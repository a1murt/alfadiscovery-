# dockbench — AI-assisted drug discovery platform (V1)

## What this is
Web platform that takes a protein target (UniProt ID or gene name), runs it through a full SBDD pipeline, and shows ranked candidate compounds with 3D poses. Pipeline mirrors Insilico Medicine's public workflow (PandaOmics → AlphaFold → Chemistry42) using open-source equivalents.

## Pipeline (end-to-end)
1. **Target resolution** — UniProt (metadata, sequence, domains, disease)
2. **Structure** — prefer RCSB PDB co-crystal with bound ligand; fallback apo PDB; last resort AlphaFold DB
3. **Known actives** — ChEMBL bioactivities filtered by IC50/Ki/Kd, deduplicated by canonical SMILES
4. **Drug-likeness filtering** — Lipinski Ro5, QED > 0.4, PAINS filter, SA score < 6
5. **Ligand prep** — RDKit ETKDGv3 conformer → MMFF94s minimization → protonation at pH 7.4 (dimorphite-DL) → Meeko PDBQT
6. **Receptor prep** — Reduce for H-addition → remove water/cofactors/ions → Meeko PDBQT (for Vina rescoring)
7. **Docking** — DiffDock-L on Modal (A10G GPU), 20 poses per ligand, blind docking
8. **Rescoring** — GNINA CNN rescoring on same GPU worker, reranks poses by predicted affinity
9. **Results** — ranked table + Mol* 3D viewer + export (CSV/SDF/PDB/PDF)

## Tech stack
- **Frontend**: Next.js 15 (App Router) + TypeScript + Tailwind v4 + shadcn/ui + Mol* viewer (`molstar` npm package)
- **API**: FastAPI (Python 3.12) + Pydantic v2 + SQLAlchemy 2.0 + Alembic
- **Queue**: Arq (Redis-backed, simpler than Celery for FastAPI)
- **DB**: PostgreSQL 16 (Neon or Supabase in prod, local via docker-compose in dev)
- **Cache**: Redis 7
- **GPU compute**: Modal (A10G for DiffDock-L + GNINA)
- **Storage**: S3-compatible (Cloudflare R2 in prod, MinIO in dev)
- **Deploy**: Frontend on Vercel, API+workers on Fly.io or Railway, DB on Neon, Modal for GPU

## Monorepo layout
```
dockbench/
├── apps/
│   ├── web/              # Next.js 15 frontend
│   └── api/              # FastAPI backend
├── packages/
│   ├── chem/             # shared chem utilities (prep, filters, parsing)
│   └── clients/          # external API clients (UniProt, PDB, ChEMBL, AlphaFold)
├── dock_worker/          # Modal GPU worker (DiffDock-L + GNINA) — named `dock_worker` not `modal` to avoid shadowing the Modal SDK at import time
├── docker-compose.yml    # Postgres + Redis + MinIO for local dev
├── .env.example
└── CLAUDE.md
```

## External APIs (canonical URLs, verify before use)
- **UniProt REST**: `https://rest.uniprot.org/uniprotkb/` — docs at `https://www.uniprot.org/help/api`
- **RCSB PDB Data API**: `https://data.rcsb.org/` — GraphQL + REST, structures at `https://files.rcsb.org/download/{PDB_ID}.pdb`
- **RCSB Search API**: `https://search.rcsb.org/rcsbsearch/v2/query` — use to find structures by UniProt accession
- **ChEMBL REST**: `https://www.ebi.ac.uk/chembl/api/data/` — activities, targets, molecules
- **AlphaFold DB**: `https://alphafold.ebi.ac.uk/api/prediction/{UNIPROT_ACC}` — JSON with PDB/CIF URLs
- **PubChem PUG-REST**: `https://pubchem.ncbi.nlm.nih.gov/rest/pug/` — fallback for SMILES/metadata

**Never invent endpoint paths.** If unsure, fetch the API's OpenAPI spec or docs page first and verify the exact route.

## Key libraries
- **RDKit** (`rdkit-pypi`): SMILES parsing, conformer gen, descriptors, filters
- **Meeko**: ligand/receptor prep for Vina/GNINA (PDBQT)
- **OpenBabel** (`openbabel-wheel`): format conversions, protonation
- **Biopython**: PDB parsing, sequence work
- **dimorphite-DL**: pH-aware protonation states
- **prody**: optional, for structure analysis

## Database schema (key tables)
- `targets` — uniprot_accession (PK), gene_name, organism, protein_name, metadata_json
- `structures` — pdb_id, uniprot_accession, resolution, has_ligand, ligand_ids[], source ('rcsb'|'alphafold')
- `screens` — id, uniprot_accession, status, created_at, config_json, selected_structure_id
- `compounds` — chembl_id (PK), canonical_smiles, mw, qed, lipinski_pass, pains_flags, sa_score
- `screen_compounds` — screen_id, compound_id, known_ic50_nm, known_source
- `poses` — id, screen_id, compound_id, rank, diffdock_confidence, gnina_affinity, pose_sdf (S3 ref)
- `cache` — hash (canonical_smiles + pdb_id), result_ref, created_at — dedup repeat docking

## Caching rules
- Cache key = `sha256(canonical_smiles || pdb_id || pipeline_version)`
- Check cache BEFORE dispatching to Modal — saves 95% of compute after first week
- TTL: infinite for deterministic pipeline; invalidate on pipeline_version bump

## Environment variables (.env.example)
```
DATABASE_URL=postgresql+asyncpg://...
REDIS_URL=redis://localhost:6379
S3_ENDPOINT=http://localhost:9000
S3_ACCESS_KEY=...
S3_SECRET_KEY=...
S3_BUCKET=dockbench
MODAL_TOKEN_ID=...
MODAL_TOKEN_SECRET=...
CHEMBL_API_BASE=https://www.ebi.ac.uk/chembl/api/data
UNIPROT_API_BASE=https://rest.uniprot.org
PDB_API_BASE=https://data.rcsb.org
ALPHAFOLD_API_BASE=https://alphafold.ebi.ac.uk/api
```

## Commands
- Install: `uv sync` (api), `pnpm install` (web)
- Dev: `docker-compose up -d && uv run uvicorn app.main:app --reload` + `pnpm --filter web dev`
- Test: `uv run pytest` + `pnpm --filter web test`
- Deploy Modal worker: `modal deploy dock_worker/worker.py`
- Test Modal worker locally: `modal run dock_worker/test_local.py`
- Migrations: `uv run alembic upgrade head`

## Non-negotiable conventions
- **Python**: type hints everywhere, Pydantic v2 models for all API I/O, async SQLAlchemy
- **TypeScript**: strict mode, no `any`, zod for runtime validation of API responses
- **Error handling**: never silently swallow — structured errors with context (which API failed, which compound/target)
- **Logging**: structlog (Python) / pino (JS), JSON logs in prod
- **Tests**: pytest for API logic, especially chem prep functions (deterministic, easy to test)
- **Secrets**: never hardcode, always via env
- **API responses**: always include `request_id` for tracing

## Pitfalls to avoid (learned from prior scoping)
- DO NOT assume AutoDock Vina has an HTTP API — it's a local binary
- DO NOT use 3Dmol.js for the viewer — use Mol* (molstar) for render quality
- DO NOT run DiffDock synchronously in the API request — always queue via Arq → Modal
- DO NOT skip receptor prep (Reduce + waters) — garbage in, garbage out
- DO NOT rely on DiffDock's own confidence for ranking — use GNINA rescoring
- DO NOT hardcode EGFR anywhere — V1 must work for any valid UniProt accession
- DO NOT fetch a PDB file and assume it has a ligand binding site — check for co-crystal ligands via RCSB metadata first
- DO NOT invent ChEMBL/UniProt/PDB endpoint schemas — fetch real responses and parse

## Definition of done for V1
- User enters "EGFR" or "P00533" or any UniProt accession → sees progress → lands on results page with ≥20 ranked compounds, Mol* viewer with top-5 poses, exportable artifacts
- Works end-to-end for at least 5 diverse targets (kinase, GPCR, enzyme, nuclear receptor, protease)
- p95 time-to-first-result under 10 min (with cold cache), under 30 sec (with warm cache)
- All API responses under 500ms except screen dispatch (which is async)
