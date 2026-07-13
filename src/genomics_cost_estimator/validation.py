"""Input and rule-table validation.

Three severities, per the spec:

* ``blocking``      – downstream calculation must not proceed (bad user input,
                      missing required configuration columns).
* ``staff_review``  – the app lacks enough rule data to answer confidently
                      (unknown assay, undefined compatibility, missing price).
                      Not the same as "impossible".
* ``warning``       – visible advisory that does not stop the calculation.
"""

from __future__ import annotations

import pandas as pd

from .models import (
    AssayLibraryRule,
    LibraryInstance,
    PriceRow,
    Project,
    Sample,
    SequencingOption,
    Severity,
    ValidationMessage,
    ValidationResult,
)


def validate_required_columns(
    df: pd.DataFrame, required_columns: set[str]
) -> list[ValidationMessage]:
    """Message-returning column check for aggregating startup validation."""
    missing = required_columns - set(df.columns)
    return [
        ValidationMessage(
            severity=Severity.blocking,
            message=f"Required column '{col}' is missing from the data table.",
            field=col,
        )
        for col in sorted(missing)
    ]


def validate_project_inputs(
    project: Project, samples: list[Sample]
) -> list[ValidationMessage]:
    messages: list[ValidationMessage] = []

    if project.pricing_category not in ("internal", "external"):
        messages.append(
            ValidationMessage(
                severity=Severity.blocking,
                message="Pricing category must be 'internal' or 'external'.",
                field="pricing_category",
            )
        )

    if not samples:
        messages.append(
            ValidationMessage(
                severity=Severity.blocking,
                message="At least one sample is required.",
                field="samples",
            )
        )

    for sample in samples:
        if sample.target_cells <= 0:
            messages.append(
                ValidationMessage(
                    severity=Severity.blocking,
                    message=(
                        f"Sample '{sample.sample_name}': target cells must be a positive "
                        f"integer (got {sample.target_cells})."
                    ),
                    field="target_cells",
                )
            )
        if sample.sample_priority_weight <= 0:
            messages.append(
                ValidationMessage(
                    severity=Severity.blocking,
                    message=(
                        f"Sample '{sample.sample_name}': sample priority weight must be "
                        f"positive (got {sample.sample_priority_weight})."
                    ),
                    field="sample_priority_weight",
                )
            )

    return messages


def validate_rules_tables(
    lims_services: list[PriceRow],
    options: list[SequencingOption],
    rules: list[AssayLibraryRule],
    compatibility: dict[tuple[str, str], bool],
    assay_code: str | None = None,
    library_types: list[str] | None = None,
) -> list[ValidationMessage]:
    messages: list[ValidationMessage] = []

    price_ids = {row.service_id for row in lims_services}
    for option in options:
        if option.service_id not in price_ids:
            messages.append(
                ValidationMessage(
                    severity=Severity.staff_review,
                    message=(
                        f"Sequencing option '{option.display_name}' "
                        f"(service_id={option.service_id}) has no matching price row. "
                        "Cost estimate requires staff review."
                    ),
                    field="service_id",
                )
            )

    if assay_code is not None:
        assay_library_pairs = {(r.assay_code, r.library_type) for r in rules}
        known_assays = {r.assay_code for r in rules}
        if assay_code not in known_assays:
            messages.append(
                ValidationMessage(
                    severity=Severity.staff_review,
                    message=(
                        f"Assay '{assay_code}' is not configured in the assay/library "
                        "rules table. No pooling or depth defaults are available; "
                        "staff review required."
                    ),
                    field="assay_code",
                )
            )
        elif library_types:
            for lt in library_types:
                if (assay_code, lt) not in assay_library_pairs:
                    messages.append(
                        ValidationMessage(
                            severity=Severity.staff_review,
                            message=(
                                f"Library type '{lt}' is not configured for assay "
                                f"'{assay_code}'. Staff review required."
                            ),
                            field="library_types",
                        )
                    )

    if library_types and len(library_types) >= 2:
        for i, lt_a in enumerate(library_types):
            for lt_b in library_types[i + 1:]:
                if (lt_a, lt_b) not in compatibility and (lt_b, lt_a) not in compatibility:
                    messages.append(
                        ValidationMessage(
                            severity=Severity.staff_review,
                            message=(
                                f"Compatibility between '{lt_a}' and '{lt_b}' is not "
                                "defined in the pooling compatibility table. "
                                "Pool assignment requires staff review."
                            ),
                            field="library_types",
                        )
                    )

    return messages


def validate_library_depths(
    libraries: list[LibraryInstance], rules: list[AssayLibraryRule]
) -> list[ValidationMessage]:
    """Warn when a chosen reads-per-cell is below the minimum or above the deep guidance."""
    messages: list[ValidationMessage] = []
    rule_by_key = {(r.assay_code, r.library_type): r for r in rules}

    for lib in libraries:
        if lib.desired_reads_per_cell <= 0:
            messages.append(
                ValidationMessage(
                    severity=Severity.blocking,
                    message=(
                        f"{lib.sample_name}/{lib.library_type}: reads per cell must be "
                        f"positive (got {lib.desired_reads_per_cell})."
                    ),
                    field="desired_reads_per_cell",
                )
            )
            continue

        rule = rule_by_key.get((lib.assay_code, lib.library_type))
        if rule is None:
            continue
        if rule.min_reads_per_cell and lib.desired_reads_per_cell < rule.min_reads_per_cell:
            messages.append(
                ValidationMessage(
                    severity=Severity.warning,
                    message=(
                        f"{lib.sample_name}/{lib.library_type}: {lib.desired_reads_per_cell:,} "
                        f"reads/cell is below the recommended minimum of "
                        f"{rule.min_reads_per_cell:,}."
                    ),
                    field="desired_reads_per_cell",
                )
            )
        elif rule.deep_reads_per_cell and lib.desired_reads_per_cell > rule.deep_reads_per_cell:
            messages.append(
                ValidationMessage(
                    severity=Severity.warning,
                    message=(
                        f"{lib.sample_name}/{lib.library_type}: {lib.desired_reads_per_cell:,} "
                        f"reads/cell is above the typical deep target of "
                        f"{rule.deep_reads_per_cell:,}."
                    ),
                    field="desired_reads_per_cell",
                )
            )

    return messages


def run_all_validations(
    project: Project,
    samples: list[Sample],
    lims_services: list[PriceRow],
    options: list[SequencingOption],
    rules: list[AssayLibraryRule],
    compatibility: dict[tuple[str, str], bool],
    assay_code: str | None = None,
    library_types: list[str] | None = None,
) -> ValidationResult:
    messages: list[ValidationMessage] = []
    messages.extend(validate_project_inputs(project, samples))
    messages.extend(
        validate_rules_tables(
            lims_services,
            options,
            rules,
            compatibility,
            assay_code=assay_code,
            library_types=library_types,
        )
    )
    return ValidationResult(messages=messages)
