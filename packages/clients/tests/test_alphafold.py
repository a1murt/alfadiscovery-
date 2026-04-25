from __future__ import annotations

import pytest

from clients import AlphaFoldClient, NotFoundError


AF_RESPONSE_P00533 = [
    {
        "entryId": "AF-P00533-F1",
        "uniprotAccession": "P00533",
        "pdbUrl": "https://alphafold.ebi.ac.uk/files/AF-P00533-F1-model_v6.pdb",
        "cifUrl": "https://alphafold.ebi.ac.uk/files/AF-P00533-F1-model_v6.cif",
        "globalMetricValue": 75.94,
        "uniprotStart": 1,
        "uniprotEnd": 1210,
        "latestVersion": 6,
    }
]


async def test_get_prediction_happy_path(httpx_mock):
    httpx_mock.add_response(
        url="https://alphafold.ebi.ac.uk/api/prediction/P00533",
        json=AF_RESPONSE_P00533,
    )
    async with AlphaFoldClient() as client:
        pred = await client.get_prediction("P00533")
    assert pred is not None
    assert pred.entry_id == "AF-P00533-F1"
    assert pred.uniprot_accession == "P00533"
    assert pred.pdb_url.endswith(".pdb")
    assert pred.avg_plddt == pytest.approx(75.94)
    assert pred.uniprot_end == 1210


async def test_get_prediction_returns_none_on_404(httpx_mock):
    httpx_mock.add_response(
        url="https://alphafold.ebi.ac.uk/api/prediction/P99999",
        status_code=404,
        text="not found",
    )
    async with AlphaFoldClient() as client:
        pred = await client.get_prediction("P99999")
    assert pred is None


async def test_get_prediction_returns_none_on_empty_list(httpx_mock):
    httpx_mock.add_response(
        url="https://alphafold.ebi.ac.uk/api/prediction/P12345",
        json=[],
    )
    async with AlphaFoldClient() as client:
        pred = await client.get_prediction("P12345")
    assert pred is None


async def test_download_pdb(httpx_mock):
    httpx_mock.add_response(
        url="https://alphafold.ebi.ac.uk/api/prediction/P00533",
        json=AF_RESPONSE_P00533,
    )
    httpx_mock.add_response(
        url="https://alphafold.ebi.ac.uk/files/AF-P00533-F1-model_v6.pdb",
        content=b"HEADER fake alphafold pdb\nATOM 1 CA ALA A 1 0.000 0.000 0.000\nEND\n",
    )
    async with AlphaFoldClient() as client:
        data = await client.download_pdb("P00533")
    assert data.startswith(b"HEADER")


async def test_download_pdb_raises_when_no_prediction(httpx_mock):
    httpx_mock.add_response(
        url="https://alphafold.ebi.ac.uk/api/prediction/P99999",
        status_code=404,
    )
    async with AlphaFoldClient() as client:
        with pytest.raises(NotFoundError):
            await client.download_pdb("P99999")
