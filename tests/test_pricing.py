"""Pricing tests, including acceptance tests #6 and #11."""

from datetime import date
from decimal import Decimal

from genomics_cost_estimator.config import AppConfig
from genomics_cost_estimator.io import load_lims_services
from genomics_cost_estimator.models import PriceRow
from genomics_cost_estimator.pricing import (
    calculate_priority_fee,
    calculate_shared_lane_price,
    price_for_service,
    resolve_price,
)

LIMS = load_lims_services(AppConfig().data_dir / "lims_services.csv")


class TestResolvePrice:
    def test_internal_vs_external_selection(self):
        # Acceptance test #11: uses the LIMS row, internal/external by category.
        row = price_for_service(LIMS, "2432")  # NovaSeqX 10B
        assert resolve_price(row, "internal") == Decimal("1720.00")
        assert resolve_price(row, "external") == Decimal("2820.00")

    def test_missing_price_resolves_to_none(self):
        row = PriceRow(service_id="9999", service_name="No price yet")
        assert resolve_price(row, "internal") is None
        assert resolve_price(row, "external") is None

    def test_new_price_supersedes_only_on_or_after_effective_date(self):
        row = PriceRow(
            service_id="2432", service_name="NovaSeqX 10B",
            base_price=Decimal("1720"), new_base=Decimal("1800"),
            effective_date=date(2026, 6, 1),
        )
        assert resolve_price(row, "internal", today=date(2026, 5, 31)) == Decimal("1720")
        assert resolve_price(row, "internal", today=date(2026, 6, 1)) == Decimal("1800")
        assert resolve_price(row, "internal", today=date(2026, 7, 1)) == Decimal("1800")

    def test_new_price_ignored_when_no_effective_date(self):
        row = PriceRow(
            service_id="x", service_name="x",
            base_price=Decimal("100"), new_base=Decimal("200"), effective_date=None,
        )
        assert resolve_price(row, "internal", today=date(2030, 1, 1)) == Decimal("100")

    def test_real_data_uses_base_price_today(self):
        row = price_for_service(LIMS, "2449")
        # effective_date is 2099-01-01 with no new_* -> current base price.
        assert resolve_price(row, "internal", today=date(2026, 7, 13)) == Decimal("185.00")


class TestPriceForService:
    def test_found_and_not_found(self):
        assert price_for_service(LIMS, "2694").service_id == "2694"
        assert price_for_service(LIMS, "does-not-exist") is None


class TestSharedLanePrice:
    def test_690m_rounds_to_700m_internal(self):
        # Acceptance test #6: 690M -> 14 x 50M = 700M; $185 + 13 x $100 = $1,485.
        first = resolve_price(price_for_service(LIMS, "2449"), "internal")
        addl = resolve_price(price_for_service(LIMS, "2450"), "internal")
        result = calculate_shared_lane_price(690_000_000, first, addl)
        assert result.num_increments == 14
        assert result.purchased_reads == 700_000_000
        assert result.total_cost == Decimal("1485.00")

    def test_690m_external_price(self):
        first = resolve_price(price_for_service(LIMS, "2449"), "external")  # 305
        addl = resolve_price(price_for_service(LIMS, "2450"), "external")   # 165
        result = calculate_shared_lane_price(690_000_000, first, addl)
        assert result.total_cost == Decimal("2450.00")  # 305 + 13 x 165

    def test_exact_increment_boundary_not_rounded_up(self):
        result = calculate_shared_lane_price(
            700_000_000, Decimal("185"), Decimal("100")
        )
        assert result.num_increments == 14
        assert result.purchased_reads == 700_000_000

    def test_single_increment(self):
        result = calculate_shared_lane_price(40_000_000, Decimal("185"), Decimal("100"))
        assert result.num_increments == 1
        assert result.purchased_reads == 50_000_000
        assert result.total_cost == Decimal("185")

    def test_zero_requested_is_free(self):
        result = calculate_shared_lane_price(0, Decimal("185"), Decimal("100"))
        assert result.total_cost == Decimal("0")
        assert result.purchased_reads == 0


class TestPriorityFee:
    def test_stat_fee_resolved_by_category(self):
        stat = price_for_service(LIMS, "2697")
        assert calculate_priority_fee(stat, "internal") == Decimal("390.00")
        assert calculate_priority_fee(stat, "external") == Decimal("640.00")

    def test_no_stat_row_returns_none(self):
        assert calculate_priority_fee(None, "internal") is None
