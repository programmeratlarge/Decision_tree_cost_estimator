# Genomics Cost Estimator (10x Sequencing Decision Tree)

A FastAPI web app for the **Cornell Genomics Facility** that helps graduate students, PIs,
and core staff plan 10x Genomics single-cell experiments. Enter samples, library types,
target cell counts, and desired reads per cell, then explore compatible pooling and
sequencing options with transparent depth and cost estimates — and export a PI-ready report.

The tool is **data-driven** (prices, rules, and capacities live in `data/*.csv`, never in
code) and deliberately does **not** make a single automatic recommendation or replace
core-facility staff review.

## Status

Multi-service estimator. The first page lists Cornell Genomics/TREx services from a
registry (`data/services.csv`); the **10x single-cell flow is the only live flow**. The
other facility services are selectable but route to a "not yet configured — contact staff"
page. Adding a future flow is a data + rules change, not new code.

## Quickstart (local)

This project uses [`uv`](https://docs.astral.sh/uv/) exclusively.

```bash
uv sync                                        # create .venv and install deps
uv run python -m genomics_cost_estimator.web   # serve on http://127.0.0.1:7863
```

Open http://127.0.0.1:7863 and follow the wizard: disclaimer → service → project →
samples → pooling → depth → options → report.

On Windows, `scripts/start-app.ps1` and `scripts/stop-app.ps1` launch and stop the
server in the background on port 7863.

> On a fresh machine, delete a stale `.venv` first (`rm -rf .venv && uv sync`); the venv
> bakes in absolute paths and does not transfer. The "failed to hardlink" warning on Box
> drives is harmless.

## Run the tests

```bash
uv run pytest -q
```

Expected: **147 passed, 1 skipped**. The skipped test is the WeasyPrint PDF renderer, which
needs GTK3 (absent on Windows dev boxes, present in Docker).

## Docker

The container installs GTK3 so PDF export works.

```bash
docker build -f docker/Dockerfile -t genomics-cost-estimator .
docker run -p 7863:7863 genomics-cost-estimator
# or:
docker compose -f docker/docker-compose.yml up --build
```

Then open http://localhost:7863. The container sets `HOST=0.0.0.0` so the published port is
reachable. Mount external data with `-e DATA_DIR=/data -v /path/to/data:/data:ro`.

## Configuration

All settings are optional environment variables (see `src/genomics_cost_estimator/config.py`):

| Variable | Default | Purpose |
|----------|---------|---------|
| `DATA_DIR` | `<repo>/data` | Location of the CSV/markdown config files |
| `HOST` / `PORT` | `127.0.0.1` / `7863` | Uvicorn bind address (Docker overrides HOST) |
| `SHARED_LANE_INCREMENT` | `50000000` | Read pairs per shared-lane increment |
| `OVER_SEQUENCES_MIN` | `1.5` | Coverage factor at/above which an option over-sequences |
| `BORDERLINE_MIN` | `0.9` | Coverage factor floor for "borderline" vs "too shallow" |

## Disclaimer

Estimates are for planning only. They are not a formal quote and do not replace review by
Cornell Genomics Facility staff. The disclaimer text (`data/disclaimer.md`) is a placeholder
pending facility approval.

See `PLAN.md` for the implementation plan/progress and `HANDOFF.md` for a maintainer guide.
