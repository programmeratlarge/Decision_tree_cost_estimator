"""Tests for validation: blocking user errors, staff-review rule gaps, warnings."""

from genomics_cost_estimator.config import AppConfig
from genomics_cost_estimator.io import (
    load_assay_library_rules,
    load_lims_services,
    load_pooling_compatibility,
    load_sequencing_options,
)
from genomics_cost_estimator.models import (
    LibraryInstance,
    Project,
    Sample,
    Severity,
    SequencingOption,
)
from genomics_cost_estimator.validation import (
    run_all_validations,
    validate_library_depths,
    validate_project_inputs,
    validate_rules_tables,
)

DATA = AppConfig().data_dir
RULES = load_assay_library_rules(DATA / "assay_library_rules.csv")
LIMS = load_lims_services(DATA / "lims_services.csv")
OPTIONS = load_sequencing_options(DATA / "sequencing_options.csv")
COMPAT = load_pooling_compatibility(DATA / "pooling_compatibility.csv")


def _severities(messages):
    return {m.severity for m in messages}


class TestValidateProjectInputs:
    def test_valid_project_has_no_messages(self):
        project = Project(pricing_category="internal")
        samples = [Sample(sample_name="S1", target_cells=5000)]
        assert validate_project_inputs(project, samples) == []

    def test_missing_pricing_category_blocks(self):
        msgs = validate_project_inputs(Project(), [Sample(sample_name="S1", target_cells=5000)])
        assert any(m.severity == Severity.blocking and m.field == "pricing_category" for m in msgs)

    def test_zero_and_negative_target_cells_block(self):
        project = Project(pricing_category="internal")
        for bad in (0, -100):
            msgs = validate_project_inputs(project, [Sample(sample_name="S1", target_cells=bad)])
            assert any(m.severity == Severity.blocking and m.field == "target_cells" for m in msgs)

    def test_empty_sample_list_blocks(self):
        msgs = validate_project_inputs(Project(pricing_category="external"), [])
        assert any(m.severity == Severity.blocking and m.field == "samples" for m in msgs)

    def test_nonpositive_weight_blocks(self):
        project = Project(pricing_category="internal")
        samples = [Sample(sample_name="S1", target_cells=5000, sample_priority_weight=0)]
        msgs = validate_project_inputs(project, samples)
        assert any(m.field == "sample_priority_weight" for m in msgs)


class TestValidateRulesTables:
    def test_unknown_assay_is_staff_review(self):
        # Acceptance test #10: unconfigured assay -> staff review, not a confident estimate.
        msgs = validate_rules_tables(LIMS, OPTIONS, RULES, COMPAT, assay_code="CG999999", library_types=["GEX"])
        staff = [m for m in msgs if m.severity == Severity.staff_review and m.field == "assay_code"]
        assert len(staff) == 1
        assert "not configured" in staff[0].message

    def test_known_assay_and_library_types_clean(self):
        msgs = validate_rules_tables(
            LIMS, OPTIONS, RULES, COMPAT, assay_code="multiome", library_types=["GEX", "ATAC"]
        )
        assert Severity.staff_review not in _severities(msgs)

    def test_library_type_not_valid_for_assay_is_staff_review(self):
        # immune_profiling defines VDJ, not ATAC.
        msgs = validate_rules_tables(
            LIMS, OPTIONS, RULES, COMPAT, assay_code="immune_profiling", library_types=["ATAC"]
        )
        assert any(m.field == "library_types" and m.severity == Severity.staff_review for m in msgs)

    def test_undefined_compatibility_pair_is_staff_review(self):
        msgs = validate_rules_tables(
            LIMS, OPTIONS, RULES, COMPAT, assay_code="multiome", library_types=["GEX", "SPATIAL"]
        )
        assert any(
            m.field == "library_types" and "Compatibility" in m.message for m in msgs
        )

    def test_option_without_price_is_staff_review(self):
        orphan = SequencingOption(service_id="0000", display_name="Mystery Sequencer")
        msgs = validate_rules_tables(LIMS, [orphan], RULES, COMPAT)
        assert any(m.field == "service_id" and m.severity == Severity.staff_review for m in msgs)


class TestValidateLibraryDepths:
    def _lib(self, reads):
        return LibraryInstance(
            sample_name="S1", library_type="GEX", assay_code="multiome",
            target_cells=5000, desired_reads_per_cell=reads,
        )

    def test_within_range_no_warning(self):
        # multiome GEX: min 20000, deep 50000.
        assert validate_library_depths([self._lib(25000)], RULES) == []

    def test_below_minimum_warns(self):
        msgs = validate_library_depths([self._lib(5000)], RULES)
        assert any(m.severity == Severity.warning and "below" in m.message for m in msgs)

    def test_above_deep_warns(self):
        msgs = validate_library_depths([self._lib(80000)], RULES)
        assert any(m.severity == Severity.warning and "above" in m.message for m in msgs)

    def test_nonpositive_reads_blocks(self):
        msgs = validate_library_depths([self._lib(0)], RULES)
        assert any(m.severity == Severity.blocking for m in msgs)


class TestRunAllValidations:
    def test_aggregate_blocking_and_staff_review(self):
        result = run_all_validations(
            project=Project(),  # missing pricing category -> blocking
            samples=[Sample(sample_name="S1", target_cells=5000)],
            lims_services=LIMS, options=OPTIONS, rules=RULES, compatibility=COMPAT,
            assay_code="CG999999", library_types=["GEX"],  # unknown assay -> staff review
        )
        assert result.is_blocking is True
        assert result.needs_staff_review is True

    def test_clean_run_has_no_blocking_or_staff_review(self):
        result = run_all_validations(
            project=Project(pricing_category="internal"),
            samples=[Sample(sample_name="S1", target_cells=5000)],
            lims_services=LIMS, options=OPTIONS, rules=RULES, compatibility=COMPAT,
            assay_code="multiome", library_types=["GEX", "ATAC"],
        )
        assert result.is_blocking is False
        assert result.needs_staff_review is False
