"""Compute tests, including acceptance tests #3, #4, #5."""

from decimal import Decimal

import pytest

from genomics_cost_estimator.compute import (
    calculate_coverage_factor,
    calculate_option_result,
    calculate_pool_requested_reads,
    calculate_required_reads,
    calculate_shared_lane_option_result,
    expected_delivered_reads_per_cell,
    populate_required_reads,
)
from genomics_cost_estimator.config import AppConfig
from genomics_cost_estimator.io import load_assay_library_rules, load_pooling_compatibility
from genomics_cost_estimator.models import LibraryInstance, SequencingOption
from genomics_cost_estimator.options import label_option_result
from genomics_cost_estimator.pooling import (
    assign_pools,
    calculate_pool_fractions,
    expand_samples_to_libraries,
)
from tests.fixtures import three_sample_gex_atac as fx

DATA = AppConfig().data_dir
RULES = load_assay_library_rules(DATA / "assay_library_rules.csv")
COMPAT = load_pooling_compatibility(DATA / "pooling_compatibility.csv")


def _lib(name, cells, reads, weight=1.0, mult=1.0):
    return LibraryInstance(
        sample_name=name, library_type="GEX", assay_code="X",
        target_cells=cells, desired_reads_per_cell=reads,
        sample_priority_weight=weight, library_multiplier=mult,
    )


def _pipeline(samples=None, reads=None):
    libs = expand_samples_to_libraries(
        samples or fx.SAMPLES, fx.LIBRARY_TYPES, RULES,
        assay_code=fx.ASSAY_CODE, desired_reads_per_cell_override=reads or fx.READS_PER_CELL,
    )
    libs = populate_required_reads(libs)
    return [calculate_pool_fractions(p) for p in assign_pools(libs, COMPAT)]


class TestCalculateRequiredReads:
    def test_simple_formula(self):
        assert calculate_required_reads(_lib("S1", 5000, 30000)) == 150_000_000

    def test_weighted_formula(self):
        assert calculate_required_reads(_lib("S1", 5000, 30000, weight=2.0)) == 300_000_000

    def test_library_multiplier(self):
        assert calculate_required_reads(_lib("S1", 5000, 30000, mult=0.5)) == 75_000_000


class TestPoolRequestedReads:
    def test_each_pool_totals_690m(self):
        # Acceptance test #3.
        pools = _pipeline()
        assert all(calculate_pool_requested_reads(p) == fx.EXPECTED_READS_PER_POOL for p in pools)


class TestPerSampleIsolation:
    def test_changing_one_sample_changes_only_its_reads(self):
        # Acceptance test #4.
        base = _pipeline()
        gex_base = next(p for p in base if p.library_types == ["GEX"])
        base_reads = {lib.sample_name: lib.required_reads for lib in gex_base.library_instances}

        bumped_samples = [
            s.model_copy(update={"target_cells": 20_000}) if s.sample_name == "Sample1" else s
            for s in fx.SAMPLES
        ]
        after = _pipeline(samples=bumped_samples)
        gex_after = next(p for p in after if p.library_types == ["GEX"])
        after_reads = {lib.sample_name: lib.required_reads for lib in gex_after.library_instances}

        assert after_reads["Sample1"] == 20_000 * 30_000
        assert after_reads["Sample2"] == base_reads["Sample2"]
        assert after_reads["Sample3"] == base_reads["Sample3"]
        # Total pool reads increased -> Sample1's fraction rose.
        s1_before = next(l.pool_fraction for l in gex_base.library_instances if l.sample_name == "Sample1")
        s1_after = next(l.pool_fraction for l in gex_after.library_instances if l.sample_name == "Sample1")
        assert s1_after > s1_before


class TestDepthAdjustment:
    def test_changing_reads_per_cell_updates_totals_and_coverage(self):
        # Acceptance test #5: adjust depth without re-entering samples.
        pools_30k = _pipeline(reads={"GEX": 30_000, "ATAC": 30_000})
        pools_20k = _pipeline(reads={"GEX": 20_000, "ATAC": 20_000})
        gex_30 = next(p for p in pools_30k if p.library_types == ["GEX"])
        gex_20 = next(p for p in pools_20k if p.library_types == ["GEX"])
        assert gex_30.total_requested_reads == 690_000_000
        assert gex_20.total_requested_reads == 460_000_000

        option = SequencingOption(service_id="2693", display_name="AVITI 750M", read_capacity_pairs=750_000_000)
        r30 = calculate_option_result(gex_30, option, Decimal("1465"))
        r20 = calculate_option_result(gex_20, option, Decimal("1465"))
        assert r20.coverage_factor > r30.coverage_factor  # shallower request -> more coverage


class TestCoverageAndDeliveredDepth:
    def test_coverage_factor(self):
        assert calculate_coverage_factor(750_000_000, 690_000_000) == pytest.approx(1.087, abs=1e-3)

    def test_coverage_zero_when_no_requested_reads(self):
        assert calculate_coverage_factor(750_000_000, 0) == 0.0

    def test_delivered_reads_per_cell_scales_with_coverage(self):
        lib = _lib("S1", 5000, 30000)
        lib = lib.model_copy(update={"required_reads": calculate_required_reads(lib)})
        # At coverage 1.0, delivered per cell == desired per cell.
        assert expected_delivered_reads_per_cell(lib, 1.0) == pytest.approx(30_000)
        assert expected_delivered_reads_per_cell(lib, 0.5) == pytest.approx(15_000)


class TestCalculateOptionResult:
    def test_result_fields_populated(self):
        pools = _pipeline()
        gex = next(p for p in pools if p.library_types == ["GEX"])
        option = SequencingOption(service_id="2693", display_name="AVITI 750M", read_capacity_pairs=750_000_000)
        result = calculate_option_result(gex, option, Decimal("1465"))
        assert result.pool_id == gex.pool_id
        assert result.requested_reads == 690_000_000
        assert result.purchased_capacity == 750_000_000
        assert result.coverage_factor == pytest.approx(750 / 690, abs=1e-4)
        assert result.cost == Decimal("1465")

    def test_explicit_purchased_capacity_overrides_option_capacity(self):
        pools = _pipeline()
        gex = next(p for p in pools if p.library_types == ["GEX"])
        option = SequencingOption(service_id="2449", display_name="Shared Lane", read_capacity_pairs=50_000_000)
        result = calculate_option_result(gex, option, Decimal("1485"), purchased_capacity=700_000_000)
        assert result.purchased_capacity == 700_000_000


class TestSharedLaneOptionResult:
    """DTCE-3: fold the first/additional 50M increments into one purchasable option."""

    FIRST = SequencingOption(
        service_id="2449", display_name="Shared Lane (first 50M)",
        instrument="NovaSeq X Plus", run_unit="shared_lane_first_50m",
        read_capacity_pairs=50_000_000, max_cycles=300,
    )

    def _gex_pool(self):
        return next(p for p in _pipeline() if p.library_types == ["GEX"])

    def test_690m_pool_rounds_up_to_700m_and_prices_all_increments(self):
        # Acceptance test #6, now at the option-result level: 690M -> 14 x 50M = 700M,
        # $185 + 13 x $100 = $1,485 internal, and coverage just over 1.0 -> recommended.
        result = calculate_shared_lane_option_result(
            self._gex_pool(), self.FIRST, Decimal("185"), Decimal("100")
        )
        assert result.purchased_capacity == 700_000_000
        assert result.cost == Decimal("1485.00")
        assert result.coverage_factor == pytest.approx(700 / 690, abs=1e-4)
        assert result.sequencing_option.display_name == "Shared Lane (14 × 50M)"
        assert label_option_result(result) == "recommended"

    def test_external_prices_sum_correctly(self):
        result = calculate_shared_lane_option_result(
            self._gex_pool(), self.FIRST, Decimal("305"), Decimal("165")
        )
        assert result.cost == Decimal("2450.00")  # 305 + 13 x 165

    def test_missing_additional_price_yields_staff_review(self):
        # >1 increment needed but the additional-increment price is absent -> no cost.
        result = calculate_shared_lane_option_result(
            self._gex_pool(), self.FIRST, Decimal("185"), None
        )
        assert result.cost is None
        assert result.purchased_capacity == 700_000_000  # capacity still shown
        assert label_option_result(result) == "staff_review"

    def test_missing_first_price_yields_staff_review(self):
        result = calculate_shared_lane_option_result(
            self._gex_pool(), self.FIRST, None, Decimal("100")
        )
        assert result.cost is None
        assert label_option_result(result) == "staff_review"

    def test_small_pool_uses_only_the_first_increment(self):
        small = self._gex_pool().model_copy(update={"total_requested_reads": 40_000_000})
        result = calculate_shared_lane_option_result(
            small, self.FIRST, Decimal("185"), None  # additional not needed
        )
        assert result.purchased_capacity == 50_000_000
        assert result.cost == Decimal("185")
        assert result.sequencing_option.display_name == "Shared Lane (1 × 50M)"
