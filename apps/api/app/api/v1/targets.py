"""POST /v1/targets/search and POST /v1/targets/{accession}/resolve."""

from __future__ import annotations

from clients import (
    AlphaFoldClient,
    ChEMBLClient,
    ClientError,
    NotFoundError,
    RCSBClient,
    UniProtClient,
)
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...middleware.request_id import request_id
from ...schemas import (
    TargetDetail,
    TargetSearchRequest,
    TargetSearchResponse,
)
from ...services.targets import resolve_target, search_targets
from .deps import alphafold_client, chembl_client, rcsb_client, uniprot_client

router = APIRouter()


@router.post("/search", response_model=TargetSearchResponse)
async def search(
    body: TargetSearchRequest,
    rid: str = Depends(request_id),
    uniprot: UniProtClient = Depends(uniprot_client),
) -> TargetSearchResponse:
    hits = await search_targets(query=body.query, limit=body.limit, uniprot=uniprot)
    return TargetSearchResponse(request_id=rid, hits=hits)


@router.post("/{accession}/resolve", response_model=TargetDetail)
async def resolve(
    accession: str,
    rid: str = Depends(request_id),
    session: AsyncSession = Depends(get_session),
    uniprot: UniProtClient = Depends(uniprot_client),
    chembl: ChEMBLClient = Depends(chembl_client),
    rcsb: RCSBClient = Depends(rcsb_client),
    alphafold: AlphaFoldClient = Depends(alphafold_client),
) -> TargetDetail:
    try:
        detail = await resolve_target(
            accession=accession.upper(),
            session=session,
            uniprot=uniprot,
            chembl=chembl,
            rcsb=rcsb,
            alphafold=alphafold,
        )
    except NotFoundError as exc:
        raise HTTPException(
            status_code=404, detail=f"target {accession} not found"
        ) from exc
    except ClientError as exc:
        # Upstream rejected our request (e.g. malformed accession → UniProt 400)
        # or had a server-side failure. Map 4xx to 400 with a clean message and
        # 5xx to 502, never bleeding the upstream URL or response body to the
        # browser.
        if 400 <= exc.status_code < 500:
            raise HTTPException(
                status_code=400,
                detail=f"invalid accession: {accession}",
            ) from exc
        raise HTTPException(
            status_code=502,
            detail="upstream data source temporarily unavailable",
        ) from exc
    detail.request_id = rid
    return detail
