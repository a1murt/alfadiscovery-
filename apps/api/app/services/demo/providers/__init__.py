"""Swappable structural-prediction backends for Tab 3.

THE ZERO-LOCK-IN RULE
---------------------
Every Boltz-2 call in this platform goes through :class:`StructuralProvider`.
Nothing else in the codebase - no router, no frontend component, no MCP tool -
knows that NVIDIA NIM exists. Switching Version 2 to the self-hosted,
MIT-licensed ``boltz`` package is therefore one environment variable, not a
refactor:

    STRUCTURAL_PROVIDER=nim_cloud     # v1: free hosted prototyping tier
    STRUCTURAL_PROVIDER=local_boltz2  # v2: self-hosted, no licence cost

That matters commercially, not just architecturally: the free hosted tier is
for prototyping and demos only, so a platform that cannot leave it cannot be
sold. Keeping the seam at exactly one file is what makes the migration
credible.
"""

from __future__ import annotations

from .base import (
    CACHE_PROVIDER_NAME,
    GuardrailViolation,
    ProviderError,
    ProviderResult,
    StructuralProvider,
    check_guardrails,
)
from .boltz_local import LocalBoltzProvider
from .boltz_nim import NimCloudProvider

__all__ = [
    "CACHE_PROVIDER_NAME",
    "GuardrailViolation",
    "LocalBoltzProvider",
    "NimCloudProvider",
    "ProviderError",
    "ProviderResult",
    "StructuralProvider",
    "check_guardrails",
    "get_provider",
]


def get_provider(name: str) -> StructuralProvider:
    """Resolve ``STRUCTURAL_PROVIDER`` to an implementation."""
    providers: dict[str, type[StructuralProvider]] = {
        "nim_cloud": NimCloudProvider,
        "local_boltz2": LocalBoltzProvider,
    }
    try:
        return providers[name]()
    except KeyError as exc:
        raise ProviderError(
            f"unknown STRUCTURAL_PROVIDER {name!r}; known: {sorted(providers)}"
        ) from exc
