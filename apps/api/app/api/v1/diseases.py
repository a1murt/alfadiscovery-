"""POST /v1/diseases/search and GET /v1/diseases/{efo_id}/targets.

Disease-first entry point — wraps Open Targets so users can start from a
condition (e.g. "psoriasis", EFO_0000676) and pick a high-scoring target
to feed into the existing target/screen flow.
"""

from __future__ import annotations

from clients import ClientError, OpenTargetsClient
from fastapi import APIRouter, Depends, HTTPException

from ...middleware.request_id import request_id
from ...schemas import (
    DiseaseSearchHit,
    DiseaseSearchRequest,
    DiseaseSearchResponse,
    DiseaseTargetRow,
    DiseaseTargetsResponse,
)
from .deps import opentargets_client

router = APIRouter()


@router.post("/search", response_model=DiseaseSearchResponse)
async def search(
    body: DiseaseSearchRequest,
    rid: str = Depends(request_id),
    ot: OpenTargetsClient = Depends(opentargets_client),
) -> DiseaseSearchResponse:
    try:
        hits = await ot.search_disease(body.query, size=body.limit)
    except ClientError as exc:
        # Open Targets sometimes returns 5xx during deploys; surface as 502
        # rather than letting it become a generic 500.
        if 500 <= exc.status_code < 600:
            raise HTTPException(
                status_code=502, detail="open targets temporarily unavailable"
            ) from exc
        raise HTTPException(status_code=400, detail="bad disease query") from exc
    return DiseaseSearchResponse(
        request_id=rid,
        hits=[
            DiseaseSearchHit(
                efo_id=h.efo_id,
                name=h.name,
                description=h.description,
                therapeutic_areas=h.therapeutic_areas,
            )
            for h in hits
        ],
    )


@router.get("/{efo_id}/targets", response_model=DiseaseTargetsResponse)
async def targets(
    efo_id: str,
    rid: str = Depends(request_id),
    ot: OpenTargetsClient = Depends(opentargets_client),
    size: int = 25,
    index: int = 0,
) -> DiseaseTargetsResponse:
    # Clamp to schema-doc bounds: max 3000 per page, default 25.
    size = max(1, min(size, 100))
    index = max(0, index)
    try:
        name, total, rows = await ot.top_targets_for_disease(
            efo_id.upper(), size=size, index=index
        )
    except ClientError as exc:
        if 500 <= exc.status_code < 600:
            raise HTTPException(
                status_code=502, detail="open targets temporarily unavailable"
            ) from exc
        raise HTTPException(status_code=400, detail=f"bad EFO id: {efo_id}") from exc
    if name is None and not rows:
        raise HTTPException(status_code=404, detail=f"disease not found: {efo_id}")
    return DiseaseTargetsResponse(
        request_id=rid,
        efo_id=efo_id.upper(),
        disease_name=name,
        total=total,
        rows=[
            DiseaseTargetRow(
                ensembl_id=r.ensembl_id,
                approved_symbol=r.approved_symbol,
                approved_name=r.approved_name,
                uniprot_accession=r.uniprot_accession,
                score=r.score,
            )
            for r in rows
        ],
    )
