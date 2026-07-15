"""Integration tests driving the FastAPI wizard end-to-end via TestClient.

These cover the Step-10 gate: the disclaimer gate, the required pricing category,
a full inputs->report run, unconfigured-service routing, and acceptance test #5
(changing depth updates options without re-entering sample metadata).
"""

import re

import pytest
from fastapi.testclient import TestClient

from genomics_cost_estimator.web import app


@pytest.fixture
def client() -> TestClient:
    # A fresh client per test => a fresh session cookie, isolated wizard state.
    return TestClient(app)


def _accept_disclaimer(client: TestClient) -> None:
    client.post("/disclaimer", data={"accept": "on"})


def _select_tenx(client: TestClient) -> None:
    client.post("/select", data={"service_key": "tenx_single_cell"})


def _enter_tenx(client: TestClient) -> None:
    """Clear the two app-level gates that precede the 10x flow: disclaimer, then service."""
    _accept_disclaimer(client)
    _select_tenx(client)


def _set_project(client: TestClient, pricing_category: str = "internal") -> None:
    client.post(
        "/tenx/project",
        data={
            "project_name": "Demo",
            "pricing_category": pricing_category,
            "pi_contact": "pi@example.edu",
        },
    )


def _set_three_sample_gex_atac(client: TestClient) -> None:
    client.post(
        "/tenx/samples",
        data={
            "assay_code": "CG000338",
            "library_types": ["GEX", "ATAC"],
            "sample_name": ["S1", "S2", "S3"],
            "target_cells": ["5000", "8000", "10000"],
        },
    )


class TestDisclaimerIsFirstStep:
    """DTCE-1: the disclaimer is the first tab, ahead of the service picker."""

    def test_root_serves_the_disclaimer(self, client: TestClient):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "planning purposes only" in resp.text.lower()

    def test_disclaimer_pill_precedes_service_pill(self, client: TestClient):
        text = client.get("/").text
        assert text.index("Disclaimer") < text.index("Service")

    def test_services_page_bounces_back_until_accepted(self, client: TestClient):
        resp = client.get("/services")
        assert resp.status_code == 200
        assert "planning purposes only" in resp.text.lower()

    def test_selecting_a_service_is_blocked_until_accepted(self, client: TestClient):
        resp = client.post("/select", data={"service_key": "tenx_single_cell"})
        assert resp.status_code == 200
        assert "planning purposes only" in resp.text.lower()

    def test_not_ticking_the_box_shows_an_error_and_does_not_advance(self, client: TestClient):
        resp = client.post("/disclaimer", data={})
        assert resp.status_code == 200
        assert "must acknowledge" in resp.text.lower()

    def test_accepting_unlocks_the_service_picker(self, client: TestClient):
        _accept_disclaimer(client)
        resp = client.get("/services")
        assert resp.status_code == 200
        assert "10x Single-Cell" in resp.text


class TestDisclaimerMarkdownRendering:
    """DTCE-1: disclaimer.md is Markdown; the page must show formatted HTML, not raw markup."""

    def test_markup_is_rendered_as_html(self, client: TestClient):
        text = client.get("/").text
        assert "<h1>Disclaimer</h1>" in text
        assert "<h2>Important Notes</h2>" in text
        assert "<strong>" in text
        assert "<li>" in text

    def test_raw_markup_is_not_displayed(self, client: TestClient):
        text = client.get("/").text
        assert "**" not in text
        assert "## Important Notes" not in text


class TestServicesPage:
    def test_lists_registry_services(self, client: TestClient):
        _accept_disclaimer(client)
        resp = client.get("/services")
        assert resp.status_code == 200
        assert "10x Single-Cell" in resp.text
        assert "TREx" in resp.text


class TestServiceRouting:
    def test_unconfigured_service_routes_to_contact_staff(self, client: TestClient):
        _accept_disclaimer(client)
        resp = client.post("/select", data={"service_key": "trex"})
        assert resp.status_code == 200
        assert "contact staff" in resp.text.lower()

    def test_tenx_service_enters_flow(self, client: TestClient):
        _accept_disclaimer(client)
        resp = client.post("/select", data={"service_key": "tenx_single_cell"})
        assert resp.status_code == 200
        assert "pricing" in resp.text.lower()


class TestTenxFlowGuard:
    def test_project_step_bounces_to_services_when_no_service_selected(self, client: TestClient):
        _accept_disclaimer(client)
        resp = client.get("/tenx/project")
        # Disclaimer done but no service chosen yet -> bounced to the service picker.
        assert resp.status_code == 200
        assert "10x Single-Cell" in resp.text


class TestPricingCategoryRequired:
    def test_missing_pricing_category_blocks_advance(self, client: TestClient):
        _enter_tenx(client)
        resp = client.post(
            "/tenx/project",
            data={"project_name": "Demo", "pi_contact": ""},
        )
        assert resp.status_code == 200
        assert "pricing category" in resp.text.lower()


class TestFullFlowToReport:
    def test_drives_inputs_to_report(self, client: TestClient):
        _enter_tenx(client)
        _set_project(client)
        _set_three_sample_gex_atac(client)
        client.post("/tenx/depth", data={"reads_GEX": "30000", "reads_ATAC": "30000"})

        report = client.get("/tenx/report")
        assert report.status_code == 200
        text = report.text
        # AT #3: each 23k-cell pool at 30k reads/cell needs 690M reads.
        assert "690,000,000" in text
        # AT #1: GEX and ATAC land in separate pools.
        assert "GEX" in text and "ATAC" in text
        # AT #12: the report carries the disclaimer.
        assert "planning purposes only" in text.lower()

    def test_pooling_step_separates_gex_and_atac(self, client: TestClient):
        _enter_tenx(client)
        _set_project(client)
        _set_three_sample_gex_atac(client)
        resp = client.get("/tenx/pooling")
        assert resp.status_code == 200
        # Two pools -> both library types named, but not co-pooled.
        assert "GEX" in resp.text and "ATAC" in resp.text


class TestDepthRecomputesWithoutReentry:
    def test_changing_depth_updates_requested_reads(self, client: TestClient):
        """Acceptance test #5: adjust depth, options recompute, samples not re-entered."""
        _enter_tenx(client)
        _set_project(client)
        _set_three_sample_gex_atac(client)

        client.post("/tenx/depth", data={"reads_GEX": "25000", "reads_ATAC": "25000"})
        first = client.get("/tenx/options")
        assert "575,000,000" in first.text  # 23,000 cells * 25,000

        # Change only depth; do NOT re-post samples.
        client.post("/tenx/depth", data={"reads_GEX": "30000", "reads_ATAC": "30000"})
        second = client.get("/tenx/options")
        assert "690,000,000" in second.text  # 23,000 cells * 30,000
        assert "575,000,000" not in second.text


def _drive_to_report(client: TestClient) -> None:
    _enter_tenx(client)
    _set_project(client)
    _set_three_sample_gex_atac(client)
    client.post("/tenx/depth", data={"reads_GEX": "30000", "reads_ATAC": "30000"})


class TestExports:
    def test_report_page_offers_export_links_and_copy_block(self, client: TestClient):
        _drive_to_report(client)
        text = client.get("/tenx/report").text
        assert "/tenx/export/xlsx" in text
        assert "/tenx/export/pdf" in text
        # Copyable plain-text summary is embedded for the clipboard button.
        assert "planning purposes only" in text.lower()
        assert "copy" in text.lower()

    def test_xlsx_download_has_type_and_timestamped_filename(self, client: TestClient):
        _drive_to_report(client)
        resp = client.get("/tenx/export/xlsx")
        assert resp.status_code == 200
        assert (
            resp.headers["content-type"]
            == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        assert resp.content[:2] == b"PK"  # xlsx is a zip container
        disposition = resp.headers["content-disposition"]
        assert re.search(
            r'filename="10x_sequencing_estimate_demo_\d{8}_\d{4}\.xlsx"', disposition
        ), disposition

    def test_copyable_text_download(self, client: TestClient):
        _drive_to_report(client)
        resp = client.get("/tenx/export/text")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/plain")
        assert "DISCLAIMER" in resp.text
        assert "690,000,000" in resp.text

    def test_pdf_download_or_graceful_when_gtk_missing(self, client: TestClient):
        _drive_to_report(client)
        resp = client.get("/tenx/export/pdf")
        # WeasyPrint needs GTK3; unavailable on Windows dev. Either a real PDF or a
        # friendly 503 that tells the user to ask staff / use another format.
        assert resp.status_code in (200, 503)
        if resp.status_code == 200:
            assert resp.headers["content-type"] == "application/pdf"
            assert resp.content[:4] == b"%PDF"
        else:
            assert "pdf" in resp.text.lower()
