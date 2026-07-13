"""Tests for the service registry/router that drives the first-page picker."""

from genomics_cost_estimator.config import AppConfig
from genomics_cost_estimator.io import load_services
from genomics_cost_estimator.models import ServiceEntry
from genomics_cost_estimator.services import (
    get_service,
    is_configured,
    list_services,
)

DATA_DIR = AppConfig().data_dir


def _entry(key: str, flow: str = "unconfigured", sort_order: int = 0) -> ServiceEntry:
    return ServiceEntry(
        service_key=key,
        display_name=key.replace("_", " ").title(),
        flow=flow,
        sort_order=sort_order,
    )


class TestListServices:
    def test_orders_by_sort_order_regardless_of_input_order(self):
        entries = [_entry("c", sort_order=3), _entry("a", sort_order=1), _entry("b", sort_order=2)]
        assert [e.service_key for e in list_services(entries)] == ["a", "b", "c"]

    def test_lists_every_service_from_real_registry_in_order(self):
        entries = load_services(DATA_DIR / "services.csv")
        ordered = list_services(entries)
        assert len(ordered) == len(entries)
        assert [e.sort_order for e in ordered] == sorted(e.sort_order for e in entries)
        assert ordered[0].service_key == "tenx_single_cell"


class TestGetService:
    def test_returns_entry_for_known_key(self):
        entries = [_entry("tenx_single_cell", flow="tenx"), _entry("trex")]
        assert get_service(entries, "trex").display_name == "Trex"

    def test_returns_none_for_unknown_key(self):
        entries = [_entry("tenx_single_cell", flow="tenx")]
        assert get_service(entries, "does_not_exist") is None


class TestIsConfigured:
    def test_tenx_flow_enters_live_flow(self):
        assert is_configured(_entry("tenx_single_cell", flow="tenx")) is True

    def test_unconfigured_routes_to_contact_staff(self):
        assert is_configured(_entry("trex", flow="unconfigured")) is False

    def test_only_the_tenx_service_is_configured_in_real_registry(self):
        entries = load_services(DATA_DIR / "services.csv")
        configured = [e for e in entries if is_configured(e)]
        assert [e.service_key for e in configured] == ["tenx_single_cell"]
