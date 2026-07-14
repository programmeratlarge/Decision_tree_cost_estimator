"""Tests for the data-table loaders against the real data/ files and temp fixtures."""

from datetime import date
from decimal import Decimal

import pytest

from genomics_cost_estimator.config import AppConfig
from genomics_cost_estimator.io import (
    DataConfigError,
    load_all,
    load_assay_library_rules,
    load_csv_or_xlsx,
    load_lims_services,
    load_pooling_compatibility,
    load_sequencing_options,
    load_services,
    load_ui_help_text,
)

DATA_DIR = AppConfig().data_dir


class TestLoadServices:
    def test_loads_registry_sorted_by_order(self):
        entries = load_services(DATA_DIR / "services.csv")
        assert [e.sort_order for e in entries] == sorted(e.sort_order for e in entries)

    def test_tenx_entry_is_live_flow_with_platforms(self):
        entries = {e.service_key: e for e in load_services(DATA_DIR / "services.csv")}
        tenx = entries["tenx_single_cell"]
        assert tenx.flow == "tenx"
        assert tenx.platform_options == ["Illumina", "Element AVITI"]

    def test_facility_services_are_unconfigured_stubs(self):
        entries = load_services(DATA_DIR / "services.csv")
        stubs = [e for e in entries if e.flow == "unconfigured"]
        # The 9 Genomics/TREx facility names, all routed to staff for now.
        assert len(stubs) == 9
        assert any(e.display_name == "TREx" for e in stubs)


class TestLoadLimsServices:
    def test_parses_prices_as_decimal(self):
        rows = {r.service_id: r for r in load_lims_services(DATA_DIR / "lims_services.csv")}
        shared_first = rows["2449"]
        assert shared_first.base_price == Decimal("185.00")
        assert shared_first.external_price == Decimal("305.00")
        # The real LIMS export leaves effective_date blank -> None.
        assert shared_first.effective_date is None

    def test_effective_date_parsed_when_present(self, tmp_path):
        csv = tmp_path / "lims.csv"
        csv.write_text(
            "service_id,service_name,base_price,new_base,effective_date\n"
            "2432,NovaSeqX 10B,1720.00,1800.00,2026-01-01\n",
            encoding="utf-8",
        )
        row = load_lims_services(csv)[0]
        assert row.effective_date == date(2026, 1, 1)
        assert row.new_base == Decimal("1800.00")

    def test_stat_fee_row_is_staff_only(self):
        rows = {r.service_id: r for r in load_lims_services(DATA_DIR / "lims_services.csv")}
        assert rows["2697"].display_flag is False


class TestLoadSequencingOptions:
    def test_capacities_parsed_as_ints(self):
        opts = {o.service_id: o for o in load_sequencing_options(DATA_DIR / "sequencing_options.csv")}
        assert opts["2693"].read_capacity_pairs == 750_000_000
        assert opts["2449"].read_capacity_pairs == 50_000_000

    def test_blank_capacity_becomes_none_not_error(self, tmp_path):
        csv = tmp_path / "seq.csv"
        csv.write_text(
            "service_id,display_name,read_capacity_pairs,max_cycles\n"
            "9999,Mystery Option,,\n",
            encoding="utf-8",
        )
        opts = load_sequencing_options(csv)
        assert opts[0].read_capacity_pairs is None
        assert opts[0].max_cycles is None


class TestLoadAssayRules:
    def test_loads_gex_and_atac_rules(self):
        rules = load_assay_library_rules(DATA_DIR / "assay_library_rules.csv")
        by_key = {(r.assay_code, r.library_type): r for r in rules}
        assert by_key[("CG000338", "GEX")].compatibility_group == "GEX_multiome"
        assert by_key[("CG000338", "ATAC")].compatibility_group == "ATAC_multiome"


class TestLoadPoolingCompatibility:
    def test_gex_atac_incompatible_gex_gex_compatible(self):
        compat = load_pooling_compatibility(DATA_DIR / "pooling_compatibility.csv")
        assert compat[("GEX", "ATAC")] is False
        assert compat[("ATAC", "GEX")] is False
        assert compat[("GEX", "GEX")] is True


class TestLoadUiHelpText:
    def test_returns_key_value_map(self):
        help_text = load_ui_help_text(DATA_DIR / "ui_help_text.csv")
        assert "staff_review_note" in help_text
        assert help_text["target_cells_help"]


class TestRequiredColumns:
    def test_missing_required_column_raises_admin_error(self, tmp_path):
        bad = tmp_path / "lims.csv"
        bad.write_text("service_id,base_price\n2449,185.00\n", encoding="utf-8")
        with pytest.raises(DataConfigError, match="service_name"):
            load_lims_services(bad)

    def test_missing_compat_column_raises(self, tmp_path):
        bad = tmp_path / "compat.csv"
        bad.write_text("library_type_a,library_type_b\nGEX,ATAC\n", encoding="utf-8")
        with pytest.raises(DataConfigError, match="compatible"):
            load_pooling_compatibility(bad)


class TestLoadCsvOrXlsx:
    def test_reads_bytes_as_csv(self):
        df = load_csv_or_xlsx(b"a,b\n1,2\n")
        assert list(df.columns) == ["a", "b"]
        assert df.iloc[0]["a"] == "1"


class TestLoadAll:
    def test_bundle_loads_every_table(self):
        tables = load_all(AppConfig())
        assert len(tables.services) == 10
        assert tables.lims_services
        assert tables.sequencing_options
        assert tables.assay_library_rules
        assert tables.pooling_compatibility
        assert tables.ui_help_text
        assert tables.disclaimer  # disclaimer.md is present
