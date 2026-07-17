"""Application configuration: data-file locations and tunable thresholds.

All values are overridable via environment variables so the app can run locally,
in Docker (with mounted data), or in tests without code changes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_PROJECT_ROOT = Path(__file__).parent.parent.parent


@dataclass
class AppConfig:
    data_dir: Path = field(
        default_factory=lambda: Path(
            os.environ.get("DATA_DIR", str(_PROJECT_ROOT / "data"))
        )
    )
    # Shared-lane purchases are sold in fixed read-pair increments (default 50M).
    shared_lane_increment: int = field(
        default_factory=lambda: int(os.environ.get("SHARED_LANE_INCREMENT", "50000000"))
    )
    # Coverage factor at/above which an option is labelled "over_sequences".
    over_sequences_min: float = field(
        default_factory=lambda: float(os.environ.get("OVER_SEQUENCES_MIN", "1.5"))
    )
    # Coverage factor at/above which an under-delivering option is "borderline"
    # rather than "too_shallow".
    borderline_min: float = field(
        default_factory=lambda: float(os.environ.get("BORDERLINE_MIN", "0.9"))
    )

    @property
    def services_path(self) -> Path:
        return self.data_dir / "services.csv"

    @property
    def lims_services_path(self) -> Path:
        return self.data_dir / "lims_services.csv"

    @property
    def sequencing_options_path(self) -> Path:
        return self.data_dir / "sequencing_options.csv"

    @property
    def assay_library_rules_path(self) -> Path:
        return self.data_dir / "assay_library_rules.csv"

    @property
    def sample_types_path(self) -> Path:
        return self.data_dir / "sample_types.csv"

    @property
    def single_cell_assays_path(self) -> Path:
        return self.data_dir / "single_cell_assays.csv"

    @property
    def pooling_compatibility_path(self) -> Path:
        return self.data_dir / "pooling_compatibility.csv"

    @property
    def ui_help_text_path(self) -> Path:
        return self.data_dir / "ui_help_text.csv"

    @property
    def disclaimer_path(self) -> Path:
        return self.data_dir / "disclaimer.md"


_config: AppConfig | None = None


def get_config() -> AppConfig:
    """Return a process-wide singleton config (built from the environment once)."""
    global _config
    if _config is None:
        _config = AppConfig()
    return _config


def reset_config() -> None:
    """Clear the cached config. Used by tests that patch environment variables."""
    global _config
    _config = None
