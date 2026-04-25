# dock_worker

Modal GPU worker for dockbench. Runs DiffDock-L pose generation followed by GNINA
CNN rescoring on an A10G, fanning out one container per ligand via `Function.map`.

## Files

| File              | Role                                                                 |
|-------------------|----------------------------------------------------------------------|
| `worker.py`       | Modal `App`, `Image`, `Volume`, `dock_single`, `dock_batch`, `smoke` |
| `test_local.py`   | `modal run` entrypoint with EGFR + Gefitinib end-to-end assertions   |
| `README.md`       | (this file) deploy + verify recipe                                   |

> The directory is named `dock_worker/`, **not** `modal/`, on purpose. A folder
> named `modal/` at the project root becomes a PEP 420 namespace package that
> shadows the real Modal SDK at `import modal` — you'd get an empty namespace
> instead of `modal.App`. Renaming kills that class of bug permanently.

## One-time setup

```bash
# 1. Install the Modal CLI in a tools-only venv (do NOT add it to the workspace
#    deps — it's a deploy tool, not a runtime dep of the chem/clients packages).
pipx install modal           # or: uv tool install modal

# 2. Authenticate. Opens a browser; pastes a token into ~/.modal.toml.
modal token new

# 3. Confirm.
modal profile current
```

## Deploy

```bash
modal deploy dock_worker/worker.py
```

First deploy builds the image (~3–6 min). The build pulls the
`nvidia/cuda:12.1.1-cudnn8-devel-ubuntu22.04` base, installs PyTorch 2.3.1 +
torch-geometric wheels for cu121, clones DiffDock at the pinned `v1.1.2` tag,
downloads the GNINA `v1.3` static binary, and creates the persistent Modal
Volume `dockbench-diffdock-cache` (mounted at `/cache`) where DiffDock's score
and confidence model checkpoints live across runs.

Subsequent deploys reuse the image layer cache and skip the volume creation.

## Verify

```bash
modal run dock_worker/test_local.py
```

This runs locally on your machine but calls `dock_batch.remote(...)` to dispatch
the actual GPU work to Modal. The test fetches PDB **1M17** (EGFR kinase + a
co-crystal ligand) and docks **Gefitinib** (CHEMBL939, a known type-I EGFR
inhibitor) against it.

### Expected output shape

```
=== fetching receptor PDB 1M17 ===
  252720 bytes
=== dispatching dock_batch.remote (GPU work happens on Modal) ===
=== gefitinib: diffdock=120.4s gnina=18.2s poses_returned=5 ===
  rank=1  diffdock_conf=0.42  cnn_affinity=8.31  cnn_score=0.81
  rank=2  diffdock_conf=0.38  cnn_affinity=8.05  cnn_score=0.76
  rank=3  diffdock_conf=0.21  cnn_affinity=7.84  cnn_score=0.71
  rank=4  diffdock_conf=0.15  cnn_affinity=7.62  cnn_score=0.68
  rank=5  diffdock_conf=0.05  cnn_affinity=7.41  cnn_score=0.65
=== all assertions passed ===
```

### Hard assertions enforced by `test_local.py`

| Assertion                                       | Threshold        | Why                                                                 |
|-------------------------------------------------|------------------|---------------------------------------------------------------------|
| `len(top_poses) >= 5`                           | 5                | DiffDock asked for ≥10, GNINA top-5 is the V1 contract              |
| `best.gnina_cnn_affinity` in `[7.0, 10.0]`      | 7.0 ≤ aff ≤ 10.0 | gnina reports CNN affinity as **positive pKd** for active inhibitors |
| `best.diffdock_confidence` ≥ −1.5               | −1.5             | DiffDock-L confidence floor — below this the pose is unreliable     |

> The original spec said "CNN affinity < −7" using the kcal/mol convention.
> gnina actually emits CNN affinity as positive pKd (`-log10(Kd)`), so the
> equivalent threshold is the **range above** for known inhibitors. Same
> physical claim, different sign convention.

### Wall-clock budget

| Phase                              | Cold start         | Warm container |
|------------------------------------|--------------------|----------------|
| Image build (one-time)             | 3–6 min            | n/a            |
| First DiffDock weight download     | +2–3 min           | 0 (cached)     |
| Per-ligand DiffDock-L inference    | 60–150 s           | 60–150 s       |
| Per-pose GNINA `--score_only`      | ~1 s × num_poses   | same           |

Plan for **8–15 min** the first time you run `modal run`; **2–4 min** thereafter.

### Smoke (no assertions)

For a quick sanity ping that just exercises the deploy pipeline against a tiny
ligand:

```bash
modal run dock_worker/worker.py::smoke --uniprot-pdb-id 1M17 --smiles 'Cc1ccccc1'
```

## Status — not deploy-verified in this session

The worker code parses cleanly and the Modal API surface (App/Image/Volume/
Function.map/local_entrypoint) was cross-checked against the current SDK docs
(see `worker.py` header). However:

1. The Modal SDK is **not installed** in this repo's `.venv` (it's a deploy
   tool, not a runtime dep — see "One-time setup" above).
2. No `modal token` has been provisioned in this sandbox.
3. The image build + `dock_batch.remote` call has **not** been executed end to
   end.

**Gate before merging to main / Phase 4:** run the full sequence
`modal deploy dock_worker/worker.py` → `modal run dock_worker/test_local.py`
and confirm GNINA CNN affinity for EGFR + Gefitinib lands in the **7.0 – 10.0
pKd** band (equivalent to the original spec's −7 to −10 kcal/mol on the
opposite sign convention). If not, debug from the printed per-pose table —
DiffDock confidence + GNINA CNN score will tell you whether the failure is
upstream (no decent poses) or downstream (rescore noise).
