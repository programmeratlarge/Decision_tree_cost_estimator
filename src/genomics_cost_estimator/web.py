"""FastAPI web wizard for the genomics cost estimator.

Routes are deliberately thin: they read/write per-session wizard state and delegate
all scientific work to the pure functions in pooling/compute/pricing/options/report.
Wizard state lives in a process-local, in-memory store keyed by a session cookie, so
nothing is persisted to disk and state is discarded when the process exits (spec §6).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from .compute import (
    SHARED_LANE_ADD_UNIT,
    SHARED_LANE_FIRST_UNIT,
    calculate_option_result,
    calculate_shared_lane_option_result,
    populate_required_reads,
)
from .config import get_config
from .io import DataTables, export_results_to_excel, load_all
from .models import (
    OptionResult,
    Pool,
    Project,
    Report,
    Sample,
    SampleType,
    SequencingOption,
    SingleCellAssay,
)
from .options import (
    filter_options_for_pool,
    label_option_result,
    rank_option_results,
)
from .pooling import assign_pools, calculate_pool_fractions, expand_samples_to_libraries
from .pricing import price_for_service, resolve_price
from .report import build_report, render_copyable_summary, render_markdown, render_pdf_report
from .services import get_service, is_configured, list_services

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

DATA: DataTables = load_all()
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
# Maintained Markdown (the disclaimer) is authored in data/ and displayed as HTML.
templates.env.filters["markdown"] = render_markdown

# Ordered wizard steps for the pill/breadcrumb header. The disclaimer applies to every
# service, so it gates the whole app ahead of the service picker; the service picker and
# the project context share one tab; the rest of the steps belong to the live 10x flow.
STEPS: list[tuple[str, str]] = [
    ("disclaimer", "Disclaimer"),
    ("services", "Service & Project"),
    ("samples", "Samples"),
    ("pooling", "Pooling"),
    ("depth", "Depth"),
    ("options", "Options"),
    ("report", "Report"),
]

app = FastAPI(title="Genomics Cost Estimator")


# --- session state -------------------------------------------------------------------


@dataclass
class WizardState:
    service_key: str = ""
    disclaimer_accepted: bool = False
    project: Project | None = None
    sample_type: str = ""  # sample_type_key
    assay_code: str = ""  # single-cell assay_key; derives library_types from the rules
    library_types: list[str] = field(default_factory=list)
    samples: list[Sample] = field(default_factory=list)
    depth_overrides: dict[str, int] = field(default_factory=dict)


_SESSIONS: dict[str, WizardState] = {}


def _session(request: Request) -> tuple[str, WizardState]:
    sid = request.cookies.get("sid") or uuid4().hex
    return sid, _SESSIONS.setdefault(sid, WizardState())


def _with_cookie(response: Response, sid: str) -> Response:
    response.set_cookie("sid", sid, httponly=True, samesite="lax")
    return response


_STEP_KEYS = [key for key, _ in STEPS]


def _render(request: Request, sid: str, name: str, active: str, **ctx) -> Response:
    active_index = _STEP_KEYS.index(active) if active in _STEP_KEYS else -1
    context = {
        "request": request,
        "steps": STEPS,
        "active": active,
        "active_index": active_index,
        **ctx,
    }
    return _with_cookie(templates.TemplateResponse(request, name, context), sid)


def _redirect(url: str, sid: str) -> Response:
    return _with_cookie(RedirectResponse(url, status_code=303), sid)


# --- calculation pipeline (delegates to pure functions) ------------------------------


def _build_pools(state: WizardState) -> list[Pool]:
    libraries = expand_samples_to_libraries(
        state.samples,
        state.library_types,
        DATA.assay_library_rules,
        assay_code=state.assay_code,
        desired_reads_per_cell_override=state.depth_overrides or None,
    )
    libraries = populate_required_reads(libraries)
    pools = assign_pools(libraries, DATA.pooling_compatibility)
    return [calculate_pool_fractions(pool) for pool in pools]


def _resolve(service_id: str, pricing_category: str):
    price_row = price_for_service(DATA.lims_services, service_id)
    return resolve_price(price_row, pricing_category) if price_row else None


def _shared_lane_result(
    pool: Pool,
    first_option: SequencingOption,
    add_option: SequencingOption | None,
    pricing_category: str,
) -> OptionResult:
    """One combined shared-lane result: increments rounded up and priced together."""
    result = calculate_shared_lane_option_result(
        pool,
        first_option,
        _resolve(first_option.service_id, pricing_category),
        _resolve(add_option.service_id, pricing_category) if add_option else None,
        increment_reads=get_config().shared_lane_increment,
    )
    return result.model_copy(update={"label": label_option_result(result)})


def _option_results_by_pool(
    pools: list[Pool], pricing_category: str
) -> dict[str, list[OptionResult]]:
    results: dict[str, list[OptionResult]] = {}
    for pool in pools:
        pool_results: list[OptionResult] = []
        shared_first: SequencingOption | None = None
        shared_add: SequencingOption | None = None
        for option in filter_options_for_pool(pool, DATA.sequencing_options):
            # The two shared-lane increments are collapsed into one priced row below,
            # so they never go through the per-option loop.
            if option.run_unit == SHARED_LANE_FIRST_UNIT:
                shared_first = option
                continue
            if option.run_unit == SHARED_LANE_ADD_UNIT:
                shared_add = option
                continue
            price = _resolve(option.service_id, pricing_category)
            result = calculate_option_result(pool, option, price)
            pool_results.append(result.model_copy(update={"label": label_option_result(result)}))
        if shared_first is not None:
            pool_results.append(
                _shared_lane_result(pool, shared_first, shared_add, pricing_category)
            )
        results[pool.pool_id] = rank_option_results(pool_results)
    return results


def _collect_warnings(pools: list[Pool]) -> list[str]:
    seen: dict[str, None] = {}
    for pool in pools:
        for warning in pool.compatibility_warnings:
            seen.setdefault(warning, None)
        for lib in pool.library_instances:
            for warning in lib.warnings:
                seen.setdefault(warning, None)
    return list(seen)


def _build_report(state: WizardState) -> tuple[Report, list[Pool], dict[str, list[OptionResult]]]:
    pools = _build_pools(state)
    results = _option_results_by_pool(pools, state.project.pricing_category)
    flat_results = [r for pool in pools for r in results[pool.pool_id]]
    report = build_report(
        state.project, pools, flat_results, _collect_warnings(pools), DATA.disclaimer
    )
    return report, pools, results


def _project_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug or "project"


def _export_filename(project: Project, ext: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return f"10x_sequencing_estimate_{_project_slug(project.project_name)}_{stamp}.{ext}"


def _rule_for(assay_code: str, library_type: str):
    return next(
        (
            r
            for r in DATA.assay_library_rules
            if r.assay_code.upper() == assay_code.upper()
            and r.library_type.upper() == library_type.upper()
        ),
        None,
    )


# --- sample type + single-cell assay lookups (Samples tab) ----------------------------


def _sample_type_by_key(key: str) -> SampleType | None:
    return next((t for t in DATA.sample_types if t.sample_type_key == key), None)


def _assay_by_key(key: str) -> SingleCellAssay | None:
    return next((a for a in DATA.single_cell_assays if a.assay_key == key), None)


def _assays_for_sample_type(sample_type: SampleType | None) -> list[SingleCellAssay]:
    """The assays offered for a sample type. An unknown/missing type offers all assays."""
    if sample_type is None:
        return list(DATA.single_cell_assays)
    allowed = set(sample_type.allowed_assays)
    return [a for a in DATA.single_cell_assays if a.assay_key in allowed]


def _library_types_for_assay(assay_key: str) -> list[str]:
    """Library types an assay expands into, e.g. multiome -> [GEX, ATAC]. Order-preserving."""
    seen: dict[str, None] = {}
    for r in DATA.assay_library_rules:
        if r.assay_code == assay_key:
            seen.setdefault(r.library_type, None)
    return list(seen)


# --- step 1: disclaimer (applies to every service, so it gates the whole app) ---------


@app.get("/")
def disclaimer_get(request: Request) -> Response:
    sid, _ = _session(request)
    return _render(request, sid, "disclaimer.html", "disclaimer", disclaimer=DATA.disclaimer)


@app.post("/disclaimer")
def disclaimer_post(request: Request, accept: str = Form(default="")) -> Response:
    sid, state = _session(request)
    if not accept:
        return _render(
            request,
            sid,
            "disclaimer.html",
            "disclaimer",
            disclaimer=DATA.disclaimer,
            error="You must acknowledge the disclaimer to continue.",
        )
    state.disclaimer_accepted = True
    return _redirect("/services", sid)


# --- step 2: service picker + project context (one tab) + router ---------------------


def _combined_tab_context(
    selected_service_key: str = "",
    project_name: str = "",
    pi_contact: str = "",
    pricing_category: str = "",
    is_prepared: bool = False,
) -> dict[str, object]:
    """Template context for the combined Service & Project tab.

    Values are passed as raw form fields rather than a ``Project`` so a submit that
    fails validation can be re-rendered exactly as the user typed it (a half-built
    ``Project`` would have to invent a pricing category).
    """
    return {
        "services": list_services(DATA.services),
        "selected_service_key": selected_service_key,
        "project_name": project_name,
        "pi_contact": pi_contact,
        "pricing_category": pricing_category,
        "is_prepared": is_prepared,
    }


@app.get("/services")
def services_page(request: Request) -> Response:
    sid, state = _session(request)
    if not state.disclaimer_accepted:
        return _redirect("/", sid)
    project = state.project
    return _render(
        request,
        sid,
        "services.html",
        "services",
        **_combined_tab_context(
            selected_service_key=state.service_key,
            project_name=project.project_name if project else "",
            pi_contact=project.pi_contact if project else "",
            pricing_category=project.pricing_category if project else "",
            is_prepared=project.is_prepared if project else False,
        ),
    )


@app.post("/select")
def select_service_and_project(
    request: Request,
    service_key: str = Form(...),
    project_name: str = Form(default=""),
    pricing_category: str = Form(default=""),
    pi_contact: str = Form(default=""),
    is_prepared: str = Form(default=""),
) -> Response:
    sid, state = _session(request)
    if not state.disclaimer_accepted:
        return _redirect("/", sid)
    entry = get_service(DATA.services, service_key)
    if entry is None:
        return _redirect("/services", sid)
    # An unconfigured service is a dead end, so route there before asking for a pricing
    # category the user would never spend.
    if not is_configured(entry):
        return _render(request, sid, "not_configured.html", "services", service=entry)
    if pricing_category not in ("internal", "external"):
        return _render(
            request,
            sid,
            "services.html",
            "services",
            **_combined_tab_context(
                selected_service_key=service_key,
                project_name=project_name,
                pi_contact=pi_contact,
                pricing_category=pricing_category,
                is_prepared=bool(is_prepared),
            ),
            error="Pricing category is required (internal or external).",
        )
    state.service_key = service_key
    state.project = Project(
        project_name=project_name,
        pricing_category=pricing_category,
        pi_contact=pi_contact,
        is_prepared=bool(is_prepared),
    )
    return _redirect("/tenx/samples", sid)


# --- 10x flow: steps -----------------------------------------------------------------


def _samples_context(state: WizardState, selected_sample_type: str, selected_assay: str) -> dict:
    sample_type = _sample_type_by_key(selected_sample_type)
    return {
        "sample_types": DATA.sample_types,
        "selected_sample_type": selected_sample_type,
        "assays": _assays_for_sample_type(sample_type),
        "selected_assay": selected_assay,
        "state": state,
    }


@app.get("/tenx/samples")
def samples_get(request: Request) -> Response:
    sid, state = _session(request)
    if state.project is None:
        return _redirect("/services", sid)
    selected_type = state.sample_type or (
        DATA.sample_types[0].sample_type_key if DATA.sample_types else ""
    )
    return _render(
        request,
        sid,
        "tenx/samples.html",
        "samples",
        **_samples_context(state, selected_type, state.assay_code),
    )


@app.get("/tenx/samples/assays")
def sample_assays(request: Request, sample_type: str = "") -> Response:
    """HTMX partial: the assay options allowed for the chosen sample type."""
    st = _sample_type_by_key(sample_type)
    return templates.TemplateResponse(
        request,
        "partials/assay_options.html",
        {"request": request, "assays": _assays_for_sample_type(st), "selected_assay": ""},
    )


@app.get("/tenx/samples/row")
def sample_row(request: Request) -> Response:
    return templates.TemplateResponse(request, "partials/sample_row.html", {"request": request})


@app.post("/tenx/samples")
def samples_post(
    request: Request,
    sample_type: str = Form(default=""),
    assay_code: str = Form(default=""),
    sample_name: list[str] = Form(default=[]),
    target_cells: list[str] = Form(default=[]),
) -> Response:
    sid, state = _session(request)
    if state.project is None:
        return _redirect("/services", sid)

    samples: list[Sample] = []
    errors: list[str] = []
    for name, cells in zip(sample_name, target_cells):
        name = name.strip()
        if not name:
            continue
        try:
            count = int(cells)
        except ValueError:
            errors.append(f"Sample '{name}': target cells must be a whole number.")
            continue
        if count <= 0:
            errors.append(f"Sample '{name}': target cells must be a positive integer.")
            continue
        samples.append(Sample(sample_name=name, target_cells=count))

    st = _sample_type_by_key(sample_type)
    assay = _assay_by_key(assay_code)
    if st is None:
        errors.append("Select a single-cell sample type.")
    if assay is None:
        errors.append("Select a single-cell assay.")
    elif st is not None and assay.assay_key not in st.allowed_assays:
        errors.append(
            f"'{assay.display_name}' is not available for sample type '{st.display_name}'."
        )
    if not samples:
        errors.append("Enter at least one sample with a positive target-cell count.")

    if errors:
        return _render(
            request,
            sid,
            "tenx/samples.html",
            "samples",
            **_samples_context(state, sample_type, assay_code),
            errors=errors,
        )

    state.sample_type = sample_type
    state.assay_code = assay.assay_key
    state.library_types = _library_types_for_assay(assay.assay_key)
    state.samples = samples
    state.depth_overrides = {}
    state.project = state.project.model_copy(
        update={"sample_type": st.display_name, "single_cell_assay": assay.display_name}
    )
    return _redirect("/tenx/pooling", sid)


@app.get("/tenx/pooling")
def pooling_get(request: Request) -> Response:
    sid, state = _session(request)
    if not state.samples:
        return _redirect("/tenx/samples", sid)
    pools = _build_pools(state)
    return _render(
        request,
        sid,
        "tenx/pooling.html",
        "pooling",
        pools=pools,
        warnings=_collect_warnings(pools),
    )


@app.get("/tenx/depth")
def depth_get(request: Request) -> Response:
    sid, state = _session(request)
    if not state.samples:
        return _redirect("/tenx/samples", sid)
    sample_type = _sample_type_by_key(state.sample_type)
    multiplier = sample_type.depth_multiplier if sample_type else 1.0
    rows = []
    for lib_type in state.library_types:
        rule = _rule_for(state.assay_code, lib_type)
        typical = (rule.typical_reads_per_cell if rule else 0) or 0
        # The sample type nudges the starting depth (provisional; multipliers are 1.0 today).
        current = state.depth_overrides.get(lib_type, round(typical * multiplier))
        rows.append(
            {
                "library_type": lib_type,
                "min": rule.min_reads_per_cell if rule else None,
                "typical": rule.typical_reads_per_cell if rule else None,
                "deep": rule.deep_reads_per_cell if rule else None,
                "current": current,
            }
        )
    return _render(request, sid, "tenx/depth.html", "depth", rows=rows)


@app.post("/tenx/depth")
async def depth_post(request: Request) -> Response:
    sid, state = _session(request)
    if not state.samples:
        return _redirect("/tenx/samples", sid)
    form = await request.form()
    overrides: dict[str, int] = {}
    for lib_type in state.library_types:
        raw = form.get(f"reads_{lib_type}")
        if raw:
            try:
                overrides[lib_type] = int(raw)
            except ValueError:
                continue
    state.depth_overrides = overrides
    return _redirect("/tenx/options", sid)


@app.get("/tenx/options")
def options_get(request: Request) -> Response:
    sid, state = _session(request)
    if not state.samples or state.project is None:
        return _redirect("/tenx/samples", sid)
    pools = _build_pools(state)
    results = _option_results_by_pool(pools, state.project.pricing_category)
    return _render(
        request,
        sid,
        "tenx/options.html",
        "options",
        pools=pools,
        results=results,
    )


@app.get("/tenx/report")
def report_get(request: Request) -> Response:
    sid, state = _session(request)
    if not state.samples or state.project is None:
        return _redirect("/tenx/samples", sid)
    report, pools, results = _build_report(state)
    return _render(
        request,
        sid,
        "tenx/report.html",
        "report",
        report=report,
        results=results,
        pools=pools,
        copyable=render_copyable_summary(report),
    )


def _attachment_headers(filename: str) -> dict[str, str]:
    return {"content-disposition": f'attachment; filename="{filename}"'}


@app.get("/tenx/export/xlsx")
def export_xlsx(request: Request) -> Response:
    sid, state = _session(request)
    if not state.samples or state.project is None:
        return _redirect("/tenx/samples", sid)
    report, _, _ = _build_report(state)
    content = export_results_to_excel(report, state.project)
    return Response(
        content=content,
        media_type=XLSX_MEDIA_TYPE,
        headers=_attachment_headers(_export_filename(state.project, "xlsx")),
    )


@app.get("/tenx/export/text")
def export_text(request: Request) -> Response:
    sid, state = _session(request)
    if not state.samples or state.project is None:
        return _redirect("/tenx/samples", sid)
    report, _, _ = _build_report(state)
    return PlainTextResponse(
        render_copyable_summary(report),
        headers=_attachment_headers(_export_filename(state.project, "txt")),
    )


@app.get("/tenx/export/pdf")
def export_pdf(request: Request) -> Response:
    sid, state = _session(request)
    if not state.samples or state.project is None:
        return _redirect("/tenx/samples", sid)
    report, _, _ = _build_report(state)
    try:
        content = render_pdf_report(report)
    except (OSError, ImportError):
        # WeasyPrint needs GTK3, which is absent on Windows dev boxes (present in Docker).
        return HTMLResponse(
            "<p>PDF export is unavailable on this server (WeasyPrint/GTK3 not installed). "
            "Use the Excel or copy-to-clipboard export, or ask facility staff.</p>",
            status_code=503,
        )
    return Response(
        content=content,
        media_type="application/pdf",
        headers=_attachment_headers(_export_filename(state.project, "pdf")),
    )


def main() -> None:
    import os

    import uvicorn

    # HOST defaults to loopback for local dev; Docker sets HOST=0.0.0.0 so the
    # published port is reachable from outside the container.
    uvicorn.run(
        app,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "7863")),
    )


if __name__ == "__main__":
    main()
