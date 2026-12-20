# ALFA DISCOVERY v1 — demo runbook

Everything needed to stand the expert demo up, and the short list of things it
deliberately does not do.

---

## 1. Environment variables

> These could not be added to `.env.example` from this session — that file is
> blocked by the workspace's permission settings. **Copy the block below into
> `.env.example` and into your own `.env`.**

```dotenv
# Which structural-prediction backend answers Tab 3.
#   nim_cloud     - NVIDIA-hosted Boltz-2 (default; leaves the A10 free)
#   local_boltz2  - a local Boltz-2 install; see the VRAM note below
STRUCTURAL_PROVIDER=nim_cloud

# NVIDIA NGC key for the hosted Boltz-2 endpoint. Free tier; not for
# commercial or production workloads.
#
# SERVER-SIDE ONLY. It must never appear in frontend code, a Docker image, a
# log line, or Git. It is read once into Settings with repr=False so it cannot
# be printed by accident, and no API response or MCP tool result contains it
# (apps/api/tests/test_demo_mcp.py asserts this).
NGC_API_KEY=

# Where the demo fixtures and the precomputed caches live.
# Defaults to <repo>/data/demo.
DEMO_DATA_DIR=

# Whether the "Re-Run Live Inference" button and the MCP tool's force_live
# argument are honoured. OFF by default, and it should stay off during a
# demo: live inference is the one operation here that spends the project's
# free NIM quota and writes to disk, and this build has no login, so
# whoever can reach the port could otherwise drain the quota the demo runs
# on. Turn it on deliberately, for the run where you intend to show the
# live path, and turn it back off.
DEMO_ALLOW_LIVE_INFERENCE=false
```

**The security posture, in one paragraph.** The demo is read-only and
unauthenticated by design — that is the v1 scope, and it is safe for every
endpoint except one. `force_live` is the exception: it costs quota and writes a
cache entry. It is therefore gated twice. First, `DEMO_ALLOW_LIVE_INFERENCE`
defaults to false, so the REST route answers 403 and the MCP tool raises before
either resolves a provider. Second, in `docker-compose.demo.yml` the API and the
MCP server publish on `127.0.0.1` only; just the web UI is on the network. If
you deploy this anywhere beyond a demo laptop, put the UI behind a reverse proxy
that authenticates, because nothing in this build does.

**The VRAM note.** `local_boltz2` loads a model that wants roughly 16 GB on its
own. The A10 has 24 GB. Run it only on a machine where nothing else holds the
card, and never alongside a precompute pass. `nim_cloud` is the default for
exactly this reason.

---

## 2. First run, in order

```bash
# 1. Real target sequences from UniProt (writes data/demo/sequences/*.fasta).
#    Verifies every annotated pocket residue against the real chain - if the
#    fixture claims EGFR T790 and the chain has something else there, it says so.
python apps/api/scripts/seed_demo.py

# 2. The QbD design matrices (4 families x 60 runs).
python apps/api/scripts/generate_qbd_dataset.py

# 3. Optional: prove the optimiser beats its own ground truth.
python apps/api/scripts/validate_qbd_loop.py

# 4. Optional: ADMET-AI predictions + the 10 flagship Boltz-2 pairs.
#    Needs admet-ai installed for the first half and NGC_API_KEY for the second.
#    Skipping it is safe: the demo then reports endpoints as "not computed".
python apps/api/scripts/precompute_demo.py
```

Steps 1 and 2 are required. 3 and 4 are not — and the demo is built to say so
on screen rather than to fake the missing numbers.

---

## 3. Running it

Locally:

```bash
uvicorn app.main:app --app-dir apps/api --port 8000   # API
pnpm --filter web dev                                  # UI on :3000, /discovery
python -m app.mcp --transport http --port 8765         # agentic surface
```

In containers:

```bash
docker compose -f docker-compose.demo.yml up demo-api demo-web demo-mcp
docker compose -f docker-compose.demo.yml --profile precompute run --rm precompute
```

The demo lives at **`/discovery`** (`/demo` redirects there) and calls
`/v1/discovery/*`, the same router as `/v1/demo/*`. It is read-only: there is no
upload route in `apps/api/app/api/v1/demo.py` and no write path to add one by
accident.

The site itself never uses the word "demo" - not in either language, the page
title, the address or the texts the API sends. It says what the data is instead:
preloaded, synthetic, not computed. `TestPublicWording` holds the API to that.

---

## 4. What the screens promise, and what they actually do

The organising rule of this build is that **every response says where its
numbers came from**. `data_source`, `backend`, `pending_precompute` and a list
of human-readable notes ride on every payload and are rendered, unabridged, in
the provenance strip at the foot of each tab.

| Claim on screen | What is behind it |
|---|---|
| Dereplication verdicts | Exact monoisotopic mass + adduct m/z against a 14-molecule curated reference subset, 5 ppm. Not a MassCube/DreaMS run. |
| "Proposed structure" badge | A structural *hypothesis* from a mass shift. The compound has not been isolated. Peaks with no defensible structure carry a formula only, and cannot be sent to the safety gate or co-folded. |
| PAINS / Brenk / NIH alerts | Real RDKit `FilterCatalog` matches. Each is labelled **interference** (blocks) or **mechanism** (warns) — artemisinin trips `BRENK:peroxide` and a naive filter would reject an approved drug. |
| ADMET endpoint values | ADMET-AI, read from the precomputed cache. Without the cache they render as "not computed", never as 0. |
| Out-of-distribution badge | Max Tanimoto similarity to the reference subset. Labelled a proxy, because it is one. |
| ipTM / pTM / affinity | Boltz-2, cached or live. An absent pair renders an explicit empty state, never a fabricated pose. |
| `affinity_pred_value` | **Not converted to IC50.** NVIDIA does not document its log base or unit; only `affinity_pic50` is converted. |
| QbD proposals | A ridge-regularised quadratic surrogate with RBF features in ethanol fraction, fitted per family, inside a per-axis trust region. Not TabPFN, not BoTorch qNEHVI. |
| Purity criterion | A **hard specification** on the lower confidence bound. When no condition can reach it the screen says "criterion unreachable" and shows the best achievable value. It does not blend purity into a weighted sum to manufacture a winner. |
| Thermal ceiling | Read from the family's own matrix (70 °C Euphorbiaceae … 85 °C Apiaceae), not a UI default. |

---

## 5. Known gaps, and the one open decision

**For the biology lead — a storyline conflict that needs your call.** The
playbook's Artemisia narrative ends with the novel peak *passing* the ADMET
gate. It does not. `ART-P07` carries an α-methylene-γ-lactone, so the gate
returns **caution** with three mechanism-based alerts. That is correct
chemistry: it is the same warhead that makes parthenolide and artemisinin work.
Two honest ways forward — **(a)** accept *caution* as the golden hit's success
state and tell that story (a covalent lead is a real lead, with selectivity
questions), or **(b)** choose a non-covalent golden hit. I did not quietly
weaken the filter to make the script come out right.

**Gaps against the playbook, stated plainly:**

- **Charts are hand-built SVG, not Plotly.js.** The mandated mark, interaction
  and accessibility specs — 4 px rounded data-ends squared at the baseline,
  2 px surface rings on overlapping marks, ≥24 px hit targets, nearest-point
  hover — are not expressible through a plotting library's option object. The
  plots carry 9–65 marks, so a 1 MB dependency bought nothing.
- **Container split follows the real dependency boundary, not the three named
  services.** Reasoning is at the top of `docker-compose.demo.yml`.
- **Backend prose stays English while the UI is bilingual.** Verdict reasons and
  provenance notes come from the services, which have no locale parameter. UI
  chrome is RU/EN. Localising the scientific prose means threading a locale
  through the service layer — a deliberate v1 boundary, not an oversight.
- **No Redis or Celery in the demo path.** The architecture diagram shows both
  in the orchestration layer. Nothing here needs them: the only slow operation
  is the live Boltz-2 call, and the route `await`s it on FastAPI's event loop
  rather than blocking a worker, so a job queue would add a polling protocol and
  a worker container to manage one HTTP request. The moment a step becomes
  genuinely long-running — a local Boltz-2 pass, or a batch over a whole
  dossier — that is when the queue earns its place.
- **MassCube / DreaMS / FIORA are not wired in.** Dereplication is exact-mass
  matching against a curated subset.
- **TabPFN v2 and BoTorch qNEHVI are not wired in.** See the table above.

**Commit the precomputed cache.** Once `precompute_demo.py` has run with a
working `NGC_API_KEY`, commit what it wrote to `data/demo/precomputed/`. That
cache is the demo's safety net: with it on disk the four storylines run with no
network at all, which is the whole point of cache-first. A few megabytes of
mmCIF is a cheap price for a demo that cannot fail on someone else's uptime.

---

## 6. The things that must not regress

1. `NGC_API_KEY` never leaves the backend. There is a test that asserts no MCP
   tool result contains it; keep it passing.
2. No upload route, no login, no RBAC — v1 scope.
3. A molecule with no defensible structure never gets one invented for it.
4. An uncomputed number renders as "not computed", never as `0`.
5. Boltz-2 payload guardrails are enforced *before* any call: ≤128 heavy atoms,
   one affinity ligand per call, ≤600 residues. `load_bundle()` fails at startup
   if a fixture target construct exceeds the residue limit.
