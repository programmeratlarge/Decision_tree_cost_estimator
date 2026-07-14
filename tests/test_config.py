"""Tests for AppConfig path derivation and environment overrides."""

from pathlib import Path

from genomics_cost_estimator.config import AppConfig, get_config, reset_config


def test_data_file_paths_derive_from_data_dir():
    cfg = AppConfig(data_dir=Path("/tmp/data"))
    assert cfg.services_path == Path("/tmp/data/services.csv")
    assert cfg.lims_services_path == Path("/tmp/data/lims_services.csv")
    assert cfg.sequencing_options_path == Path("/tmp/data/sequencing_options.csv")
    assert cfg.assay_library_rules_path == Path("/tmp/data/assay_library_rules.csv")
    assert cfg.pooling_compatibility_path == Path("/tmp/data/pooling_compatibility.csv")
    assert cfg.ui_help_text_path == Path("/tmp/data/ui_help_text.csv")
    assert cfg.disclaimer_path == Path("/tmp/data/disclaimer.md")


def test_defaults_match_shared_lane_and_threshold_spec():
    cfg = AppConfig(data_dir=Path("/tmp/data"))
    assert cfg.shared_lane_increment == 50_000_000
    assert cfg.over_sequences_min == 1.5
    assert cfg.borderline_min == 0.9


def test_env_overrides_are_applied(monkeypatch):
    monkeypatch.setenv("DATA_DIR", "/custom/data")
    monkeypatch.setenv("SHARED_LANE_INCREMENT", "25000000")
    monkeypatch.setenv("OVER_SEQUENCES_MIN", "2.0")
    cfg = AppConfig()
    assert cfg.data_dir == Path("/custom/data")
    assert cfg.shared_lane_increment == 25_000_000
    assert cfg.over_sequences_min == 2.0


def test_get_config_is_cached_until_reset(monkeypatch):
    reset_config()
    monkeypatch.setenv("SHARED_LANE_INCREMENT", "10")
    first = get_config()
    monkeypatch.setenv("SHARED_LANE_INCREMENT", "20")
    assert get_config() is first  # cached, not rebuilt
    reset_config()
    assert get_config().shared_lane_increment == 20
    reset_config()
