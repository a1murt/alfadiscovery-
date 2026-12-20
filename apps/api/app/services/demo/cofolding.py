"""Tab 3 - cache-first co-folding with a live-inference toggle.

THE RULE THAT KEEPS A LIVE DEMO ALIVE
-------------------------------------
Pre-run the flagship (target, ligand) pairs and serve them from disk; offer a
"Re-Run Live Inference" button for the expert who wants to watch it happen.
Cached pairs render instantly, and the free NIM tier's rate limit can only ever
cost the optional button, never the walkthrough.

So the order of preference is: cache, then live, then an honest empty state.
What it never does is fail. If the cache misses and the endpoint is unreachable,
Tab 3 says "not computed" - it does not show a plausible-looking structure from
somewhere else.

Cache keys are content-addressed on ``(target_id, canonical SMILES,
provider-independent pipeline version)``. Canonicalising the SMILES first means
the same molecule written two ways hits the same cache entry.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import structlog

from ...schemas.demo import (
    CoFoldingResponse,
    ComputeBackend,
    ConfidenceMetrics,
    DataSource,
    DemoMeta,
    TargetSummary,
)
from . import chemistry
from .fixtures import DemoBundle
from .providers import (
    CACHE_PROVIDER_NAME,
    GuardrailViolation,
    ProviderError,
    ProviderResult,
    StructuralProvider,
    check_guardrails,
)

_log = structlog.get_logger(__name__)

# Bump to invalidate every cached complex at once (e.g. after changing how a
# construct is trimmed). Independent of which provider produced the entry.
COFOLDING_VERSION = "v1"


def cache_key(target_id: str, canonical_smiles: str) -> str:
    digest = hashlib.sha256(
        f"{target_id}|{canonical_smiles}|{COFOLDING_VERSION}".encode()
    ).hexdigest()
    return digest[:16]


def _cache_paths(data_dir: Path, key: str) -> tuple[Path, Path]:
    directory = data_dir / "precomputed" / "boltz"
    return directory / f"{key}.json", directory / f"{key}.mmcif"


def read_cache(data_dir: Path, key: str) -> tuple[dict, str | None] | None:
    meta_path, mmcif_path = _cache_paths(data_dir, key)
    if not meta_path.is_file():
        return None
    with meta_path.open(encoding="utf-8") as fh:
        meta = json.load(fh)
    mmcif = mmcif_path.read_text(encoding="utf-8") if mmcif_path.is_file() else None
    return meta, mmcif


def write_cache(
    data_dir: Path,
    key: str,
    *,
    target_id: str,
    canonical_smiles: str,
    result: ProviderResult,
) -> Path:
    """Persist a live result so the next request - and the demo - is instant."""
    meta_path, mmcif_path = _cache_paths(data_dir, key)
    meta_path.parent.mkdir(parents=True, exist_ok=True)

    meta = {
        "cache_key": key,
        "target_id": target_id,
        "canonical_smiles": canonical_smiles,
        "cofolding_version": COFOLDING_VERSION,
        "provider": result.provider,
        "binding_probability_pct": result.binding_probability_pct,
        "predicted_pic50": result.predicted_pic50,
        "predicted_ic50_um": result.predicted_ic50_um,
        "confidence": result.confidence.model_dump(),
        "sampling": result.sampling,
        "raw_metadata": result.raw_metadata,
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if result.mmcif:
        mmcif_path.write_text(result.mmcif, encoding="utf-8")

    return mmcif_path


def _sequence_for(target: TargetSummary, data_dir: Path) -> str | None:
    """Read the construct's sequence, which seed_demo.py fetched from UniProt.

    Returns None when the seed has not run. Tab 3 then cannot call live
    inference - and must say so rather than sending a placeholder sequence.
    """
    path = data_dir / "sequences" / f"{target.uniprot_accession}.fasta"
    if not path.is_file():
        return None

    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    sequence = "".join(line for line in lines if line and not line.startswith(">"))
    if not sequence:
        return None

    start, end = target.residue_span
    # FASTA is the full chain; the construct is the trimmed domain. Slicing with
    # 1-based inclusive bounds is what keeps the request under 600 aa.
    construct = sequence[start - 1 : end]
    return construct or None


async def cofold(
    *,
    request_id: str,
    bundle: DemoBundle,
    target_id: str,
    smiles: str | None = None,
    molecule_id: str | None = None,
    force_live: bool = False,
    provider: StructuralProvider | None = None,
    data_dir: Path,
) -> CoFoldingResponse:
    """Serve a protein-ligand complex: cache first, live on request."""
    started = time.perf_counter()

    target = bundle.targets.get(target_id)
    if target is None:
        raise KeyError(target_id)

    if molecule_id:
        molecule = bundle.molecules.get(molecule_id)
        if molecule is None:
            raise KeyError(molecule_id)
        smiles = molecule.canonical_smiles
    if not smiles:
        raise ValueError("either molecule_id or smiles is required")

    canonical = chemistry.canonical_smiles(smiles)
    heavy_atoms = chemistry.heavy_atom_count(canonical)

    # Guardrails run before anything else - including before a cache read, so a
    # payload that could never have been submitted cannot be served from cache
    # either.
    guardrails = check_guardrails(
        heavy_atoms=heavy_atoms,
        target_residues=target.sequence_length,
    )

    key = cache_key(target_id, canonical)
    notes: list[str] = []
    cached = read_cache(data_dir, key)

    use_cache = cached is not None and not force_live
    result: ProviderResult | None = None
    data_source = DataSource.CURATED_DEMO
    backend = ComputeBackend.FIXTURE
    provider_name = CACHE_PROVIDER_NAME
    mmcif_available = False

    if use_cache:
        meta, mmcif = cached
        result = ProviderResult(
            binding_probability_pct=meta.get("binding_probability_pct"),
            predicted_pic50=meta.get("predicted_pic50"),
            predicted_ic50_um=meta.get("predicted_ic50_um"),
            mmcif=mmcif,
            confidence=ConfidenceMetrics(**(meta.get("confidence") or {})),
            provider=CACHE_PROVIDER_NAME,
            sampling=meta.get("sampling") or {},
            raw_metadata=meta.get("raw_metadata") or {},
        )
        data_source = DataSource.CACHE
        provider_name = CACHE_PROVIDER_NAME
        mmcif_available = mmcif is not None
        notes.append(
            f"Served from the pre-computed cache (originally produced by "
            f"{meta.get('provider', 'unknown')}). Use force_live=true to re-run inference."
        )
    else:
        sequence = _sequence_for(target, data_dir)
        if provider is None:
            notes.append("No structural provider is configured (STRUCTURAL_PROVIDER).")
        elif sequence is None:
            notes.append(
                f"No sequence on disk for {target.uniprot_accession}: run "
                "scripts/seed_demo.py to fetch it from UniProt. Live inference cannot be "
                "called without the real construct sequence."
            )
        else:
            try:
                result = await provider.predict(sequence=sequence, smiles=canonical)
                data_source = DataSource.LIVE_INFERENCE
                backend = (
                    ComputeBackend.NIM_CLOUD
                    if result.provider == "nim_cloud"
                    else ComputeBackend.LOCAL_BOLTZ2
                )
                provider_name = result.provider
                mmcif_available = result.mmcif is not None
                write_cache(
                    data_dir,
                    key,
                    target_id=target_id,
                    canonical_smiles=canonical,
                    result=result,
                )
                notes.append("Live inference; the result has been cached for subsequent requests.")
            except ProviderError as exc:
                # Degrade to the cache if one exists, otherwise to an honest
                # empty state. Never to a fabricated structure.
                _log.warning("cofolding_live_failed", target_id=target_id, error=str(exc))
                notes.append(f"Live inference failed: {exc}")
                if cached is not None:
                    meta, mmcif = cached
                    result = ProviderResult(
                        binding_probability_pct=meta.get("binding_probability_pct"),
                        predicted_pic50=meta.get("predicted_pic50"),
                        predicted_ic50_um=meta.get("predicted_ic50_um"),
                        mmcif=mmcif,
                        confidence=ConfidenceMetrics(**(meta.get("confidence") or {})),
                        provider=CACHE_PROVIDER_NAME,
                        sampling=meta.get("sampling") or {},
                        raw_metadata=meta.get("raw_metadata") or {},
                    )
                    data_source = DataSource.CACHE
                    mmcif_available = mmcif is not None
                    notes.append("Fell back to the cached complex.")

    if result is None:
        # Not curated_demo: nothing was curated, computed or cached. The empty
        # state gets its own provenance so a caller that reads only data_source
        # still learns there is no answer here.
        data_source = DataSource.UNAVAILABLE
        notes.append(
            "No structure for this pair: it is not in the pre-computed cache and live "
            "inference was unavailable. Nothing is being shown in the 3D viewer because "
            "there is nothing to show."
        )

    runtime_ms = int((time.perf_counter() - started) * 1000)

    return CoFoldingResponse(
        request_id=request_id,
        target_id=target_id,
        gene_name=target.gene_name,
        molecule_id=molecule_id,
        smiles=canonical,
        binding_probability_pct=result.binding_probability_pct if result else None,
        predicted_pic50=result.predicted_pic50 if result else None,
        predicted_ic50_um=result.predicted_ic50_um if result else None,
        mmcif_path=str(_cache_paths(data_dir, key)[1]) if mmcif_available else None,
        mmcif_url=f"/v1/discovery/structures/{key}.mmcif" if mmcif_available else None,
        confidence=result.confidence if result else ConfidenceMetrics(),
        guardrails=guardrails,
        provider=provider_name,
        sampling=result.sampling if result else {},
        meta=DemoMeta(
            data_source=data_source,
            backend=backend,
            runtime_ms=runtime_ms,
            cache_key=key,
            pending_precompute=result is None,
            notes=notes,
        ),
    )


__all__ = ["COFOLDING_VERSION", "GuardrailViolation", "cache_key", "cofold", "write_cache"]
