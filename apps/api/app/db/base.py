"""Async SQLAlchemy engine + session bootstrap.

The engine is constructed lazily on first request so that test code can swap in
its own URL via :func:`init_engine` before the FastAPI app is exercised.
Production code calls :func:`init_engine` once at startup; afterwards
:func:`get_session_factory` returns the cached factory.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from ..config import get_settings


class Base(DeclarativeBase):
    """Common declarative base. ORM models inherit from this."""


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def init_engine(url: str | None = None, **engine_kwargs: Any) -> AsyncEngine:
    """(Re)create the global engine. Idempotent — safe to call from tests."""
    global _engine, _session_factory
    if url is None:
        url = get_settings().database_url
    _engine = create_async_engine(url, **engine_kwargs)
    _session_factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_engine() -> AsyncEngine:
    if _engine is None:
        init_engine()
    assert _engine is not None
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _session_factory is None:
        init_engine()
    assert _session_factory is not None
    return _session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: yields a session, rolls back on error, always closes."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
