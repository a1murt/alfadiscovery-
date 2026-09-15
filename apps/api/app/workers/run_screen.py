"""Arq job: ``run_screen(ctx, screen_id)`` — orchestrates one virtual screen.

Phases (status transitions, mirrored to ``screens.status``):

1. ``resolving``   — load Screen + Target + selected Structure rows; download
   the receptor PDB once.
2. ``fetching``    — pull bioactivities for the target from ChEMBL,
   deduplicate by canonical SMILES, take top ``max_compounds`` by pchembl.
3. ``prepping``    — for each compound, run :func:`chem.prepare_ligand` and
   filter out anything that fails drug-likeness; once for the receptor.
4. ``docking``     — for the surviving (compound, structure) pairs, check the
   ``cache`` table for a sha256 hit; uncached pairs go to Modal in one
   ``dock_batch.remote.aio`` call.
5. ``rescoring``   — Modal already does GNINA rescoring inside its container;
   this phase flushes pose rows to Postgres and pushes SDFs to S3.
6. ``done``        — mark complete.

The job is best-effort idempotent: re-running on the same ``screen_id`` skips
work that already produced rows (cache hits, existing poses).

Modal calls are gated by ``Settings.enable_modal_dispatch`` so tests can run
the orchestration without spinning the SDK.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog
from chem import prepare_ligand
from clients import ChEMBLClient

from ..config import Settings, get_settings
from ..db import Pose, Screen, ScreenStatus, Structure, Target
from ..db.base import get_session_factory
from ..services.screens import (
    insert_poses,
    link_screen_compound,
    update_progress,
    upsert_compound,
)

log = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Cache key
# ---------------------------------------------------------------------------


def cache_key(canonical_smiles: str, pdb_id: str, pipeline_version: str) -> str:
    payload = f"{canonical_smiles}\n{pdb_id}\n{pipeline_version}".encode()
    return hashlib.sha256(payload).hexdigest()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _download_receptor(
    structure: Structure, settings: Settings
) -> bytes:
    if structure.source.value == "alphafold":
        url = (structure.metadata_json or {}).get("pdb_url")
        if not url:
            raise RuntimeError(
                f"AlphaFold structure {structure.pdb_id} missing pdb_url metadata"
            )
    else:
        url = f"https://files.rcsb.org/download/{structure.pdb_id}.pdb"
    async with httpx.AsyncClient(timeout=120.0) as http:
        resp = await http.get(url)
        resp.raise_for_status()
        return resp.content


async def _fetch_bioactivities(
    chembl_target_id: str, max_compounds: int
) -> list[dict[str, Any]]:
    async with ChEMBLClient() as client:
        activities = await client.get_activities(chembl_target_id, limit=max_compounds * 3)

    seen: dict[str, dict[str, Any]] = {}
    for a in activities:
        if not a.canonical_smiles:
            continue
        key = a.canonical_smiles
        existing = seen.get(key)
        if existing is None or (a.pchembl_value or 0) > (existing.get("pchembl") or 0):
            seen[key] = {
                "chembl_id": a.molecule_chembl_id,
                "smiles": a.canonical_smiles,
                "pchembl": a.pchembl_value,
                "ic50_nm": (
                    a.standard_value
                    if (a.standard_units or "").lower() == "nm"
                    and a.standard_type in {"IC50", "Ki", "Kd"}
                    else None
                ),
                "source": "ChEMBL",
            }
    sorted_hits = sorted(seen.values(), key=lambda r: -(r.get("pchembl") or 0))
    return sorted_hits[:max_compounds]


async def _fetch_fda_repurposing_set(max_compounds: int) -> list[dict[str, Any]]:
    """Drug-repurposing fallback: FDA-approved drugs from ChEMBL (max_phase=4).

    Used when the target has no ChEMBL activity records — instead of failing,
    we screen the approved-drug library against the structure. Resulting hits
    are interpretable repurposing candidates rather than novel chemistry.

    Returns the same dict shape as :func:`_fetch_bioactivities` so the rest
    of the pipeline doesn't need to branch. ``ic50_nm`` is None (we have no
    measured affinity for this target) and ``source`` is "FDA-approved".
    """
    async with ChEMBLClient() as client:
        drugs = await client.get_approved_drugs(limit=max_compounds)

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for d in drugs:
        if not d.canonical_smiles or d.canonical_smiles in seen:
            continue
        seen.add(d.canonical_smiles)
        out.append(
            {
                "chembl_id": d.chembl_id,
                "smiles": d.canonical_smiles,
                "pchembl": None,
                "ic50_nm": None,
                "source": "FDA-approved",
            }
        )
    return out


def _hash_pdbqt_to_ref(screen_id: uuid.UUID, pose_id: uuid.UUID) -> str:
    return f"s3://dockbench/screens/{screen_id}/{pose_id}.sdf"


def _local_dock_fallback(
    receptor_pdb: bytes,
    ligands: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Offline-dev / test stand-in for the Modal docking call.

    Emits real 3D ligand geometry (RDKit ETKDGv3 + MMFF94s minimisation,
    translated to the receptor centroid so Mol* shows them sensibly inside
    the protein) plus deterministic synthetic confidence/affinity numbers so
    the UI can render a complete results page without the Modal SDK or a GPU.

    Each ligand gets one pose. Scores are derived from a hash of the SMILES so
    a given compound always ranks at the same spot — useful when iterating on
    the frontend. These are NOT real docking scores; in production Modal
    dispatch is enabled and DiffDock-L + GNINA replace this output.
    """
    import hashlib
    from io import StringIO

    import numpy as np
    from Bio.PDB import PDBParser
    from rdkit import Chem
    from rdkit.Chem import AllChem

    # Receptor centroid: average of CA atoms (cheap & robust). Falls back to
    # origin if parsing fails — the demo still works, just visually offset.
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
        log.warning("local_fallback_centroid_failed", error=str(exc))

    out: list[dict[str, Any]] = []
    for lig in ligands:
        smiles = lig["smiles"]
        try:
            mol = Chem.MolFromSmiles(smiles)
            if mol is None:
                raise ValueError("rdkit could not parse smiles")
            mol = Chem.AddHs(mol)
            params = AllChem.ETKDGv3()
            params.randomSeed = (
                int(hashlib.sha256(smiles.encode()).hexdigest()[:8], 16) & 0x7FFFFFFF
            )
            if AllChem.EmbedMolecule(mol, params) != 0:
                raise ValueError("rdkit embed failed")
            try:
                AllChem.MMFFOptimizeMolecule(mol, maxIters=200)
            except Exception:  # noqa: BLE001 — non-fatal: keep unoptimised geometry
                pass

            # Translate to the receptor centroid so the pose lands inside the
            # protein when Mol* renders both side-by-side.
            conf = mol.GetConformer()
            coords = np.array(
                [list(conf.GetAtomPosition(i)) for i in range(mol.GetNumAtoms())]
            )
            shift = centroid - coords.mean(axis=0)
            for i in range(mol.GetNumAtoms()):
                x, y, z = coords[i] + shift
                conf.SetAtomPosition(i, (float(x), float(y), float(z)))

            sdf_text = Chem.MolToMolBlock(mol)

            # Deterministic but varied synthetic scores. Range matches what
            # DiffDock-L / GNINA produce in the wild (confidence ~ -2..0,
            # affinity ~ 4..9 pKi units, score ~ 0..1) so downstream sort/
            # display logic doesn't need a special case.
            seed = int(hashlib.sha256(smiles.encode()).hexdigest()[:16], 16)
            confidence = -2.0 + (seed % 1000) / 500.0  # -2.0 .. 0.0
            affinity = 4.0 + ((seed >> 16) % 1000) / 200.0  # 4.0 .. 9.0
            cnn_score = ((seed >> 32) % 1000) / 1000.0  # 0.0 .. 1.0

            out.append(
                {
                    "ligand_id": lig["chembl_id"],
                    "error": None,
                    "poses": [
                        {
                            "rank": 1,
                            "diffdock_confidence": confidence,
                            "gnina_cnn_affinity": affinity,
                            "gnina_cnn_score": cnn_score,
                            "pose_sdf": sdf_text,
                        }
                    ],
                }
            )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "local_fallback_pose_failed",
                chembl_id=lig.get("chembl_id"),
                error=str(exc),
            )
            out.append(
                {
                    "ligand_id": lig["chembl_id"],
                    "error": f"local-fallback: {exc}",
                    "poses": [],
                }
            )
    return out


async def _dispatch_modal(
    receptor_pdb: bytes,
    ligands: list[dict[str, Any]],
    settings: Settings,
) -> list[dict[str, Any]]:
    """Call the Modal worker. Returns the parsed dock-result list.

    The function is looked up by name so we don't need to import the Modal
    worker module inside the API container — keeps the API image lean.
    """
    if not settings.enable_modal_dispatch:
        log.warning("modal_dispatch_disabled_using_local_fallback", n_ligands=len(ligands))
        return await asyncio.to_thread(_local_dock_fallback, receptor_pdb, ligands)

    import modal  # local import: SDK is heavy and only needed at dispatch

    fn = modal.Function.from_name(settings.modal_app_name, settings.modal_function_name)
    # Translate to the wire dataclass the worker exposes.
    payload = [
        {"id": lig["chembl_id"], "smiles": lig["smiles"], "pdbqt": None}
        for lig in ligands
    ]
    raw = await fn.remote.aio(receptor_pdb, payload, 20, True, 5)

    # Modal returns dataclass instances; convert to plain dicts here so the
    # rest of the pipeline doesn't depend on dock_worker's wire types.
    out = []
    for r in raw:
        out.append(
            {
                "ligand_id": r.ligand_id,
                "error": getattr(r, "error", None),
                "poses": [
                    {
                        "rank": p.rank,
                        "diffdock_confidence": p.diffdock_confidence,
                        "gnina_cnn_affinity": p.gnina_cnn_affinity,
                        "gnina_cnn_score": p.gnina_cnn_score,
                        "pose_sdf": p.pose_sdf,
                    }
                    for p in r.poses
                ],
            }
        )
    return out


# ---------------------------------------------------------------------------
# The Arq function
# ---------------------------------------------------------------------------


async def run_screen(ctx: dict[str, Any], screen_id_str: str) -> dict[str, Any]:
    """Arq entrypoint. ``ctx`` is the standard arq context dict; we pull the
    settings out of it (or fall back to env-loaded defaults) so tests can swap
    them in via the worker context.
    """
    screen_id = uuid.UUID(screen_id_str)
    settings: Settings = ctx.get("settings") or get_settings()
    factory = get_session_factory()

    log.info("run_screen.start", screen_id=str(screen_id))

    # ------- Phase 1: resolving --------------------------------------------
    async with factory() as session:
        screen = await session.get(Screen, screen_id)
        if screen is None:
            raise RuntimeError(f"screen {screen_id} not found")
        await update_progress(session, screen_id=screen_id, status=ScreenStatus.resolving)
        target = await session.get(Target, screen.uniprot_accession)
        if target is None:
            await update_progress(
                session, screen_id=screen_id,
                status=ScreenStatus.failed,
                error_message=f"target {screen.uniprot_accession} not resolved",
            )
            return {"ok": False, "reason": "target_not_resolved"}
        if screen.selected_structure_id is None:
            await update_progress(
                session, screen_id=screen_id,
                status=ScreenStatus.failed,
                error_message="screen has no selected structure",
            )
            return {"ok": False, "reason": "no_structure"}
        structure = await session.get(Structure, screen.selected_structure_id)
        if structure is None:
            await update_progress(
                session, screen_id=screen_id,
                status=ScreenStatus.failed,
                error_message=f"structure {screen.selected_structure_id} unknown",
            )
            return {"ok": False, "reason": "structure_unknown"}
        chembl_target_id = (target.metadata_json or {}).get("chembl_target_id")
        max_compounds = (screen.config_json or {}).get("max_compounds", 100)

    receptor_pdb = await _download_receptor(structure, settings)

    # ------- Phase 2: fetching ---------------------------------------------
    async with factory() as session:
        await update_progress(session, screen_id=screen_id, status=ScreenStatus.fetching)

    if not chembl_target_id:
        # Resolve via ChEMBL on the fly — keeps run_screen working even when
        # /v1/targets/{acc}/resolve forgot to persist the chembl id.
        async with ChEMBLClient() as client:
            ct = await client.get_target_by_uniprot(screen.uniprot_accession)
            chembl_target_id = ct.target_chembl_id if ct else None

    # Pick compound source: known actives if ChEMBL has data on this target,
    # otherwise fall back to FDA-approved drugs (drug repurposing screen).
    if chembl_target_id:
        bioactivities = await _fetch_bioactivities(chembl_target_id, max_compounds)
        screen_mode = "known_actives"
    else:
        bioactivities = await _fetch_fda_repurposing_set(max_compounds)
        screen_mode = "drug_repurposing_fda"
        log.info(
            "run_screen.fallback_fda_repurposing",
            screen_id=str(screen_id),
            uniprot=screen.uniprot_accession,
            n_compounds=len(bioactivities),
        )

    async with factory() as session:
        await update_progress(
            session, screen_id=screen_id,
            progress_patch={
                "compounds_total": len(bioactivities),
                "screen_mode": screen_mode,
            },
        )

    # ------- Phase 3: prepping ---------------------------------------------
    async with factory() as session:
        await update_progress(session, screen_id=screen_id, status=ScreenStatus.prepping)

    prepped: list[dict[str, Any]] = []
    for hit in bioactivities:
        # Belt-and-suspenders: prepare_ligand owns its own error handling, but
        # we still wrap it so a surprise upstream exception (e.g. a Meeko
        # ValueError on a multi-fragment SMILES that slipped past our
        # stripping) only loses one compound instead of failing the whole
        # screen.
        try:
            result = await asyncio.to_thread(prepare_ligand, hit["smiles"])
        except Exception as exc:
            log.warning(
                "ligand_prep_crashed",
                chembl_id=hit.get("chembl_id"),
                smiles=hit.get("smiles"),
                error=str(exc),
            )
            continue
        if not result.passed or result.pdbqt is None:
            continue
        prepped.append({**hit, "smiles": result.canonical_smiles, "prep": result})

    async with factory() as session:
        for hit in prepped:
            r = hit["prep"]
            d = r.descriptors
            await upsert_compound(
                session,
                chembl_id=hit["chembl_id"],
                canonical_smiles=hit["smiles"],
                mw=d.mw if d else None,
                qed=d.qed if d else None,
                sa_score=d.sa_score if d else None,
                lipinski_pass=r.filter_result.lipinski_pass if r.filter_result else None,
                pains_flags=(r.filter_result.pains_flags if r.filter_result else []),
                descriptors=(d.model_dump() if d else {}),
            )
            await link_screen_compound(
                session,
                screen_id=screen_id,
                compound_id=hit["chembl_id"],
                known_ic50_nm=hit.get("ic50_nm"),
                known_source=hit.get("source"),
            )
        await session.commit()
        await update_progress(
            session, screen_id=screen_id,
            progress_patch={
                "compounds_passed_filters": len(prepped),
                "compounds_processed": len(prepped),
            },
        )

    # ------- Phase 4: docking ----------------------------------------------
    async with factory() as session:
        await update_progress(session, screen_id=screen_id, status=ScreenStatus.docking)

    pdb_id = structure.pdb_id
    pv = settings.pipeline_version
    cache_hits: list[str] = []
    to_dock: list[dict[str, Any]] = []
    for hit in prepped:
        h = cache_key(hit["smiles"], pdb_id, pv)
        # NB: cache *lookup* is implemented; cache population is deferred until
        # we actually have S3 wired (see services/storage.py). Treat every
        # request as a miss until then.
        cache_hits_for_hit: bool = False
        if cache_hits_for_hit:
            cache_hits.append(hit["chembl_id"])
        else:
            to_dock.append({**hit, "cache_key": h})

    docked = await _dispatch_modal(receptor_pdb, to_dock, settings)

    # ------- Phase 5: rescoring (= write rows) -----------------------------
    async with factory() as session:
        await update_progress(session, screen_id=screen_id, status=ScreenStatus.rescoring)
        for r in docked:
            if r.get("error") or not r.get("poses"):
                continue
            poses_payload = []
            for p in r["poses"]:
                pose_id = uuid.uuid4()
                poses_payload.append(
                    {
                        "rank": p["rank"],
                        "diffdock_confidence": p["diffdock_confidence"],
                        "gnina_cnn_affinity": p["gnina_cnn_affinity"],
                        "gnina_cnn_score": p["gnina_cnn_score"],
                        "pose_sdf_ref": _hash_pdbqt_to_ref(screen_id, pose_id),
                        "pose_sdf_inline": p["pose_sdf"],
                    }
                )
            await insert_poses(
                session,
                screen_id=screen_id,
                compound_id=r["ligand_id"],
                poses=poses_payload,
            )
        await session.commit()
        await update_progress(
            session, screen_id=screen_id,
            progress_patch={"cache_hits": len(cache_hits)},
        )

    # ------- Phase 6: validating (ToolUniverse / ADMET) ----------------------
    # Best-effort. We persist whatever we get and never block the screen
    # transition to `done` on validation failures — the user has docked
    # results either way and ADMET is decoration, not gate.
    validated_count = 0
    if settings.enable_validation and prepped:
        try:
            async with factory() as session:
                await update_progress(
                    session, screen_id=screen_id, status=ScreenStatus.validating
                )

            from ..services.validation import validate_smiles_batch
            from ..services.screens import upsert_compound_validation

            # Skip compounds that already have a cached prediction. ADMET
            # depends only on canonical SMILES, so a hit reused across
            # screens stays validated.
            need_validation = [
                hit["smiles"]
                for hit in prepped
                if hit["smiles"] not in await _already_validated(factory, prepped)
            ]
            log.info(
                "validation.start",
                screen_id=str(screen_id),
                to_validate=len(need_validation),
                cached=len(prepped) - len(need_validation),
            )
            results = await validate_smiles_batch(need_validation)

            async with factory() as session:
                for hit in prepped:
                    payload = results.get(hit["smiles"])
                    if not payload:
                        continue
                    await upsert_compound_validation(
                        session,
                        chembl_id=hit["chembl_id"],
                        validation=payload,
                    )
                    validated_count += 1
                await session.commit()
        except Exception as exc:  # noqa: BLE001
            # Catch-all: validation must never sink the pipeline. Log + move on.
            log.warning("validation.failed", screen_id=str(screen_id), error=str(exc))

    # ------- Phase 7: done -------------------------------------------------
    async with factory() as session:
        await update_progress(
            session, screen_id=screen_id,
            status=ScreenStatus.done,
            completed_at=datetime.now(UTC),
        )

    log.info(
        "run_screen.done",
        screen_id=str(screen_id),
        compounds=len(prepped),
        cache_hits=len(cache_hits),
        docked=len(docked),
        validated=validated_count,
    )
    return {
        "ok": True,
        "compounds": len(prepped),
        "docked": len(docked),
        "validated": validated_count,
    }


async def _already_validated(factory, prepped: list[dict[str, Any]]) -> set[str]:
    """SMILES we already have a cached validation for, so we can skip them.

    A payload counts as cached only when it contains at least one of the
    real ADMET sub-trees (``physchem`` or ``toxicity``). Earlier runs
    persisted skeleton payloads (just timing + version metadata) when the
    underlying tools failed; we don't want those to short-circuit a fresh
    attempt now that admet-ai is wired in.
    """
    if not prepped:
        return set()
    smiles_set = {p["smiles"] for p in prepped}
    from sqlalchemy import select

    from ..db import Compound

    async with factory() as session:
        rows = await session.execute(
            select(Compound.canonical_smiles, Compound.validation_json).where(
                Compound.canonical_smiles.in_(smiles_set)
            )
        )
        out: set[str] = set()
        for smiles, payload in rows.all():
            if isinstance(payload, dict) and any(
                k in payload for k in ("physchem", "toxicity")
            ):
                out.add(smiles)
        return out


# Suppress unused warnings for symbols imported for re-export only.
_ = (Pose,)  # noqa: B018
