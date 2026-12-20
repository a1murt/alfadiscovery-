# --------------------------------------------------------------------------
# dockbench API + Arq worker image.
#
# A single image powers two Fly.io processes: ``api`` (uvicorn) and
# ``worker`` (arq). They share the same Python deps so we keep one Dockerfile.
#
# Heavy chem deps (rdkit, openbabel, reportlab → cairo) are linux-only via apt
# rather than relying on wheels that don't exist for Alpine.
# --------------------------------------------------------------------------
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    UV_LINK_MODE=copy

# System deps:
#   * libxrender / libxext / libgomp — RDKit drawing
#   * libpango / libcairo / libgdk-pixbuf — ReportLab PNG embedding via Pillow
#   * curl — Modal CLI relies on it for streaming logs in some paths
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
        libxrender1 \
        libxext6 \
        libgomp1 \
        libpango-1.0-0 \
        libcairo2 \
        libjpeg62-turbo \
        libfreetype6 \
        libffi8 \
    && rm -rf /var/lib/apt/lists/*

# Install uv (matches what we use locally — keeps lockfile semantics).
# Using the install script rather than COPY --from=ghcr.io because some hosts
# block GHCR.
ADD https://astral.sh/uv/install.sh /tmp/uv-install.sh
RUN sh /tmp/uv-install.sh && \
    mv /root/.local/bin/uv /usr/local/bin/uv && \
    rm /tmp/uv-install.sh

WORKDIR /app

# Workspace layout: copy only the manifest files first so the dependency layer
# is cached when only source changes.
COPY pyproject.toml uv.lock /app/
COPY apps/api/pyproject.toml /app/apps/api/pyproject.toml
COPY packages/chem/pyproject.toml /app/packages/chem/pyproject.toml
COPY packages/clients/pyproject.toml /app/packages/clients/pyproject.toml

# Now copy the actual sources.
COPY apps/api /app/apps/api
COPY packages /app/packages

# The demo fixtures (plant dossiers, target sequences, QbD design matrices)
# are part of the code contract rather than user data: ``load_bundle`` fails
# fast when a stored molecular formula disagrees with its SMILES, so the
# files have to travel with the image that validates them. Both config.py
# and services/demo/fixtures.py resolve REPO_ROOT to /app, so the demo
# looks for them at /app/data/demo.
COPY data /app/data

# Sync the api project; we only ship its deps, not web/dock_worker.
RUN uv sync --package api --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"
WORKDIR /app/apps/api

# Default command runs the API. fly.toml overrides for the worker process.
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
