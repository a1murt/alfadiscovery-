# dockbench

AI-assisted drug discovery platform. Takes a protein target (UniProt ID or gene name) and runs a full structure-based drug design pipeline, returning ranked candidate compounds with 3D poses.

See [`CLAUDE.md`](./CLAUDE.md) for the full spec.

## Prerequisites

- Node.js 20+ and pnpm 9+
- Python 3.12+ and uv 0.4+
- Docker + Docker Compose
- GNU Make (on Windows: via Git Bash, WSL, or `choco install make`)

## Setup

```bash
cp .env.example .env
make install
```

`make install` runs `uv sync` (Python workspace: api + chem + clients) and `pnpm install` (Node workspace: web).

## Run locally

```bash
make dev
```

Starts Postgres, Redis, MinIO via docker-compose, then launches:

- API at <http://localhost:8000> (health check: `/health`)
- Web at <http://localhost:3000>

Run them separately if you prefer: `make dev-api` / `make dev-web`.

## Other targets

| Target | What it does |
| --- | --- |
| `make test` | `uv run pytest` + `pnpm --filter web test` |
| `make lint` | `uvx ruff check .` + `pnpm --filter web lint` |
| `make migrate` | `alembic upgrade head` inside `apps/api` |
| `make down` | Stop docker-compose services |

## Layout

```
apps/web       Next.js 15 + Tailwind v4 + shadcn/ui
apps/api       FastAPI + SQLAlchemy 2.0 + Arq
packages/chem  Shared chemistry utilities (RDKit, Meeko, dimorphite-DL)
packages/clients  External API clients (UniProt, PDB, ChEMBL, AlphaFold)
dock_worker/   Modal GPU worker (DiffDock-L + GNINA)
```
