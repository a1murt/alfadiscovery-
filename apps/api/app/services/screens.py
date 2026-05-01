"""Screen lifecycle: create, status, results.

The actual heavy lifting (ChEMBL fetch → ligand prep → Modal docking → S3
upload → DB writes) is performed by the Arq worker; this module only owns the
synchronous DB-touching surface that the HTTP layer calls.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.exc import NoResultFound
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..db import Compound, Pose, Screen, ScreenCompound, ScreenStatus, Target
from ..schemas.screens import (
    CompoundOut,
    PoseOut,
    ResultRow,
    ScreenProgress,
    ScreenStatusResponse,
)

log = structlog.get_logger(__name__)


class ScreenNotFound(Exception):
    """Raised when /v1/screens/{id} is asked for an id that doesn't exist."""


class TargetNotResolved(Exception):
    """Raised when a screen is requested for a target that hasn't been resolved.

    The frontend's UX requires hitting POST /v1/targets/{accession}/resolve
    before /v1/screens — that's where structures get persisted.
    """


async def create_screen(
    *,
    session: AsyncSession,
    uniprot_accession: str,
    selected_structure_id: str | None,
    max_compounds: int,
    config: dict[str, Any] | None,
) -> Screen:
    target = await session.get(Target, uniprot_accession)
    if target is None:
        raise TargetNotResolved(
            f"target {uniprot_accession!r} not resolved yet — call "
            f"POST /v1/targets/{uniprot_accession}/resolve first"
        )

    screen = Screen(
        id=uuid.uuid4(),
        uniprot_accession=uniprot_accession,
        selected_structure_id=selected_structure_id,
        status=ScreenStatus.queued,
        config_json={"max_compounds": max_compounds, **(config or {})},
        progress_json=ScreenProgress().model_dump(),
    )
    session.add(screen)
    await session.commit()
    await session.refresh(screen)
    return screen


async def get_screen(session: AsyncSession, screen_id: uuid.UUID) -> Screen:
    screen = await session.get(Screen, screen_id)
    if screen is None:
        raise ScreenNotFound(str(screen_id))
    return screen


def screen_to_status(screen: Screen, request_id: str) -> ScreenStatusResponse:
    progress = ScreenProgress.model_validate(screen.progress_json or {})
    return ScreenStatusResponse(
        request_id=request_id,
        screen_id=screen.id,
        uniprot_accession=screen.uniprot_accession,
        selected_structure_id=screen.selected_structure_id,
        status=screen.status,
        progress=progress,
        created_at=screen.created_at,
        completed_at=screen.completed_at,
        error_message=screen.error_message,
    )


async def fetch_results(
    session: AsyncSession,
    screen_id: uuid.UUID,
    *,
    include_inline_sdf: bool = False,
) -> list[ResultRow]:
    """Group all poses for a screen by compound, surface the top-ranked pose
    for each, and attach the screen-specific known-IC50 metadata.
    """
    poses_q = (
        select(Pose)
        .where(Pose.screen_id == screen_id)
        .options(selectinload(Pose.compound))
        .order_by(Pose.compound_id, Pose.rank)
    )
    poses = list((await session.execute(poses_q)).scalars())

    sc_q = select(ScreenCompound).where(ScreenCompound.screen_id == screen_id)
    sc_rows = {r.compound_id: r for r in (await session.execute(sc_q)).scalars()}

    grouped: dict[str, list[Pose]] = {}
    for p in poses:
        grouped.setdefault(p.compound_id, []).append(p)

    rows: list[ResultRow] = []
    for compound_id, plist in grouped.items():
        plist.sort(key=lambda p: p.rank)
        top, *rest = plist
        compound = top.compound
        sc = sc_rows.get(compound_id)
        rows.append(
            ResultRow(
                compound=CompoundOut(
                    chembl_id=compound.chembl_id,
                    canonical_smiles=compound.canonical_smiles,
                    mw=compound.mw,
                    qed=compound.qed,
                    sa_score=compound.sa_score,
                    lipinski_pass=compound.lipinski_pass,
                    pains_flags=list(compound.pains_flags or []),
                    known_ic50_nm=sc.known_ic50_nm if sc else None,
                    known_source=sc.known_source if sc else None,
                    validation=compound.validation_json,
                ),
                top_pose=_pose_to_out(top, include_inline=include_inline_sdf),
                additional_poses=[
                    _pose_to_out(p, include_inline=include_inline_sdf) for p in rest
                ],
            )
        )

    # Best top pose first, ranked by GNINA CNN affinity (higher pKd = better),
    # falling back to DiffDock confidence when GNINA didn't run.
    rows.sort(
        key=lambda r: (
            -(r.top_pose.gnina_cnn_affinity or -1e9),
            -(r.top_pose.diffdock_confidence or -1e9),
        )
    )
    return rows


def _pose_to_out(pose: Pose, *, include_inline: bool) -> PoseOut:
    return PoseOut(
        pose_id=pose.id,
        rank=pose.rank,
        diffdock_confidence=pose.diffdock_confidence,
        gnina_cnn_affinity=pose.gnina_cnn_affinity,
        gnina_cnn_score=pose.gnina_cnn_score,
        pose_sdf_ref=pose.pose_sdf_ref,
        pose_sdf=pose.pose_sdf_inline if include_inline else None,
    )


async def upsert_compound(
    session: AsyncSession,
    *,
    chembl_id: str,
    canonical_smiles: str,
    mw: float | None = None,
    qed: float | None = None,
    sa_score: float | None = None,
    lipinski_pass: bool | None = None,
    pains_flags: Iterable[str] = (),
    descriptors: dict[str, Any] | None = None,
) -> Compound:
    """Upsert a Compound row by chembl_id. Used by the worker pipeline."""
    existing = await session.get(Compound, chembl_id)
    if existing is None:
        existing = Compound(chembl_id=chembl_id, canonical_smiles=canonical_smiles)
        session.add(existing)
    existing.canonical_smiles = canonical_smiles
    existing.mw = mw
    existing.qed = qed
    existing.sa_score = sa_score
    existing.lipinski_pass = lipinski_pass
    existing.pains_flags = list(pains_flags)
    existing.descriptors = descriptors or {}
    return existing


async def upsert_compound_validation(
    session: AsyncSession,
    *,
    chembl_id: str,
    validation: dict[str, Any],
) -> None:
    """Set the ToolUniverse / ADMET payload on an existing Compound row.

    No-op if the compound row hasn't been written yet (shouldn't happen —
    upsert_compound runs in the prepping phase before validation).
    """
    compound = await session.get(Compound, chembl_id)
    if compound is None:
        return
    compound.validation_json = validation


async def link_screen_compound(
    session: AsyncSession,
    *,
    screen_id: uuid.UUID,
    compound_id: str,
    known_ic50_nm: float | None,
    known_source: str | None,
) -> None:
    existing = await session.get(ScreenCompound, (screen_id, compound_id))
    if existing is None:
        session.add(
            ScreenCompound(
                screen_id=screen_id,
                compound_id=compound_id,
                known_ic50_nm=known_ic50_nm,
                known_source=known_source,
            )
        )
    else:
        existing.known_ic50_nm = known_ic50_nm
        existing.known_source = known_source


async def insert_poses(
    session: AsyncSession,
    *,
    screen_id: uuid.UUID,
    compound_id: str,
    poses: list[dict[str, Any]],
) -> None:
    for p in poses:
        session.add(
            Pose(
                id=uuid.uuid4(),
                screen_id=screen_id,
                compound_id=compound_id,
                rank=p["rank"],
                diffdock_confidence=p.get("diffdock_confidence"),
                gnina_cnn_affinity=p.get("gnina_cnn_affinity"),
                gnina_cnn_score=p.get("gnina_cnn_score"),
                pose_sdf_ref=p["pose_sdf_ref"],
                pose_sdf_inline=p.get("pose_sdf_inline"),
            )
        )


async def update_progress(
    session: AsyncSession,
    *,
    screen_id: uuid.UUID,
    status: ScreenStatus | None = None,
    progress_patch: dict[str, Any] | None = None,
    error_message: str | None = None,
    completed_at: Any = None,
) -> None:
    """In-place patch on a screen row. Workers call this between phases."""
    try:
        screen = await session.get(Screen, screen_id)
        if screen is None:
            raise NoResultFound(str(screen_id))
        if status is not None:
            screen.status = status
        if progress_patch:
            current = dict(screen.progress_json or {})
            current.update(progress_patch)
            screen.progress_json = current
        if error_message is not None:
            screen.error_message = error_message
        if completed_at is not None:
            screen.completed_at = completed_at
        await session.commit()
    except Exception:
        await session.rollback()
        raise
