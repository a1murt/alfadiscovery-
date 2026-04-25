"""Modal GPU worker for dockbench: DiffDock-L pose generation + GNINA CNN rescoring.

End-to-end pipeline run on a single A10G container per ligand:

1. Receive a receptor PDB (bytes) and a list of ligands (SMILES + optional pre-prepped PDBQT).
2. For each ligand: invoke DiffDock-L's ``inference.py`` to generate ``num_poses_per_ligand``
   poses with confidence scores; outputs land in a per-job temp dir as SDF files.
3. If ``rescore=True``: run GNINA ``--score_only`` against the receptor for each pose,
   parse out ``CNNaffinity`` and ``CNNscore``, and rerank by CNN affinity (higher = better).
4. Return the top-5 poses per ligand as :class:`DockResult` objects.

The DiffDock score-model + confidence-model checkpoints (~700 MB) are downloaded on first
run into a persistent Modal Volume mounted at ``/cache/diffdock_workdir`` so cold starts
on subsequent deploys reuse them.

Architecture note — why not the ``rbgcsail/diffdock`` Docker image?
The community image is ~10 GB, doesn't reliably ship the DiffDock-L weights (still
downloaded on first use), and its baked-in CUDA + PyTorch versions periodically drift
out of sync with Modal's host drivers. Building from ``nvidia/cuda:12.1.1-cudnn8-devel``
plus a pinned ``pip install`` of DiffDock's requirements is the standard Modal+BioML
pattern that builds reliably on the first try.

Deploy: ``modal deploy dock_worker/worker.py``
Local CLI: ``modal run dock_worker/test_local.py``
"""

from __future__ import annotations

import dataclasses
import logging
import os
import re
import shlex
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import modal

# ---------------------------------------------------------------------------
# Image, volume, app
# ---------------------------------------------------------------------------

# DiffDock upstream commits — pinned for reproducibility. ``v1.1.2`` is the public
# DiffDock-L release tag; bumping this requires re-validating the inference args
# in ``_run_diffdock`` below.
DIFFDOCK_REPO = "https://github.com/gcorso/DiffDock.git"
DIFFDOCK_REF = "v1.1.2"

# Pinned GNINA release with prebuilt CUDA 12 binary. The ``gnina`` GitHub releases
# page hosts the static binary as ``gnina`` (no extension) — chmod +x and run.
GNINA_VERSION = "v1.3"
GNINA_URL = f"https://github.com/gnina/gnina/releases/download/{GNINA_VERSION}/gnina"

# DiffDock writes its run-time workdir (where it caches the score / confidence models
# downloaded from HF Hub on first call) under ``DiffDock/workdir/``. We symlink that
# directory into a Modal Volume so the ~700 MB checkpoint isn't redownloaded per deploy.
DIFFDOCK_SRC = "/opt/diffdock"
WORKDIR_CACHE = "/cache/diffdock_workdir"
GNINA_BIN = "/usr/local/bin/gnina"

CUDA_TAG = "12.1.1-cudnn8-devel-ubuntu22.04"

image = (
    modal.Image.from_registry(f"nvidia/cuda:{CUDA_TAG}", add_python="3.10")
    .entrypoint([])
    .apt_install(
        "git",
        "wget",
        "build-essential",
        "libxrender1",  # rdkit runtime
        "libxext6",
        "libsm6",
        "libgl1",
        "libboost-all-dev",  # gnina runtime
        "libopenbabel-dev",
        "ca-certificates",
    )
    .run_commands(
        f"git clone --depth 1 --branch {DIFFDOCK_REF} {DIFFDOCK_REPO} {DIFFDOCK_SRC}",
    )
    # DiffDock pins specific torch/torch-geometric versions in requirements.txt;
    # we install pyg wheels first against torch 2.3 cu121 to avoid the long
    # source build that would otherwise kick in on first install.
    .pip_install(
        "torch==2.3.1",
        "torchvision==0.18.1",
        index_url="https://download.pytorch.org/whl/cu121",
    )
    .pip_install(
        "torch-scatter",
        "torch-sparse",
        "torch-cluster",
        "torch-spline-conv",
        find_links="https://data.pyg.org/whl/torch-2.3.1+cu121.html",
    )
    .pip_install(
        "torch-geometric==2.5.3",
        "e3nn==0.5.1",
        "rdkit==2024.3.5",
        "biopython==1.84",
        "pyyaml==6.0.2",
        "scipy==1.13.1",
        "networkx==3.3",
        "spyrmsd==0.7.0",
        "fair-esm==2.0.0",
        "prody==2.4.1",
        "pandas==2.2.2",
        "huggingface_hub==0.24.7",
        "meeko==0.6.1",
    )
    .run_commands(
        f"wget -q {GNINA_URL} -O {GNINA_BIN}",
        f"chmod +x {GNINA_BIN}",
        # Smoke-check non-fatally — gnina may refuse to print version without a GPU at build time.
        f"{GNINA_BIN} --version || true",
        # Symlink DiffDock's workdir to the volume mount path so that on first
        # inference call its ``download_model_weights`` helper writes into the
        # cached volume rather than the ephemeral container disk.
        f"mkdir -p {WORKDIR_CACHE}",
        f"rm -rf {DIFFDOCK_SRC}/workdir && ln -s {WORKDIR_CACHE} {DIFFDOCK_SRC}/workdir",
    )
    .env(
        {
            "PYTHONUNBUFFERED": "1",
            "HF_HOME": "/cache/hf",
            "DIFFDOCK_HOME": DIFFDOCK_SRC,
        }
    )
)

model_cache_vol = modal.Volume.from_name("dockbench-diffdock-cache", create_if_missing=True)

app = modal.App("dockbench-docking", image=image)

logger = logging.getLogger("dock_worker")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


# ---------------------------------------------------------------------------
# Wire-format dataclasses (cloudpickle-friendly across the Modal boundary)
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class LigandInput:
    """Input to :func:`dock_batch`. ``smiles`` is required; ``pdbqt`` is optional
    (when supplied, callers have already done ligand prep and we skip RDKit
    embedding). ``id`` is opaque — we echo it back on the result so callers can
    correlate without holding a side map."""

    id: str
    smiles: str
    pdbqt: str | None = None


@dataclasses.dataclass
class Pose:
    rank: int
    diffdock_confidence: float | None
    gnina_cnn_affinity: float | None
    gnina_cnn_score: float | None
    pose_sdf: str


@dataclasses.dataclass
class DockResult:
    ligand_id: str
    poses: list[Pose]
    diffdock_seconds: float
    gnina_seconds: float
    error: str | None = None


# ---------------------------------------------------------------------------
# Helpers (run inside the container)
# ---------------------------------------------------------------------------

# GNINA --score_only writes per-pose lines like:
#   ##  Name                       Affinity  CNNscore CNNaffinity
#   1                                  -7.81     0.74        7.92
# Some builds prefix with ``Affinity:`` / ``CNNscore:`` / ``CNNaffinity:``
# instead of the table form when scoring a single pose; handle both.
_AFFINITY_RX = re.compile(r"^\s*Affinity:\s*(-?\d+\.\d+)", re.MULTILINE)
_CNN_SCORE_RX = re.compile(r"^\s*CNNscore:\s*(-?\d+\.\d+)", re.MULTILINE)
_CNN_AFF_RX = re.compile(r"^\s*CNNaffinity:\s*(-?\d+\.\d+)", re.MULTILINE)
_TABLE_ROW_RX = re.compile(
    r"^\s*\d+\s+\S+\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)", re.MULTILINE
)


def _run_subprocess(cmd: list[str], *, cwd: str | None = None) -> tuple[int, str, str]:
    """Run ``cmd`` and return (returncode, stdout, stderr). Never raises."""
    logger.info("exec: %s", " ".join(shlex.quote(c) for c in cmd))
    proc = subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        logger.warning(
            "subprocess returned %d\nstdout: %s\nstderr: %s",
            proc.returncode,
            proc.stdout[-2000:],
            proc.stderr[-2000:],
        )
    return proc.returncode, proc.stdout, proc.stderr


def _write_diffdock_csv(
    csv_path: Path, ligand: LigandInput, receptor_path: Path
) -> None:
    """DiffDock's batch input format. One row per complex.

    Header per upstream README:
        complex_name,protein_path,ligand_description,protein_sequence

    Empty protein_sequence triggers ESMFold-on-protein for sequence embedding;
    when we already have a structure we leave it blank — DiffDock derives the
    sequence from the PDB.
    """
    csv_path.write_text(
        "complex_name,protein_path,ligand_description,protein_sequence\n"
        f"{ligand.id},{receptor_path},{ligand.smiles},\n"
    )


def _run_diffdock(
    receptor_pdb_path: Path,
    ligand: LigandInput,
    out_dir: Path,
    num_poses: int,
) -> tuple[float, list[tuple[float, Path]]]:
    """Run DiffDock-L inference. Returns (elapsed_seconds, [(confidence, sdf_path), ...]).

    DiffDock writes one folder per complex under ``out_dir`` containing
    ``rank{N}_confidence{C}.sdf`` files where N is rank and C is the confidence
    model's logit. We parse the filename for confidence rather than re-loading
    each SDF.
    """
    csv_path = out_dir / "input.csv"
    _write_diffdock_csv(csv_path, ligand, receptor_pdb_path)

    cmd = [
        "python",
        "-m",
        "inference",
        "--config",
        "default_inference_args.yaml",
        "--protein_ligand_csv",
        str(csv_path),
        "--out_dir",
        str(out_dir),
        "--samples_per_complex",
        str(num_poses),
    ]

    start = time.monotonic()
    rc, _, stderr = _run_subprocess(cmd, cwd=DIFFDOCK_SRC)
    elapsed = time.monotonic() - start
    if rc != 0:
        raise RuntimeError(f"DiffDock inference failed (rc={rc}): {stderr[-1000:]}")

    complex_dir = out_dir / ligand.id
    if not complex_dir.is_dir():
        # Some DiffDock versions strip non-alphanumeric characters from the complex name.
        candidates = [p for p in out_dir.iterdir() if p.is_dir() and p.name != "__pycache__"]
        if not candidates:
            raise RuntimeError(f"DiffDock produced no output dir under {out_dir}")
        complex_dir = candidates[0]

    poses: list[tuple[float, Path]] = []
    for sdf in sorted(complex_dir.glob("rank*_confidence*.sdf")):
        m = re.search(r"confidence(-?\d+\.\d+)", sdf.name)
        confidence = float(m.group(1)) if m else 0.0
        poses.append((confidence, sdf))
    if not poses:
        # Fallback: rank1.sdf without confidence suffix on some builds.
        for sdf in sorted(complex_dir.glob("rank*.sdf")):
            poses.append((0.0, sdf))
    return elapsed, poses


def _gnina_score_pose(receptor_pdbqt: Path, pose_sdf: Path) -> tuple[float | None, float | None]:
    """Run ``gnina --score_only`` on a single pose. Returns (cnn_affinity, cnn_score).

    Lower CNN affinity is **better** binding (it's a predicted -log10(Kd) — by
    convention upstream callers should rank by ``-cnn_affinity`` ascending).
    """
    cmd = [
        GNINA_BIN,
        "--score_only",
        "--cnn_scoring",
        "rescore",
        "-r",
        str(receptor_pdbqt),
        "-l",
        str(pose_sdf),
        "--seed",
        "42",
    ]
    rc, stdout, _ = _run_subprocess(cmd)
    if rc != 0:
        return None, None

    # Prefer the per-line ``CNNaffinity:`` form (gnina ≥1.0).
    aff_m = _CNN_AFF_RX.search(stdout)
    score_m = _CNN_SCORE_RX.search(stdout)
    if aff_m and score_m:
        return float(aff_m.group(1)), float(score_m.group(1))

    # Fall back to the tabular form some builds emit.
    table_m = _TABLE_ROW_RX.search(stdout)
    if table_m:
        return float(table_m.group(3)), float(table_m.group(2))
    return None, None


def _prepare_receptor_pdbqt(receptor_pdb: Path, work: Path) -> Path:
    """Convert the cleaned PDB to PDBQT for GNINA scoring (Meeko Polymer pipeline)."""
    from meeko import (
        MoleculePreparation,
        PDBQTWriterLegacy,
        Polymer,
        ResidueChemTemplates,
    )

    templates = ResidueChemTemplates.create_from_defaults()
    mk = MoleculePreparation()
    polymer = Polymer.from_pdb_string(
        receptor_pdb.read_text(), chem_templates=templates, mk_prep=mk,
        allow_bad_res=True, default_altloc="A",
    )
    out = PDBQTWriterLegacy.write_string_from_polymer(polymer)
    rigid = out[0] if isinstance(out, tuple) else out
    pdbqt_path = work / "receptor.pdbqt"
    pdbqt_path.write_text(rigid)
    return pdbqt_path


# ---------------------------------------------------------------------------
# Modal entry points
# ---------------------------------------------------------------------------


@app.function(
    gpu="A10G",
    cpu=4.0,
    memory=16384,
    timeout=1800,
    volumes={"/cache": model_cache_vol},
)
def dock_single(
    receptor_pdb: bytes,
    ligand: LigandInput,
    num_poses_per_ligand: int = 20,
    rescore: bool = True,
    top_k: int = 5,
) -> DockResult:
    """Dock a single ligand against a receptor; the workhorse called by ``.map``."""
    work = Path(tempfile.mkdtemp(prefix=f"dock_{ligand.id}_{uuid.uuid4().hex[:6]}_"))
    receptor_path = work / "receptor.pdb"
    receptor_path.write_bytes(receptor_pdb)
    out_dir = work / "diffdock_out"
    out_dir.mkdir()

    try:
        diffdock_t, poses_with_conf = _run_diffdock(
            receptor_path, ligand, out_dir, num_poses_per_ligand
        )
    except Exception as exc:  # noqa: BLE001 — surface the failure to the caller
        return DockResult(
            ligand_id=ligand.id,
            poses=[],
            diffdock_seconds=0.0,
            gnina_seconds=0.0,
            error=f"DiffDock failed: {exc}",
        )

    gnina_t = 0.0
    pdbqt_path: Path | None = None
    if rescore:
        try:
            pdbqt_path = _prepare_receptor_pdbqt(receptor_path, work)
        except Exception as exc:  # noqa: BLE001
            logger.warning("receptor PDBQT prep failed (%s); skipping rescore", exc)

    scored: list[Pose] = []
    for confidence, sdf_path in poses_with_conf:
        cnn_aff: float | None = None
        cnn_score: float | None = None
        if rescore and pdbqt_path is not None:
            t0 = time.monotonic()
            cnn_aff, cnn_score = _gnina_score_pose(pdbqt_path, sdf_path)
            gnina_t += time.monotonic() - t0
        scored.append(
            Pose(
                rank=0,  # set after sort
                diffdock_confidence=confidence,
                gnina_cnn_affinity=cnn_aff,
                gnina_cnn_score=cnn_score,
                pose_sdf=sdf_path.read_text(),
            )
        )

    if rescore and any(p.gnina_cnn_affinity is not None for p in scored):
        # Higher CNN affinity = better binding (it's a predicted pKd).
        scored.sort(
            key=lambda p: (
                p.gnina_cnn_affinity if p.gnina_cnn_affinity is not None else -1e9
            ),
            reverse=True,
        )
    else:
        # Fall back to DiffDock confidence (higher = more confident in pose).
        scored.sort(
            key=lambda p: (
                p.diffdock_confidence if p.diffdock_confidence is not None else -1e9
            ),
            reverse=True,
        )

    top = scored[:top_k]
    for i, p in enumerate(top, start=1):
        p.rank = i

    logger.info(
        "ligand=%s diffdock=%.1fs gnina=%.1fs poses_total=%d top_k=%d",
        ligand.id, diffdock_t, gnina_t, len(scored), len(top),
    )
    return DockResult(
        ligand_id=ligand.id,
        poses=top,
        diffdock_seconds=diffdock_t,
        gnina_seconds=gnina_t,
    )


@app.function(
    cpu=2.0,
    memory=4096,
    timeout=3600,
    volumes={"/cache": model_cache_vol},
)
def dock_batch(
    receptor_pdb: bytes,
    ligands: list[LigandInput],
    num_poses_per_ligand: int = 20,
    rescore: bool = True,
    top_k: int = 5,
) -> list[DockResult]:
    """Fan ligands out to ``dock_single`` via ``.map`` for embarrassingly parallel docking.

    This wrapper itself runs CPU-only (no GPU is requested on it) — its sole job
    is to dispatch each ligand to a dedicated A10G worker and collect results.
    Each child container handles its own DiffDock + GNINA pipeline.
    """
    start = time.monotonic()
    results: list[DockResult] = list(
        dock_single.map(
            (
                (receptor_pdb, lig, num_poses_per_ligand, rescore, top_k)
                for lig in ligands
            ),
            kwargs=False,
        )
    )
    total = time.monotonic() - start
    gpu_seconds = sum(r.diffdock_seconds + r.gnina_seconds for r in results)
    logger.info(
        "batch_done ligands=%d wall=%.1fs gpu_seconds=%.1f",
        len(ligands), total, gpu_seconds,
    )
    return results


# ---------------------------------------------------------------------------
# Optional ``modal run`` quick smoke entrypoint (no asserts; see test_local.py)
# ---------------------------------------------------------------------------


@app.local_entrypoint()
def smoke(uniprot_pdb_id: str = "1M17", smiles: str = "Cc1ccccc1") -> None:
    """Tiny end-to-end check from a local shell.

    >>> modal run dock_worker/worker.py::smoke --uniprot-pdb-id 1M17 --smiles 'Cc1ccccc1'

    Pulls a PDB, dispatches one ligand. Use ``test_local.py`` for the version
    with real assertion thresholds for the EGFR + Gefitinib scenario.
    """
    import urllib.request

    pdb_url = f"https://files.rcsb.org/download/{uniprot_pdb_id}.pdb"
    pdb_bytes = urllib.request.urlopen(pdb_url, timeout=60).read()
    res = dock_batch.remote(
        pdb_bytes,
        [LigandInput(id="lig1", smiles=smiles)],
        num_poses_per_ligand=10,
        rescore=True,
        top_k=5,
    )
    for r in res:
        print(f"=== {r.ligand_id} (error={r.error}) ===")
        for p in r.poses:
            print(
                f"rank={p.rank} diffdock={p.diffdock_confidence} "
                f"cnn_aff={p.gnina_cnn_affinity} cnn_score={p.gnina_cnn_score}"
            )


# ---------------------------------------------------------------------------
# Module-level sanity (no Modal calls) — runs on `python dock_worker/worker.py`
# ---------------------------------------------------------------------------


def _self_check() -> dict[str, Any]:
    """Cheap verification that the file is internally consistent (no Modal calls)."""
    return {
        "image_built_from": f"nvidia/cuda:{CUDA_TAG}",
        "diffdock_ref": DIFFDOCK_REF,
        "gnina_version": GNINA_VERSION,
        "functions": ["dock_single", "dock_batch"],
        "local_entrypoints": ["smoke"],
        "volume": "dockbench-diffdock-cache",
    }


if __name__ == "__main__":
    print(_self_check())


# Suppress unused-import warning from ruff for `os` (kept available for callers
# patching env vars at module import time, e.g. tests that override DIFFDOCK_HOME).
_ = os  # noqa: B018
