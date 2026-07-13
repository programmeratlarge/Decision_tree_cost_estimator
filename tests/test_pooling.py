"""Pooling tests, including spec acceptance tests #1, #2, #9."""

import pytest

from genomics_cost_estimator.config import AppConfig
from genomics_cost_estimator.io import (
    load_assay_library_rules,
    load_pooling_compatibility,
)
from genomics_cost_estimator.models import LibraryInstance, Sample
from genomics_cost_estimator.pooling import (
    assign_pools,
    calculate_pool_fractions,
    expand_samples_to_libraries,
)
from tests.fixtures import three_sample_gex_atac as fx

DATA = AppConfig().data_dir
RULES = load_assay_library_rules(DATA / "assay_library_rules.csv")
COMPAT = load_pooling_compatibility(DATA / "pooling_compatibility.csv")


def _expanded():
    return expand_samples_to_libraries(
        fx.SAMPLES, fx.LIBRARY_TYPES, RULES,
        assay_code=fx.ASSAY_CODE, desired_reads_per_cell_override=fx.READS_PER_CELL,
    )


def _with_required_reads(libraries):
    """Populate required_reads = target_cells x reads/cell (compute lands in Step 5)."""
    return [
        lib.model_copy(update={"required_reads": lib.target_cells * lib.desired_reads_per_cell})
        for lib in libraries
    ]


class TestExpandSamplesToLibraries:
    def test_one_instance_per_sample_and_library_type(self):
        libs = _expanded()
        assert len(libs) == len(fx.SAMPLES) * len(fx.LIBRARY_TYPES)
        names = {(lib.sample_name, lib.library_type) for lib in libs}
        assert ("Sample1", "GEX") in names
        assert ("Sample3", "ATAC") in names

    def test_override_reads_per_cell_applied(self):
        libs = _expanded()
        assert all(lib.desired_reads_per_cell == 30_000 for lib in libs)

    def test_default_reads_from_rule_when_no_override(self):
        libs = expand_samples_to_libraries(
            fx.SAMPLES, ["ATAC"], RULES, assay_code=fx.ASSAY_CODE
        )
        # PLACEHOLDER_MULTI ATAC typical = 25000.
        assert all(lib.desired_reads_per_cell == 25_000 for lib in libs)

    def test_missing_rule_records_warning(self):
        libs = expand_samples_to_libraries(
            fx.SAMPLES, ["MYSTERY"], RULES, assay_code=fx.ASSAY_CODE
        )
        assert all(lib.warnings for lib in libs)


class TestAssignPools:
    def test_gex_and_atac_form_separate_pools(self):
        # Acceptance test #1 and #9.
        pools = assign_pools(_expanded(), COMPAT)
        assert len(pools) == 2
        type_sets = sorted(tuple(p.library_types) for p in pools)
        assert type_sets == [("ATAC",), ("GEX",)]

    def test_each_pool_has_three_libraries(self):
        pools = assign_pools(_expanded(), COMPAT)
        assert all(len(p.library_instances) == 3 for p in pools)

    def test_compatible_types_share_a_pool(self):
        # GEX + VDJ are marked compatible -> one pool.
        libs = expand_samples_to_libraries(
            [Sample(sample_name="S1", target_cells=5000)],
            ["GEX", "VDJ"], RULES, assay_code="CG000208",
        )
        pools = assign_pools(libs, COMPAT)
        assert len(pools) == 1
        assert sorted(pools[0].library_types) == ["GEX", "VDJ"]

    def test_undefined_pair_separates_with_staff_review_warning(self):
        libs = [
            LibraryInstance(sample_name="S1", library_type="GEX", assay_code="X",
                            target_cells=5000, desired_reads_per_cell=30000),
            LibraryInstance(sample_name="S1", library_type="SPATIAL", assay_code="X",
                            target_cells=5000, desired_reads_per_cell=30000),
        ]
        pools = assign_pools(libs, COMPAT)
        assert len(pools) == 2
        assert any("unknown" in w for p in pools for w in p.compatibility_warnings)

    def test_empty_input_returns_no_pools(self):
        assert assign_pools([], COMPAT) == []


class TestCalculatePoolFractions:
    def test_fractions_match_spec_21_7_34_8_43_5(self):
        # Acceptance test #2.
        pools = assign_pools(_with_required_reads(_expanded()), COMPAT)
        for pool in pools:
            fractions = {lib.sample_name: lib.pool_fraction for lib in calculate_pool_fractions(pool).library_instances}
            for sample_name, expected in fx.EXPECTED_FRACTIONS.items():
                assert fractions[sample_name] == pytest.approx(expected, abs=1e-4)

    def test_rounded_fractions_are_user_friendly(self):
        pools = assign_pools(_with_required_reads(_expanded()), COMPAT)
        pct = sorted(round(lib.pool_fraction * 100, 1) for lib in calculate_pool_fractions(pools[0]).library_instances)
        assert pct == [21.7, 34.8, 43.5]

    def test_total_requested_reads_set(self):
        pools = assign_pools(_with_required_reads(_expanded()), COMPAT)
        assert all(calculate_pool_fractions(p).total_requested_reads == fx.EXPECTED_READS_PER_POOL for p in pools)
