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


def _select_tenx(client: TestClient, **overrides: str) -> None:
    """Submit the combined Service & Project form (DTCE-2) for the live 10x service."""
    data = {
        "service_key": "tenx_single_cell",
        "project_name": "Demo",
        "pricing_category": "internal",
        "pi_contact": "pi@example.edu",
    }
    data.update(overrides)
    client.post("/select", data=data)


def _enter_tenx(client: TestClient) -> None:
    """Clear the gates preceding the 10x flow: disclaimer, then service + project context."""
    _accept_disclaimer(client)
    _select_tenx(client)


def _set_three_sample_gex_atac(client: TestClient) -> None:
    # Multiome expands to GEX + ATAC (DTCE-4); nuclei_suspension is a sample type that allows it.
    client.post(
        "/tenx/samples",
        data={
            "sample_type": "nuclei_suspension",
            "assay_code": "multiome",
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


class TestCombinedServiceAndProjectTab:
    """DTCE-2: services and project context share tab 2 (services left, project right)."""

    def test_page_carries_both_the_services_and_the_project_fields(self, client: TestClient):
        _accept_disclaimer(client)
        text = client.get("/services").text
        assert "10x Single-Cell" in text  # service list
        for field in ('name="project_name"', 'name="pi_contact"', 'name="pricing_category"'):
            assert field in text

    def test_project_fields_appear_in_the_order_the_ticket_specifies(self, client: TestClient):
        _accept_disclaimer(client)
        text = client.get("/services").text
        assert (
            text.index('name="project_name"')
            < text.index('name="pi_contact"')
            < text.index('name="pricing_category"')
        )

    def test_prepared_libraries_field_is_kept_after_the_three(self, client: TestClient):
        _accept_disclaimer(client)
        text = client.get("/services").text
        assert 'name="is_prepared"' in text
        assert text.index('name="pricing_category"') < text.index('name="is_prepared"')

    @pytest.mark.parametrize(
        "submitted, expected_status",
        [({"is_prepared": "on"}, "Prepared"), ({}, "Planning")],
    )
    def test_prepared_checkbox_still_drives_the_reported_library_status(
        self, client: TestClient, submitted: dict, expected_status: str
    ):
        # The field survives the merge only if it still reaches Project.is_prepared.
        _accept_disclaimer(client)
        _select_tenx(client, **submitted)
        _set_three_sample_gex_atac(client)
        assert f"Library status: {expected_status}" in client.get("/tenx/report").text

    def test_pill_is_labelled_service_and_project(self, client: TestClient):
        _accept_disclaimer(client)
        text = client.get("/services").text
        assert "Service &amp; Project" in text
        # The separate Project pill is gone.
        assert not re.search(r">\s*Project\s*<", text)

    def test_one_submit_records_both_service_and_project(self, client: TestClient):
        _enter_tenx(client)
        # Landing on samples proves both the service gate and the project gate were satisfied.
        resp = client.get("/tenx/samples")
        assert resp.status_code == 200
        assert "target cells" in resp.text.lower()

    def test_project_values_reach_the_report(self, client: TestClient):
        _accept_disclaimer(client)
        _select_tenx(client, project_name="Kidney Atlas", pi_contact="lee@cornell.edu")
        _set_three_sample_gex_atac(client)
        text = client.get("/tenx/report").text
        assert "Kidney Atlas" in text
        assert "lee@cornell.edu" in text

    def test_old_project_route_is_gone(self, client: TestClient):
        _enter_tenx(client)
        assert client.get("/tenx/project").status_code == 404


class TestServiceRouting:
    def test_unconfigured_service_routes_to_contact_staff(self, client: TestClient):
        _accept_disclaimer(client)
        resp = client.post("/select", data={"service_key": "trex"})
        assert resp.status_code == 200
        assert "contact staff" in resp.text.lower()

    def test_unconfigured_service_skips_project_validation(self, client: TestClient):
        """An unconfigured service is a dead end, so don't nag for a pricing category."""
        _accept_disclaimer(client)
        resp = client.post("/select", data={"service_key": "trex", "pricing_category": ""})
        assert resp.status_code == 200
        assert "contact staff" in resp.text.lower()
        assert "pricing category is required" not in resp.text.lower()

    def test_tenx_service_enters_flow(self, client: TestClient):
        _accept_disclaimer(client)
        _select_tenx(client)
        resp = client.get("/tenx/samples")
        assert resp.status_code == 200
        assert "target cells" in resp.text.lower()


class TestTenxFlowGuard:
    def test_samples_step_bounces_to_services_when_nothing_selected(self, client: TestClient):
        _accept_disclaimer(client)
        resp = client.get("/tenx/samples")
        # Disclaimer done but no service/project yet -> bounced to the combined tab.
        assert resp.status_code == 200
        assert "10x Single-Cell" in resp.text


class TestPricingCategoryRequired:
    def test_missing_pricing_category_blocks_advance(self, client: TestClient):
        _accept_disclaimer(client)
        resp = client.post(
            "/select", data={"service_key": "tenx_single_cell", "project_name": "Demo"}
        )
        assert resp.status_code == 200
        assert "pricing category" in resp.text.lower()

    def test_error_rerender_keeps_the_service_and_project_entries(self, client: TestClient):
        _accept_disclaimer(client)
        resp = client.post(
            "/select",
            data={
                "service_key": "tenx_single_cell",
                "project_name": "Kidney Atlas",
                "pi_contact": "lee@cornell.edu",
            },
        )
        # Typed project values survive the failed submit (tenx_single_cell is the only
        # configured service and renders first, so its radio state proves nothing here).
        assert "Kidney Atlas" in resp.text
        assert "lee@cornell.edu" in resp.text

    def test_blocked_submit_does_not_record_a_project(self, client: TestClient):
        _accept_disclaimer(client)
        client.post("/select", data={"service_key": "tenx_single_cell", "project_name": "Demo"})
        resp = client.get("/tenx/samples")
        # Still bounced back: the invalid submit must not have entered the flow.
        assert "10x Single-Cell" in resp.text


class TestFullFlowToReport:
    def test_drives_inputs_to_report(self, client: TestClient):
        _enter_tenx(client)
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
        _set_three_sample_gex_atac(client)
        resp = client.get("/tenx/pooling")
        assert resp.status_code == 200
        # Two pools -> both library types named, but not co-pooled.
        assert "GEX" in resp.text and "ATAC" in resp.text


class TestSampleTypeAndAssay:
    """DTCE-4: Samples tab has a Sample-type dropdown + an assay dropdown it filters."""

    def _open_samples(self, client: TestClient):
        _enter_tenx(client)
        return client.get("/tenx/samples")

    def test_samples_tab_shows_both_dropdowns(self, client: TestClient):
        text = self._open_samples(client).text
        assert 'name="sample_type"' in text
        assert 'name="assay_code"' in text
        # All eight sample types are offered.
        assert "Live cell suspension" in text and "FFPE block" in text
        # Assay dropdown defaults to the first sample type's assays (live cell). Anchor on
        # apostrophe-free names since Jinja escapes 3'scRNA -> 3&#39;scRNA.
        assert "scRNA flex" in text and "Immune profiling" in text

    def test_htmx_route_filters_assays_by_sample_type(self, client: TestClient):
        _enter_tenx(client)
        # FFPE block allows only scRNA flex.
        ffpe = client.get("/tenx/samples/assays", params={"sample_type": "ffpe_block"}).text
        assert "scRNA flex" in ffpe
        assert "ATAC" not in ffpe and "Multiome" not in ffpe
        # Nuclei allows ATAC + Multiome but not the 5' / immune assays.
        nuclei = client.get("/tenx/samples/assays", params={"sample_type": "nuclei_suspension"}).text
        assert "ATAC" in nuclei and "Multiome (ATAC + gene expression)" in nuclei
        assert "Immune profiling" not in nuclei and "5&#39;scRNA" not in nuclei

    def test_assay_not_allowed_for_sample_type_is_rejected(self, client: TestClient):
        _enter_tenx(client)
        resp = client.post(
            "/tenx/samples",
            data={
                "sample_type": "ffpe_block",       # allows only scRNA flex
                "assay_code": "multiome",          # not allowed here
                "sample_name": ["S1"],
                "target_cells": ["5000"],
            },
        )
        assert resp.status_code == 200
        assert "not available for sample type" in resp.text
        # Rejected -> no samples recorded, so /tenx/pooling bounces back to the samples tab.
        assert 'name="sample_type"' in client.get("/tenx/pooling").text

    def test_single_library_assay_makes_one_pool(self, client: TestClient):
        _enter_tenx(client)
        client.post(
            "/tenx/samples",
            data={
                "sample_type": "live_cell_suspension",
                "assay_code": "3prime_scrna",  # -> GEX only
                "sample_name": ["S1", "S2"],
                "target_cells": ["5000", "8000"],
            },
        )
        text = client.get("/tenx/pooling").text
        assert "GEX" in text
        assert "ATAC" not in text  # 3'scRNA is GEX-only

    def test_multiome_expands_to_two_pools(self, client: TestClient):
        _enter_tenx(client)
        _set_three_sample_gex_atac(client)  # multiome -> GEX + ATAC
        text = client.get("/tenx/pooling").text
        assert "GEX" in text and "ATAC" in text

    def test_sample_type_and_assay_reach_the_report(self, client: TestClient):
        _enter_tenx(client)
        _set_three_sample_gex_atac(client)
        client.post("/tenx/depth", data={"reads_GEX": "30000", "reads_ATAC": "30000"})
        text = client.get("/tenx/report").text
        assert "Nuclei suspension" in text
        assert "Multiome (ATAC + gene expression)" in text


class TestSharedLaneOptionOnOptionsTab:
    """DTCE-3: the Options tab shows shared lanes as one rounded-up purchase, not 50M."""

    def _options_text(self, client: TestClient) -> str:
        _enter_tenx(client)
        _set_three_sample_gex_atac(client)
        client.post("/tenx/depth", data={"reads_GEX": "30000", "reads_ATAC": "30000"})
        return client.get("/tenx/options").text

    def test_shows_one_combined_shared_lane_row(self, client: TestClient):
        text = self._options_text(client)
        # 690M -> 14 x 50M = 700M at $1,485 internal, a genuinely competitive option.
        assert "Shared Lane (14 × 50M)" in text
        assert "700,000,000" in text
        assert "1,485.00" in text

    def test_no_longer_shows_the_raw_50m_increment_rows(self, client: TestClient):
        text = self._options_text(client)
        assert "Shared Lane (first 50M)" not in text
        assert "Shared Lane (additional 50M)" not in text
        # The old single-increment coverage (50M / 690M = 0.07x) is gone.
        assert "0.07" not in text


class TestDepthRecomputesWithoutReentry:
    def test_changing_depth_updates_requested_reads(self, client: TestClient):
        """Acceptance test #5: adjust depth, options recompute, samples not re-entered."""
        _enter_tenx(client)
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
