from __future__ import annotations

import pytest


async def test_export_csv_contains_compound_row(client, seeded_screen_with_results):
    sid = seeded_screen_with_results["screen_id"]
    r = await client.get(f"/v1/screens/{sid}/export.csv")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    body = r.text
    assert "chembl_id" in body.splitlines()[0]
    assert "CHEMBL939" in body
    # Top-pose values are present (rank 1 → gnina_cnn_affinity 8.0).
    assert "8.0" in body


async def test_export_sdf_contains_metadata_props(client, seeded_screen_with_results):
    sid = seeded_screen_with_results["screen_id"]
    r = await client.get(f"/v1/screens/{sid}/export.sdf")
    assert r.status_code == 200
    body = r.text
    assert "<CHEMBL_ID>" in body
    assert "CHEMBL939" in body
    assert "<GNINA_CNN_AFFINITY>" in body
    assert body.rstrip().endswith("$$$$")


async def test_export_unknown_format_400(client, seeded_screen_with_results):
    sid = seeded_screen_with_results["screen_id"]
    r = await client.get(f"/v1/screens/{sid}/export.xls")
    assert r.status_code == 400


@pytest.mark.skip(
    reason="PDB export hits files.rcsb.org for the receptor and we don't mock the network here; "
    "covered by the worker E2E gate."
)
async def test_export_pdb(client, seeded_screen_with_results):  # pragma: no cover
    pass
