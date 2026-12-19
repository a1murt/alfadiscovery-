"""Self-hosted MIT ``boltz`` adapter - the Version 2 exit from the hosted tier.

Not implemented in v1, and deliberately so: the 48-hour sprint runs on one 24 GB
A10, where Boltz-2's ~16.5 GB alongside DreaMS, FIORA, ADMET-AI and TabPFN adds
up to ~30.5 GB and crashes with CUDA OOM. Offloading co-folding to the hosted
endpoint is what keeps local peak VRAM at ~14 GB.

What this file exists for is the migration contract. When Version 2 moves to
self-hosted inference - which it must, because the free hosted tier is licensed
for prototyping only - the change is:

    STRUCTURAL_PROVIDER=local_boltz2

and an implementation of ``predict`` here. No router, component or MCP tool
changes, because none of them has ever referenced a provider by name.

Implementation notes for whoever picks this up:
  * ``pip install boltz`` (MIT licence, github.com/jwohlwend/boltz) - no NVIDIA
    AI Enterprise licence, unlike self-hosting the NIM container.
  * Boltz-2 needs an MSA. Do NOT download the 2 TB ColabFold database onto the
    1.92 TB RAID-10 array; use the MSA server or a trimmed database.
  * Keep the returned mmCIF text and the affinity semantics identical to
    :mod:`boltz_nim`, including its refusal to convert ``affinity_pred_value``
    without a documented unit.
"""

from __future__ import annotations

from .base import ProviderError, ProviderResult


class LocalBoltzProvider:
    """Placeholder for self-hosted inference. Fails loudly, never silently."""

    name = "local_boltz2"

    @property
    def configured(self) -> bool:
        return False

    async def predict(
        self,
        *,
        sequence: str,
        smiles: str,
        recycling_steps: int = 3,
        diffusion_samples: int = 1,
    ) -> ProviderResult:
        raise ProviderError(
            "STRUCTURAL_PROVIDER=local_boltz2 is the Version 2 path and is not implemented "
            "in v1. Set STRUCTURAL_PROVIDER=nim_cloud, or serve the cached complexes."
        )
