"""Target search + resolve flows.

``search`` is a fast read-through to UniProt's text-search endpoint with no
side effects. ``resolve`` aggregates UniProt + ChEMBL + (RCSB ∪ AlphaFold) and
persists the merged view into ``targets`` and ``structures`` so subsequent
calls (and the screen worker) can read from Postgres rather than re-hitting
external APIs.
"""

from __future__ import annotations

import structlog
from clients import (
    AlphaFoldClient,
    ChEMBLClient,
    NotFoundError,
    RCSBClient,
    StructureRef,
    UniProtClient,
    UniProtEntry,
)
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import Structure, StructureSource, Target
from ..schemas.targets import (
    TargetDetail,
    TargetDetailStructure,
    TargetSearchHit,
)

log = structlog.get_logger(__name__)


def _format_structure_label(ref: StructureRef) -> str:
    parts = [ref.pdb_id]
    if ref.has_ligand and ref.ligand_ids:
        parts.append(f"with bound {ref.ligand_ids[0]}")
    if ref.resolution is not None:
        parts.append(f"{ref.resolution:.2f} Å")
    return " — ".join(parts) if len(parts) > 1 else parts[0]


def _format_alphafold_label(uniprot: str, plddt: float | None) -> str:
    if plddt is None:
        return f"AlphaFold:{uniprot}"
    return f"AlphaFold:{uniprot} (avg pLDDT {plddt:.0f})"


async def search_targets(
    *,
    query: str,
    limit: int,
    uniprot: UniProtClient,
) -> list[TargetSearchHit]:
    entries = await uniprot.search(query, size=limit)
    return [
        TargetSearchHit(
            uniprot_accession=e.accession,
            gene_name=e.gene_name,
            organism=e.organism_scientific or e.organism_common,
            protein_name=e.protein_name,
        )
        for e in entries
    ]


async def _persist_target(session: AsyncSession, entry: UniProtEntry) -> None:
    """Upsert a UniProt entry into the ``targets`` table."""
    payload = {
        "uniprot_accession": entry.accession,
        "gene_name": entry.gene_name,
        "organism": entry.organism_scientific or entry.organism_common,
        "protein_name": entry.protein_name,
        "metadata_json": {
            "uniprot_id": entry.uniprot_id,
            "sequence_length": entry.sequence_length,
            "function": entry.function_summary,
            "diseases": [d.model_dump() for d in entry.diseases],
            "pfam_domains": [p.model_dump() for p in entry.pfam_domains],
        },
    }
    dialect = session.get_bind().dialect.name
    insert = pg_insert if dialect == "postgresql" else sqlite_insert
    stmt = insert(Target).values(**payload)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Target.uniprot_accession],
        set_={k: v for k, v in payload.items() if k != "uniprot_accession"},
    )
    await session.execute(stmt)


async def _persist_structure(
    session: AsyncSession,
    *,
    accession: str,
    pdb_id: str,
    source: StructureSource,
    resolution: float | None,
    has_ligand: bool,
    ligand_ids: list[str],
    metadata: dict | None = None,
) -> None:
    payload = {
        "pdb_id": pdb_id,
        "uniprot_accession": accession,
        "resolution": resolution,
        "has_ligand": has_ligand,
        "ligand_ids": list(ligand_ids),
        "source": source,
        "metadata_json": metadata or {},
    }
    dialect = session.get_bind().dialect.name
    insert = pg_insert if dialect == "postgresql" else sqlite_insert
    stmt = insert(Structure).values(**payload)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Structure.pdb_id],
        set_={k: v for k, v in payload.items() if k != "pdb_id"},
    )
    await session.execute(stmt)


async def resolve_target(
    *,
    accession: str,
    session: AsyncSession,
    uniprot: UniProtClient,
    chembl: ChEMBLClient,
    rcsb: RCSBClient,
    alphafold: AlphaFoldClient,
) -> TargetDetail:
    """Fetch + persist a complete target view (UniProt + ChEMBL + structures).

    Structures are sorted: co-crystals (with ligand) first, then apo PDB
    entries, then the AlphaFold prediction as last-resort fallback. Within
    each tier, sort by best resolution (lowest Å).
    """
    entry = await uniprot.get_by_accession(accession)
    await _persist_target(session, entry)

    chembl_target = None
    try:
        chembl_target = await chembl.get_target_by_uniprot(accession)
    except NotFoundError:
        log.info("chembl_target_not_found", accession=accession)

    import contextlib

    structure_refs: list[StructureRef] = []
    with contextlib.suppress(NotFoundError):
        structure_refs = await rcsb.find_structures_for_uniprot(accession)

    detail_structures: list[TargetDetailStructure] = []

    # Tier 1+2: RCSB structures, co-crystals before apo, best resolution first.
    structure_refs.sort(
        key=lambda r: (
            0 if r.has_ligand else 1,
            r.resolution if r.resolution is not None else 99.0,
        )
    )
    for ref in structure_refs:
        await _persist_structure(
            session,
            accession=accession,
            pdb_id=ref.pdb_id,
            source=StructureSource.rcsb,
            resolution=ref.resolution,
            has_ligand=ref.has_ligand,
            ligand_ids=list(ref.ligand_ids),
            metadata={"method": ref.method},
        )
        detail_structures.append(
            TargetDetailStructure(
                pdb_id=ref.pdb_id,
                source="rcsb",
                resolution=ref.resolution,
                has_ligand=ref.has_ligand,
                ligand_ids=list(ref.ligand_ids),
                label=_format_structure_label(ref),
            )
        )

    # Tier 3: AlphaFold fallback. Always offered when available so the UI can
    # still kick off a screen if there are no experimental structures.
    af = None
    with contextlib.suppress(NotFoundError):
        af = await alphafold.get_prediction(accession)
    if af is not None:
        af_pdb_id = f"AF-{accession}"
        await _persist_structure(
            session,
            accession=accession,
            pdb_id=af_pdb_id,
            source=StructureSource.alphafold,
            resolution=None,
            has_ligand=False,
            ligand_ids=[],
            metadata={
                "pdb_url": af.pdb_url,
                "cif_url": af.cif_url,
                "avg_plddt": af.avg_plddt,
                "version": af.latest_version,
            },
        )
        detail_structures.append(
            TargetDetailStructure(
                pdb_id=af_pdb_id,
                source="alphafold",
                resolution=None,
                has_ligand=False,
                ligand_ids=[],
                label=_format_alphafold_label(accession, af.avg_plddt),
            )
        )

    await session.commit()

    return TargetDetail(
        request_id="",  # filled in by the router
        uniprot_accession=entry.accession,
        gene_name=entry.gene_name,
        organism=entry.organism_scientific or entry.organism_common,
        protein_name=entry.protein_name,
        chembl_target_id=chembl_target.target_chembl_id if chembl_target else None,
        sequence_length=entry.sequence_length,
        function_text=entry.function_summary,
        diseases=[d.description for d in entry.diseases if d.description],
        pfam_domains=[p.name or p.pfam_id for p in entry.pfam_domains],
        structures=detail_structures,
    )


async def get_persisted_target(
    session: AsyncSession, accession: str
) -> Target | None:
    """Read-only lookup used by the worker — never hits external APIs."""
    result = await session.execute(
        select(Target).where(Target.uniprot_accession == accession)
    )
    return result.scalar_one_or_none()
