"""The structural-provider seam: protocol, guardrails and result type."""

from __future__ import annotations

from typing import Protocol

from ....schemas.demo import ConfidenceMetrics, StructuralGuardrails

CACHE_PROVIDER_NAME = "cache"

# Payload guardrails, hard-coded per the spec's non-negotiable rules. Checked
# before a request leaves the building, because a 128-heavy-atom limit enforced
# by the remote endpoint costs a rate-limited retry on stage, while the same
# limit enforced here costs nothing.
HEAVY_ATOM_LIMIT = 128
TARGET_RESIDUE_LIMIT = 600
AFFINITY_LIGANDS_PER_CALL = 1


class ProviderError(RuntimeError):
    """The backend could not produce a structure."""


class GuardrailViolation(ValueError):
    """The request would have violated a Boltz-2 payload limit."""

    def __init__(self, message: str, guardrails: StructuralGuardrails) -> None:
        super().__init__(message)
        self.guardrails = guardrails


class ProviderResult:
    """What a structural backend returns, independent of which backend it was."""

    __slots__ = (
        "binding_probability_pct",
        "predicted_pic50",
        "predicted_ic50_um",
        "mmcif",
        "confidence",
        "provider",
        "sampling",
        "raw_metadata",
    )

    def __init__(
        self,
        *,
        binding_probability_pct: float | None,
        predicted_pic50: float | None,
        predicted_ic50_um: float | None,
        mmcif: str | None,
        confidence: ConfidenceMetrics,
        provider: str,
        sampling: dict[str, int],
        raw_metadata: dict | None = None,
    ) -> None:
        self.binding_probability_pct = binding_probability_pct
        self.predicted_pic50 = predicted_pic50
        self.predicted_ic50_um = predicted_ic50_um
        self.mmcif = mmcif
        self.confidence = confidence
        self.provider = provider
        self.sampling = sampling
        self.raw_metadata = raw_metadata or {}


def check_guardrails(*, heavy_atoms: int, target_residues: int) -> StructuralGuardrails:
    """Validate a payload. Raises :class:`GuardrailViolation` if it fails."""
    guardrails = StructuralGuardrails(
        heavy_atoms=heavy_atoms,
        heavy_atom_limit=HEAVY_ATOM_LIMIT,
        target_residues=target_residues,
        target_residue_limit=TARGET_RESIDUE_LIMIT,
        affinity_ligands=AFFINITY_LIGANDS_PER_CALL,
        passed=heavy_atoms <= HEAVY_ATOM_LIMIT and target_residues <= TARGET_RESIDUE_LIMIT,
    )

    if not guardrails.passed:
        reasons = []
        if heavy_atoms > HEAVY_ATOM_LIMIT:
            reasons.append(f"{heavy_atoms} heavy atoms exceeds the limit of {HEAVY_ATOM_LIMIT}")
        if target_residues > TARGET_RESIDUE_LIMIT:
            reasons.append(
                f"{target_residues} residues exceeds the limit of {TARGET_RESIDUE_LIMIT}"
            )
        raise GuardrailViolation("; ".join(reasons), guardrails)

    return guardrails


def pic50_to_ic50_um(pic50: float) -> float:
    """pIC50 -> IC50 in micromolar. IC50 = 10^-pIC50 M = 10^(6-pIC50) uM."""
    return float(10.0 ** (6.0 - pic50))


class StructuralProvider(Protocol):
    """Anything that can co-fold a ligand into a target and score the binding."""

    name: str

    async def predict(
        self,
        *,
        sequence: str,
        smiles: str,
        recycling_steps: int = 3,
        diffusion_samples: int = 1,
    ) -> ProviderResult:
        """Return a complex structure and an affinity estimate."""
        ...
