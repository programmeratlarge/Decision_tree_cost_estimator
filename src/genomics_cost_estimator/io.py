"""Loading and normalizing the maintained data tables.

Loaders raise :class:`DataConfigError` when a required column is missing (a clear
admin-facing error at startup). Missing *values* within an optional field (e.g. a
blank read capacity) become ``None`` so downstream logic can route them to staff
review rather than crashing.
"""

from __future__ import annotations

import io as _io
from dataclasses import dataclass
from datetime import date as _date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

from .config import AppConfig, get_config
from .models import (
    AssayLibraryRule,
    PriceRow,
    Project,
    Report,
    SampleType,
    SequencingOption,
    ServiceEntry,
    SingleCellAssay,
)


class DataConfigError(ValueError):
    """A maintained data table is missing required columns or files."""


# --- generic reading + cell coercion -------------------------------------------------


def load_csv_or_xlsx(path_or_bytes) -> pd.DataFrame:
    """Read a CSV or XLSX file (or bytes) into an all-string DataFrame.

    Cells are read as strings with blanks preserved as empty strings so the typed
    loaders control coercion explicitly.
    """
    if isinstance(path_or_bytes, (str, Path)):
        path = Path(path_or_bytes)
        if path.suffix.lower() in (".xlsx", ".xls"):
            return pd.read_excel(path, dtype=str).fillna("")
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    buf = _io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else path_or_bytes
    try:
        buf.seek(0)
        return pd.read_csv(buf, dtype=str, keep_default_na=False)
    except Exception:
        buf.seek(0)
        return pd.read_excel(buf, dtype=str).fillna("")


def _require_columns(df: pd.DataFrame, required: set[str], source: str) -> None:
    missing = required - set(df.columns)
    if missing:
        raise DataConfigError(f"{source} is missing required columns: {sorted(missing)}")


def _str(row: pd.Series, col: str, default: str = "") -> str:
    val = row.get(col, default)
    return val.strip() if isinstance(val, str) else default


def _opt_int(row: pd.Series, col: str) -> int | None:
    s = _str(row, col)
    if not s:
        return None
    try:
        return int(float(s)) if ("." in s or "e" in s.lower()) else int(s)
    except ValueError:
        return None


def _opt_float(row: pd.Series, col: str) -> float | None:
    s = _str(row, col)
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _opt_decimal(row: pd.Series, col: str) -> Decimal | None:
    s = _str(row, col)
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _opt_date(row: pd.Series, col: str) -> _date | None:
    s = _str(row, col)
    if not s:
        return None
    try:
        return _date.fromisoformat(s)
    except ValueError:
        return None


def _bool(row: pd.Series, col: str, default: bool = True) -> bool:
    val = row.get(col, None)
    if val is None or (isinstance(val, str) and val.strip() == ""):
        return default
    return str(val).strip().upper() in ("TRUE", "YES", "1", "T", "Y")


def _split_list(value: str) -> list[str]:
    return [part.strip() for part in value.split("|") if part.strip()]


# --- typed loaders -------------------------------------------------------------------


def load_services(path) -> list[ServiceEntry]:
    df = load_csv_or_xlsx(path)
    _require_columns(df, {"service_key", "display_name", "flow"}, "services")
    entries: list[ServiceEntry] = []
    for _, row in df.iterrows():
        flow = _str(row, "flow") or "unconfigured"
        entries.append(
            ServiceEntry(
                service_key=_str(row, "service_key"),
                display_name=_str(row, "display_name"),
                flow=flow if flow in ("tenx", "unconfigured") else "unconfigured",
                platform_options=_split_list(_str(row, "platform_options")),
                sort_order=_opt_int(row, "sort_order") or 0,
                facility_id=_opt_int(row, "facility_id"),
                notes=_str(row, "notes"),
            )
        )
    entries.sort(key=lambda e: e.sort_order)
    return entries


def load_lims_services(path) -> list[PriceRow]:
    df = load_csv_or_xlsx(path)
    _require_columns(df, {"service_id", "service_name"}, "lims_services")
    rows: list[PriceRow] = []
    for _, row in df.iterrows():
        rows.append(
            PriceRow(
                service_id=_str(row, "service_id"),
                service_name=_str(row, "service_name"),
                base_price=_opt_decimal(row, "base_price"),
                external_price=_opt_decimal(row, "external_price"),
                new_base=_opt_decimal(row, "new_base"),
                new_external=_opt_decimal(row, "new_external"),
                effective_date=_opt_date(row, "effective_date"),
                display_flag=_bool(row, "display_flag"),
            )
        )
    return rows


def load_sequencing_options(path) -> list[SequencingOption]:
    df = load_csv_or_xlsx(path)
    _require_columns(df, {"service_id", "display_name"}, "sequencing_options")
    options: list[SequencingOption] = []
    for _, row in df.iterrows():
        options.append(
            SequencingOption(
                service_id=_str(row, "service_id"),
                display_name=_str(row, "display_name"),
                instrument=_str(row, "instrument"),
                run_unit=_str(row, "run_unit"),
                read_capacity_pairs=_opt_int(row, "read_capacity_pairs"),
                gb_capacity=_opt_float(row, "gb_capacity"),
                read_format=_str(row, "read_format"),
                max_cycles=_opt_int(row, "max_cycles"),
                chemistry=_str(row, "chemistry"),
                timing=_str(row, "timing"),
                notes=_str(row, "notes"),
                visible=_bool(row, "visible"),
            )
        )
    return options


def load_assay_library_rules(path) -> list[AssayLibraryRule]:
    df = load_csv_or_xlsx(path)
    _require_columns(df, {"assay_code", "library_type"}, "assay_library_rules")
    rules: list[AssayLibraryRule] = []
    for _, row in df.iterrows():
        rules.append(
            AssayLibraryRule(
                assay_code=_str(row, "assay_code"),
                library_type=_str(row, "library_type"),
                read_structure=_str(row, "read_structure"),
                compatibility_group=_str(row, "compatibility_group"),
                min_reads_per_cell=_opt_int(row, "min_reads_per_cell"),
                typical_reads_per_cell=_opt_int(row, "typical_reads_per_cell"),
                deep_reads_per_cell=_opt_int(row, "deep_reads_per_cell"),
                notes=_str(row, "notes"),
            )
        )
    return rules


def load_single_cell_assays(path) -> list[SingleCellAssay]:
    df = load_csv_or_xlsx(path)
    _require_columns(df, {"assay_key", "display_name"}, "single_cell_assays")
    assays = [
        SingleCellAssay(
            assay_key=_str(row, "assay_key"),
            display_name=_str(row, "display_name"),
            sort_order=_opt_int(row, "sort_order") or 0,
        )
        for _, row in df.iterrows()
    ]
    assays.sort(key=lambda a: a.sort_order)
    return assays


def load_sample_types(path) -> list[SampleType]:
    df = load_csv_or_xlsx(path)
    _require_columns(df, {"sample_type_key", "display_name", "allowed_assays"}, "sample_types")
    types = [
        SampleType(
            sample_type_key=_str(row, "sample_type_key"),
            display_name=_str(row, "display_name"),
            sort_order=_opt_int(row, "sort_order") or 0,
            allowed_assays=_split_list(_str(row, "allowed_assays")),
            depth_multiplier=_opt_float(row, "depth_multiplier") or 1.0,
        )
        for _, row in df.iterrows()
    ]
    types.sort(key=lambda t: t.sort_order)
    return types


def load_pooling_compatibility(path) -> dict[tuple[str, str], bool]:
    """Return an explicit compatibility lookup keyed by (library_type_a, library_type_b)."""
    df = load_csv_or_xlsx(path)
    _require_columns(
        df, {"library_type_a", "library_type_b", "compatible"}, "pooling_compatibility"
    )
    lookup: dict[tuple[str, str], bool] = {}
    for _, row in df.iterrows():
        a = _str(row, "library_type_a")
        b = _str(row, "library_type_b")
        lookup[(a, b)] = _bool(row, "compatible", default=False)
    return lookup


def load_ui_help_text(path) -> dict[str, str]:
    df = load_csv_or_xlsx(path)
    _require_columns(df, {"key", "text"}, "ui_help_text")
    return {_str(row, "key"): _str(row, "text") for _, row in df.iterrows()}


def load_disclaimer(path) -> str:
    p = Path(path)
    return p.read_text(encoding="utf-8") if p.exists() else ""


# --- bundle --------------------------------------------------------------------------


@dataclass
class DataTables:
    services: list[ServiceEntry]
    lims_services: list[PriceRow]
    sequencing_options: list[SequencingOption]
    assay_library_rules: list[AssayLibraryRule]
    single_cell_assays: list[SingleCellAssay]
    sample_types: list[SampleType]
    pooling_compatibility: dict[tuple[str, str], bool]
    ui_help_text: dict[str, str]
    disclaimer: str


def load_all(config: AppConfig | None = None) -> DataTables:
    cfg = config or get_config()
    return DataTables(
        services=load_services(cfg.services_path),
        lims_services=load_lims_services(cfg.lims_services_path),
        sequencing_options=load_sequencing_options(cfg.sequencing_options_path),
        assay_library_rules=load_assay_library_rules(cfg.assay_library_rules_path),
        single_cell_assays=load_single_cell_assays(cfg.single_cell_assays_path),
        sample_types=load_sample_types(cfg.sample_types_path),
        pooling_compatibility=load_pooling_compatibility(cfg.pooling_compatibility_path),
        ui_help_text=load_ui_help_text(cfg.ui_help_text_path),
        disclaimer=load_disclaimer(cfg.disclaimer_path),
    )


# --- Excel export --------------------------------------------------------------------


def export_results_to_excel(report: Report, project: Project) -> bytes:
    """Write the report to an .xlsx workbook with one sheet per section."""
    buf = _io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        _sheet_input_summary(report, project).to_excel(writer, sheet_name="InputSummary", index=False)
        _sheet_pool_summary(report).to_excel(writer, sheet_name="PoolSummary", index=False)
        _sheet_depth(report).to_excel(writer, sheet_name="DepthCalculations", index=False)
        _sheet_options(report).to_excel(writer, sheet_name="SequencingOptions", index=False)
        _sheet_warnings(report).to_excel(writer, sheet_name="Warnings", index=False)
        _sheet_validation_log().to_excel(writer, sheet_name="ValidationLog", index=False)
    return buf.getvalue()


def _sheet_input_summary(report: Report, project: Project) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"Field": "Project Name", "Value": project.project_name},
            {"Field": "Pricing Category", "Value": project.pricing_category or ""},
            {"Field": "PI/Contact", "Value": project.pi_contact},
            {"Field": "Sample Type", "Value": project.sample_type},
            {"Field": "Single-Cell Assay", "Value": project.single_cell_assay},
            {"Field": "Library Status", "Value": "Prepared" if project.is_prepared else "Planning"},
            {"Field": "Disclaimer", "Value": report.disclaimer},
        ]
    )


def _sheet_pool_summary(report: Report) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Pool ID": pool.pool_id,
                "Library Types": ", ".join(pool.library_types),
                "Total Requested Reads": pool.total_requested_reads,
                "Warnings": "; ".join(pool.compatibility_warnings),
            }
            for pool in report.pool_summary
        ]
    )


def _sheet_depth(report: Report) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Sample": lib.sample_name,
                "Library Type": lib.library_type,
                "Target Cells": lib.target_cells,
                "Desired Reads/Cell": lib.desired_reads_per_cell,
                "Required Reads": lib.required_reads,
                "Pool Fraction": f"{lib.pool_fraction:.1%}",
                "Warnings": "; ".join(lib.warnings),
            }
            for lib in report.depth_calculations
        ]
    )


def _sheet_options(report: Report) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Pool ID": r.pool_id,
                "Option": r.sequencing_option.display_name,
                "Instrument": r.sequencing_option.instrument,
                "Purchased Capacity": r.purchased_capacity,
                "Requested Reads": r.requested_reads,
                "Coverage Factor": f"{r.coverage_factor:.2f}",
                "Under/Over Target %": f"{r.under_over_target_pct:+.1f}%",
                "Cost": str(r.cost) if r.cost is not None else "staff review",
                "Label": r.label,
                "Notes": r.notes,
            }
            for r in report.sequencing_options
        ]
    )


def _sheet_warnings(report: Report) -> pd.DataFrame:
    return pd.DataFrame({"Warning": report.warnings})


def _sheet_validation_log() -> pd.DataFrame:
    return pd.DataFrame(columns=["Severity", "Field", "Message"])
