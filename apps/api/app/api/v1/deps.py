"""Shared FastAPI dependencies for v1 routers.

The client / queue dependencies are wired through factory functions so tests
can override them with ``app.dependency_overrides[...]``. They never reach for
real network in the test path.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from clients import (
    AlphaFoldClient,
    ChEMBLClient,
    OpenTargetsClient,
    RCSBClient,
    UniProtClient,
)

from ...config import Settings, get_settings


def settings_dep() -> Settings:
    return get_settings()


# ---------------------------------------------------------------------------
# External API clients — one shared httpx.AsyncClient per dependency lifecycle
# ---------------------------------------------------------------------------

async def uniprot_client() -> AsyncIterator[UniProtClient]:
    settings = get_settings()
    async with httpx.AsyncClient(
        base_url=settings.uniprot_api_base,
        timeout=60.0,
        headers={"Accept": "application/json"},
    ) as http:
        client = UniProtClient(base_url=settings.uniprot_api_base, client=http)
        yield client


async def chembl_client() -> AsyncIterator[ChEMBLClient]:
    settings = get_settings()
    async with httpx.AsyncClient(
        base_url=settings.chembl_api_base,
        timeout=60.0,
        headers={"Accept": "application/json"},
    ) as http:
        client = ChEMBLClient(base_url=settings.chembl_api_base, client=http)
        yield client


async def rcsb_client() -> AsyncIterator[RCSBClient]:
    async with httpx.AsyncClient(timeout=60.0) as http:
        yield RCSBClient(client=http)


async def opentargets_client() -> AsyncIterator[OpenTargetsClient]:
    async with httpx.AsyncClient(
        timeout=60.0,
        headers={"Accept": "application/json"},
    ) as http:
        yield OpenTargetsClient(client=http)


async def alphafold_client() -> AsyncIterator[AlphaFoldClient]:
    settings = get_settings()
    async with httpx.AsyncClient(
        base_url=settings.alphafold_api_base, timeout=60.0
    ) as http:
        yield AlphaFoldClient(base_url=settings.alphafold_api_base, client=http)


# ---------------------------------------------------------------------------
# Arq queue
# ---------------------------------------------------------------------------

async def arq_pool() -> AsyncIterator[ArqRedis]:
    settings = get_settings()
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        yield pool
    finally:
        await pool.aclose()
