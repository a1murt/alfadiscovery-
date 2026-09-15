"""POST /v1/screens, GET /v1/screens/{id}, GET /v1/screens/{id}/results,
GET /v1/screens/{id}/export.{csv,sdf,pdb}.
"""

from __future__ import annotations

import hashlib
import uuid

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import Settings
from ...db import Screen, ScreenCompound, get_session
from ...middleware.request_id import request_id
from ...schemas import (
    ExportFormat,
    ScreenCreateRequest,
    ScreenCreateResponse,
    ScreenListResponse,
    ScreenResultsResponse,
    ScreenStatusResponse,
    ScreenSummary,
)
from ...services import export as export_service
from ...services.screens import (
    ScreenNotFound,
    TargetNotResolved,
    count_active_screens,
    create_screen,
    fetch_results,
    find_active_duplicate,
    get_screen,
    screen_to_status,
)
from .deps import arq_pool, settings_dep

router = APIRouter()


@router.post("", response_model=ScreenCreateResponse, status_code=202)
async def create(
    body: ScreenCreateRequest,
    request: Request,
    rid: str = Depends(request_id),
    session: AsyncSession = Depends(get_session),
    queue: ArqRedis = Depends(arq_pool),
    settings: Settings = Depends(settings_dep),
) -> ScreenCreateResponse:
    accession = body.uniprot_accession.upper()

    # The same inputs already running (double click, refresh, second tab):
    # hand back that screen instead of spending GPU time twice.
    duplicate = await find_active_duplicate(
        session,
        uniprot_accession=accession,
        selected_structure_id=body.selected_structure_id,
        max_compounds=body.max_compounds,
    )
    if duplicate is not None:
        return ScreenCreateResponse(
            request_id=rid, screen_id=duplicate.id, status=duplicate.status
        )

    if await count_active_screens(session) >= settings.max_active_screens:
        raise HTTPException(
            status_code=429,
            detail="The docking queue is full right now. Please try again in a few minutes.",
        )
    if await _over_hourly_quota(
        queue, _client_key(request), settings.screens_per_client_per_hour
    ):
        raise HTTPException(
            status_code=429,
            detail=(
                f"You can start up to {settings.screens_per_client_per_hour} screens "
                "per hour. Please try again later."
            ),
        )

    try:
        screen = await create_screen(
            session=session,
            uniprot_accession=accession,
            selected_structure_id=body.selected_structure_id,
            max_compounds=body.max_compounds,
            config=body.config,
        )
    except TargetNotResolved as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    await queue.enqueue_job("run_screen", str(screen.id), _job_id=f"screen-{screen.id}")
    return ScreenCreateResponse(
        request_id=rid, screen_id=screen.id, status=screen.status
    )


def _client_key(request: Request) -> str:
    """Stable, non-reversible id for the submitting client.

    Behind Cloudflare Tunnel → Caddy the TCP peer is always the proxy, so the
    real address comes from CF-Connecting-IP (or X-Forwarded-For on LAN).
    """
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    ip = (
        request.headers.get("cf-connecting-ip")
        or forwarded
        or (request.client.host if request.client else "unknown")
    )
    return hashlib.sha256(ip.encode()).hexdigest()[:16]


async def _over_hourly_quota(queue: ArqRedis, client: str, limit: int) -> bool:
    if limit <= 0:
        return False
    key = f"quota:screens:{client}"
    count = await queue.incr(key)
    if count == 1:
        await queue.expire(key, 3600)
    return count > limit


@router.get("", response_model=ScreenListResponse)
async def list_screens(
    rid: str = Depends(request_id),
    session: AsyncSession = Depends(get_session),
    limit: int = 50,
) -> ScreenListResponse:
    """Recent screens, newest first. Used by the /screens history page."""
    # Count compounds linked to each screen (i.e. those that passed prep
    # filters). Counting Pose rows here would silently report 0 whenever
    # docking was skipped (e.g. ENABLE_MODAL_DISPATCH=false in dev), which
    # made the history page misleading even though prep had succeeded.
    compound_count_q = (
        select(
            ScreenCompound.screen_id,
            func.count(ScreenCompound.compound_id).label("n"),
        )
        .group_by(ScreenCompound.screen_id)
        .subquery()
    )
    rows_q = (
        select(Screen, compound_count_q.c.n)
        .outerjoin(compound_count_q, compound_count_q.c.screen_id == Screen.id)
        .order_by(Screen.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(rows_q)
    summaries = [
        ScreenSummary(
            screen_id=screen.id,
            uniprot_accession=screen.uniprot_accession,
            status=screen.status,
            created_at=screen.created_at,
            completed_at=screen.completed_at,
            compounds_total=int(n or 0),
        )
        for screen, n in result.all()
    ]
    return ScreenListResponse(request_id=rid, screens=summaries)


@router.get("/{screen_id}", response_model=ScreenStatusResponse)
async def status(
    screen_id: uuid.UUID,
    rid: str = Depends(request_id),
    session: AsyncSession = Depends(get_session),
) -> ScreenStatusResponse:
    try:
        screen = await get_screen(session, screen_id)
    except ScreenNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return screen_to_status(screen, request_id=rid)


@router.get("/{screen_id}/results", response_model=ScreenResultsResponse)
async def results(
    screen_id: uuid.UUID,
    rid: str = Depends(request_id),
    session: AsyncSession = Depends(get_session),
) -> ScreenResultsResponse:
    try:
        screen = await get_screen(session, screen_id)
    except ScreenNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    rows = await fetch_results(session, screen_id, inline_top_pose=True)
    return ScreenResultsResponse(
        request_id=rid, screen_id=screen.id, status=screen.status, rows=rows
    )


@router.get("/{screen_id}/export.{fmt}")
async def export(
    screen_id: uuid.UUID,
    fmt: str,
    session: AsyncSession = Depends(get_session),
) -> Response:
    try:
        ExportFormat(fmt)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"unknown export format {fmt!r}; want one of csv, sdf, pdb, pdf",
        ) from exc

    try:
        screen = await get_screen(session, screen_id)
    except ScreenNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    rows = await fetch_results(session, screen_id, include_inline_sdf=True)
    fname_stub = f"screen-{screen.id}"
    if fmt == "csv":
        body = export_service.render_csv(rows)
        return PlainTextResponse(
            body,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{fname_stub}.csv"'},
        )
    if fmt == "sdf":
        body = export_service.render_sdf(rows)
        return PlainTextResponse(
            body,
            media_type="chemical/x-mdl-sdfile",
            headers={"Content-Disposition": f'attachment; filename="{fname_stub}.sdf"'},
        )
    if fmt == "pdf":
        # Load the target row explicitly — async SQLAlchemy doesn't lazy-load
        # relationships, and the bare ``screen.target`` access would raise.
        from ...db import Target as _Target

        target = await session.get(_Target, screen.uniprot_accession)
        gene = (target.gene_name if target else None) or ""
        target_label = (
            f"{gene} ({screen.uniprot_accession})".strip()
            if gene
            else screen.uniprot_accession
        )
        try:
            body_bytes = export_service.render_pdf_report(
                target_label=target_label,
                structure_id=screen.selected_structure_id,
                rows=rows,
                top_n=10,
            )
        except ImportError as exc:
            raise HTTPException(
                status_code=501,
                detail=f"PDF export unavailable: {exc}",
            ) from exc
        return Response(
            content=body_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{fname_stub}.pdf"'},
        )
    # PDB — needs the receptor PDB; we read it from the structure metadata.
    if screen.selected_structure_id is None:
        raise HTTPException(
            status_code=409,
            detail="cannot export PDB: screen has no selected structure",
        )
    receptor_pdb = await _fetch_receptor_pdb(session, screen.selected_structure_id)
    body = export_service.render_pdb(receptor_pdb, rows)
    return PlainTextResponse(
        body,
        media_type="chemical/x-pdb",
        headers={"Content-Disposition": f'attachment; filename="{fname_stub}.pdb"'},
    )


@router.get("/{screen_id}/receptor.pdb")
async def receptor_pdb(
    screen_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Stream the raw receptor PDB used by this screen.

    The frontend's Mol* viewer hits this so it can overlay top-5 poses without
    needing to know the original RCSB / AlphaFold URL.
    """
    try:
        screen = await get_screen(session, screen_id)
    except ScreenNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if screen.selected_structure_id is None:
        raise HTTPException(
            status_code=409,
            detail="screen has no selected structure",
        )
    pdb_text = await _fetch_receptor_pdb(session, screen.selected_structure_id)
    return PlainTextResponse(
        pdb_text,
        media_type="chemical/x-pdb",
        headers={"Cache-Control": "public, max-age=86400"},
    )


async def _fetch_receptor_pdb(session: AsyncSession, pdb_id: str) -> str:
    """Resolve a structure id to a receptor PDB body.

    For RCSB ids we hit ``files.rcsb.org`` directly; for AlphaFold predictions
    the URL is stored in the structure's ``metadata_json`` payload.
    """
    from ...db import Structure, StructureSource

    structure = await session.get(Structure, pdb_id)
    if structure is None:
        raise HTTPException(status_code=404, detail=f"structure {pdb_id!r} unknown")

    import httpx

    if structure.source == StructureSource.alphafold:
        meta = structure.metadata_json or {}
        url = meta.get("pdb_url")
        if not url:
            raise HTTPException(
                status_code=502, detail="AlphaFold structure missing pdb_url"
            )
    else:
        url = f"https://files.rcsb.org/download/{pdb_id}.pdb"

    async with httpx.AsyncClient(timeout=60.0) as http:
        resp = await http.get(url)
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"failed to fetch receptor PDB ({resp.status_code})",
            )
        return resp.text
