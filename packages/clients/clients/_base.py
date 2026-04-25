from __future__ import annotations

import httpx
import structlog
from tenacity import (
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from .errors import ClientError, NotFoundError, RetryableStatusError

log = structlog.get_logger(__name__)

DEFAULT_USER_AGENT = "dockbench/0.1 (+https://github.com/dockbench)"

# Shared tenacity config for all client HTTP calls.
# Retries on transient transport errors and 5xx/429, max 3 attempts, exponential backoff.
retry_config = dict(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    retry=retry_if_exception_type((httpx.TransportError, RetryableStatusError)),
    reraise=True,
)


def classify_response(resp: httpx.Response) -> None:
    """Raise typed errors for non-2xx responses. Rate-limit aware via Retry-After header."""
    if resp.status_code < 400:
        return

    url = str(resp.url)
    body = resp.text[:500] if resp.text else ""

    if resp.status_code == 429:
        retry_after = resp.headers.get("Retry-After")
        log.warning(
            "rate_limited",
            url=url,
            retry_after=retry_after,
            rate_limit_remaining=resp.headers.get("X-RateLimit-Remaining"),
        )
        raise RetryableStatusError(429, f"rate limited (Retry-After={retry_after})", url=url)

    if 500 <= resp.status_code < 600:
        raise RetryableStatusError(resp.status_code, body, url=url)

    if resp.status_code == 404:
        raise NotFoundError(404, body, url=url)

    raise ClientError(resp.status_code, body, url=url)
