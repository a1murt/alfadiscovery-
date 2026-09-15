"""Target search + resolve flows.

``search`` is a fast read-through to UniProt's text-search endpoint with no
side effects. ``resolve`` aggregates UniProt + ChEMBL + (RCSB ∪ AlphaFold) and
persists the merged view into ``targets`` and ``structures`` so subsequent
calls (and the screen worker) can read from Postgres rather than re-hitting
external APIs.
"""

from __future__ import annotations

import structlog
from chem.pocket import NON_LIGAND_RESNAMES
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

HUMAN_TAXON_ID = 9606


def _drug_like_ligands(ligand_ids: list[str]) -> list[str]:
    """Bound components that could be the ligand of interest.

    RCSB lists every non-polymer — ions, glycans, buffers, co-factors — so a
    raw ``has_ligand`` marks e.g. an EGFR ectodomain with only NAG as a
    "co-crystal". Those are dropped here for ranking and display; the stored
    ``has_ligand`` keeps the raw value.
    """
    return [lig for lig in ligand_ids if lig.upper() not in NON_LIGAND_RESNAMES]


def _format_structure_label(ref: StructureRef) -> str:
    parts = [ref.pdb_id]
    ligands = _drug_like_ligands(ref.ligand_ids)
    if ligands:
        parts.append(f"with bound {ligands[0]}")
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
    # Reviewed (Swiss-Prot) entries first, human on top: a bare gene symbol
    # like "EGFR" otherwise lists honeybee and mouse orthologs above P00533.
    entries = await uniprot.search(query, size=limit, reviewed_only=True)
    if not entries:
        entries = await uniprot.search(query, size=limit)
    entries = sorted(entries, key=lambda e: e.taxon_id != HUMAN_TAXON_ID)
    return [
        TargetSearchHit(
            uniprot_accession=e.accession,
            gene_name=e.gene_name,
            organism=e.organism_scientific or e.organism_common,
            protein_name=e.protein_name,
        )
        for e in entries
    ]


async def _persist_target(
    session: AsyncSession,
    entry: UniProtEntry,
    *,
    chembl_target_id: str | None,
) -> None:
    """Upsert a UniProt entry into the ``targets`` table.

    ``chembl_target_id`` is stowed in metadata_json so the screen worker can
    skip a redundant ChEMBL lookup later. ``run_screen.py`` reads it from
    ``target.metadata_json["chembl_target_id"]``.
    """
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
            "chembl_target_id": chembl_target_id,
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


async def _load_target_from_db(
    session: AsyncSession, accession: str
) -> TargetDetail | None:
    """Build a full TargetDetail from the persisted rows, or return None.

    A target is considered "fully resolved" iff it has a Target row AND at
    least one Structure row (even if just the AlphaFold fallback). A bare
    Target row alone means a previous resolve crashed mid-flight, so we
    refuse the cache and let the caller redo the external fetches.
    """
    target = await session.get(Target, accession)
    if target is None:
        return None
    structs_q = select(Structure).where(Structure.uniprot_accession == accession)
    structures = list((await session.execute(structs_q)).scalars())
    if not structures:
        return None

    meta = target.metadata_json or {}
    detail_structures: list[TargetDetailStructure] = []
    # Reorder same way the live path does: co-crystals → apo → AlphaFold,
    # within each tier by best resolution.
    def _sort_key(s: Structure) -> tuple:
        if s.source == StructureSource.alphafold:
            tier = 2
        elif _drug_like_ligands(s.ligand_ids or []):
            tier = 0
        else:
            tier = 1
        return (tier, s.resolution if s.resolution is not None else 99.0)

    for s in sorted(structures, key=_sort_key):
        if s.source == StructureSource.alphafold:
            label = _format_alphafold_label(
                accession, (s.metadata_json or {}).get("avg_plddt")
            )
            source = "alphafold"
        else:
            label_parts = [s.pdb_id]
            ligands = _drug_like_ligands(s.ligand_ids or [])
            if ligands:
                label_parts.append(f"with bound {ligands[0]}")
            if s.resolution is not None:
                label_parts.append(f"{s.resolution:.2f} Å")
            label = " — ".join(label_parts) if len(label_parts) > 1 else label_parts[0]
            source = "rcsb"
        detail_structures.append(
            TargetDetailStructure(
                pdb_id=s.pdb_id,
                source=source,
                resolution=s.resolution,
                has_ligand=bool(_drug_like_ligands(s.ligand_ids or [])),
                ligand_ids=_drug_like_ligands(s.ligand_ids or []),
                label=label,
            )
        )

    diseases_raw = meta.get("diseases") or []
    pfam_raw = meta.get("pfam_domains") or []
    return TargetDetail(
        request_id="",  # filled in by the router
        uniprot_accession=target.uniprot_accession,
        gene_name=target.gene_name,
        organism=target.organism,
        protein_name=target.protein_name,
        chembl_target_id=meta.get("chembl_target_id"),
        sequence_length=meta.get("sequence_length"),
        function_text=meta.get("function"),
        diseases=[d["description"] for d in diseases_raw if d.get("description")],
        pfam_domains=[p.get("name") or p.get("pfam_id") for p in pfam_raw],
        structures=detail_structures,
    )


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

    First checks the local DB — for human EGFR a fresh resolve fans out into
    ~50 parallel RCSB metadata calls plus UniProt/ChEMBL/AlphaFold, taking
    10–30 s and rate-limiting RCSB. Once a target has been resolved once,
    every subsequent visit is a single Postgres query.

    Structures are sorted: co-crystals (with ligand) first, then apo PDB
    entries, then the AlphaFold prediction as last-resort fallback. Within
    each tier, sort by best resolution (lowest Å).
    """
    cached = await _load_target_from_db(session, accession)
    if cached is not None:
        log.info("target_resolve_cache_hit", accession=accession)
        return cached
    log.info("target_resolve_cache_miss", accession=accession)

    entry = await uniprot.get_by_accession(accession)

    chembl_target = None
    try:
        chembl_target = await chembl.get_target_by_uniprot(accession)
    except NotFoundError:
        log.info("chembl_target_not_found", accession=accession)

    await _persist_target(
        session,
        entry,
        chembl_target_id=chembl_target.target_chembl_id if chembl_target else None,
    )

    import contextlib

    structure_refs: list[StructureRef] = []
    with contextlib.suppress(NotFoundError):
        structure_refs = await rcsb.find_structures_for_uniprot(accession)

    detail_structures: list[TargetDetailStructure] = []

    # Tier 1+2: RCSB structures, co-crystals before apo, best resolution first.
    structure_refs.sort(
        key=lambda r: (
            0 if _drug_like_ligands(r.ligand_ids) else 1,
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
                has_ligand=bool(_drug_like_ligands(ref.ligand_ids)),
                ligand_ids=_drug_like_ligands(ref.ligand_ids),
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
