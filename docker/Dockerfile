# ── Base image ─────────────────────────────────────────────────────────────
FROM python:3.12-slim

# ── System dependencies for WeasyPrint (GTK3 / Pango / Cairo) ─────────────
# WeasyPrint requires these shared libraries to convert HTML to PDF.
# On Windows/Mac dev machines, WeasyPrint PDF tests are skipped;
# inside this container they will pass.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libcairo2 \
        libpango-1.0-0 \
        libpangoft2-1.0-0 \
        libpangocairo-1.0-0 \
        libgdk-pixbuf-2.0-0 \
        libglib2.0-0 \
        libffi8 \
        shared-mime-info \
        fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

# ── Install uv ─────────────────────────────────────────────────────────────
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# ── Copy dependency manifest first (layer-cache optimisation) ──────────────
COPY pyproject.toml uv.lock README.md ./

# ── Copy source and data ───────────────────────────────────────────────────
COPY src/ ./src/
COPY data/ ./data/

# ── Install Python dependencies (no dev/test extras, no editable install) ──
# UV_SYSTEM_PYTHON=1  → use the system Python from the base image
# UV_COMPILE_BYTECODE=1 → pre-compile .pyc files for faster startup
# UV_LINK_MODE=copy   → copy files instead of hardlinks (safe on all FSes)
ENV UV_SYSTEM_PYTHON=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

RUN uv sync --frozen --no-dev

# ── Runtime configuration ──────────────────────────────────────────────────
EXPOSE 7863

# DATA_DIR can be overridden at runtime to mount external config files.
ENV DATA_DIR=/app/data \
    HOST=0.0.0.0 \
    PORT=7863

CMD ["uv", "run", "python", "-m", "genomics_cost_estimator.web"]
