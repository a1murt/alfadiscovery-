"""Arq WorkerSettings module.

Run with::

    uv run arq app.workers.worker_settings.WorkerSettings
"""

from __future__ import annotations

from arq.connections import RedisSettings

from ..config import get_settings
from .run_screen import run_screen


class WorkerSettings:
    """Arq reads ``redis_settings`` as an attribute (a RedisSettings *instance*),
    not a callable — defining it as a staticmethod here would crash arq with
    ``'staticmethod' object has no attribute 'host'``. Compute it once at
    import time from the live env.
    """

    functions = [run_screen]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)

    job_timeout = 60 * 60  # 1h ceiling for an entire screen
    keep_result = 60 * 60 * 24  # 1d
    max_jobs = 4
