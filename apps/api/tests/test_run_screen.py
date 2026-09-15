"""End-to-end orchestration test: run_screen against fakes (no Modal, no network).

We:

* Seed a target + structure + screen row.
* Patch the ChEMBL client used inside _fetch_bioactivities (it constructs its
  own client via ``ChEMBLClient()``) and the receptor-PDB downloader.
* Set ``ENABLE_MODAL_DISPATCH=false`` (already done in conftest) so the Modal
  call is a no-op returning ``[]``.
* Inject a fake "modal returned poses" payload by monkeypatching the dispatch
  helper so we exercise the rescore-write phase.

Asserts the screen ends up in status ``done`` with poses persisted.
"""

from __future__ import annotations

import uuid

import pytest
from app.config import get_settings
from app.db import Pose, Screen, ScreenStatus
from app.db.base import init_engine
from app.workers import run_screen as run_screen_module


@pytest.fixture
def patch_external(monkeypatch, session_factory):
    """Patch ChEMBLClient + receptor download + Modal dispatch."""
    # Worker uses get_session_factory() which reads the global; point it at
    # the test factory instead.
    init_engine(url=str(session_factory.kw["bind"].url))

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        async def get_target_by_uniprot(self, accession):
            from clients import ChEMBLTarget

            return ChEMBLTarget(
                target_chembl_id="CHEMBL203",
                pref_name="EGFR",
                organism="Homo sapiens",
                target_type="SINGLE PROTEIN",
                uniprot_accession=accession,
            )

        async def get_activities(self, target_id, limit=500):
            from clients import Activity

            return [
                Activity(
                    activity_id=1,
                    molecule_chembl_id="CHEMBL939",
                    canonical_smiles="COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1",
                    standard_type="IC50",
                    standard_relation="=",
                    standard_value=33.0,
                    standard_units="nM",
                    pchembl_value=7.48,
                    target_chembl_id=target_id,
                ),
            ]

    monkeypatch.setattr(run_screen_module, "ChEMBLClient", _FakeClient)

    async def _fake_download(structure, settings):
        return b"HEADER FAKE PDB\nEND\n"

    monkeypatch.setattr(run_screen_module, "_download_receptor", _fake_download)

    async def _fake_dock(receptor_pdb, ligands, *, settings, on_progress=None):
        from app.services.docking import DockingRun

        if on_progress is not None:
            await on_progress(len(ligands), len(ligands))
        return DockingRun(
            backend="gnina_http",
            results=[
                {
                    "ligand_id": lig["chembl_id"],
                    "error": None,
                    "poses": [
                        {
                            "rank": 1,
                            "diffdock_confidence": None,
                            "gnina_cnn_affinity": 8.31,
                            "gnina_cnn_score": 0.81,
                            "vina_affinity_kcal_mol": -9.2,
                            "pose_sdf": "fake-sdf\n$$$$\n",
                        }
                    ],
                }
                for lig in ligands
            ],
        )

    monkeypatch.setattr(run_screen_module, "dock_ligands", _fake_dock)


async def test_run_screen_end_to_end(
    patch_external, session_factory, seeded_target
):
    from sqlalchemy import select

    # Seed a queued screen.
    screen_id = uuid.uuid4()
    async with session_factory() as s:
        s.add(
            Screen(
                id=screen_id,
                uniprot_accession="P00533",
                selected_structure_id="1M17",
                status=ScreenStatus.queued,
                config_json={"max_compounds": 5},
                progress_json={},
            )
        )
        await s.commit()

    settings = get_settings()
    settings_dict = settings.model_dump()
    ctx = {"settings": settings}

    result = await run_screen_module.run_screen(ctx, str(screen_id))
    assert result["ok"] is True
    assert result["docked"] >= 1

    async with session_factory() as s:
        screen = await s.get(Screen, screen_id)
        assert screen is not None
        assert screen.status == ScreenStatus.done
        assert screen.completed_at is not None
        poses = (await s.execute(select(Pose).where(Pose.screen_id == screen_id))).scalars().all()
        assert len(poses) >= 1
        assert poses[0].gnina_cnn_affinity == 8.31

    # Sanity: settings round-tripped.
    assert "database_url" in settings_dict
