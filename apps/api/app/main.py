"""FastAPI app entry point.

Tests construct a fresh app (``create_app()``) so they can swap in dependency
overrides without polluting the prod singleton at module level.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api.v1 import v1_router
from .config import get_settings
from .db.base import init_engine
from .middleware.request_id import RequestIdMiddleware

_log = structlog.get_logger(__name__)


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
        max_age=600,
        # Chrome 130+ on private→private fetches sends a PNA preflight
        # (Access-Control-Request-Private-Network: true). Default Starlette
        # rejects it with 400; we opt in so LAN→LAN works without surprises.
        allow_private_network=True,
    )

    app.include_router(v1_router)

    @app.exception_handler(Exception)
    async def _unhandled_exc(request: Request, exc: Exception) -> JSONResponse:
        # Without an explicit handler, an unhandled exception escapes
        # CORSMiddleware and the browser reports it as a CORS error rather
        # than a 500. Returning JSONResponse keeps it inside the middleware
        # stack so CORS headers get attached.
        # We log the full repr server-side but never echo it back to the
        # caller — that response body is rendered verbatim in the UI and
        # would leak upstream URLs / stack frames to end users.
        request_id = request.headers.get("x-request-id")
        _log.error(
            "unhandled_exception",
            path=request.url.path,
            method=request.method,
            error=repr(exc),
            request_id=request_id,
        )
        return JSONResponse(
            {"detail": "internal server error"},
            status_code=500,
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()
