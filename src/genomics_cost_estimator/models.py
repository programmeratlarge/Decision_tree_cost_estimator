"""Typed domain models for the cost estimator.

These models capture structure, required fields, and native types. Business-rule
validation (positive counts, sensible ranges, unknown assays, missing prices) is
deliberately kept out of the models and lives in ``validation.py`` so that bad
input produces friendly ``ValidationMessage``s instead of raising exceptions.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class Severity(str, Enum):
    blocking = "blocking"
    staff_review = "staff_review"
    warning = "warning"


class ValidationMessage(BaseModel):
    severity: Severity
    message: str
    field: str | None = None


class ValidationResult(BaseModel):
    messages: list[ValidationMessage] = Field(default_factory=list)

    @property
    def is_blocking(self) -> bool:
        return any(m.severity == Severity.blocking for m in self.messages)

    @property
    def needs_staff_review(self) -> bool:
        return any(m.severity == Severity.staff_review for m in self.messages)

    def by_severity(self, severity: Severity) -> list[ValidationMessage]:
        return [m for m in self.messages if m.severity == severity]


class ServiceEntry(BaseModel):
    """One selectable service on the Michigan-style first page.

    ``flow`` decides where selecting the service leads: ``tenx`` enters the
    10x single-cell decision tree; ``unconfigured`` routes to a "contact staff"
    page until rules for that service are added.
    """

    service_key: str
    display_name: str
    flow: Literal["tenx", "unconfigured"] = "unconfigured"
    platform_options: list[str] = Field(default_factory=list)
    sort_order: int = 0
    facility_id: int | None = None
    notes: str = ""


class SingleCellAssay(BaseModel):
    """One selectable 10x single-cell assay on the Samples tab (e.g. 3'scRNA, Multiome).

    Its constituent library types, read structures, and default depths live in the
    ``assay_library_rules`` table keyed by ``assay_key``.
    """

    assay_key: str
    display_name: str
    sort_order: int = 0


class SampleType(BaseModel):
    """A biological sample type (e.g. Live cell suspension, FFPE block).

    ``allowed_assays`` constrains which assays the Samples tab offers for this type;
    ``depth_multiplier`` scales the assay's default reads/cell (provisional — pending
    facility values, currently 1.0 for every type).
    """

    sample_type_key: str
    display_name: str
    sort_order: int = 0
    allowed_assays: list[str] = Field(default_factory=list)
    depth_multiplier: float = 1.0


class Project(BaseModel):
    project_name: str = ""
    pricing_category: Literal["internal", "external"] | None = None
    pi_contact: str = ""
    is_prepared: bool = False
    sample_type: str = ""
    single_cell_assay: str = ""
    final_pool_qc: Literal["yes", "no", "unknown"] = "unknown"
    turnaround: Literal["standard", "short", "urgent", "unknown"] = "unknown"
    created_at: str = ""


class Sample(BaseModel):
    sample_name: str
    target_cells: int
    notes: str = ""
    sample_priority_weight: float = 1.0


class LibraryInstance(BaseModel):
    sample_name: str
    library_type: str
    assay_code: str
    target_cells: int
    desired_reads_per_cell: int
    sample_priority_weight: float = 1.0
    library_multiplier: float = 1.0
    compatibility_group: str = ""
    required_read_structure: str = ""
    required_reads: int = 0
    pool_fraction: float = 0.0
    warnings: list[str] = Field(default_factory=list)


class Pool(BaseModel):
    pool_id: str
    library_instances: list[LibraryInstance] = Field(default_factory=list)
    library_types: list[str] = Field(default_factory=list)
    total_requested_reads: int = 0
    read_structure_requirements: str = ""
    compatibility_warnings: list[str] = Field(default_factory=list)


class SequencingOption(BaseModel):
    service_id: str
    display_name: str
    instrument: str = ""
    run_unit: str = ""
    read_capacity_pairs: int | None = None
    gb_capacity: float | None = None
    read_format: str = ""
    max_cycles: int | None = None
    chemistry: str = ""
    timing: str = ""
    notes: str = ""
    visible: bool = True


class PriceRow(BaseModel):
    service_id: str
    service_name: str
    base_price: Decimal | None = None
    external_price: Decimal | None = None
    new_base: Decimal | None = None
    new_external: Decimal | None = None
    effective_date: date | None = None
    display_flag: bool = True


class AssayLibraryRule(BaseModel):
    assay_code: str
    library_type: str
    read_structure: str = ""
    compatibility_group: str = ""
    min_reads_per_cell: int | None = None
    typical_reads_per_cell: int | None = None
    deep_reads_per_cell: int | None = None
    notes: str = ""


class OptionResult(BaseModel):
    pool_id: str
    sequencing_option: SequencingOption
    requested_reads: int
    purchased_capacity: int
    coverage_factor: float
    under_over_target_pct: float
    cost: Decimal | None = None
    label: str = ""
    notes: str = ""
    warnings: list[str] = Field(default_factory=list)


class Report(BaseModel):
    input_summary: str = ""
    project: Project | None = None
    pool_summary: list[Pool] = Field(default_factory=list)
    depth_calculations: list[LibraryInstance] = Field(default_factory=list)
    sequencing_options: list[OptionResult] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    selected_scenario: str | None = None
    disclaimer: str = ""
