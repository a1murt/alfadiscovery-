from __future__ import annotations


async def test_search_returns_uniprot_hits(client):
    r = await client.post("/v1/targets/search", json={"query": "EGFR", "limit": 5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["request_id"]
    assert any(h["uniprot_accession"] == "P00533" for h in body["hits"])


async def test_search_input_validation(client):
    r = await client.post("/v1/targets/search", json={"query": "", "limit": 5})
    assert r.status_code == 422


async def test_resolve_persists_target_and_structures(client, session):
    r = await client.post("/v1/targets/P00533/resolve")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["uniprot_accession"] == "P00533"
    assert body["chembl_target_id"] == "CHEMBL203"
    # Co-crystals before apo, AlphaFold last.
    sources = [s["source"] for s in body["structures"]]
    assert sources[-1] == "alphafold"
    assert "rcsb" in sources
    has_ligands = [s["has_ligand"] for s in body["structures"] if s["source"] == "rcsb"]
    assert has_ligands[0] is True

    from app.db import Structure, Target

    # The resolve endpoint persisted to the DB.
    persisted = await session.get(Target, "P00533")
    assert persisted is not None
    assert persisted.gene_name == "EGFR"
    s = await session.get(Structure, "1M17")
    assert s is not None and s.has_ligand is True
