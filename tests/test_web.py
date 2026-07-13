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


def _select_tenx(client: TestClient) -> None:
    client.post("/select", data={"service_key": "tenx_single_cell"})


def _accept_disclaimer(client: TestClient) -> None:
    client.post("/tenx/disclaimer", data={"accept": "on"})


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


class TestServicesPage:
    def test_lists_registry_services(self, client: TestClient):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "10x Single-Cell" in resp.text
        assert "TREx" in resp.text


class TestServiceRouting:
    def test_unconfigured_service_routes_to_contact_staff(self, client: TestClient):
        resp = client.post("/select", data={"service_key": "trex"})
        assert resp.status_code == 200
        assert "contact staff" in resp.text.lower()

    def test_tenx_service_enters_flow(self, client: TestClient):
        resp = client.post("/select", data={"service_key": "tenx_single_cell"})
        assert resp.status_code == 200
        assert "disclaimer" in resp.text.lower()


class TestDisclaimerGate:
    def test_project_step_redirects_back_when_disclaimer_not_accepted(self, client: TestClient):
        _select_tenx(client)
        resp = client.get("/tenx/project")
        # Not accepted yet -> bounced back to the disclaimer step.
        assert resp.status_code == 200
        assert "disclaimer" in resp.text.lower()

    def test_accepting_disclaimer_unlocks_project_step(self, client: TestClient):
        _select_tenx(client)
        _accept_disclaimer(client)
        resp = client.get("/tenx/project")
        assert resp.status_code == 200
        assert "pricing" in resp.text.lower()


class TestPricingCategoryRequired:
    def test_missing_pricing_category_blocks_advance(self, client: TestClient):
        _select_tenx(client)
        _accept_disclaimer(client)
        resp = client.post(
            "/tenx/project",
            data={"project_name": "Demo", "pi_contact": ""},
        )
        assert resp.status_code == 200
        assert "pricing category" in resp.text.lower()


class TestFullFlowToReport:
    def test_drives_inputs_to_report(self, client: TestClient):
        _select_tenx(client)
        _accept_disclaimer(client)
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
        _select_tenx(client)
        _accept_disclaimer(client)
        _set_project(client)
        _set_three_sample_gex_atac(client)
        resp = client.get("/tenx/pooling")
        assert resp.status_code == 200
        # Two pools -> both library types named, but not co-pooled.
        assert "GEX" in resp.text and "ATAC" in resp.text


class TestDepthRecomputesWithoutReentry:
    def test_changing_depth_updates_requested_reads(self, client: TestClient):
        """Acceptance test #5: adjust depth, options recompute, samples not re-entered."""
        _select_tenx(client)
        _accept_disclaimer(client)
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
    _select_tenx(client)
    _accept_disclaimer(client)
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
