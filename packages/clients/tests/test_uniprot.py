from __future__ import annotations

import re

import pytest

from clients import NotFoundError, UniProtClient

UNIPROT_ENTRY_P00533 = {
    "primaryAccession": "P00533",
    "uniProtkbId": "EGFR_HUMAN",
    "organism": {
        "scientificName": "Homo sapiens",
        "commonName": "Human",
        "taxonId": 9606,
    },
    "genes": [
        {
            "geneName": {"value": "EGFR"},
            "synonyms": [{"value": "ERBB"}, {"value": "ERBB1"}, {"value": "HER1"}],
        }
    ],
    "proteinDescription": {
        "recommendedName": {
            "fullName": {"value": "Epidermal growth factor receptor"}
        }
    },
    "sequence": {"value": "MRPSGTAGAALLALLAALCPASRA", "length": 24, "molWeight": 2500},
    "comments": [
        {
            "commentType": "FUNCTION",
            "texts": [{"value": "Receptor tyrosine kinase binding EGF."}],
        },
        {
            "commentType": "DISEASE",
            "disease": {
                "diseaseId": "Lung cancer",
                "diseaseAccession": "DI-02205",
                "description": "A common malignancy of the lung.",
            },
        },
    ],
    "uniProtKBCrossReferences": [
        {
            "database": "Pfam",
            "id": "PF00757",
            "properties": [{"key": "EntryName", "value": "Furin-like"}],
        },
        {"database": "GO", "id": "GO:0004714", "properties": []},
    ],
}


async def test_get_by_accession_happy_path(httpx_mock):
    httpx_mock.add_response(
        url=re.compile(r"^https://rest\.uniprot\.org/uniprotkb/P00533\?.*"),
        json=UNIPROT_ENTRY_P00533,
    )
    async with UniProtClient() as client:
        entry = await client.get_by_accession("P00533")

    assert entry.accession == "P00533"
    assert entry.uniprot_id == "EGFR_HUMAN"
    assert entry.gene_name == "EGFR"
    assert entry.gene_synonyms == ["ERBB", "ERBB1", "HER1"]
    assert entry.protein_name == "Epidermal growth factor receptor"
    assert entry.organism_scientific == "Homo sapiens"
    assert entry.taxon_id == 9606
    assert entry.sequence_length == 24
    assert entry.function_summary is not None
    assert "tyrosine kinase" in entry.function_summary
    assert len(entry.diseases) == 1
    assert entry.diseases[0].disease_id == "Lung cancer"
    assert len(entry.pfam_domains) == 1
    assert entry.pfam_domains[0].pfam_id == "PF00757"
    assert entry.pfam_domains[0].name == "Furin-like"


async def test_search_happy_path(httpx_mock):
    httpx_mock.add_response(
        url=re.compile(r"^https://rest\.uniprot\.org/uniprotkb/search\?.*"),
        json={"results": [UNIPROT_ENTRY_P00533]},
    )
    async with UniProtClient() as client:
        entries = await client.search("EGFR")
    assert len(entries) == 1
    assert entries[0].accession == "P00533"


async def test_get_by_accession_404(httpx_mock):
    httpx_mock.add_response(
        url=re.compile(r"^https://rest\.uniprot\.org/uniprotkb/NOSUCH\?.*"),
        status_code=404,
        text="not found",
    )
    async with UniProtClient() as client:
        with pytest.raises(NotFoundError):
            await client.get_by_accession("NOSUCH")


async def test_search_empty_results(httpx_mock):
    httpx_mock.add_response(
        url=re.compile(r"^https://rest\.uniprot\.org/uniprotkb/search\?.*"),
        json={"results": []},
    )
    async with UniProtClient() as client:
        entries = await client.search("zzzzzzzzzzzzzzz")
    assert entries == []
