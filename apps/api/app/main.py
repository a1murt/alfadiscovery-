"""FastAPI app entry point.

Tests construct a fresh app (``create_app()``) so they can swap in dependency
overrides without polluting the prod singleton at module level.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.v1 import v1_router
from .config import get_settings
from .db.base import init_engine
from .middleware.request_id import RequestIdMiddleware


@asynccontextmanager
async def _lifespan(app: FastAPI):
    init_engine()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="dockbench API",
        version="0.1.0",
        lifespan=_lifespan,
    )
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id"],
    )

    app.include_router(v1_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()
