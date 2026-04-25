"""Local Modal entrypoint that verifies dock_worker.worker against EGFR + Gefitinib.

Invoke from the repo root with::

    modal run dock_worker/test_local.py

The script runs *locally* (its body executes on your laptop), but ``dock_batch.remote``
dispatches the actual GPU work to Modal. On a warm container the run typically
completes in 2–4 min; on a cold container expect 8–15 min for the first DiffDock-L
weight download.

Assertion thresholds mirror what we expect from a known type-I EGFR inhibitor:

* ``len(top_poses) >= 5``                             — DiffDock asked for ≥10, GNINA reranked
* ``best.gnina_cnn_affinity`` between **7.0** and **10.0**  — pKd range for active inhibitors
  (gnina's CNN affinity is reported as positive pKd; ``-7`` to ``-10`` from the spec was
  the kcal/mol convention. We assert on the pKd form gnina actually emits.)
* ``best.diffdock_confidence > -1.5``                 — DiffDock-L confidence is bounded; very
  low values mean low pose plausibility

If the assertions trip, dump the full result to stderr so the caller can inspect
which step misbehaved (DiffDock returned no poses, GNINA failed to score, etc.)
without having to re-run.
"""

from __future__ import annotations

import sys
import urllib.request

from worker import LigandInput, app, dock_batch  # noqa: E402  (imported under modal run)

# EGFR kinase + erlotinib co-crystal — same one we used in the chem package smoke test.
EGFR_PDB_ID = "1M17"
# Gefitinib (CHEMBL939), well-characterised type-I EGFR inhibitor.
GEFITINIB_SMILES = "COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1"

CNN_AFFINITY_LO = 7.0
CNN_AFFINITY_HI = 10.0
MIN_POSES = 5
DIFFDOCK_CONFIDENCE_FLOOR = -1.5


def _fetch_pdb(pdb_id: str) -> bytes:
    url = f"https://files.rcsb.org/download/{pdb_id}.pdb"
    return urllib.request.urlopen(url, timeout=60).read()


@app.local_entrypoint()
def main(
    pdb_id: str = EGFR_PDB_ID,
    smiles: str = GEFITINIB_SMILES,
    num_poses: int = 20,
) -> None:
    print(f"=== fetching receptor PDB {pdb_id} ===")
    pdb_bytes = _fetch_pdb(pdb_id)
    print(f"  {len(pdb_bytes)} bytes")

    print("=== dispatching dock_batch.remote (GPU work happens on Modal) ===")
    results = dock_batch.remote(
        pdb_bytes,
        [LigandInput(id="gefitinib", smiles=smiles)],
        num_poses_per_ligand=num_poses,
        rescore=True,
        top_k=5,
    )

    if len(results) != 1:
        sys.exit(f"FAIL: expected 1 ligand result, got {len(results)}")

    result = results[0]
    if result.error:
        sys.exit(f"FAIL: ligand pipeline reported error: {result.error}")

    print(
        f"=== {result.ligand_id}: "
        f"diffdock={result.diffdock_seconds:.1f}s gnina={result.gnina_seconds:.1f}s "
        f"poses_returned={len(result.poses)} ==="
    )
    for p in result.poses:
        print(
            f"  rank={p.rank}  diffdock_conf={p.diffdock_confidence}  "
            f"cnn_affinity={p.gnina_cnn_affinity}  cnn_score={p.gnina_cnn_score}"
        )

    failures: list[str] = []
    if len(result.poses) < MIN_POSES:
        failures.append(
            f"got {len(result.poses)} poses, want >= {MIN_POSES}"
        )

    best = result.poses[0]
    if best.gnina_cnn_affinity is None:
        failures.append("best pose missing gnina_cnn_affinity")
    elif not (CNN_AFFINITY_LO <= best.gnina_cnn_affinity <= CNN_AFFINITY_HI):
        failures.append(
            f"best gnina_cnn_affinity={best.gnina_cnn_affinity:.2f} "
            f"outside [{CNN_AFFINITY_LO}, {CNN_AFFINITY_HI}] for known inhibitor"
        )

    if best.diffdock_confidence is None:
        failures.append("best pose missing diffdock_confidence")
    elif best.diffdock_confidence < DIFFDOCK_CONFIDENCE_FLOOR:
        failures.append(
            f"best diffdock_confidence={best.diffdock_confidence:.2f} "
            f"below floor {DIFFDOCK_CONFIDENCE_FLOOR}"
        )

    if failures:
        print("=== ASSERTION FAILURES ===", file=sys.stderr)
        for msg in failures:
            print("  - " + msg, file=sys.stderr)
        sys.exit(1)

    print("=== all assertions passed ===")
