"""Arq WorkerSettings module.

Run with::

    uv run arq app.workers.worker_settings.WorkerSettings
"""

from __future__ import annotations

from typing import Any

from arq import cron
from arq.connections import RedisSettings

from ..config import get_settings
from .run_screen import run_screen, sweep_stale_screens


async def _on_startup(ctx: dict[str, Any]) -> None:
    # A restart orphans whatever was mid-flight; fail those now instead of
    # waiting for the first cron tick.
    await sweep_stale_screens(ctx)


class WorkerSettings:
    """Arq reads ``redis_settings`` as an attribute (a RedisSettings *instance*),
    not a callable — defining it as a staticmethod here would crash arq with
    ``'staticmethod' object has no attribute 'host'``. Compute it once at
    import time from the live env.
    """

    functions = [run_screen]
    cron_jobs = [cron(sweep_stale_screens, minute={0, 15, 30, 45})]
    on_startup = _on_startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)

    job_timeout = 60 * 60  # 1h ceiling for an entire screen
    keep_result = 60 * 60 * 24  # 1d
    # Each screen already fans out GNINA_CONCURRENCY requests to a GPU shared
    # with other lab services; two screens at a time keeps them responsive.
    max_jobs = 2
