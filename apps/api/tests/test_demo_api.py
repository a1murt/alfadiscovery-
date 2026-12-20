"""HTTP contract of `/v1/demo/*`.

Covers the three things an endpoint test should: the happy path returns the
agreed shape, bad input gets the right status, and - specific to this
platform - the response says where its numbers came from.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterator

from openpyxl import load_workbook


class TestCatalogue:
    async def test_lists_four_dossiers(self, client) -> None:
        r = await client.get("/v1/demo/plants")
        assert r.status_code == 200
        body = r.json()
        assert len(body["plants"]) == 4
        assert body["request_id"]
        assert {p["family"] for p in body["plants"]} == {
            "Asteraceae",
            "Lamiaceae",
            "Euphorbiaceae",
            "Apiaceae",
        }

    async def test_dossier_detail_includes_the_curation_note(self, client) -> None:
        r = await client.get("/v1/demo/plants/PLT-ARTEMISIA")
        assert r.status_code == 200
        dossier = r.json()["dossier"]
        assert "SYNTHETIC" in dossier["curation_note"]
        assert dossier["summary"]["storyline"] == "golden_hit"

    async def test_unknown_dossier_is_404(self, client) -> None:
        r = await client.get("/v1/demo/plants/PLT-NOPE")
        assert r.status_code == 404

    async def test_targets_fit_the_guardrail_and_declare_sequence_state(self, client) -> None:
        r = await client.get("/v1/demo/targets")
        assert r.status_code == 200
        targets = r.json()["targets"]
        assert len(targets) == 5
        for target in targets:
            assert target["sequence_length"] <= 600
            # Honest about whether the UniProt seed has run.
            assert isinstance(target["sequence_available"], bool)

    async def test_bcl2_ships_without_a_guessed_pocket(self, client) -> None:
        """An empty annotation is the honest state; a guessed one is not."""
        r = await client.get("/v1/demo/targets")
        bcl2 = next(t for t in r.json()["targets"] if t["target_id"] == "TGT-BCL2")
        assert bcl2["binding_site_residues"] == []
        assert bcl2["binding_site_source"] is None


class TestMetabolomicsEndpoint:
    async def test_returns_peaks_and_counts(self, client) -> None:
        r = await client.post("/v1/demo/metabolomics", json={"plant_id": "PLT-ARTEMISIA"})
        assert r.status_code == 200
        body = r.json()
        assert body["counts"]["total"] == 9
        assert body["counts"]["rediscovery_rate"] > 0.6
        assert body["meta"]["data_source"] == "curated_demo"

    async def test_filters_by_verdict(self, client) -> None:
        r = await client.post(
            "/v1/demo/metabolomics",
            json={"plant_id": "PLT-ARTEMISIA", "verdicts": ["novel_druglike"]},
        )
        assert r.status_code == 200
        peaks = r.json()["peaks"]
        assert [p["peak_id"] for p in peaks] == ["ART-P07"]
        assert peaks[0]["structure_is_proposed"] is True

    async def test_rejects_an_out_of_range_intensity(self, client) -> None:
        r = await client.post(
            "/v1/demo/metabolomics", json={"plant_id": "PLT-ARTEMISIA", "min_intensity": 500}
        )
        assert r.status_code == 422

    async def test_unknown_dossier_is_404(self, client) -> None:
        r = await client.post("/v1/demo/metabolomics", json={"plant_id": "PLT-NOPE"})
        assert r.status_code == 404


class TestAdmetEndpoint:
    async def test_pains_molecule_fails_the_gate(self, client) -> None:
        r = await client.post("/v1/demo/admet", json={"molecule_id": "MOL-ROSMARINIC-ACID"})
        assert r.status_code == 200
        body = r.json()
        assert body["verdict"] == "fail"
        assert any("PAINS" in a["catalog"] for a in body["structural_alerts"])

    async def test_accepts_raw_smiles(self, client) -> None:
        r = await client.post("/v1/demo/admet", json={"smiles": "Cc1ccc(C(C)C)c(O)c1"})
        assert r.status_code == 200
        assert r.json()["name"] == "Thymol"

    async def test_requires_an_input(self, client) -> None:
        r = await client.post("/v1/demo/admet", json={})
        assert r.status_code == 422

    async def test_unparseable_smiles_is_422_not_500(self, client) -> None:
        r = await client.post("/v1/demo/admet", json={"smiles": "this is not a molecule"})
        assert r.status_code == 422

    async def test_unknown_molecule_is_404(self, client) -> None:
        r = await client.post("/v1/demo/admet", json={"molecule_id": "MOL-NOPE"})
        assert r.status_code == 404


class TestCoFoldingEndpoint:
    async def test_live_inference_is_refused_unless_the_server_enabled_it(
        self, client
    ) -> None:
        """`force_live` is the one paid operation here, and the demo has no login.

        Without a server-side gate, the "Re-Run Live Inference" button is an
        unauthenticated spend button for anyone who can reach the port: it burns
        the project's free NIM quota and writes a cache entry. The refusal must
        come before the provider is even resolved. It is read by a visitor, so
        it names the state, not the setting; the setting goes to the log.
        """
        r = await client.post(
            "/v1/demo/boltz",
            json={
                "target_id": "TGT-EGFR",
                "molecule_id": "MOL-APIGENIN",
                "force_live": True,
            },
        )
        assert r.status_code == 403
        assert "disabled" in r.json()["detail"]
        assert "DEMO_ALLOW_LIVE_INFERENCE" not in r.json()["detail"]

    async def test_the_cached_path_is_unaffected_by_the_gate(self, client) -> None:
        """Closing the gate must not break the demo, only the paid path."""
        r = await client.post(
            "/v1/demo/boltz",
            json={
                "target_id": "TGT-EGFR",
                "molecule_id": "MOL-APIGENIN",
                "force_live": False,
            },
        )
        assert r.status_code == 200

    async def test_cache_miss_is_an_honest_empty_state(self, client) -> None:
        """No structure, no invention.

        With nothing cached and no provider, Tab 3 must report that it has
        nothing - not render something plausible.
        """
        r = await client.post(
            "/v1/demo/boltz", json={"target_id": "TGT-EGFR", "molecule_id": "MOL-APIGENIN"}
        )
        assert r.status_code == 200
        body = r.json()
        assert body["mmcif_url"] is None
        assert body["binding_probability_pct"] is None
        assert body["meta"]["pending_precompute"] is True
        assert body["guardrails"]["passed"] is True
        assert body["meta"]["cache_key"]

    async def test_guardrails_are_reported_even_on_a_miss(self, client) -> None:
        r = await client.post(
            "/v1/demo/boltz", json={"target_id": "TGT-STAT3", "molecule_id": "MOL-APIGENIN"}
        )
        guardrails = r.json()["guardrails"]
        assert guardrails["heavy_atom_limit"] == 128
        assert guardrails["target_residue_limit"] == 600
        assert guardrails["target_residues"] == 596
        assert guardrails["affinity_ligands"] == 1

    async def test_oversized_ligand_is_rejected_before_any_call(self, client) -> None:
        """A 128-heavy-atom limit enforced locally costs nothing.

        Enforced by the remote endpoint it costs a rate-limited retry, on stage.
        """
        huge = "C" * 200  # 200 heavy atoms, a valid SMILES and far over the limit
        r = await client.post("/v1/demo/boltz", json={"target_id": "TGT-EGFR", "smiles": huge})
        assert r.status_code == 422
        detail = r.json()["detail"]
        assert detail["guardrails"]["passed"] is False
        assert detail["guardrails"]["heavy_atoms"] == 200

    async def test_unknown_target_is_404(self, client) -> None:
        r = await client.post(
            "/v1/demo/boltz", json={"target_id": "TGT-NOPE", "molecule_id": "MOL-APIGENIN"}
        )
        assert r.status_code == 404

    async def test_structure_route_rejects_path_traversal(self, client) -> None:
        r = await client.get("/v1/demo/structures/..%2F..%2Fsecrets.mmcif")
        assert r.status_code in (400, 404)


class TestQbDEndpoint:
    async def test_returns_proposals_and_the_design_window(self, client) -> None:
        r = await client.post(
            "/v1/demo/qbd",
            json={"plant_family": "Euphorbiaceae", "temperature_ceiling_c": 70.0},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["observed_runs"] == 60
        assert len(body["next_experiments"]) == 5
        assert body["design_space"]["thermal_ceiling_c"] == 70.0
        assert body["experiment_reduction_pct"] is None

    async def test_respects_the_thermal_ceiling(self, client) -> None:
        r = await client.post(
            "/v1/demo/qbd",
            json={"plant_family": "Asteraceae", "temperature_ceiling_c": 45.0},
        )
        for point in r.json()["next_experiments"]:
            assert point["condition"]["temperature_c"] <= 45.0

    async def test_rejects_an_unknown_family(self, client) -> None:
        r = await client.post("/v1/demo/qbd", json={"plant_family": "Rosaceae"})
        assert r.status_code == 422


def _texts(node: object, key: str = "") -> Iterator[tuple[str, str]]:
    """Every (field name, string) pair in a JSON body."""
    if isinstance(node, dict):
        for name, value in node.items():
            yield from _texts(value, name)
    elif isinstance(node, list):
        for value in node:
            yield from _texts(value, key)
    elif isinstance(node, str):
        yield key, node


class TestPublicWording:
    """The site must not call itself a demo: not in texts, links or downloads."""

    # Identifiers the page never prints: an enum value and a server-side path.
    NOT_SHOWN = frozenset({"data_source", "spectra_file"})
    WORD = re.compile(r"(?<![a-z])demo(?![a-z])", re.IGNORECASE)

    async def test_no_text_sent_to_the_page_says_demo(self, client) -> None:
        api = "/v1/discovery"
        catalogue = await client.get(f"{api}/plants")
        answers = [catalogue, await client.get(f"{api}/targets")]
        for plant in catalogue.json()["plants"]:
            plant_id, family = plant["plant_id"], plant["family"]
            answers += [
                await client.get(f"{api}/plants/{plant_id}"),
                await client.post(f"{api}/metabolomics", json={"plant_id": plant_id}),
                await client.post(f"{api}/qbd", json={"plant_family": family}),
            ]
        pair = {"target_id": "TGT-EGFR", "molecule_id": "MOL-APIGENIN"}
        answers += [
            await client.post(f"{api}/admet", json={"molecule_id": "MOL-APIGENIN"}),
            await client.post(f"{api}/boltz", json=pair),
        ]
        assert {r.status_code for r in answers} == {200}
        answers.append(await client.post(f"{api}/boltz", json={**pair, "force_live": True}))

        offenders = [
            (field, text)
            for r in answers
            for field, text in _texts(r.json())
            if field not in self.NOT_SHOWN and self.WORD.search(text)
        ]
        assert offenders == []

    async def test_the_synthetic_label_survives_the_wording_rule(self, client) -> None:
        """Dropping a word must not drop the disclosure that stood next to it."""
        for path, body in (
            ("metabolomics", {"plant_id": "PLT-ARTEMISIA"}),
            ("qbd", {"plant_family": "Asteraceae"}),
        ):
            r = await client.post(f"/v1/discovery/{path}", json=body)
            notes = r.json()["meta"]["notes"]
            assert any(note.startswith("SYNTHETIC") for note in notes), path

    async def test_the_workbook_and_its_link_follow_the_same_rule(
        self, client
    ) -> None:
        r = await client.post("/v1/discovery/qbd", json={"plant_family": "Asteraceae"})
        link = r.json()["xlsx_export_path"]
        assert link.startswith("/v1/discovery/qbd/export.xlsx?")
        workbook = await client.get(link)
        assert workbook.status_code == 200

        book = load_workbook(io.BytesIO(workbook.content))
        cells = [
            str(value)
            for sheet in book
            for row in sheet.iter_rows(values_only=True)
            for value in row
            if value is not None
        ]
        assert "Curated preloaded data" in cells
        assert [text for text in cells if self.WORD.search(text)] == []
