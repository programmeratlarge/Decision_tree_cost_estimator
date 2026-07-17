# HANDOFF — Genomics Cost Estimator (10x Sequencing Decision Tree)

> This project was **rebuilt from scratch**. The package is `genomics_cost_estimator`
> (the old `tenx_sequencing_decision_tree` code is under `legacy/`, reference only).
> Authoritative plan + progress: **`PLAN.md`**. Detailed spec + rules: **`CLAUDE.md`**.

## Project in one sentence

A FastAPI + Jinja/HTMX web app for Cornell Genomics Facility staff, PIs, and students to
plan 10x Genomics experiments: enter samples, library types, and target cell counts; get
compatible pools and sequencing options with transparent depth/cost estimates; export a
PI-ready report (Excel / PDF / copyable text).

---

## Getting started on a new machine

```bash
# 1. From the repo root. Delete any stale .venv (it bakes in absolute paths and
#    does NOT transfer between machines / user profiles).
rm -rf .venv
uv sync
#    A "failed to hardlink" warning on Box drives is harmless.

# 2. Run the tests
uv run pytest -q
#    Expected: 172 passed, 1 skipped
#    (the skip is the WeasyPrint PDF test — needs GTK3, absent on Windows, present in Docker)

# 3. Run the app locally
uv run python -m genomics_cost_estimator.web
#    Open http://127.0.0.1:7863   (Windows: scripts/start-app.ps1 / scripts/stop-app.ps1)
#    "address already in use" (Windows error 10048) => an old uvicorn holds port 7863:
#      netstat -ano | findstr :7863   -> note PID -> taskkill /PID <pid> /F

# 4. OR run via Docker (PDF export works in-container)
docker build -f docker/Dockerfile -t genomics-cost-estimator .
docker run -p 7863:7863 genomics-cost-estimator
#    or: docker compose -f docker/docker-compose.yml up --build
```

**This project uses `uv` exclusively.** Never `pip install` or run `python` directly —
always `uv run` / `uv add`.

---

## Architecture

Two layers: a **pure calculation core** (no FastAPI imports) and a **thin web layer**.

```
src/genomics_cost_estimator/
  config.py       AppConfig: data paths + thresholds via env vars (get_config/reset_config)
  models.py       Pydantic v2 models. Value-range checks live in validation.py, NOT the
                  models, so bad input yields ValidationMessages instead of exceptions.
  io.py           load_csv_or_xlsx, typed loaders (incl. load_sample_types /
                  load_single_cell_assays), load_all()->DataTables,
                  export_results_to_excel, DataConfigError
  services.py     Registry/router: list_services / get_service / is_configured
  validation.py   validate_project_inputs / validate_rules_tables / validate_library_depths
                  / run_all_validations  (blocking vs staff_review vs warning)
  pooling.py      expand_samples_to_libraries, assign_pools (union-find over the explicit
                  compatibility table — never name-inferred), calculate_pool_fractions
  compute.py      calculate_required_reads (+weighted), calculate_pool_requested_reads,
                  coverage factor, expected delivered depth, calculate_option_result,
                  calculate_shared_lane_option_result (rounds a pool up to whole 50M
                  increments and prices them as one combined shared-lane option)
  pricing.py      resolve_price (effective-date precedence), calculate_shared_lane_price,
                  calculate_priority_fee
  options.py      required_read_cycles, filter_options_for_pool (visible + interpretable
                  capacity + enough read cycles), label_option_result, rank_option_results
  report.py       build_report, render_input_summary, render_copyable_summary,
                  render_markdown (disclaimer Markdown -> HTML), render_report_html,
                  render_pdf_report (WeasyPrint)
  web.py          FastAPI app + routes (thin; delegates to the pure functions above)
  templates/      base.html, disclaimer.html, services.html, not_configured.html,
                  tenx/{samples,pooling,depth,options,report,_labels}.html,
                  partials/{sample_row,assay_options}.html
data/             services.csv, lims_services.csv, sequencing_options.csv,
                  assay_library_rules.csv, sample_types.csv, single_cell_assays.csv,
                  pooling_compatibility.csv, ui_help_text.csv, disclaimer.md
tests/            test_*.py (unit) + test_web.py (integration) + fixtures/
docker/           Dockerfile (python:3.12-slim + GTK3 + uv sync), docker-compose.yml
```

### Web flow & state

- **Disclaimer first** (`/`, `disclaimer.html`). It applies to every service, so it gates
  the whole app: `/services` and `/select` bounce back to `/` until it is accepted.
  `data/disclaimer.md` is Markdown and is rendered to HTML via the `markdown` Jinja filter
  (`report.render_markdown`); the Markdown source is kept verbatim in `Report.disclaimer`
  so the plain-text and Excel exports stay readable.
- **Service & project on one tab** (`/services`, `services.html`): the `data/services.csv`
  registry list on the left, project context on the right (project name → PI/lab/contact →
  pricing category → prepared-libraries checkbox). One `POST /select` records both.
  Choosing an unconfigured service renders `not_configured.html` ("contact staff") *before*
  project validation, so a dead-end path never nags for a pricing category.
- **Samples tab** (`/tenx/samples`) collects a **Single-Cell Sample type** and a
  **Single-Cell Assay** (Michigan two-column dropdowns) instead of the old assay-code +
  library-type checkboxes. The sample type filters the assay dropdown via HTMX
  (`GET /tenx/samples/assays`, `partials/assay_options.html`) from `sample_types.csv`'s
  `allowed_assays`. The chosen assay expands into its library types from
  `assay_library_rules.csv` (keyed by assay key; e.g. `multiome` → GEX + ATAC → two pools),
  so pooling/depth/options are unchanged downstream. `sample_types.depth_multiplier` scales
  the depth-tab starting value (provisional; all 1.0 today).
- **Linear 10x wizard**, one page per step, with a pill/breadcrumb header:
  `disclaimer → service & project → samples → pooling → depth → options → report`.
  Backward navigation (options ↔ depth) recomputes without re-entering samples.
- **State is a process-local, in-memory dict keyed by a `sid` cookie** (`_SESSIONS` in
  `web.py`). Nothing is written to disk; state is discarded when the process exits
  (spec §6 privacy). Data tables are loaded once at import via `load_all()`.
- **Exports:** `GET /tenx/export/{xlsx,text,pdf}`. Filenames are
  `10x_sequencing_estimate_<project_slug>_<YYYYMMDD_HHMM>.<ext>`. The PDF route returns a
  friendly **503** when GTK3 is missing (Windows dev); it produces a real PDF in Docker.
  The report page also has a copy-to-clipboard summary.

---

## Acceptance / regression numbers (spec §24)

Three samples (5,000 / 8,000 / 10,000 cells) × GEX + ATAC:

- GEX and ATAC land in **separate pools** (explicit `GEX,ATAC = no` in the compat table).
- Each 23,000-cell pool at 30,000 reads/cell → **690,000,000** reads.
- Pool fractions: **21.7% / 34.8% / 43.5%**.
- Shared-lane: 690M rounds up to **700M** (14 × 50M); **$1,485 internal** ($185 + 13×$100).
- 400M option for a 690M pool → `too_shallow`; 1.1B option → `over_sequences`.
- Unknown assay → staff review, not a confident estimate.

All 12 §24 acceptance tests are proven at the unit level; AT #5 (change depth, options
update without re-entering samples) is also proven through the UI in `test_web.py`.

---

## What is NOT done / open items

**Deferred code:**
- `render_docx_compatible_report` (Word export) — open decision whether it's required.
- `calculate_priority_fee` exists as a pure function but is **not surfaced in the UI**
  (STAT surcharge; business rule unconfirmed).
- Auth / access control — none; app is open to anyone who can reach the server.
- Admin data-update workflow — staff edit `data/*.csv` and redeploy.
- Saved scenarios / email delivery — future.

**Facility decisions needed (data, not code):**

| File | What to confirm | Why |
|------|-----------------|-----|
| `disclaimer.md` | Replace placeholder with approved language | Required before any release |
| `lims_services.csv` | `display_flag` user-visible vs staff-only; STAT fee handling | Controls what users see |
| `assay_library_rules.csv` | Per-assay library types, read structures, default min/typical/deep reads/cell (**provisional, DTCE-4** — authored from standard 10x values, not facility-sourced) | Drives pooling + depth defaults |
| `sample_types.csv` | Which assays each sample type allows (`allowed_assays`) + `depth_multiplier` (**provisional, DTCE-4** — sample-type→assay validity is invented 10x biology; multipliers are all 1.0 pending real values) | Filters the assay dropdown + nudges depth |
| `single_cell_assays.csv` | The assay display names/order shown on the Samples tab | Samples-tab dropdown |
| `sequencing_options.csv` | Validate `read_capacity_pairs` vs delivered-run data; fill `timing` | Coverage math + turnaround |
| — | Which non-Illumina platforms are valid per 10x library type | Option filtering |

---

## Env vars (all optional)

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATA_DIR` | `<repo>/data` | Path to config files (override to mount external data in Docker) |
| `HOST` | `127.0.0.1` | Uvicorn bind address. **Docker sets `0.0.0.0`** so the port is reachable. |
| `PORT` | `7863` | Uvicorn port |
| `SHARED_LANE_INCREMENT` | `50000000` | Read pairs per shared-lane increment |
| `OVER_SEQUENCES_MIN` | `1.5` | Coverage factor at/above which an option over-sequences |
| `BORDERLINE_MIN` | `0.9` | Coverage floor for "borderline" vs "too shallow" |

---

## Known gotchas

- **`.venv` is machine-specific** — `rm -rf .venv && uv sync` when moving machines.
- **Box drive locks files mid-write** ("Device or resource busy" / EPERM) during sync;
  retry, or pause Box sync while editing.
- **`data/lims_services.csv` has `effective_date=2099-01-01`** on all rows, so scheduled
  `new_*` prices never win today — current `base_price`/`external_price` apply.
- **WeasyPrint PDF** needs GTK3; the PDF test skips on Windows and the `/tenx/export/pdf`
  route returns 503. Both work in Docker. Expected, not a bug.
- `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated` —
  harmless until we upgrade the test client.

---

## Source of the LIMS data

Pricing was curated from `genomics_rows_from_LIMS_services.csv` (repo root; ~193 rows across
all facility services). Only the 10x-relevant rows were imported into `data/lims_services.csv`.
Capacities/cycles/read-format live in `data/sequencing_options.csv` (LIMS has no capacity data)
and are joined to prices by explicit `service_id`.
