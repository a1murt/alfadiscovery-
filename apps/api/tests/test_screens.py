from __future__ import annotations

import uuid


async def test_create_screen_409_when_target_not_resolved(client):
    r = await client.post(
        "/v1/screens",
        json={
            "uniprot_accession": "P00533",
            "selected_structure_id": "1M17",
            "max_compounds": 20,
        },
    )
    assert r.status_code == 409
    assert "resolve" in r.json()["detail"]


async def test_create_screen_succeeds_after_target_resolved(client, fake_queue):
    await client.post("/v1/targets/P00533/resolve")
    r = await client.post(
        "/v1/screens",
        json={
            "uniprot_accession": "P00533",
            "selected_structure_id": "1M17",
            "max_compounds": 20,
        },
    )
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued"
    assert uuid.UUID(body["screen_id"])
    # Arq job was enqueued with the screen id.
    assert len(fake_queue.jobs) == 1
    fn, args, _ = fake_queue.jobs[0]
    assert fn == "run_screen"
    assert args[0] == body["screen_id"]


async def test_get_status_returns_404_for_unknown_id(client):
    r = await client.get(f"/v1/screens/{uuid.uuid4()}")
    assert r.status_code == 404


async def test_get_results_for_seeded_screen(client, seeded_screen_with_results):
    sid = seeded_screen_with_results["screen_id"]
    r = await client.get(f"/v1/screens/{sid}/results")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "done"
    assert len(body["rows"]) == 1
    row = body["rows"][0]
    assert row["compound"]["chembl_id"] == "CHEMBL939"
    assert row["top_pose"]["rank"] == 1
    assert row["top_pose"]["gnina_cnn_affinity"] == 8.0
    assert len(row["additional_poses"]) == 2
    # Only each compound's best pose is inlined — enough for the 3D viewer.
    assert row["top_pose"]["pose_sdf"]
    assert all(p["pose_sdf"] is None for p in row["additional_poses"])


async def test_get_status_includes_progress_payload(client, seeded_screen_with_results):
    sid = seeded_screen_with_results["screen_id"]
    r = await client.get(f"/v1/screens/{sid}")
    assert r.status_code == 200
    body = r.json()
    assert body["progress"]["compounds_total"] == 1
    assert body["status"] == "done"
