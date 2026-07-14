"""Sequencing-option filtering, labeling, and ranking (spec §12).

Filtering removes options that cannot serve a pool: hidden options, options whose
read-pair capacity cannot be interpreted, and options with too few read cycles for
the pool's read structure. Labeling turns a computed coverage factor into a
user-facing verdict; ranking orders results for display.

Note: index-read (i7/i5) compatibility filtering is intentionally not applied here
because the current sequencing_options table does not encode per-instrument index
support. That check is left for when the data captures it.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import OptionResult, Pool, SequencingOption


@dataclass
class OptionThresholds:
    borderline_min: float = 0.9      # [borderline_min, 1.0) -> borderline
    over_sequences_min: float = 1.5  # >= over_sequences_min -> over_sequences


def required_read_cycles(pool: Pool) -> int | None:
    """Read (SBS) cycles a pool needs: max over its libraries of R1 + R2.

    Read structures look like ``R1xi7xi5xR2`` (e.g. ``28x10x10x90``). Index cycles
    (i7/i5) are excluded. Returns None if no library has an interpretable structure.
    """
    max_cycles: int | None = None
    for lib in pool.library_instances:
        parts = [p for p in lib.required_read_structure.split("x") if p.strip()]
        if len(parts) < 4:
            continue
        try:
            r1, r2 = int(parts[0]), int(parts[3])
        except ValueError:
            continue
        max_cycles = max(max_cycles or 0, r1 + r2)
    return max_cycles


def filter_options_for_pool(
    pool: Pool, options: list[SequencingOption]
) -> list[SequencingOption]:
    needed_cycles = required_read_cycles(pool)
    kept: list[SequencingOption] = []
    for opt in options:
        if not opt.visible:
            continue
        if opt.read_capacity_pairs is None:
            continue  # uninterpretable capacity -> cannot compare
        if (
            needed_cycles is not None
            and opt.max_cycles is not None
            and opt.max_cycles < needed_cycles
        ):
            continue  # not enough read cycles for this pool
        kept.append(opt)
    return kept


def label_option_result(
    result: OptionResult,
    thresholds: OptionThresholds | None = None,
) -> str:
    thresholds = thresholds or OptionThresholds()
    if result.warnings or result.cost is None:
        return "staff_review"
    cf = result.coverage_factor
    if cf >= thresholds.over_sequences_min:
        return "over_sequences"
    if cf >= 1.0:
        return "recommended"
    if cf >= thresholds.borderline_min:
        return "borderline"
    return "too_shallow"


_LABEL_ORDER = {
    "recommended": 0,
    "borderline": 1,
    "over_sequences": 2,
    "too_shallow": 3,
    "staff_review": 4,
    "": 5,
}


def rank_option_results(results: list[OptionResult]) -> list[OptionResult]:
    """Order best-fit first: recommended, then by closeness of coverage to 1.0."""
    return sorted(
        results,
        key=lambda r: (_LABEL_ORDER.get(r.label, 5), abs(r.coverage_factor - 1.0)),
    )
