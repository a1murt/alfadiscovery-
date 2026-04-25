from __future__ import annotations


class ClientError(Exception):
    """Non-retryable HTTP failure (4xx other than 429, or schema parse errors)."""

    def __init__(self, status_code: int, body: str = "", *, url: str | None = None) -> None:
        self.status_code = status_code
        self.body = body
        self.url = url
        location = f" [{url}]" if url else ""
        super().__init__(f"HTTP {status_code}{location}: {body[:200]}")


class NotFoundError(ClientError):
    """404 — resource does not exist upstream."""


class RetryableStatusError(ClientError):
    """5xx or 429 — tenacity should retry these."""
