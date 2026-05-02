"""ADMET / drug-likeness validation.

Two surfaces:

* :func:`validate_smiles_batch` — runs ADMET-AI on a list of SMILES and
  returns one ``{physchem, toxicity, ...}`` dict per SMILES. Used by the
  screen worker after rescoring.
* :func:`run_tool` — direct passthrough for ad-hoc tool invocations
  through ToolUniverse, kept around for tests and interactive use.

We call admet-ai directly here rather than going through ToolUniverse's
ADMETAI_* tools — ToolUniverse 1.1.x ships a glue layer that's
incompatible with admet-ai 2.x ("pop from empty list"), and we already
have admet-ai installed natively. ToolUniverse stays useful as the MCP
server registered in `.mcp.json`, where Claude Code (or any other MCP
client) can use it interactively for the other 1000+ tools.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

import structlog

log = structlog.get_logger(__name__)


# ADMET-AI returns a flat dict with both physchem and tox keys mixed
# together. We split them into named sub-trees so the UI can read each
# group cheaply and so the persisted JSON doesn't bury intent.
_PHYSCHEM_KEYS = {
    "molecular_weight",
    "logP",
    "hydrogen_bond_acceptors",
    "hydrogen_bond_donors",
    "Lipinski",
    "QED",
    "stereo_centers",
    "tpsa",
}
_TOX_KEYS = {
    "AMES",
    "Carcinogens_Lagunin",
    "ClinTox",
    "DILI",
    "LD50_Zhu",
    "Skin_Reaction",
    "hERG",
    "NR-AR",
    "NR-AR-LBD",
    "NR-AhR",
    "NR-Aromatase",
    "NR-ER",
    "NR-ER-LBD",
    "NR-PPAR-gamma",
    "SR-ARE",
    "SR-ATAD5",
    "SR-HSE",
    "SR-MMP",
    "SR-p53",
    "PAINS_alert",
    "BRENK_alert",
    "NIH_alert",
}


_admet_model: Any = None
_admet_lock = asyncio.Lock()


def _get_admet_model() -> Any:
    """Singleton ADMETModel — first init loads ~50MB of CHEMprop weights."""
    global _admet_model
    if _admet_model is not None:
        return _admet_model
    from admet_ai import ADMETModel  # type: ignore[import-not-found]

    _admet_model = ADMETModel()
    return _admet_model


def _split_predictions(raw: dict[str, Any]) -> dict[str, Any]:
    """Group admet-ai's flat prediction dict into ``{physchem, toxicity, other}``.

    Each value is kept as the model returned it (raw float). Percentile
    twins (``*_drugbank_approved_percentile``) are stored under ``other``
    so the UI's tooltip can show them on demand without cluttering the
    main two trees.
    """
    physchem: dict[str, Any] = {}
    tox: dict[str, Any] = {}
    other: dict[str, Any] = {}
    for k, v in raw.items():
        if k.endswith("_drugbank_approved_percentile"):
            other[k] = v
            continue
        if k in _PHYSCHEM_KEYS:
            physchem[k] = v
        elif k in _TOX_KEYS:
            tox[k] = v
        else:
            other[k] = v
    return {"physchem": physchem, "toxicity": tox, "other": other}


def _validate_one(smiles: str) -> dict[str, Any]:
    """Run admet-ai on one SMILES and wrap the output."""
    started = time.monotonic()
    out: dict[str, Any] = {
        "computed_at": datetime.now(UTC).isoformat(),
    }
    try:
        import admet_ai  # type: ignore[import-not-found]

        out["admet_ai_version"] = getattr(admet_ai, "__version__", "unknown")
    except Exception:  # noqa: BLE001
        out["admet_ai_version"] = "unknown"

    try:
        model = _get_admet_model()
        raw = model.predict(smiles=smiles)
        if hasattr(raw, "to_dict"):
            # DataFrame fallback — happens when admet-ai is given a list.
            raw = raw.to_dict()
        if isinstance(raw, dict):
            out.update(_split_predictions(raw))
        else:
            out["raw"] = str(raw)[:500]
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "admet_predict_failed", smiles=smiles[:60], error=str(exc)[:200]
        )
    out["elapsed_seconds"] = round(time.monotonic() - started, 2)
    return out


async def validate_smiles_batch(
    smiles_list: list[str],
    *,
    concurrency: int = 1,
) -> dict[str, dict[str, Any]]:
    """Validate every SMILES, returning ``{smiles: validation_payload}``.

    Concurrency defaults to 1 because admet-ai's predict path serializes
    on a Lightning trainer; running multiple in parallel mostly fights
    over the GIL plus a global progress bar. The thread-pool wrapper still
    keeps the asyncio loop free.
    """
    if not smiles_list:
        return {}

    sem = asyncio.Semaphore(max(1, concurrency))
    results: dict[str, dict[str, Any]] = {}

    async def _one(s: str) -> None:
        async with sem:
            try:
                results[s] = await asyncio.to_thread(_validate_one, s)
            except Exception as exc:  # noqa: BLE001
                log.warning("validation_smiles_failed", smiles=s[:60], error=str(exc))
                results[s] = {}

    await asyncio.gather(*(_one(s) for s in smiles_list))
    return results


async def run_tool(name: str, smiles: str) -> dict[str, Any] | None:
    """Best-effort call into ToolUniverse for ad-hoc invocations.

    Used by tests and any future code path that wants a non-ADMET tool.
    Returns ``None`` if the call fails for any reason.
    """

    def _call() -> dict[str, Any] | None:
        try:
            from tooluniverse import ToolUniverse  # type: ignore[import-not-found]

            tu = ToolUniverse()
            tu.load_tools(include_tools=[name])
            res = tu.run_one_function(
                {"name": name, "arguments": {"smiles": smiles}}, validate=False
            )
            if isinstance(res, dict) and res.get("status") == "error":
                log.warning("tooluniverse_tool_failed", tool=name, error=str(res.get("error"))[:200])
                return None
            return res if isinstance(res, dict) else {"value": res}
        except Exception as exc:  # noqa: BLE001
            log.warning("tooluniverse_call_crashed", tool=name, error=str(exc)[:200])
            return None

    return await asyncio.to_thread(_call)
