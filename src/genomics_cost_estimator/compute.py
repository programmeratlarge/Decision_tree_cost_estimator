"""Read-depth and delivered-depth calculations (spec §10).

Pure functions, independent of the web layer. All read counts are read pairs.
"""

from __future__ import annotations

import math
from decimal import Decimal

from .models import LibraryInstance, OptionResult, Pool, SequencingOption
from .pricing import calculate_shared_lane_price

# run_unit values that mark the two shared-lane price rows in sequencing_options.csv.
SHARED_LANE_FIRST_UNIT = "shared_lane_first_50m"
SHARED_LANE_ADD_UNIT = "shared_lane_add_50m"


def calculate_required_reads(library: LibraryInstance) -> int:
    """target_cells x desired_reads_per_cell x sample_priority_weight x library_multiplier.

    With default weights of 1.0 this reduces to the simple target_cells x reads/cell form.
    """
    return int(
        library.target_cells
        * library.desired_reads_per_cell
        * library.sample_priority_weight
        * library.library_multiplier
    )


def populate_required_reads(libraries: list[LibraryInstance]) -> list[LibraryInstance]:
    """Return copies of ``libraries`` with ``required_reads`` filled in."""
    return [
        lib.model_copy(update={"required_reads": calculate_required_reads(lib)})
        for lib in libraries
    ]


def calculate_pool_requested_reads(pool: Pool) -> int:
    return sum(lib.required_reads for lib in pool.library_instances)


def calculate_coverage_factor(purchased_capacity: int, requested_reads: int) -> float:
    """purchased capacity / pool requested reads. Below 1.0 under-delivers; above over-delivers."""
    if requested_reads <= 0:
        return 0.0
    return purchased_capacity / requested_reads


def expected_delivered_reads_per_cell(
    library: LibraryInstance, coverage_factor: float
) -> float:
    """Estimated delivered read pairs per cell for a library under a coverage factor."""
    if library.target_cells <= 0:
        return 0.0
    delivered_reads = library.required_reads * coverage_factor
    return delivered_reads / library.target_cells


def calculate_option_result(
    pool: Pool,
    option: SequencingOption,
    price: Decimal | None,
    purchased_capacity: int | None = None,
) -> OptionResult:
    """Combine a pool and a sequencing option into a coverage/cost result."""
    requested = pool.total_requested_reads or calculate_pool_requested_reads(pool)
    purchased = (
        purchased_capacity
        if purchased_capacity is not None
        else (option.read_capacity_pairs or 0)
    )
    coverage_factor = calculate_coverage_factor(purchased, requested)
    under_over_pct = (coverage_factor - 1.0) * 100.0
    return OptionResult(
        pool_id=pool.pool_id,
        sequencing_option=option,
        requested_reads=requested,
        purchased_capacity=purchased,
        coverage_factor=coverage_factor,
        under_over_target_pct=under_over_pct,
        cost=price,
    )


def calculate_shared_lane_option_result(
    pool: Pool,
    first_increment_option: SequencingOption,
    first_increment_price: Decimal | None,
    additional_increment_price: Decimal | None,
    increment_reads: int = 50_000_000,
) -> OptionResult:
    """Fold the first + additional shared-lane increments into one purchasable option.

    Shared lanes are sold in fixed increments: the pool's requested reads round *up* to
    the next increment, priced as one first increment plus (N-1) additional increments.
    The returned OptionResult carries the rounded-up capacity and total cost so its
    coverage and label reflect the real purchase rather than a single 50M increment.

    A price required for the purchase but missing (the first increment always, the
    additional increment only when more than one is needed) yields ``cost=None``, which
    ``label_option_result`` renders as staff review.
    """
    requested = pool.total_requested_reads or calculate_pool_requested_reads(pool)
    num_increments = math.ceil(requested / increment_reads) if requested > 0 else 0
    purchased = num_increments * increment_reads

    needs_additional = num_increments > 1
    if first_increment_price is None or (needs_additional and additional_increment_price is None):
        cost: Decimal | None = None
    else:
        cost = calculate_shared_lane_price(
            requested,
            first_increment_price,
            additional_increment_price or Decimal("0"),
            increment_reads,
        ).total_cost

    combined_option = first_increment_option.model_copy(
        update={
            "display_name": f"Shared Lane ({num_increments} × {increment_reads // 1_000_000}M)",
            "run_unit": "shared_lane",
            "read_capacity_pairs": purchased,
        }
    )
    return calculate_option_result(pool, combined_option, cost, purchased_capacity=purchased)
