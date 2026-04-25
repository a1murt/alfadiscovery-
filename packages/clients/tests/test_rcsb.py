from __future__ import annotations

import re

import pytest

from clients import ClientError, RCSBClient
from clients.rcsb import _parse_ligand_coords


def _entry_metadata(pdb_id: str, resolution: float, ligands: list[str] | None, method: str = "X-RAY DIFFRACTION") -> dict:
    return {
        "rcsb_id": pdb_id,
        "rcsb_entry_info": {
            "resolution_combined": [resolution],
            "experimental_method": method,
            "deposited_polymer_entity_instance_count": 1,
            "nonpolymer_bound_components": ligands,
        },
    }


SAMPLE_PDB_WITH_LIGAND = """\
HEADER    TRANSFERASE                             01-JAN-13   4HJO
HETATM    1  N1  03P A 501      10.000  20.000  30.000  1.00 25.00           N
HETATM    2  C1  03P A 501      11.000  21.000  31.000  1.00 25.00           C
HETATM    3  C2  03P A 501      12.000  22.000  32.000  1.00 25.00           C
HETATM    4  H1  03P A 501      12.500  22.500  32.500  1.00 25.00           H
HETATM    5  O   HOH A 601      99.000  99.000  99.000  1.00 50.00           O
ATOM      6  CA  ALA A  10       5.000   5.000   5.000  1.00 20.00           C
END
"""


async def test_find_structures_sorts_cocrystal_by_resolution(httpx_mock):
    httpx_mock.add_response(
        method="POST",
        url="https://search.rcsb.org/rcsbsearch/v2/query",
        json={
            "result_set": [
                {"identifier": "1APO", "score": 1.0},
                {"identifier": "2LIG", "score": 1.0},
                {"identifier": "3BAD", "score": 1.0},
            ],
            "total_count": 3,
        },
    )
    httpx_mock.add_response(
        url="https://data.rcsb.org/rest/v1/core/entry/1APO",
        json=_entry_metadata("1APO", 1.5, None),
    )
    httpx_mock.add_response(
        url="https://data.rcsb.org/rest/v1/core/entry/2LIG",
        json=_entry_metadata("2LIG", 2.5, ["XYZ"]),
    )
    httpx_mock.add_response(
        url="https://data.rcsb.org/rest/v1/core/entry/3BAD",
        status_code=500,
        text="boom",
    )
    # retry for 3BAD — tenacity will try up to 3 times
    httpx_mock.add_response(
        url="https://data.rcsb.org/rest/v1/core/entry/3BAD",
        status_code=500,
        text="boom",
    )
    httpx_mock.add_response(
        url="https://data.rcsb.org/rest/v1/core/entry/3BAD",
        status_code=500,
        text="boom",
    )

    async with RCSBClient() as client:
        # shrink retry wait for speed — reach into tenacity config
        refs = await client.find_structures_for_uniprot("P00533")

    assert [r.pdb_id for r in refs] == ["2LIG", "1APO"]  # co-crystal first, then apo
    assert refs[0].has_ligand is True
    assert refs[1].has_ligand is False


async def test_get_structure_metadata(httpx_mock):
    httpx_mock.add_response(
        url="https://data.rcsb.org/rest/v1/core/entry/4HJO",
        json=_entry_metadata("4HJO", 2.75, ["03P"]),
    )
    async with RCSBClient() as client:
        md = await client.get_structure_metadata("4hjo")
    assert md.pdb_id == "4HJO"
    assert md.resolution == 2.75
    assert md.has_ligand is True
    assert md.ligand_ids == ["03P"]


async def test_download_pdb(httpx_mock):
    httpx_mock.add_response(
        url="https://files.rcsb.org/download/4HJO.pdb",
        content=SAMPLE_PDB_WITH_LIGAND.encode(),
    )
    async with RCSBClient() as client:
        data = await client.download_pdb("4hjo")
    assert b"HETATM" in data


async def test_get_native_ligand_coords(httpx_mock):
    httpx_mock.add_response(
        url="https://files.rcsb.org/download/4HJO.pdb",
        content=SAMPLE_PDB_WITH_LIGAND.encode(),
    )
    async with RCSBClient() as client:
        bs = await client.get_native_ligand_coords("4HJO", "03P")
    assert bs.pdb_id == "4HJO"
    assert bs.ligand_id == "03P"
    assert bs.num_heavy_atoms == 3  # hydrogen and water filtered out
    assert bs.centroid == pytest.approx((11.0, 21.0, 31.0))
    assert bs.box_min == (10.0, 20.0, 30.0)
    assert bs.box_max == (12.0, 22.0, 32.0)


async def test_get_native_ligand_coords_missing_ligand_raises(httpx_mock):
    httpx_mock.add_response(
        url="https://files.rcsb.org/download/4HJO.pdb",
        content=SAMPLE_PDB_WITH_LIGAND.encode(),
    )
    async with RCSBClient() as client:
        with pytest.raises(ValueError, match="not found"):
            await client.get_native_ligand_coords("4HJO", "ZZZ")


async def test_get_structure_metadata_404(httpx_mock):
    from clients import NotFoundError

    httpx_mock.add_response(
        url=re.compile(r"^https://data\.rcsb\.org/rest/v1/core/entry/NOPE$"),
        status_code=404,
        text="not found",
    )
    async with RCSBClient() as client:
        with pytest.raises(NotFoundError):
            await client.get_structure_metadata("NOPE")


def test_parse_ligand_coords_ignores_non_matching():
    coords = _parse_ligand_coords(SAMPLE_PDB_WITH_LIGAND, "HOH")
    # water had no H filter and should return 1 coord
    assert len(coords) == 1


def test_parse_ligand_coords_empty_when_missing():
    assert _parse_ligand_coords(SAMPLE_PDB_WITH_LIGAND, "ZZZ") == []
