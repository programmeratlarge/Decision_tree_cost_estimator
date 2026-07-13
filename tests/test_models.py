"""Tests for the typed domain models.

Models enforce structure (required fields, types, enums, defaults, Decimal/date
coercion). Business-rule range checks live in validation.py and are tested there.
"""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from genomics_cost_estimator.models import (
    AssayLibraryRule,
    LibraryInstance,
    PriceRow,
    Project,
    Sample,
    SequencingOption,
    ServiceEntry,
    Severity,
    ValidationMessage,
    ValidationResult,
)


class TestSample:
    def test_defaults_applied(self):
        s = Sample(sample_name="S1", target_cells=5000)
        assert s.sample_priority_weight == 1.0
        assert s.notes == ""

    def test_missing_required_field_raises(self):
        with pytest.raises(ValidationError):
            Sample(sample_name="S1")  # target_cells missing

    def test_numeric_string_is_coerced_to_int(self):
        s = Sample(sample_name="S1", target_cells="5000")
        assert s.target_cells == 5000

    def test_non_numeric_target_cells_raises(self):
        with pytest.raises(ValidationError):
            Sample(sample_name="S1", target_cells="abc")


class TestProject:
    def test_pricing_category_defaults_to_none(self):
        assert Project().pricing_category is None

    def test_invalid_pricing_category_rejected(self):
        with pytest.raises(ValidationError):
            Project(pricing_category="freebie")

    @pytest.mark.parametrize("category", ["internal", "external"])
    def test_valid_pricing_categories_accepted(self, category):
        assert Project(pricing_category=category).pricing_category == category

    def test_turnaround_and_qc_defaults(self):
        p = Project()
        assert p.turnaround == "unknown"
        assert p.final_pool_qc == "unknown"


class TestServiceEntry:
    def test_flow_defaults_to_unconfigured(self):
        e = ServiceEntry(service_key="genomics_illumina", display_name="Genomics (Illumina Sequencing)")
        assert e.flow == "unconfigured"
        assert e.platform_options == []

    def test_invalid_flow_rejected(self):
        with pytest.raises(ValidationError):
            ServiceEntry(service_key="x", display_name="X", flow="spatial")

    def test_tenx_flow_with_platforms(self):
        e = ServiceEntry(
            service_key="tenx",
            display_name="10x Single-Cell",
            flow="tenx",
            platform_options=["Illumina", "AVITI"],
            sort_order=1,
        )
        assert e.flow == "tenx"
        assert e.platform_options == ["Illumina", "AVITI"]


class TestPriceRow:
    def test_decimal_and_date_coercion(self):
        row = PriceRow(
            service_id="2449",
            service_name="NovaSeq shared lane first 50M",
            base_price="185.00",
            external_price="305.00",
            effective_date="2099-01-01",
        )
        assert row.base_price == Decimal("185.00")
        assert row.external_price == Decimal("305.00")
        assert row.effective_date == date(2099, 1, 1)
        assert row.new_base is None

    def test_display_flag_bool_coercion(self):
        assert PriceRow(service_id="1", service_name="x", display_flag="true").display_flag is True
        assert PriceRow(service_id="1", service_name="x", display_flag="false").display_flag is False


class TestConfigurationModels:
    def test_sequencing_option_allows_missing_capacity(self):
        opt = SequencingOption(service_id="2432", display_name="NovaSeqX 10B")
        assert opt.read_capacity_pairs is None
        assert opt.max_cycles is None
        assert opt.visible is True

    def test_assay_rule_allows_missing_depth_defaults(self):
        rule = AssayLibraryRule(assay_code="CG000338G", library_type="GEX")
        assert rule.min_reads_per_cell is None
        assert rule.compatibility_group == ""


class TestValidationResult:
    def test_is_blocking_true_when_any_blocking(self):
        vr = ValidationResult(
            messages=[
                ValidationMessage(severity=Severity.warning, message="w"),
                ValidationMessage(severity=Severity.blocking, message="b"),
            ]
        )
        assert vr.is_blocking is True
        assert vr.needs_staff_review is False

    def test_needs_staff_review_and_filtering(self):
        vr = ValidationResult(
            messages=[
                ValidationMessage(severity=Severity.staff_review, message="s"),
                ValidationMessage(severity=Severity.warning, message="w"),
            ]
        )
        assert vr.is_blocking is False
        assert vr.needs_staff_review is True
        assert len(vr.by_severity(Severity.staff_review)) == 1

    def test_empty_result_is_clean(self):
        vr = ValidationResult()
        assert vr.is_blocking is False
        assert vr.needs_staff_review is False
