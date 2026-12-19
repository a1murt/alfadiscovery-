"""NVIDIA NIM hosted Boltz-2 adapter - the ONLY file that knows NIM exists.

Written against the hosted OpenAPI (API version 1.5.0) at
``https://build.nvidia.com/mit/boltz2/apireference.md``, not from memory. Three
details that differ from what one would reasonably guess, and that each cost a
422 if guessed:

1. ``predict_affinity`` is a property of the **ligand**, not of the request. The
   request schema is ``additionalProperties: false``, so a top-level
   ``predict_affinity`` is rejected outright.
2. Every score in the response is an **array**, one entry per diffusion sample:
   ``iptm_scores``, ``ptm_scores``, ``complex_plddt_scores``,
   ``confidence_scores``. The singular forms do not exist.
3. The protein goes in ``polymers``, each with ``molecule_type`` and
   ``sequence`` - not in a field called ``sequences``.

The hosted tier also enforces tighter sampling limits than the self-hosted NIM
container (``recycling_steps`` <= 6, ``diffusion_samples`` <= 5), so requests are
clamped here rather than discovering the limits through rejections.

A NOTE ON THE AFFINITY UNITS, WHICH WE DO NOT PRETEND TO KNOW
------------------------------------------------------------
``affinity_pred_value`` is documented only as "the predicted log(IC50)". The
docs state neither the logarithm's base nor whether the IC50 is in molar or
micromolar, and the hosted schema's own tooltip calls pIC50 "kcal/mol", which is
dimensionally wrong. So this adapter converts to IC50 **only** from
``affinity_pic50``, where the conversion is unambiguous
(IC50[uM] = 10^(6 - pIC50)). When only ``affinity_pred_value`` is returned, it is
passed through raw in ``raw_metadata`` and the IC50 field stays empty. An
undocumented unit conversion silently applied to a number an expert reads off a
slide is exactly the kind of error that is never caught.
"""

from __future__ import annotations

import asyncio
import os

import httpx
import structlog

from ....schemas.demo import ConfidenceMetrics
from .base import ProviderError, ProviderResult, pic50_to_ic50_um

_log = structlog.get_logger(__name__)

DEFAULT_ENDPOINT = "https://health.api.nvidia.com/v1/biology/mit/boltz2/predict"
# Async completions come back as 202 + an `nvcf-reqid` header, polled here. This
# pattern is from NVIDIA's prototype script rather than the OpenAPI document.
NVCF_STATUS_URL = "https://api.nvcf.nvidia.com/v2/nvcf/pexec/status/{task_id}"

# Hosted-tier ceilings (self-hosted NIM allows more).
MAX_RECYCLING_STEPS = 6
MAX_DIFFUSION_SAMPLES = 5
LIGAND_ID = "L1"
POLYMER_ID = "A"


class NimCloudProvider:
    """Calls the hosted Boltz-2 endpoint over HTTPS."""

    name = "nim_cloud"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        endpoint: str | None = None,
        timeout_s: float = 300.0,
        poll_interval_s: float = 3.0,
        max_poll_attempts: int = 100,
    ) -> None:
        # The key is read from the environment and never logged, echoed in an
        # error, or sent anywhere but the Authorization header.
        self._api_key = api_key or os.environ.get("NGC_API_KEY", "")
        self._endpoint = endpoint or os.environ.get("BOLTZ_NIM_ENDPOINT", DEFAULT_ENDPOINT)
        self._timeout_s = timeout_s
        self._poll_interval_s = poll_interval_s
        self._max_poll_attempts = max_poll_attempts

    @property
    def configured(self) -> bool:
        return bool(self._api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            # Ask the gateway to hold the connection open rather than handing
            # back a 202 we then have to poll.
            "NVCF-POLL-SECONDS": "300",
        }

    @staticmethod
    def build_payload(
        *,
        sequence: str,
        smiles: str,
        recycling_steps: int,
        diffusion_samples: int,
    ) -> dict:
        """Assemble a request body that satisfies the hosted schema."""
        return {
            "polymers": [
                {
                    "id": POLYMER_ID,
                    "molecule_type": "protein",
                    "sequence": sequence,
                }
            ],
            "ligands": [
                {
                    "id": LIGAND_ID,
                    "smiles": smiles,
                    # Per-ligand flag; exactly one ligand per request may carry it.
                    "predict_affinity": True,
                }
            ],
            "recycling_steps": max(1, min(recycling_steps, MAX_RECYCLING_STEPS)),
            "diffusion_samples": max(1, min(diffusion_samples, MAX_DIFFUSION_SAMPLES)),
            "sampling_steps": 50,
            "step_scale": 1.638,
            "output_format": "mmcif",
        }

    @staticmethod
    def parse_response(payload: dict) -> ProviderResult:
        """Map the hosted response onto the provider-agnostic result type."""
        structures = payload.get("structures") or []
        confidences = payload.get("confidence_scores") or []

        # With several diffusion samples, report the most confident one rather
        # than the first - the array order is sample order, not rank.
        best = 0
        if len(confidences) > 1:
            best = max(range(len(confidences)), key=lambda i: confidences[i])

        def _at(key: str) -> float | None:
            values = payload.get(key) or []
            if not values:
                return None
            index = best if best < len(values) else 0
            value = values[index]
            return float(value) if value is not None else None

        mmcif: str | None = None
        if structures:
            index = best if best < len(structures) else 0
            mmcif = structures[index].get("structure")

        affinities = payload.get("affinities") or {}
        affinity = affinities.get(LIGAND_ID) or (
            next(iter(affinities.values())) if affinities else {}
        )

        def _affinity_at(key: str) -> float | None:
            values = affinity.get(key) if isinstance(affinity, dict) else None
            if isinstance(values, list) and values:
                return float(values[0])
            if isinstance(values, (int, float)):
                return float(values)
            return None

        probability = _affinity_at("affinity_probability_binary")
        pic50 = _affinity_at("affinity_pic50")
        pred_value = _affinity_at("affinity_pred_value")

        return ProviderResult(
            binding_probability_pct=(
                round(probability * 100.0, 1) if probability is not None else None
            ),
            predicted_pic50=round(pic50, 2) if pic50 is not None else None,
            # Only ever derived from pIC50 - see the module docstring.
            predicted_ic50_um=round(pic50_to_ic50_um(pic50), 4) if pic50 is not None else None,
            mmcif=mmcif,
            confidence=ConfidenceMetrics(
                iptm=_at("iptm_scores"),
                ptm=_at("ptm_scores"),
                plddt_mean=_at("complex_plddt_scores"),
                ligand_iptm=_at("ligand_iptm_scores"),
            ),
            provider="nim_cloud",
            sampling={
                "diffusion_samples": len(confidences) or 1,
                "selected_sample": best,
            },
            raw_metadata={
                "confidence_score": _at("confidence_scores"),
                # Raw, unconverted: the documentation does not define its base
                # or unit, so nothing downstream may treat it as an IC50.
                "affinity_pred_value_raw_log_ic50": pred_value,
            },
        )

    async def predict(
        self,
        *,
        sequence: str,
        smiles: str,
        recycling_steps: int = 3,
        diffusion_samples: int = 1,
    ) -> ProviderResult:
        if not self.configured:
            raise ProviderError(
                "NGC_API_KEY is not set - the hosted Boltz-2 endpoint cannot be called. "
                "Tab 3 should serve its cached complexes instead."
            )

        payload = self.build_payload(
            sequence=sequence,
            smiles=smiles,
            recycling_steps=recycling_steps,
            diffusion_samples=diffusion_samples,
        )

        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            response = await client.post(self._endpoint, json=payload, headers=self._headers())

            if response.status_code == 202:
                task_id = response.headers.get("nvcf-reqid")
                if not task_id:
                    raise ProviderError("endpoint returned 202 without an nvcf-reqid header")
                response = await self._poll(client, task_id)

            if response.status_code == 429:
                # Expected on the free tier. The caller falls back to the cache;
                # this is the failure mode the cache exists for.
                raise ProviderError(
                    "rate limited by the free NIM tier (HTTP 429) - serving the cached complex"
                )

            if response.status_code != 200:
                # Never echo the response body wholesale: it can contain the
                # request, and the request contains nothing secret today but
                # might tomorrow. Status plus the validation detail is enough.
                detail = ""
                if response.status_code == 422:
                    try:
                        detail = f" validation: {response.json().get('detail')}"
                    except ValueError:
                        detail = ""
                raise ProviderError(
                    f"Boltz-2 endpoint returned HTTP {response.status_code}{detail}"
                )

            return self.parse_response(response.json())

    async def _poll(self, client: httpx.AsyncClient, task_id: str) -> httpx.Response:
        """Poll the NVCF status endpoint until the job leaves 202."""
        url = NVCF_STATUS_URL.format(task_id=task_id)

        for attempt in range(self._max_poll_attempts):
            await asyncio.sleep(self._poll_interval_s)
            status = await client.get(url, headers=self._headers())
            if status.status_code != 202:
                return status
            _log.debug("boltz_nim_polling", task_id=task_id, attempt=attempt)

        raise ProviderError(
            f"Boltz-2 job {task_id} still pending after "
            f"{self._max_poll_attempts * self._poll_interval_s:.0f}s"
        )
