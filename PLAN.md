# Implementation Plan — Genomics Cost Estimator (10x Sequencing Decision Tree)

## Progress log (as of Steps 0–8 complete)

**Status: ALL STEPS (0–12) DONE and green. `159 passed, 1 skipped` (PDF skips on Windows w/o GTK3).**
All 12 spec §24 acceptance tests pass at the unit level. Docker image builds and serves;
PDF export verified working inside the container (real %PDF via WeasyPrint/GTK3).

| Step | Status | Module(s) | Tests | Acceptance tests proven |
|------|--------|-----------|-------|--------------------------|
| 0 Clean slate + scaffolding | ✅ | package rename → `genomics_cost_estimator`; old code moved to `legacy/`; `.venv` rebuilt | smoke | — |
| 1 config + models | ✅ | `config.py`, `models.py` | 23 | — |
| 2 data + IO loaders | ✅ | `io.py`, `data/services.csv` | 15 | — |
| 3 validation | ✅ | `validation.py` | 16 | **#10** unknown assay→staff review |
| 4 pooling | ✅ | `pooling.py`, fixture | 12 | **#1, #2, #9** |
| 5 compute | ✅ | `compute.py` | 11 | **#3, #4, #5** |
| 6 pricing | ✅ | `pricing.py` | 13 | **#6, #11** |
| 7 options | ✅ | `options.py` | 15 | **#7, #8** |
| 8 report/export | ✅ | `report.py`, `io.export_results_to_excel`, `templates/report.html` | 7 | **#12** |
| 9 service registry/router | ✅ | `services.py` | 7 | — |
| 10 FastAPI web wizard | ✅ | `web.py`, templates | 9 | **#5 via UI** (+ #1/#3/#12 surfaced in UI) |
| 11 export wiring + copy | ✅ | `web.py` | 4 | — |
| 12 Docker + docs + full pass | ✅ | `docker/`, README, HANDOFF | full pass | **all 12** (unit) + Docker build/serve/PDF verified |

**Decisions made during execution (beyond the plan header):**
- Old `src/`/`tests/` were **not in git** → moved to `legacy/` (not deleted). `data/` reused.
- Value-range checks (positive ints, ranges) live in `validation.py`, NOT as pydantic
  constraints, so bad input yields `ValidationMessage`s instead of exceptions.
- Loaders pass `None` for uninterpretable capacity/cycles (→ staff review) instead of raising.
- `services.csv` = one live `tenx_single_cell` entry (flow=`tenx`) + the 9 Genomics/TREx
  facility names as `unconfigured` stubs (all shown on tab 1). **User confirmed.**
- `resolve_price(row, category, today=None)` replaces the legacy policy enum; `new_*` wins
  only when `today >= effective_date`.
- `assign_pools(libraries, compatibility)` — dropped the unused `rules` param; compatibility
  lookup normalized to uppercase pairs (case-insensitive).
- Cycle-count filtering implemented in `options.py` (legacy gap); index-structure filtering
  deferred (no supporting data). DOCX export deferred (open decision).

**Environment note:** the Box drive intermittently locks files mid-write ("Device or resource
busy" / EPERM) during sync. Retrying usually works; consider pausing Box sync while editing.

---

Clean-rebuild plan produced via the `feature-dev` workflow. Sources: the detailed spec
(`10X_Sequencing_Decision_Tree_App_Detailed_Spec_draft_1.docx`), `CLAUDE.md`, the Michigan
AGC screenshots, the `10x Sequencing Guide.xlsx`, `facilities.csv`, and `data/lims_services.csv`.

## Locked decisions (from discovery + clarifying questions)

1. **Full clean rebuild.** Existing `src/` and `tests/` are removed; old code is reference
   only (recoverable from git history at commit `8411bb8`). `data/` CSVs are curated and reused.
2. **Multi-service architecture, 10x flow live.** A data-driven service registry populates the
   first page from the 9 Genomics/TREx service names. Only the **10x single-cell** flow is fully
   implemented now. The other 8 services are selectable but route to a "not yet configured —
   contact staff" page. Adding a future service = adding config/rules, not code.
3. **Michigan visual + spec's fuller steps.** Pill/breadcrumb progress header, clean cards,
   blue accent, line-item estimate table — but the richer per-sample / pooling / depth steps
   from the spec, not just Michigan's 3 steps.
4. **Stack:** FastAPI + server-rendered Jinja templates + HTMX + Tailwind (CDN). Pure calc core
   independent of the web layer.
5. **Price precedence:** use `new_base`/`new_external` only when `today >= effective_date`;
   otherwise `base_price`/`external_price`. Missing/stale price → "price not available; staff review".
6. **Timing:** display-only, from a maintained field; else "timing not available; ask core staff".
   Never drives feasibility.

## Notable design decisions (flag if you disagree)

- **Package name:** rename to `genomics_cost_estimator` (multi-service). The 10x flow lives in
  `flows/tenx/`. `pyproject.toml`, Docker entrypoint, and CLAUDE.md portability commands update
  to match. (Alternative: keep `tenx_sequencing_decision_tree`.)
- **Service registry file:** new `data/services.csv` maps each facility service name → a `flow`
  key (`tenx` or `unconfigured`) + display order + platform options. Derived from the spec's
  explicit 9-name list (not a fragile `short_name` filter).
- **Prices are authoritative from `lims_services.csv`**, joined to a separate
  `sequencing_options.csv` for capacities/cycles/read-format (LIMS has no capacity data).

## Architecture (module layout)

```
src/genomics_cost_estimator/
  config.py       AppConfig: data paths + thresholds via env vars
  models.py       Pydantic v2 models (Project, Sample, LibraryInstance, Pool,
                  SequencingOption, PriceRow, AssayLibraryRule, ServiceEntry,
                  OptionResult, Report, ValidationMessage, ValidationResult)
  io.py           load_csv_or_xlsx + typed loaders + Excel export
  services.py     service registry / router (facilities list -> flow)
  validation.py   required-columns, user-input, rules-table validations
  pooling.py      expand_samples_to_libraries, assign_pools, calculate_pool_fractions
  compute.py      calculate_required_reads, pool_requested_reads, option_result depth
  pricing.py      resolve_price (effective_date), calculate_shared_lane_price, priority_fee
  options.py      filter_options_for_pool, label_option_result, rank_option_results
  report.py       render_copyable_summary, render_pdf_report, export_results_to_excel
  web.py          FastAPI app + routes (thin; delegates to pure functions)
  templates/      base.html, services.html, not_configured.html, tenx/*, partials/*
data/             services.csv, lims_services.csv, sequencing_options.csv,
                  assay_library_rules.csv, pooling_compatibility.csv, ui_help_text.csv, disclaimer.md
tests/            fixtures/ + test_*.py (unit) + test_web.py (integration)
docker/           Dockerfile, docker-compose.yml
```

## Acceptance tests (spec §24) mapped to steps

| # | Acceptance test | Verified in step |
|---|-----------------|------------------|
| 1 | 3 samples GEX+ATAC → separate GEX/ATAC pools | 4 |
| 2 | Pool fractions ≈ 21.7% / 34.8% / 43.5% | 4 |
| 3 | 23k cells @ 30k reads/cell → 690M reads/pool | 5 |
| 4 | Changing one sample's cells changes only its reads + fraction | 5 |
| 5 | Changing reads/cell updates results w/o re-entering samples | 5 (calc) + 9 (UI) |
| 6 | 690M pool → 700M shared-lane purchase (50M increments) | 6 |
| 7 | 400M option for 690M pool → below target | 7 |
| 8 | 1.1B option for 690M pool → above target | 7 |
| 9 | ATAC not pooled with incompatible libraries (rule table) | 4 |
| 10 | Unconfigured assay → staff review, not a confident estimate | 3 |
| 11 | Uses LIMS price for mapped row; internal/external per user choice | 6 |
| 12 | Report includes inputs, pools, depth, options, warnings, disclaimer | 8 |

Plus the CLAUDE.md regression fixture (three-sample GEX+ATAC), required by T-5.

## Build steps (each is TDD; a step is DONE only when its tests are green)

**Step 0 — Clean slate & scaffolding**
- Remove old `src/` and `tests/`; keep `data/`. Fix broken `.venv` (`rm -rf .venv && uv sync`).
- Update `pyproject.toml` (package name, deps). Create empty package + test tree.
- ✅ Gate: `uv run pytest -q` runs green (0 tests); `uv run python -c "import genomics_cost_estimator"` works.

**Step 1 — config + models**
- `config.py` (paths, thresholds, env vars) and all Pydantic models with field validators.
- ✅ Gate: model unit tests (positive-int constraints, required fields, defaults) pass.

**Step 2 — data files + IO loaders + startup table validation**
- Curate `data/*.csv` (incl. new `services.csv`); typed loaders; `validate_required_columns`.
- ✅ Gate: loaders parse every table into models; a missing required column raises a clear admin error.

**Step 3 — validation (user inputs + rules tables + staff-review)**
- `validate_project_inputs`, `validate_rules_tables`, `run_all_validations`; blocking vs staff_review vs warning.
- ✅ Gate: negative/zero/non-numeric inputs block; **unknown assay → staff review** (AT #10); unknown compatibility → staff-review pool.

**Step 4 — pooling**
- `expand_samples_to_libraries`, `assign_pools` (explicit compatibility table, never name-inferred), `calculate_pool_fractions`.
- ✅ Gate: **AT #1** (separate GEX/ATAC pools), **AT #2** (21.7/34.8/43.5%), **AT #9** (ATAC separation).

**Step 5 — compute (reads + delivered depth)**
- `calculate_required_reads` (+ weighted), `calculate_pool_requested_reads`, coverage factor + delivered depth.
- ✅ Gate: **AT #3** (690M), **AT #4** (per-sample isolation), **AT #5** (depth recompute).

**Step 6 — pricing**
- `resolve_price` (effective-date precedence, internal/external), `calculate_shared_lane_price` (round up to 50M; first + additional), priority-fee line item.
- ✅ Gate: **AT #6** (690M→700M, $185 + 13×$100 = $1,485 internal), **AT #11** (LIMS price + category), missing price → staff review.

**Step 7 — options (filter + label + rank)**
- Filter by read cycles / index structure / interpretable capacity; label recommended/borderline/too_shallow/over_sequences/staff_review; rank.
- ✅ Gate: **AT #7** (400M→below target), **AT #8** (1.1B→over target), cycle/compat filtering.

**Step 8 — report/export**
- `render_copyable_summary` (plain text), `export_results_to_excel` (InputSummary/PoolSummary/DepthCalculations/SequencingOptions/Warnings/ValidationLog), `render_pdf_report` (WeasyPrint; skips on Windows w/o GTK3).
- ✅ Gate: **AT #12** (report has all sections + disclaimer); xlsx has all sheets.

**Step 9 — service registry + router**
- `services.py` reads `services.csv`; maps names→flows; 10x→flow, others→`unconfigured`.
- ✅ Gate: registry lists the 9 services in order; non-10x → not-configured; 10x → enters flow.

**Step 10 — FastAPI web (Michigan-styled wizard)**
- `base.html` pill-progress layout; Step-1 `services.html` (service + platform, Michigan Screen 1); 10x wizard: disclaimer → project context → assay/library setup → pooling review → depth selection → sequencing options → scenario comparison → report/export. HTMX dynamic panels; backward navigation depth↔options. Line-item estimate table styled like Michigan Screen 3.
- ✅ Gate: integration test drives inputs→report end-to-end; disclaimer gate; pricing-category required; **AT #5** via UI (change depth, options update without re-entry).

**Step 11 — export wiring + copy-to-clipboard**
- Download routes for xlsx/PDF; copyable text block; timestamped filenames.
- ✅ Gate: downloads return correct content-types; filename includes project slug + timestamp.

**Step 12 — Docker + docs + full pass**
- `docker/Dockerfile` (python:3.12-slim + GTK3 for WeasyPrint + `uv sync`); compose; refreshed `README.md` + `HANDOFF.md`.
- ✅ Gate: full `uv run pytest` green (PDF tests skip on Windows / pass in Docker); container builds and serves; all 12 acceptance tests pass.

## Open items surfaced as TODOs (not silently decided; per CLAUDE.md)

- Exact facility-approved **disclaimer** text (placeholder used, flagged).
- Which LIMS rows are **user-visible vs staff-only** (`display_flag` review).
- **Default reads/cell** (min/typical/deep) per assay/library type — confirm with facility.
- `sequencing_options.csv` **read-capacity** estimates need validation vs delivered-run data.
- Which **non-Illumina platforms** are valid per 10x library type.
- Auth / external release / admin-update workflow — deferred to v2.

## Working agreement

- One step at a time. I implement a step, run its tests, and report results before starting the next.
- I do **not** advance past a step until its acceptance tests are green.
- Prices, 10x rules, capacities, and disclaimer live in data files — never hard-coded in calc code.
