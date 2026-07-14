"""Options tests, including acceptance tests #7 (under target) and #8 (over target)."""

from decimal import Decimal

from genomics_cost_estimator.compute import (
    calculate_option_result,
    populate_required_reads,
)
from genomics_cost_estimator.config import AppConfig
from genomics_cost_estimator.io import (
    load_assay_library_rules,
    load_pooling_compatibility,
    load_sequencing_options,
)
from genomics_cost_estimator.models import OptionResult, Pool, SequencingOption
from genomics_cost_estimator.options import (
    OptionThresholds,
    filter_options_for_pool,
    label_option_result,
    rank_option_results,
    required_read_cycles,
)
from genomics_cost_estimator.pooling import (
    assign_pools,
    calculate_pool_fractions,
    expand_samples_to_libraries,
)
from tests.fixtures import three_sample_gex_atac as fx

DATA = AppConfig().data_dir
RULES = load_assay_library_rules(DATA / "assay_library_rules.csv")
COMPAT = load_pooling_compatibility(DATA / "pooling_compatibility.csv")
OPTIONS = load_sequencing_options(DATA / "sequencing_options.csv")


def _gex_pool():
    libs = populate_required_reads(
        expand_samples_to_libraries(
            fx.SAMPLES, fx.LIBRARY_TYPES, RULES,
            assay_code=fx.ASSAY_CODE, desired_reads_per_cell_override=fx.READS_PER_CELL,
        )
    )
    pools = [calculate_pool_fractions(p) for p in assign_pools(libs, COMPAT)]
    return next(p for p in pools if p.library_types == ["GEX"])


def _result(capacity, cost=Decimal("1000")):
    pool = _gex_pool()
    option = SequencingOption(service_id="X", display_name=f"{capacity} option", read_capacity_pairs=capacity)
    return calculate_option_result(pool, option, cost, purchased_capacity=capacity)


class TestRequiredReadCycles:
    def test_gex_pool_needs_r1_plus_r2(self):
        # PLACEHOLDER_MULTI GEX read structure 28x10x10x90 -> 28 + 90 = 118.
        assert required_read_cycles(_gex_pool()) == 118

    def test_none_when_unparseable(self):
        pool = Pool(pool_id="P", library_instances=[])
        assert required_read_cycles(pool) is None


class TestFilterOptions:
    def test_hidden_option_removed(self):
        opts = OPTIONS + [SequencingOption(service_id="H", display_name="Hidden", read_capacity_pairs=500_000_000, visible=False)]
        kept = filter_options_for_pool(_gex_pool(), opts)
        assert all(o.display_name != "Hidden" for o in kept)

    def test_uninterpretable_capacity_removed(self):
        opts = [SequencingOption(service_id="N", display_name="No capacity", read_capacity_pairs=None)]
        assert filter_options_for_pool(_gex_pool(), opts) == []

    def test_insufficient_cycles_removed(self):
        # 118 cycles needed; a 75-cycle kit cannot serve this pool.
        opts = [SequencingOption(service_id="S", display_name="Tiny kit", read_capacity_pairs=800_000_000, max_cycles=75)]
        assert filter_options_for_pool(_gex_pool(), opts) == []

    def test_sufficient_cycles_and_unknown_cycles_kept(self):
        opts = [
            SequencingOption(service_id="A", display_name="150cyc", read_capacity_pairs=8_000_000, max_cycles=150),
            SequencingOption(service_id="B", display_name="unknown cyc", read_capacity_pairs=8_000_000, max_cycles=None),
        ]
        kept = {o.display_name for o in filter_options_for_pool(_gex_pool(), opts)}
        assert kept == {"150cyc", "unknown cyc"}

    def test_real_options_survive_for_gex_pool(self):
        assert len(filter_options_for_pool(_gex_pool(), OPTIONS)) >= 1


class TestLabeling:
    def test_400m_option_is_too_shallow(self):
        # Acceptance test #7: 400M for a 690M pool -> below target.
        result = _result(400_000_000)
        assert result.coverage_factor < 1.0
        assert label_option_result(result) == "too_shallow"

    def test_1_1b_option_is_over_sequences(self):
        # Acceptance test #8: 1.1B for a 690M pool -> above target.
        result = _result(1_100_000_000)
        assert result.coverage_factor >= 1.5
        assert label_option_result(result) == "over_sequences"

    def test_matched_option_is_recommended(self):
        result = _result(750_000_000)  # 750/690 = 1.087
        assert label_option_result(result) == "recommended"

    def test_slightly_under_is_borderline(self):
        result = _result(650_000_000)  # 650/690 = 0.942
        assert label_option_result(result) == "borderline"

    def test_missing_price_is_staff_review(self):
        result = _result(750_000_000, cost=None)
        assert label_option_result(result) == "staff_review"

    def test_existing_warning_forces_staff_review(self):
        result = _result(750_000_000)
        result = result.model_copy(update={"warnings": ["capacity estimated"]})
        assert label_option_result(result) == "staff_review"

    def test_thresholds_are_configurable(self):
        result = _result(1_100_000_000)  # cf 1.594
        loose = OptionThresholds(over_sequences_min=2.0)
        assert label_option_result(result, loose) == "recommended"


class TestRanking:
    def test_recommended_before_shallow_and_closest_coverage_first(self):
        results = []
        for cap, label in [(400_000_000, "too_shallow"), (750_000_000, "recommended"), (700_000_000, "recommended")]:
            r = _result(cap)
            results.append(r.model_copy(update={"label": label}))
        ranked = rank_option_results(results)
        assert ranked[0].label == "recommended"
        # 700M (cf 1.014) is closer to 1.0 than 750M (cf 1.087).
        assert ranked[0].purchased_capacity == 700_000_000
        assert ranked[-1].label == "too_shallow"
