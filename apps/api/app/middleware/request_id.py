"""Per-request correlation id (header in, header out, available on ``request.state``).

The frontend can attach an ``X-Request-Id`` header to thread its own ids through
our logs; if absent, we mint a UUID. Every response echoes the id back so the
caller can correlate without a side channel.
"""

from __future__ import annotations

import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

HEADER_NAME = "X-Request-Id"


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        rid = request.headers.get(HEADER_NAME) or uuid.uuid4().hex
        request.state.request_id = rid
        response: Response = await call_next(request)
        response.headers[HEADER_NAME] = rid
        return response


def request_id(request: Request) -> str:
    """FastAPI dependency: returns the current request's id (set by the middleware)."""
    return getattr(request.state, "request_id", "")
