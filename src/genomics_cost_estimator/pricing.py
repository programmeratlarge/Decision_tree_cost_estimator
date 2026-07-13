"""Price resolution and shared-lane cost math.

Prices are authoritative from the LIMS table. A scheduled new price
(``new_base``/``new_external``) supersedes the current price only once
``today >= effective_date``; otherwise the current price applies. A missing
price resolves to ``None`` so callers surface "price not available; staff review".
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from .models import PriceRow

PricingCategory = Literal["internal", "external"]


def price_for_service(
    rows: list[PriceRow], service_id: str
) -> PriceRow | None:
    for row in rows:
        if row.service_id == service_id:
            return row
    return None


def resolve_price(
    price_row: PriceRow,
    pricing_category: PricingCategory,
    today: date | None = None,
) -> Decimal | None:
    """Return the applicable price for the category, honoring the effective date."""
    today = today or date.today()
    current = price_row.base_price if pricing_category == "internal" else price_row.external_price
    scheduled = price_row.new_base if pricing_category == "internal" else price_row.new_external

    if (
        scheduled is not None
        and price_row.effective_date is not None
        and today >= price_row.effective_date
    ):
        return scheduled
    return current


@dataclass
class PriceResult:
    total_cost: Decimal
    purchased_reads: int
    num_increments: int


def calculate_shared_lane_price(
    requested_reads: int,
    first_increment_price: Decimal,
    additional_increment_price: Decimal,
    increment_reads: int = 50_000_000,
) -> PriceResult:
    """Round requested reads up to the next increment; price first + additional increments."""
    if requested_reads <= 0:
        return PriceResult(total_cost=Decimal("0"), purchased_reads=0, num_increments=0)
    num_increments = math.ceil(requested_reads / increment_reads)
    purchased_reads = num_increments * increment_reads
    total_cost = first_increment_price + (num_increments - 1) * additional_increment_price
    return PriceResult(
        total_cost=total_cost,
        purchased_reads=purchased_reads,
        num_increments=num_increments,
    )


def calculate_priority_fee(
    stat_price_row: PriceRow | None,
    pricing_category: PricingCategory,
    today: date | None = None,
) -> Decimal | None:
    """Return the STAT/priority surcharge for the category, or None if unconfigured."""
    if stat_price_row is None:
        return None
    return resolve_price(stat_price_row, pricing_category, today=today)
