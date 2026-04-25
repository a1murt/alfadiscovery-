from __future__ import annotations

import re

import pytest

from clients import ChEMBLClient, ClientError


async def test_get_target_by_uniprot(httpx_mock):
    httpx_mock.add_response(
        url=re.compile(r"^https://www\.ebi\.ac\.uk/chembl/api/data/target\.json\?.*"),
        json={
            "targets": [
                {
                    "target_chembl_id": "CHEMBL203",
                    "pref_name": "Epidermal growth factor receptor",
                    "organism": "Homo sapiens",
                    "target_type": "SINGLE PROTEIN",
                }
            ],
            "page_meta": {"total_count": 1, "next": None},
        },
    )
    async with ChEMBLClient() as c:
        target = await c.get_target_by_uniprot("P00533")
    assert target is not None
    assert target.target_chembl_id == "CHEMBL203"
    assert target.target_type == "SINGLE PROTEIN"
    assert target.uniprot_accession == "P00533"


async def test_get_target_by_uniprot_none_when_empty(httpx_mock):
    httpx_mock.add_response(
        url=re.compile(r"^https://www\.ebi\.ac\.uk/chembl/api/data/target\.json\?.*"),
        json={"targets": [], "page_meta": {"total_count": 0, "next": None}},
    )
    async with ChEMBLClient() as c:
        target = await c.get_target_by_uniprot("P99999")
    assert target is None


async def test_get_activities_paginates_until_limit(httpx_mock):
    page1 = {
        "activities": [
            {
                "activity_id": i,
                "molecule_chembl_id": f"CHEMBL{i}",
                "canonical_smiles": "CCO",
                "standard_type": "IC50",
                "standard_relation": "=",
                "standard_value": "10.0",
                "standard_units": "nM",
                "pchembl_value": "8.0",
                "target_chembl_id": "CHEMBL203",
                "assay_chembl_id": "CHEMBL_A",
            }
            for i in range(1, 3)
        ],
        "page_meta": {
            "next": "/chembl/api/data/activity.json?limit=2&offset=2&target_chembl_id=CHEMBL203",
            "total_count": 4,
        },
    }
    page2 = {
        "activities": [
            {
                "activity_id": i,
                "molecule_chembl_id": f"CHEMBL{i}",
                "canonical_smiles": "CCO",
                "standard_type": "Ki",
                "standard_relation": "=",
                "standard_value": "20.0",
                "standard_units": "nM",
                "pchembl_value": "7.0",
                "target_chembl_id": "CHEMBL203",
                "assay_chembl_id": "CHEMBL_A",
            }
            for i in range(3, 5)
        ],
        "page_meta": {"next": None, "total_count": 4},
    }
    httpx_mock.add_response(
        url=re.compile(r"^https://www\.ebi\.ac\.uk/chembl/api/data/activity\.json\?target_chembl_id=CHEMBL203.*"),
        json=page1,
    )
    httpx_mock.add_response(
        url=re.compile(r"^https://www\.ebi\.ac\.uk/chembl/api/data/activity\.json\?limit=2.*"),
        json=page2,
    )

    async with ChEMBLClient() as c:
        acts = await c.get_activities("CHEMBL203", limit=4)

    assert len(acts) == 4
    assert acts[0].molecule_chembl_id == "CHEMBL1"
    assert acts[0].pchembl_value == 8.0
    assert acts[-1].standard_type == "Ki"


async def test_get_molecule(httpx_mock):
    httpx_mock.add_response(
        url="https://www.ebi.ac.uk/chembl/api/data/molecule/CHEMBL25.json",
        json={
            "molecule_chembl_id": "CHEMBL25",
            "pref_name": "ASPIRIN",
            "molecule_structures": {"canonical_smiles": "CC(=O)Oc1ccccc1C(=O)O"},
            "molecule_properties": {
                "mw_freebase": "180.16",
                "qed_weighted": "0.55",
                "alogp": "1.19",
                "psa": "63.60",
                "hba": "4",
                "hbd": "1",
                "aromatic_rings": "1",
                "heavy_atoms": "13",
                "num_ro5_violations": "0",
                "rtb": "3",
            },
        },
    )
    async with ChEMBLClient() as c:
        mol = await c.get_molecule("CHEMBL25")
    assert mol.chembl_id == "CHEMBL25"
    assert mol.canonical_smiles == "CC(=O)Oc1ccccc1C(=O)O"
    assert mol.properties.mw == 180.16
    assert mol.properties.qed == 0.55
    assert mol.properties.num_ro5_violations == 0
    assert mol.properties.hba == 4


async def test_get_molecule_404(httpx_mock):
    from clients import NotFoundError

    httpx_mock.add_response(
        url="https://www.ebi.ac.uk/chembl/api/data/molecule/CHEMBLNOPE.json",
        status_code=404,
        text="not found",
    )
    async with ChEMBLClient() as c:
        with pytest.raises(NotFoundError):
            await c.get_molecule("CHEMBLNOPE")
