"""Shared test plumbing.

* SQLite-in-file async engine per test session, schema built via
  ``Base.metadata.create_all`` (alembic is tested separately).
* ``app`` fixture wires dependency overrides for the DB session, external
  API clients (UniProt/ChEMBL/RCSB/AlphaFold), and the arq queue.
* ``client`` fixture: ``httpx.AsyncClient`` against the wired app.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from app.api.v1 import deps as v1_deps
from app.config import get_settings
from app.db import Base
from app.db.base import get_session
from app.main import create_app
from clients import (
    Activity,
    AlphaFoldPrediction,
    ChEMBLTarget,
    DiseaseAssociation,
    PfamDomain,
    StructureMetadata,
    StructureRef,
    UniProtEntry,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure get_settings sees a deterministic config.
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379")
os.environ.setdefault("ENABLE_MODAL_DISPATCH", "false")


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def engine() -> AsyncIterator:
    # File-backed (not :memory:) so the worker + the request handler share state
    # — :memory: is per-connection in SQLite.
    tmp = Path(tempfile.mkdtemp())
    url = f"sqlite+aiosqlite:///{tmp / 'test.db'}"
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def session(session_factory) -> AsyncIterator[AsyncSession]:
    async with session_factory() as s:
        yield s


# ---------------------------------------------------------------------------
# Fake clients (subset, just enough surface for the routes we test)
# ---------------------------------------------------------------------------


class FakeUniProtClient:
    async def search(self, query: str, size: int = 10, *, reviewed_only: bool = False):
        return [
            UniProtEntry(
                accession="P00533",
                uniprot_id="EGFR_HUMAN",
                gene_name="EGFR",
                gene_synonyms=["ERBB1"],
                protein_name="Epidermal growth factor receptor",
                organism_scientific="Homo sapiens",
                organism_common="Human",
                taxon_id=9606,
                sequence="MRPSGTAGAALLALLAALCPASRA",
                sequence_length=1210,
                function_summary="Receptor tyrosine kinase.",
                pfam_domains=[PfamDomain(pfam_id="PF07714", name="Pkinase_Tyr")],
                diseases=[
                    DiseaseAssociation(
                        disease_id="DI-12345",
                        accession="MIM:211980",
                        description="Lung cancer",
                    )
                ],
            )
        ]

    async def get_by_accession(self, accession: str):
        entries = await self.search(accession)
        return entries[0]

    async def aclose(self):  # pragma: no cover - parity with real client
        pass


class FakeChEMBLClient:
    async def get_target_by_uniprot(self, accession: str):
        return ChEMBLTarget(
            target_chembl_id="CHEMBL203",
            pref_name="Epidermal growth factor receptor",
            organism="Homo sapiens",
            target_type="SINGLE PROTEIN",
            uniprot_accession=accession,
        )

    async def get_activities(self, target_id: str, limit: int = 500):
        return [
            Activity(
                activity_id=1,
                molecule_chembl_id="CHEMBL939",  # gefitinib
                canonical_smiles="COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1",
                standard_type="IC50",
                standard_relation="=",
                standard_value=33.0,
                standard_units="nM",
                pchembl_value=7.48,
                target_chembl_id=target_id,
            ),
        ]

    async def aclose(self):  # pragma: no cover
        pass


class FakeRCSBClient:
    async def find_structures_for_uniprot(self, accession: str):
        return [
            StructureRef(
                pdb_id="1M17",
                has_ligand=True,
                resolution=2.6,
                ligand_ids=["AQ4"],
                method="X-RAY DIFFRACTION",
            ),
            StructureRef(
                pdb_id="2ITX",
                has_ligand=False,
                resolution=2.98,
                ligand_ids=[],
                method="X-RAY DIFFRACTION",
            ),
        ]

    async def get_structure_metadata(self, pdb_id: str):
        return StructureMetadata(
            pdb_id=pdb_id, resolution=2.6, method="X-RAY DIFFRACTION",
            chains=["A"], ligand_ids=["AQ4"], has_ligand=True,
        )

    async def download_pdb(self, pdb_id: str):
        return b"HEADER FAKE"

    async def aclose(self):  # pragma: no cover
        pass


class FakeAlphaFoldClient:
    async def get_prediction(self, accession: str):
        return AlphaFoldPrediction(
            entry_id=f"AF-{accession}",
            uniprot_accession=accession,
            pdb_url=f"https://example.invalid/{accession}.pdb",
            cif_url=f"https://example.invalid/{accession}.cif",
            avg_plddt=87.4,
            uniprot_start=1,
            uniprot_end=1210,
            latest_version=4,
        )

    async def download_pdb(self, accession: str):
        return b"HEADER FAKE"

    async def aclose(self):  # pragma: no cover
        pass


# ---------------------------------------------------------------------------
# Stub Arq queue (records jobs without touching Redis)
# ---------------------------------------------------------------------------


class FakeArqRedis:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, tuple, dict]] = []
        self.counters: dict[str, int] = {}

    async def incr(self, key: str) -> int:
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def enqueue_job(self, function, *args, **kwargs):
        self.jobs.append((function, args, kwargs))

        class _Job:
            job_id = "stub"

        return _Job()

    async def aclose(self):  # pragma: no cover
        pass


# ---------------------------------------------------------------------------
# App fixture with all overrides wired
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_queue() -> FakeArqRedis:
    return FakeArqRedis()


@pytest_asyncio.fixture
async def app(session_factory, fake_queue):
    # Reset the cached settings so env mutations from above are picked up.
    get_settings.cache_clear()
    app = create_app()

    async def _override_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as s:
            try:
                yield s
            except Exception:
                await s.rollback()
                raise

    async def _override_uniprot():
        yield FakeUniProtClient()

    async def _override_chembl():
        yield FakeChEMBLClient()

    async def _override_rcsb():
        yield FakeRCSBClient()

    async def _override_alphafold():
        yield FakeAlphaFoldClient()

    async def _override_queue():
        yield fake_queue

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[v1_deps.uniprot_client] = _override_uniprot
    app.dependency_overrides[v1_deps.chembl_client] = _override_chembl
    app.dependency_overrides[v1_deps.rcsb_client] = _override_rcsb
    app.dependency_overrides[v1_deps.alphafold_client] = _override_alphafold
    app.dependency_overrides[v1_deps.arq_pool] = _override_queue

    yield app


@pytest_asyncio.fixture
async def client(app) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


# ---------------------------------------------------------------------------
# Convenience seeding for screen + pose tests
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def seeded_target(session) -> dict:
    from app.db import Structure, StructureSource, Target

    target = Target(
        uniprot_accession="P00533",
        gene_name="EGFR",
        organism="Homo sapiens",
        protein_name="Epidermal growth factor receptor",
        metadata_json={"chembl_target_id": "CHEMBL203"},
    )
    structure = Structure(
        pdb_id="1M17",
        uniprot_accession="P00533",
        resolution=2.6,
        has_ligand=True,
        ligand_ids=["AQ4"],
        source=StructureSource.rcsb,
        metadata_json={"method": "X-RAY DIFFRACTION"},
    )
    session.add_all([target, structure])
    await session.commit()
    return {"target": target, "structure": structure}


@pytest_asyncio.fixture
async def seeded_screen_with_results(session, seeded_target) -> dict:
    """A finished screen with one compound + 3 ranked poses (inline SDF)."""
    from app.db import Compound, Pose, Screen, ScreenCompound, ScreenStatus

    screen_id = uuid.uuid4()
    screen = Screen(
        id=screen_id,
        uniprot_accession="P00533",
        selected_structure_id="1M17",
        status=ScreenStatus.done,
        config_json={"max_compounds": 50},
        progress_json={"compounds_total": 1, "compounds_processed": 1},
        completed_at=datetime.now(UTC),
    )
    compound = Compound(
        chembl_id="CHEMBL939",
        canonical_smiles="COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1",
        mw=446.9,
        qed=0.52,
        sa_score=2.34,
        lipinski_pass=True,
        pains_flags=[],
        descriptors={"mw": 446.9, "qed": 0.52},
    )
    sc = ScreenCompound(
        screen_id=screen_id,
        compound_id="CHEMBL939",
        known_ic50_nm=33.0,
        known_source="ChEMBL",
    )
    sample_sdf = (
        "fake\n  RDKit\n\n  3  2  0  0  0  0  0  0  0  0999 V2000\n"
        "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "    1.0000    0.0000    0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "    2.0000    0.0000    0.0000 N   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "  1  2  1  0\n  2  3  1  0\nM  END\n$$$$\n"
    )
    poses = [
        Pose(
            id=uuid.uuid4(),
            screen_id=screen_id,
            compound_id="CHEMBL939",
            rank=i,
            diffdock_confidence=0.5 - 0.1 * (i - 1),
            gnina_cnn_affinity=8.0 - 0.2 * (i - 1),
            gnina_cnn_score=0.8 - 0.05 * (i - 1),
            pose_sdf_ref=f"s3://dockbench/screens/{screen_id}/{i}.sdf",
            pose_sdf_inline=sample_sdf,
        )
        for i in range(1, 4)
    ]
    session.add_all([screen, compound, sc, *poses])
    await session.commit()
    return {"screen_id": screen_id}
