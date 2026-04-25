"""Arq WorkerSettings module.

Run with::

    uv run arq app.workers.worker_settings.WorkerSettings
"""

from __future__ import annotations

from arq.connections import RedisSettings

from ..config import get_settings
from .run_screen import run_screen


class WorkerSettings:
    """Arq looks at this class for ``functions``, ``redis_settings``, etc."""

    functions = [run_screen]

    @staticmethod
    def redis_settings() -> RedisSettings:
        return RedisSettings.from_dsn(get_settings().redis_url)

    job_timeout = 60 * 60  # 1h ceiling for an entire screen
    keep_result = 60 * 60 * 24  # 1d
    max_jobs = 4
