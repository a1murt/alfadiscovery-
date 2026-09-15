"""Docking backends for the screen worker.

``gnina_http`` (production) talks to the lab's GPU docking services on
univer-gpu3: GNINA does site-directed docking with CNN rescoring, and DiffDock
is used only to *locate* a pocket when the chosen structure has no bound
ligand to anchor the box. ``modal`` is the original hosted DiffDock-L + GNINA
worker. ``fake`` is the offline-dev stand-in with synthetic scores — the
worker records which backend ran so the UI can flag fake results.

Every backend returns the same per-ligand shape::

    {"ligand_id": str, "error": str | None, "poses": [
        {"rank", "diffdock_confidence", "gnina_cnn_affinity",
         "gnina_cnn_score", "vina_affinity_kcal_mol", "pose_sdf"}, ...]}
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import structlog
from chem import prepare_receptor
from chem.pocket import (
    Pocket,
    find_native_ligand_pocket,
    pocket_from_pose,
    whole_protein_pocket,
)

from ..config import Settings

log = structlog.get_logger(__name__)

ProgressCallback = Callable[[int, int], Awaitable[None]]


class DockingError(RuntimeError):
    """Docking could not run at all — as opposed to one ligand failing.

    The message is shown to the user as-is, so keep it free of internals.
    """


@dataclass
class DockingRun:
    results: list[dict[str, Any]]
    backend: str
    pocket: Pocket | None = None
    receptor_chains: str | None = None
    receptor_notes: list[str] = field(default_factory=list)


async def dock_ligands(
    receptor_pdb: bytes,
    ligands: list[dict[str, Any]],
    *,
    settings: Settings,
    on_progress: ProgressCallback | None = None,
) -> DockingRun:
    backend = settings.resolved_docking_backend
    if backend == "gnina_http":
        return await _dock_gnina_http(receptor_pdb, ligands, settings, on_progress)
    if backend == "modal":
        results = await _dock_modal(receptor_pdb, ligands, settings)
    elif backend == "fake":
        results = await asyncio.to_thread(_dock_fake, receptor_pdb, ligands)
    else:
        raise DockingError(f"unknown docking backend {backend!r}")
    if on_progress is not None:
        await on_progress(len(ligands), len(ligands))
    return DockingRun(results=results, backend=backend)


# ---------------------------------------------------------------------------
# gnina_http
# ---------------------------------------------------------------------------


@dataclass
class _PreparedReceptor:
    pdb_text: str
    pocket: Pocket | None
    chains: str | None
    notes: list[str]


def _prepare_receptor(receptor_pdb: bytes) -> _PreparedReceptor:
    """Locate the pocket on the raw file, then strip it down for docking.

    Order matters: the native ligand defines the box, so it has to be found
    before :func:`prepare_receptor` removes it (along with waters and other
    hetero groups). Only the ligand's chain is kept — docking against every
    copy in the asymmetric unit just adds decoy interfaces.
    """
    pocket = find_native_ligand_pocket(receptor_pdb)
    keep = [pocket.chain_id] if pocket and pocket.chain_id else None
    # GNINA reads the cleaned PDB directly, so Meeko's PDBQT step is skipped.
    prep = prepare_receptor(receptor_pdb, keep_chains=keep, keep_metals=True, to_pdbqt=False)
    if not prep.cleaned_pdb or prep.residue_count == 0:
        raise DockingError(
            "Could not prepare this structure for docking — try a different structure."
        )
    chains = ",".join(c.chain_id for c in prep.chains) or None
    notes = [
        f"removed {prep.dropped_water_count} waters and "
        f"{prep.dropped_hetatm_count} other hetero groups"
    ]
    if any(c.has_metals for c in prep.chains):
        notes.append("kept metal ions")
    return _PreparedReceptor(prep.cleaned_pdb, pocket, chains, notes)


def _titled_sdf(lig: dict[str, Any]) -> str | None:
    """Ligand SDF with the ChEMBL id as molblock title.

    The docking services ``strip()`` each output block, which eats an empty
    title line and shifts the whole molblock — poses then fail to parse in
    both RDKit and Mol*. A non-empty title keeps them intact.
    """
    prep = lig.get("prep")
    sdf = getattr(prep, "sdf", None) if prep is not None else lig.get("sdf")
    if not sdf:
        return None
    first, sep, rest = sdf.partition("\n")
    return f"{lig['chembl_id']}{sep}{rest}" if not first.strip() else sdf


async def _dock_gnina_http(
    receptor_pdb: bytes,
    ligands: list[dict[str, Any]],
    settings: Settings,
    on_progress: ProgressCallback | None,
) -> DockingRun:
    if not settings.gnina_url:
        raise DockingError("Docking is not configured on this server.")
    gnina_url = settings.gnina_url.rstrip("/")
    receptor = await asyncio.to_thread(_prepare_receptor, receptor_pdb)

    timeout = httpx.Timeout(settings.gnina_timeout_s, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as http:
        await _require_healthy(http, gnina_url)

        pocket = receptor.pocket
        if pocket is None and settings.diffdock_url and ligands:
            pocket = await _probe_pocket_with_diffdock(
                http, settings.diffdock_url.rstrip("/"), receptor.pdb_text, ligands[0]
            )
        if pocket is None:
            pocket = whole_protein_pocket(receptor.pdb_text.encode())
        if pocket is None:
            raise DockingError(
                "Could not find a binding site on this structure — try a different structure."
            )
        log.info(
            "docking.pocket",
            source=pocket.source,
            ligand=pocket.ligand_id,
            center=pocket.center,
            size=pocket.size,
            chains=receptor.chains,
        )

        semaphore = asyncio.Semaphore(max(1, settings.gnina_concurrency))

        async def dock_one(lig: dict[str, Any]) -> dict[str, Any]:
            async with semaphore:
                return await _gnina_dock_one(
                    http, gnina_url, settings, receptor.pdb_text, lig, pocket
                )

        tasks = [asyncio.create_task(dock_one(lig)) for lig in ligands]
        results: list[dict[str, Any]] = []
        try:
            for next_done in asyncio.as_completed(tasks):
                results.append(await next_done)
                if on_progress is not None:
                    await on_progress(len(results), len(ligands))
        except BaseException:
            for task in tasks:
                task.cancel()
            raise

    return DockingRun(
        results=results,
        backend="gnina_http",
        pocket=pocket,
        receptor_chains=receptor.chains,
        receptor_notes=receptor.notes,
    )


async def _require_healthy(http: httpx.AsyncClient, url: str) -> None:
    try:
        resp = await http.get(f"{url}/health", timeout=10.0)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        log.error("docking.service_unreachable", url=url, error=str(exc))
        raise DockingError(
            "The docking service is unavailable right now. Please try again later."
        ) from exc


async def _gnina_dock_one(
    http: httpx.AsyncClient,
    url: str,
    settings: Settings,
    receptor_pdb_text: str,
    lig: dict[str, Any],
    pocket: Pocket,
) -> dict[str, Any]:
    chembl_id = lig["chembl_id"]
    sdf = _titled_sdf(lig)
    if sdf is None:
        return {"ligand_id": chembl_id, "error": "no 3D conformer", "poses": []}
    (cx, cy, cz), (sx, sy, sz) = pocket.center, pocket.size
    form = {
        "grid_center_x": str(cx),
        "grid_center_y": str(cy),
        "grid_center_z": str(cz),
        "grid_size_x": str(sx),
        "grid_size_y": str(sy),
        "grid_size_z": str(sz),
        "exhaustiveness": str(settings.gnina_exhaustiveness),
        "num_modes": str(settings.gnina_num_modes),
        "cnn_scoring": "rescore",
        "seed": "42",
    }
    files = {
        "protein_pdb": ("receptor.pdb", receptor_pdb_text, "chemical/x-pdb"),
        "ligand_sdf": (f"{chembl_id}.sdf", sdf, "chemical/x-mdl-sdfile"),
    }
    try:
        resp = await http.post(f"{url}/dock", data=form, files=files)
    except httpx.HTTPError as exc:
        log.warning("docking.ligand_failed", chembl_id=chembl_id, error=str(exc)[:300])
        return {"ligand_id": chembl_id, "error": f"gnina: {exc!s}"[:240], "poses": []}
    if resp.status_code != 200:
        log.warning(
            "docking.ligand_failed",
            chembl_id=chembl_id,
            status=resp.status_code,
            body=resp.text[:300],
        )
        return {
            "ligand_id": chembl_id,
            "error": f"gnina HTTP {resp.status_code}",
            "poses": [],
        }

    # GNINA orders poses by CNNscore (pose plausibility); rank 1 is the pose
    # the model trusts most, which is what the results table surfaces.
    poses = [
        {
            "rank": rank,
            "diffdock_confidence": None,
            "gnina_cnn_affinity": p.get("cnn_affinity_pK"),
            "gnina_cnn_score": p.get("cnn_score"),
            "vina_affinity_kcal_mol": p.get("vina_affinity_kcal_mol"),
            "pose_sdf": p.get("pose_sdf"),
        }
        for rank, p in enumerate(resp.json().get("poses") or [], start=1)
        if p.get("pose_sdf")
    ]
    return {
        "ligand_id": chembl_id,
        "error": None if poses else "gnina returned no poses",
        "poses": poses,
    }


async def _probe_pocket_with_diffdock(
    http: httpx.AsyncClient,
    url: str,
    receptor_pdb_text: str,
    lig: dict[str, Any],
) -> Pocket | None:
    """Blind-dock one ligand to find *where* a pocket is.

    Only the location is used: GNINA then docks every ligand into a box
    around DiffDock's most confident pose. Failure just falls through to
    the whole-protein box.
    """
    sdf = _titled_sdf(lig)
    if sdf is None:
        return None
    try:
        resp = await http.post(
            f"{url}/dock",
            data={"n_samples": "10", "n_inference_steps": "20", "batch_size": "1", "seed": "42"},
            files={
                "protein_pdb": ("receptor.pdb", receptor_pdb_text, "chemical/x-pdb"),
                "ligand_sdf": (f"{lig['chembl_id']}.sdf", sdf, "chemical/x-mdl-sdfile"),
            },
            timeout=httpx.Timeout(660.0, connect=10.0),
        )
    except httpx.HTTPError as exc:
        log.warning("docking.diffdock_probe_failed", error=str(exc)[:300])
        return None
    if resp.status_code != 200:
        log.warning("docking.diffdock_probe_failed", status=resp.status_code)
        return None
    for pose in sorted(resp.json().get("poses") or [], key=lambda p: p.get("rank", 99)):
        pocket = pocket_from_pose(pose.get("pose_sdf") or "")
        if pocket is not None:
            return pocket
    return None


# ---------------------------------------------------------------------------
# modal
# ---------------------------------------------------------------------------


async def _dock_modal(
    receptor_pdb: bytes,
    ligands: list[dict[str, Any]],
    settings: Settings,
) -> list[dict[str, Any]]:
    """Call the hosted Modal worker (DiffDock-L + GNINA rescoring).

    The function is looked up by name so the API image doesn't need to import
    the worker module — keeps it lean.
    """
    import modal  # local import: SDK is heavy and only needed at dispatch

    fn = modal.Function.from_name(settings.modal_app_name, settings.modal_function_name)
    payload = [
        {"id": lig["chembl_id"], "smiles": lig["smiles"], "pdbqt": None}
        for lig in ligands
    ]
    raw = await fn.remote.aio(receptor_pdb, payload, 20, True, 5)
    return [
        {
            "ligand_id": r.ligand_id,
            "error": getattr(r, "error", None),
            "poses": [
                {
                    "rank": p.rank,
                    "diffdock_confidence": p.diffdock_confidence,
                    "gnina_cnn_affinity": p.gnina_cnn_affinity,
                    "gnina_cnn_score": p.gnina_cnn_score,
                    "vina_affinity_kcal_mol": None,
                    "pose_sdf": p.pose_sdf,
                }
                for p in r.poses
            ],
        }
        for r in raw
    ]


# ---------------------------------------------------------------------------
# fake
# ---------------------------------------------------------------------------


def _dock_fake(
    receptor_pdb: bytes,
    ligands: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Offline-dev stand-in: real 3D geometry, synthetic scores.

    Ligands get an RDKit conformer translated to the receptor's CA centroid so
    Mol* renders something sensible, plus deterministic scores hashed from the
    SMILES. These are NOT docking results; the worker records
    ``docking_backend="fake"`` and the UI labels them as demo output.
    """
    import hashlib
    from io import StringIO

    import numpy as np
    from Bio.PDB import PDBParser
    from rdkit import Chem
    from rdkit.Chem import AllChem

    centroid = np.zeros(3, dtype=float)
    try:
        parser = PDBParser(QUIET=True)
        struct = parser.get_structure(
            "rec", StringIO(receptor_pdb.decode("utf-8", errors="replace"))
        )
        ca = [a.coord for a in struct.get_atoms() if a.get_id() == "CA"]
        if ca:
            centroid = np.mean(np.array(ca, dtype=float), axis=0)
    except Exception as exc:  # noqa: BLE001 — best-effort fallback
        log.warning("fake_docking.centroid_failed", error=str(exc))

    out: list[dict[str, Any]] = []
    for lig in ligands:
        smiles = lig["smiles"]
        try:
            mol = Chem.MolFromSmiles(smiles)
            if mol is None:
                raise ValueError("rdkit could not parse smiles")
            mol = Chem.AddHs(mol)
            params = AllChem.ETKDGv3()
            digest = hashlib.sha256(smiles.encode()).hexdigest()
            params.randomSeed = int(digest[:8], 16) & 0x7FFFFFFF
            if AllChem.EmbedMolecule(mol, params) != 0:
                raise ValueError("rdkit embed failed")
            # Non-fatal: an unminimised conformer still renders.
            with contextlib.suppress(Exception):
                AllChem.MMFFOptimizeMolecule(mol, maxIters=200)
            conf = mol.GetConformer()
            coords = np.array(
                [list(conf.GetAtomPosition(i)) for i in range(mol.GetNumAtoms())]
            )
            shift = centroid - coords.mean(axis=0)
            for i in range(mol.GetNumAtoms()):
                x, y, z = coords[i] + shift
                conf.SetAtomPosition(i, (float(x), float(y), float(z)))
            mol.SetProp("_Name", lig["chembl_id"])

            seed = int(digest[:16], 16)
            out.append(
                {
                    "ligand_id": lig["chembl_id"],
                    "error": None,
                    "poses": [
                        {
                            "rank": 1,
                            "diffdock_confidence": -2.0 + (seed % 1000) / 500.0,
                            "gnina_cnn_affinity": 4.0 + ((seed >> 16) % 1000) / 200.0,
                            "gnina_cnn_score": ((seed >> 32) % 1000) / 1000.0,
                            "vina_affinity_kcal_mol": None,
                            "pose_sdf": Chem.MolToMolBlock(mol),
                        }
                    ],
                }
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("fake_docking.pose_failed", chembl_id=lig.get("chembl_id"), error=str(exc))
            out.append({"ligand_id": lig["chembl_id"], "error": f"fake: {exc}", "poses": []})
    return out
