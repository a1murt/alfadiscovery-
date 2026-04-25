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
from starlette.types import ASGIApp, Receive, Scope, Send

from .api.v1 import v1_router
from .config import get_settings
from .db.base import init_engine
from .middleware.request_id import RequestIdMiddleware

_log = structlog.get_logger(__name__)


class PrivateNetworkAccessMiddleware:
    """Adds ``Access-Control-Allow-Private-Network: true`` to preflight responses.

    Chrome 130+ enforces Private Network Access for fetches that cross address
    spaces (public→private, private→loopback). Even when the page and API are
    on the same private IP, certain enterprise / lab network configurations
    cause Chrome to require this opt-in header. CORSMiddleware doesn't speak
    PNA, so we layer it on as a tiny ASGI wrapper that runs *outside*
    CORSMiddleware and only injects the header when the client explicitly
    requested it.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        wants_pna = any(
            name == b"access-control-request-private-network" and value == b"true"
            for name, value in scope.get("headers", [])
        )
        if not wants_pna:
            await self.app(scope, receive, send)
            return

        async def _send(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                message["headers"] = [
                    *message["headers"],
                    (b"access-control-allow-private-network", b"true"),
                ]
            await send(message)

        await self.app(scope, receive, _send)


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
    )
    # PNA wrapper sits OUTSIDE CORSMiddleware (added last → outermost) so it
    # can decorate the OPTIONS response with the PNA opt-in header.
    app.add_middleware(PrivateNetworkAccessMiddleware)

    app.include_router(v1_router)

    @app.exception_handler(Exception)
    async def _unhandled_exc(request: Request, exc: Exception) -> JSONResponse:
        # Without an explicit handler, an unhandled exception escapes
        # CORSMiddleware and the browser reports it as a CORS error rather
        # than a 500. Returning JSONResponse keeps it inside the middleware
        # stack so CORS headers get attached.
        _log.error(
            "unhandled_exception",
            path=request.url.path,
            method=request.method,
            error=repr(exc),
        )
        return JSONResponse(
            {"detail": f"internal error: {exc!r}"},
            status_code=500,
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.1.0"}

    return app


app = create_app()
