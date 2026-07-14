"""Read-depth and delivered-depth calculations (spec §10).

Pure functions, independent of the web layer. All read counts are read pairs.
"""

from __future__ import annotations

from decimal import Decimal

from .models import LibraryInstance, OptionResult, Pool, SequencingOption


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
