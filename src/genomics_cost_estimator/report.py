"""Report assembly and rendering: copyable text, PDF (WeasyPrint), and Excel (io.py).

``build_report`` assembles a :class:`Report` from pipeline outputs so the report
can be produced and tested without the web layer.
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from markdown import markdown
from markupsafe import Markup

from .models import OptionResult, Pool, Project, Report

_TEMPLATES_DIR = Path(__file__).parent / "templates"


def render_markdown(text: str) -> Markup:
    """Render maintained Markdown (e.g. ``data/disclaimer.md``) as display HTML.

    Reports keep the Markdown source verbatim so the plain-text and Excel exports stay
    readable; only the HTML surfaces convert it. The source files are maintainer-authored
    and ship with the app, so the result is marked safe — never pass user input here.
    """
    return Markup(markdown(text))


def _jinja_env() -> Environment:
    env = Environment(loader=FileSystemLoader(str(_TEMPLATES_DIR)), autoescape=True)
    env.filters["thousands"] = lambda n: f"{int(n):,}" if n is not None else ""
    env.filters["signed_pct"] = lambda n: f"{float(n):+.1f}%" if n is not None else ""
    env.filters["pct1"] = lambda n: f"{float(n) * 100:.1f}%" if n is not None else ""
    env.filters["fmt2"] = lambda n: f"{float(n):.2f}" if n is not None else ""
    env.filters["markdown"] = render_markdown
    return env


def render_input_summary(project: Project) -> str:
    lines = [
        f"Project: {project.project_name or '(unnamed)'}",
        f"Pricing category: {project.pricing_category or '(not set)'}",
        f"PI/contact: {project.pi_contact or '(none)'}",
        f"Sample type: {project.sample_type or '(not set)'}",
        f"Single-cell assay: {project.single_cell_assay or '(not set)'}",
        f"Library status: {'Prepared' if project.is_prepared else 'Planning'}",
        f"Turnaround preference: {project.turnaround}",
        f"Final pool QC: {project.final_pool_qc}",
    ]
    return "\n".join(lines)


def build_report(
    project: Project,
    pools: list[Pool],
    option_results: list[OptionResult],
    warnings: list[str],
    disclaimer: str,
    selected_scenario: str | None = None,
) -> Report:
    depth_calculations = [lib for pool in pools for lib in pool.library_instances]
    return Report(
        input_summary=render_input_summary(project),
        project=project,
        pool_summary=pools,
        depth_calculations=depth_calculations,
        sequencing_options=option_results,
        warnings=warnings,
        selected_scenario=selected_scenario,
        disclaimer=disclaimer,
    )


def render_copyable_summary(report: Report) -> str:
    sections: list[str] = []

    if report.disclaimer:
        sections.append("=== DISCLAIMER ===")
        sections.append(report.disclaimer)

    if report.input_summary:
        sections.append("=== INPUT SUMMARY ===")
        sections.append(report.input_summary)

    if report.pool_summary:
        sections.append("=== POOL SUMMARY ===")
        for pool in report.pool_summary:
            sections.append(
                f"Pool: {pool.pool_id}  |  Library types: {', '.join(pool.library_types)}"
            )
            sections.append(f"  Total requested reads: {pool.total_requested_reads:,}")
            for lib in pool.library_instances:
                sections.append(
                    f"  {lib.sample_name:<20} {lib.library_type:<8} "
                    f"{lib.target_cells:>10,} cells  "
                    f"{lib.required_reads:>14,} reads  "
                    f"fraction: {lib.pool_fraction:.1%}"
                )
            for w in pool.compatibility_warnings:
                sections.append(f"  [STAFF REVIEW] {w}")

    if report.depth_calculations:
        sections.append("=== DEPTH CALCULATIONS ===")
        header = (
            f"{'Sample':<20} {'Library':<8} {'Cells':>10} "
            f"{'Reads/Cell':>12} {'Req Reads':>14} {'Fraction':>10}"
        )
        sections.append(header)
        sections.append("-" * len(header))
        for lib in report.depth_calculations:
            sections.append(
                f"{lib.sample_name:<20} {lib.library_type:<8} "
                f"{lib.target_cells:>10,} {lib.desired_reads_per_cell:>12,} "
                f"{lib.required_reads:>14,} {lib.pool_fraction:>9.1%}"
            )

    if report.sequencing_options:
        sections.append("=== SEQUENCING OPTIONS ===")
        for r in report.sequencing_options:
            cost_str = f"${r.cost:,.2f}" if r.cost is not None else "staff review"
            sections.append(
                f"{r.sequencing_option.display_name} | {r.sequencing_option.instrument} | "
                f"capacity: {r.purchased_capacity:,} | "
                f"coverage: {r.coverage_factor:.2f}x ({r.under_over_target_pct:+.1f}%) | "
                f"cost: {cost_str} | {r.label}"
            )

    if report.warnings:
        sections.append("=== WARNINGS ===")
        for w in report.warnings:
            sections.append(f"  ! {w}")

    return "\n".join(sections)


def render_report_html(report: Report) -> str:
    """Render the printable report document. Split out from :func:`render_pdf_report`
    so the template stays testable where GTK3 (and therefore WeasyPrint) is absent."""
    return _jinja_env().get_template("report.html").render(report=report)


def render_pdf_report(report: Report) -> bytes:
    # Lazy import: WeasyPrint initializes GTK/Pango on first use and is unavailable
    # on Windows without GTK3 (works in Docker).
    from weasyprint import HTML  # noqa: PLC0415

    return HTML(string=render_report_html(report)).write_pdf()
