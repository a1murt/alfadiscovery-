"""ADMET / drug-likeness validation via mims-harvard/ToolUniverse.

Two thin layers:

* :func:`validate_smiles_batch` — runs the configured ToolUniverse tools on
  a list of SMILES in a worker thread and returns one dict per SMILES.
  Used by the screen worker after rescoring.
* :func:`run_tool` — direct passthrough for ad-hoc tool invocations the
  rest of the codebase (or unit tests) might want.

ToolUniverse imports are lazy: the catalog load is heavy (loads
configurations for 1000+ tools), so we don't pay it on API boot, only
when a screen actually reaches the validating phase.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

import structlog

log = structlog.get_logger(__name__)

# Default tools to run on every compound. Both take ``smiles`` (single
# string) and return a dict of predictions. Order doesn't matter — they're
# combined under different keys.
DEFAULT_TOOLS = (
    ("physchem", "ADMETAI_predict_physicochemical_properties"),
    ("toxicity", "ADMETAI_predict_toxicity"),
)


_universe_cache: Any = None


def _get_universe() -> Any:
    """Singleton ToolUniverse instance with only the tools we need loaded.

    First call takes a few seconds while the tool registry loads; subsequent
    calls return the cached instance.
    """
    global _universe_cache
    if _universe_cache is not None:
        return _universe_cache
    # Local import: tooluniverse is heavy and only the worker needs it.
    from tooluniverse import ToolUniverse  # type: ignore[import-not-found]

    tu = ToolUniverse()
    # ``include_tools`` was renamed at some point — try the current name and
    # fall back to the older one if running against an older release.
    tool_names = [name for _, name in DEFAULT_TOOLS]
    loaded = False
    for kw in ("include_tools", "tool_names"):
        try:
            tu.load_tools(**{kw: tool_names})
            loaded = True
            break
        except TypeError:
            continue
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "tooluniverse_selective_load_failed", kwarg=kw, error=str(exc)
            )
    if not loaded:
        # Fall back to whole-catalog load — slower but functional.
        try:
            tu.load_tools()
        except Exception as exc:  # noqa: BLE001
            log.warning("tooluniverse_full_load_failed", error=str(exc))
    _universe_cache = tu
    return _universe_cache


def _run_one(tool_name: str, smiles: str) -> dict[str, Any] | None:
    """Invoke a single ToolUniverse tool via ``run_one_function``.

    The SDK exposes a JSON-RPC-flavoured surface: pass a function-call
    object ``{"name": "...", "arguments": {...}}`` and get back a dict
    with ``status`` plus the tool's payload (or an ``error`` key when the
    tool itself failed — e.g. missing optional deps, bad SMILES).
    """
    tu = _get_universe()
    fcall = {"name": tool_name, "arguments": {"smiles": smiles}}
    try:
        result = tu.run_one_function(fcall, validate=False)
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "tooluniverse_tool_crashed",
            tool=tool_name,
            smiles=smiles[:60],
            error=str(exc),
        )
        return None

    if isinstance(result, dict) and result.get("status") == "error":
        log.warning(
            "tooluniverse_tool_failed",
            tool=tool_name,
            smiles=smiles[:60],
            error=str(result.get("error"))[:300],
        )
        return None
    return result if isinstance(result, dict) else {"value": result}


def _validate_one(
    smiles: str, tools: tuple[tuple[str, str], ...]
) -> dict[str, Any]:
    """Run every configured tool against one SMILES, collecting their
    outputs into a single dict (with timing + version metadata)."""
    started = time.monotonic()
    out: dict[str, Any] = {
        "computed_at": datetime.now(UTC).isoformat(),
    }
    try:
        import tooluniverse  # type: ignore[import-not-found]

        out["tool_universe_version"] = getattr(tooluniverse, "__version__", "unknown")
    except Exception:  # noqa: BLE001
        out["tool_universe_version"] = "unknown"
    for key, tool_name in tools:
        result = _run_one(tool_name, smiles)
        if result is not None:
            out[key] = result
    out["elapsed_seconds"] = round(time.monotonic() - started, 2)
    return out


async def validate_smiles_batch(
    smiles_list: list[str],
    *,
    tools: tuple[tuple[str, str], ...] = DEFAULT_TOOLS,
    concurrency: int = 4,
) -> dict[str, dict[str, Any]]:
    """Validate every SMILES in the list, returning ``{smiles: validation}``.

    Failed SMILES (e.g. parse error inside a tool) get an empty dict rather
    than being omitted, so the caller can persist a sentinel and not retry
    the same compound on every screen.
    """
    if not smiles_list:
        return {}

    sem = asyncio.Semaphore(max(1, concurrency))
    results: dict[str, dict[str, Any]] = {}

    async def _one(s: str) -> None:
        async with sem:
            try:
                # Tool calls are synchronous CPU work / blocking HTTP — push
                # to a thread so we don't stall the event loop.
                results[s] = await asyncio.to_thread(_validate_one, s, tools)
            except Exception as exc:  # noqa: BLE001
                log.warning("validation_smiles_failed", smiles=s[:60], error=str(exc))
                results[s] = {}

    await asyncio.gather(*(_one(s) for s in smiles_list))
    return results


async def run_tool(name: str, smiles: str) -> dict[str, Any] | None:
    """One-off invocation of a named ToolUniverse tool. Used by tests and
    by ad-hoc code that wants a single prediction without batching."""
    return await asyncio.to_thread(_run_one, name, smiles)
