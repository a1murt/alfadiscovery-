"""Arq job: ``run_screen(ctx, screen_id)`` — orchestrates one virtual screen.

Phases (status transitions, mirrored to ``screens.status``):

1. ``resolving``   — load Screen + Target + selected Structure rows; download
   the receptor PDB once.
2. ``fetching``    — pull bioactivities for the target from ChEMBL,
   deduplicate by canonical SMILES, take top ``max_compounds`` by pchembl.
   Targets without ChEMBL activity data fall back to FDA-approved drugs.
3. ``prepping``    — for each compound, run :func:`chem.prepare_ligand` and
   drop anything that fails drug-likeness or 3D preparation.
4. ``docking``     — dock the survivors through :mod:`app.services.docking`
   (GNINA on the lab GPU in production), reporting progress per compound.
5. ``rescoring``   — persist pose rows.
6. ``validating``  — ToolUniverse / ADMET predictions, best-effort.
7. ``done``        — mark complete.

Any exception marks the screen ``failed`` with a message fit for the UI, so a
crash can never leave a screen spinning in an intermediate status. Screens
orphaned by a worker restart are failed by :func:`sweep_stale_screens`.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from chem import prepare_ligand
from clients import ChEMBLClient
from sqlalchemy import select

from ..config import Settings, get_settings
from ..db import Screen, ScreenStatus, Structure, Target
from ..db.base import get_session_factory
from ..services.docking import DockingError, dock_ligands
from ..services.screens import (
    insert_poses,
    link_screen_compound,
    update_progress,
    upsert_compound,
)

log = structlog.get_logger(__name__)

#: A screen still non-terminal this long after creation has outlived the arq
#: job timeout (1 h), so no worker is running it any more.
STALE_SCREEN_AFTER = timedelta(hours=2)
#: Rough per-compound docking time on the lab A10, for the first ETA shown
#: before any compound has finished.
ESTIMATED_SECONDS_PER_COMPOUND = 20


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
            in_nm = (a.standard_units or "").lower() == "nm"
            seen[key] = {
                "chembl_id": a.molecule_chembl_id,
                "smiles": a.canonical_smiles,
                "pchembl": a.pchembl_value,
                "ic50_nm": a.standard_value if in_nm else None,
                # The measurement type travels in known_source ("ChEMBL Ki")
                # so the UI never presents a Ki or Kd as an IC50.
                "source": f"ChEMBL {a.standard_type}" if in_nm else "ChEMBL",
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


def _user_facing_error(exc: BaseException) -> str:
    if isinstance(exc, DockingError):
        return str(exc)
    if isinstance(exc, httpx.HTTPError):
        return (
            "An external data source (UniProt, ChEMBL or RCSB) did not respond. "
            "Please try again in a few minutes."
        )
    return (
        "The pipeline hit an unexpected error. Please try again; if it keeps "
        "failing, pick a different structure."
    )


async def _mark_failed(screen_id: uuid.UUID, message: str) -> None:
    try:
        async with get_session_factory()() as session:
            await update_progress(
                session,
                screen_id=screen_id,
                status=ScreenStatus.failed,
                error_message=message,
                completed_at=datetime.now(UTC),
            )
    except Exception:  # noqa: BLE001 — never mask the original failure
        log.exception("run_screen.mark_failed_failed", screen_id=str(screen_id))


async def sweep_stale_screens(ctx: dict[str, Any] | None = None) -> int:
    """Fail screens no worker is running any more. Arq cron + worker startup."""
    cutoff = datetime.now(UTC) - STALE_SCREEN_AFTER
    async with get_session_factory()() as session:
        stale = (
            await session.execute(
                select(Screen).where(
                    Screen.status.not_in((ScreenStatus.done, ScreenStatus.failed)),
                    Screen.created_at < cutoff,
                )
            )
        ).scalars().all()
        for screen in stale:
            screen.status = ScreenStatus.failed
            screen.error_message = (
                "This screen was interrupted before it finished. Please run it again."
            )
            screen.completed_at = datetime.now(UTC)
        await session.commit()
    if stale:
        log.warning("sweep_stale_screens", failed=len(stale))
    return len(stale)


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
    try:
        return await _run_screen(screen_id, settings)
    except asyncio.CancelledError:
        # arq cancels the job on its timeout or on worker shutdown.
        await _mark_failed(
            screen_id,
            "This screen was stopped before it finished. Try again, or dock fewer compounds.",
        )
        raise
    except Exception as exc:
        log.exception("run_screen.failed", screen_id=str(screen_id))
        await _mark_failed(screen_id, _user_facing_error(exc))
        return {"ok": False, "reason": type(exc).__name__}


async def _run_screen(screen_id: uuid.UUID, settings: Settings) -> dict[str, Any]:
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
        max_compounds = (screen.config_json or {}).get("max_compounds", 50)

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

    # Known actives when ChEMBL has any for this target; otherwise screen the
    # FDA-approved drugs instead (drug repurposing). A ChEMBL target entry with
    # zero usable activities counts as "no data" too.
    bioactivities: list[dict[str, Any]] = []
    if chembl_target_id:
        bioactivities = await _fetch_bioactivities(chembl_target_id, max_compounds)
    screen_mode = "known_actives"
    if not bioactivities:
        bioactivities = await _fetch_fda_repurposing_set(max_compounds)
        screen_mode = "drug_repurposing_fda"
        log.info(
            "run_screen.fallback_fda_repurposing",
            screen_id=str(screen_id),
            uniprot=screen.uniprot_accession,
            chembl_target=chembl_target_id,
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
    rejected_filters = 0
    prep_failed = 0
    for hit in bioactivities:
        # prepare_ligand owns its error handling, but a surprise upstream
        # exception (e.g. Meeko on an odd multi-fragment SMILES) must only
        # lose this compound, not the screen.
        try:
            result = await asyncio.to_thread(prepare_ligand, hit["smiles"])
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "ligand_prep_crashed",
                chembl_id=hit.get("chembl_id"),
                smiles=hit.get("smiles"),
                error=str(exc),
            )
            prep_failed += 1
            continue
        if result.filter_result is not None and not result.filter_result.passed:
            rejected_filters += 1
            continue
        if not result.passed or result.pdbqt is None:
            prep_failed += 1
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
                "compounds_rejected_filters": rejected_filters,
                "compounds_prep_failed": prep_failed,
            },
        )

    # ------- Phase 4: docking ----------------------------------------------
    backend = settings.resolved_docking_backend
    initial_eta = (
        len(prepped) * ESTIMATED_SECONDS_PER_COMPOUND // max(1, settings.gnina_concurrency)
        if backend == "gnina_http" and prepped
        else None
    )
    async with factory() as session:
        await update_progress(
            session, screen_id=screen_id,
            status=ScreenStatus.docking,
            progress_patch={
                "docking_backend": backend,
                "compounds_docked": 0,
                "eta_seconds": initial_eta,
            },
        )

    docked: list[dict[str, Any]] = []
    if prepped:
        started = time.monotonic()

        async def on_progress(done: int, total: int) -> None:
            elapsed = time.monotonic() - started
            eta = round(elapsed / done * (total - done)) if done else initial_eta
            async with factory() as session:
                await update_progress(
                    session, screen_id=screen_id,
                    progress_patch={"compounds_docked": done, "eta_seconds": eta},
                )

        run = await dock_ligands(
            receptor_pdb, prepped, settings=settings, on_progress=on_progress
        )
        docked = [r for r in run.results if not r.get("error") and r.get("poses")]
        pocket = run.pocket
        async with factory() as session:
            await update_progress(
                session, screen_id=screen_id,
                progress_patch={
                    "compounds_docked": len(docked),
                    "compounds_dock_failed": len(run.results) - len(docked),
                    "eta_seconds": None,
                    "docking_backend": run.backend,
                    "site_source": pocket.source if pocket else None,
                    "site_ligand": pocket.ligand_id if pocket else None,
                    "receptor_chains": run.receptor_chains,
                },
            )
        if not docked:
            first_error = next((r["error"] for r in run.results if r.get("error")), None)
            log.error(
                "run_screen.all_docking_failed",
                screen_id=str(screen_id),
                first_error=first_error,
            )
            raise DockingError(
                f"Docking failed for all {len(prepped)} compounds. The docking "
                "service may be busy — please try again later."
            )

    # ------- Phase 5: rescoring (= write rows) -----------------------------
    async with factory() as session:
        await update_progress(session, screen_id=screen_id, status=ScreenStatus.rescoring)
        for r in docked:
            poses_payload = []
            for p in r["poses"]:
                pose_id = uuid.uuid4()
                poses_payload.append(
                    {
                        "rank": p["rank"],
                        "diffdock_confidence": p.get("diffdock_confidence"),
                        "gnina_cnn_affinity": p.get("gnina_cnn_affinity"),
                        "gnina_cnn_score": p.get("gnina_cnn_score"),
                        "vina_affinity_kcal_mol": p.get("vina_affinity_kcal_mol"),
                        "pose_sdf_ref": _hash_pdbqt_to_ref(screen_id, pose_id),
                        "pose_sdf_inline": p.get("pose_sdf"),
                    }
                )
            await insert_poses(
                session,
                screen_id=screen_id,
                compound_id=r["ligand_id"],
                poses=poses_payload,
            )
        await session.commit()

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

            from ..services.screens import upsert_compound_validation
            from ..services.validation import validate_smiles_batch

            # ADMET depends only on canonical SMILES, so a compound validated
            # in an earlier screen stays validated.
            already = await _already_validated(factory, prepped)
            need_validation = [hit["smiles"] for hit in prepped if hit["smiles"] not in already]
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
