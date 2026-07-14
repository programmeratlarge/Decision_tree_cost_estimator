"""Report/export tests, including acceptance test #12 (report has all sections)."""

import io as _io
from decimal import Decimal

import openpyxl
import pytest

from genomics_cost_estimator.compute import calculate_option_result, populate_required_reads
from genomics_cost_estimator.config import AppConfig
from genomics_cost_estimator.io import (
    export_results_to_excel,
    load_assay_library_rules,
    load_disclaimer,
    load_pooling_compatibility,
    load_sequencing_options,
    load_lims_services,
)
from genomics_cost_estimator.models import Project
from genomics_cost_estimator.options import label_option_result
from genomics_cost_estimator.pooling import (
    assign_pools,
    calculate_pool_fractions,
    expand_samples_to_libraries,
)
from genomics_cost_estimator.pricing import price_for_service, resolve_price
from genomics_cost_estimator.report import (
    build_report,
    render_copyable_summary,
    render_pdf_report,
)
from tests.fixtures import three_sample_gex_atac as fx

DATA = AppConfig().data_dir
RULES = load_assay_library_rules(DATA / "assay_library_rules.csv")
COMPAT = load_pooling_compatibility(DATA / "pooling_compatibility.csv")
OPTIONS = load_sequencing_options(DATA / "sequencing_options.csv")
LIMS = load_lims_services(DATA / "lims_services.csv")
DISCLAIMER = load_disclaimer(DATA / "disclaimer.md")


def _full_report():
    project = Project(project_name="MyStudy", pricing_category="internal", pi_contact="pi@cornell.edu")
    libs = populate_required_reads(
        expand_samples_to_libraries(
            fx.SAMPLES, fx.LIBRARY_TYPES, RULES,
            assay_code=fx.ASSAY_CODE, desired_reads_per_cell_override=fx.READS_PER_CELL,
        )
    )
    pools = [calculate_pool_fractions(p) for p in assign_pools(libs, COMPAT)]

    results = []
    option = next(o for o in OPTIONS if o.service_id == "2693")  # AVITI 750M
    price = resolve_price(price_for_service(LIMS, "2693"), "internal")
    for pool in pools:
        r = calculate_option_result(pool, option, price)
        results.append(r.model_copy(update={"label": label_option_result(r)}))

    return build_report(
        project=project, pools=pools, option_results=results,
        warnings=["Capacities for some options are estimated; confirm with staff."],
        disclaimer=DISCLAIMER,
    ), project


class TestBuildReport:
    def test_depth_calculations_flatten_all_libraries(self):
        report, _ = _full_report()
        assert len(report.depth_calculations) == len(fx.SAMPLES) * len(fx.LIBRARY_TYPES)

    def test_input_summary_contains_project_fields(self):
        report, _ = _full_report()
        assert "MyStudy" in report.input_summary
        assert "internal" in report.input_summary


class TestCopyableSummary:
    def test_contains_all_required_sections(self):
        # Acceptance test #12: input summary, pool summary, depth, options, warnings, disclaimer.
        report, _ = _full_report()
        text = render_copyable_summary(report)
        for section in (
            "=== DISCLAIMER ===",
            "=== INPUT SUMMARY ===",
            "=== POOL SUMMARY ===",
            "=== DEPTH CALCULATIONS ===",
            "=== SEQUENCING OPTIONS ===",
            "=== WARNINGS ===",
        ):
            assert section in text

    def test_shows_690m_reads_and_disclaimer_text(self):
        report, _ = _full_report()
        text = render_copyable_summary(report)
        assert "690,000,000" in text
        assert DISCLAIMER.strip().split("\n")[0][:20] in text


class TestExcelExport:
    def test_workbook_has_all_six_sheets(self):
        report, project = _full_report()
        data = export_results_to_excel(report, project)
        wb = openpyxl.load_workbook(_io.BytesIO(data))
        assert wb.sheetnames == [
            "InputSummary", "PoolSummary", "DepthCalculations",
            "SequencingOptions", "Warnings", "ValidationLog",
        ]

    def test_pool_summary_sheet_has_expected_reads(self):
        report, project = _full_report()
        wb = openpyxl.load_workbook(_io.BytesIO(export_results_to_excel(report, project)))
        ws = wb["PoolSummary"]
        totals = [row[2] for row in ws.iter_rows(min_row=2, values_only=True)]
        assert 690_000_000 in totals


class TestPdfExport:
    def test_pdf_renders_or_skips_without_gtk(self):
        report, _ = _full_report()
        try:
            pdf = render_pdf_report(report)
        except (OSError, ImportError) as exc:
            pytest.skip(f"WeasyPrint/GTK not available on this platform: {exc}")
        assert pdf.startswith(b"%PDF")
