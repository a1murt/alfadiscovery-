"""Tests for the agentic layer: the four MCP tools and the views behind them.

These pin two separate things. The view tests assert that flattening does not
quietly drop an honesty signal - a verdict reaching the agent without the alert
that caused it, or an empty result wearing a provenance it has not earned. The
server tests assert the tool surface the specification names, because an agent
client binds to those exact tool names and an accidental rename is invisible
until a demo day.
"""

from __future__ import annotations

import pytest
from app.mcp.server import build_server
from app.schemas.demo import BotanicalFamily, DataSource, PeakVerdict
from app.services.demo import admet as admet_service
from app.services.demo import cofolding as cofolding_service
from app.services.demo import mcp_views
from app.services.demo import metabolomics as metabolomics_service
from app.services.demo import qbd as qbd_service
from app.services.demo.fixtures import load_bundle, load_qbd_matrix, thermal_ceiling
from fastmcp import Client
from fastmcp.exceptions import ToolError

ARTEMISININ = "CC1CCC2C(C)C(=O)OC3OC4(C)CCC1C32OO4"
ROSMARINIC_ACID = "O=C(/C=C/c1ccc(O)c(O)c1)OC(Cc1ccc(O)c(O)c1)C(=O)O"

# The four names the specification fixes. An agent client calls these strings.
EXPECTED_TOOLS = {
    "analyze_plant_demo",
    "check_admet_pains",
    "run_boltz2_demo",
    "get_qbd_next_experiments",
}


# ---------------------------------------------------------------------------
# The cross-module coupling that would fail silently
# ---------------------------------------------------------------------------


def test_headline_endpoint_names_match_the_precompute_map():
    """``mcp_views`` looks up ADMET endpoints by name; the precompute writes them.

    These are two files with no import between them, joined only by four string
    literals. Rename a row in ADMET_COLUMN_MAP and ``check_admet_pains`` starts
    returning ``herg: null`` on a molecule whose hERG probability was computed
    perfectly well - a silent downgrade from a number to a non-answer, with no
    error anywhere. This test is the import the design does not have.
    """
    import sys
    from pathlib import Path

    scripts = Path(__file__).resolve().parents[1] / "scripts"
    sys.path.insert(0, str(scripts))
    try:
        from precompute_demo import ADMET_COLUMN_MAP
    finally:
        sys.path.remove(str(scripts))

    produced = {name for _, name, _, _, _ in ADMET_COLUMN_MAP}
    consumed = {
        mcp_views._HERG,
        mcp_views._DILI,
        mcp_views._AMES,
        mcp_views._SOLUBILITY,
    }
    missing = consumed - produced
    assert not missing, (
        f"mcp_views reads endpoint names the precompute never writes: {sorted(missing)}. "
        "Either the map was renamed or the view was; they have to agree."
    )


# ---------------------------------------------------------------------------
# View functions
# ---------------------------------------------------------------------------


def test_plant_view_groups_ambiguous_with_novel():
    """An unsettled peak must not be filed as known - that is the costly error."""
    bundle = load_bundle()
    response = metabolomics_service.analyze(
        request_id="t", bundle=bundle, plant_id="PLT-ARTEMISIA"
    )
    view = mcp_views.plant_view(response)

    novel_ids = {p.peak_id for p in view.novel_peaks}
    known_ids = {p.peak_id for p in view.known_peaks}

    ambiguous = {p.peak_id for p in response.peaks if p.verdict == PeakVerdict.AMBIGUOUS}
    assert ambiguous, "the Artemisia dossier is expected to carry an ambiguous peak"
    assert ambiguous <= novel_ids
    assert not ambiguous & known_ids
    assert len(novel_ids) + len(known_ids) == len(response.peaks)


def test_plant_view_flags_proposed_structures_in_the_note():
    bundle = load_bundle()
    response = metabolomics_service.analyze(
        request_id="t", bundle=bundle, plant_id="PLT-ARTEMISIA"
    )
    view = mcp_views.plant_view(response)
    assert any(p.structure_is_proposed for p in response.peaks)
    assert "PROPOSED" in view.note


def test_admet_view_keeps_mechanism_alerts_not_only_pains():
    """Artemisinin's peroxide bridge must survive the flattening.

    An agent that sees only the PAINS catalogue would conclude an approved
    antimalarial is clean, which is the exact overclaim the gate exists to stop.
    """
    bundle = load_bundle()
    from app.config import get_settings

    response = admet_service.evaluate(
        request_id="t",
        bundle=bundle,
        smiles=ARTEMISININ,
        data_dir=get_settings().demo_data_dir,
    )
    view = mcp_views.admet_view(response)

    assert any("peroxide" in alert for alert in view.pains_alerts)
    assert len(view.pains_alerts) == len(response.structural_alerts)


def test_admet_view_reports_uncomputed_endpoints_as_none():
    """Never zero. A zero probability is a claim; None is the truth."""
    bundle = load_bundle()
    from app.config import get_settings

    response = admet_service.evaluate(
        request_id="t",
        bundle=bundle,
        smiles=ROSMARINIC_ACID,
        data_dir=get_settings().demo_data_dir,
    )
    view = mcp_views.admet_view(response)

    if response.meta.pending_precompute:
        assert view.herg is None
        assert view.dili is None
        assert "null rather than as zero" in view.note


@pytest.mark.anyio
async def test_boltz_view_labels_an_empty_result_unavailable():
    """No cache and no provider must not be dressed up as curated data."""
    bundle = load_bundle()
    from app.config import get_settings

    response = await cofolding_service.cofold(
        request_id="t",
        bundle=bundle,
        target_id="TGT-EGFR",
        smiles="CC(C)=CCO",  # nothing has ever been folded against this
        force_live=False,
        provider=None,
        data_dir=get_settings().demo_data_dir,
    )
    view = mcp_views.boltz_view(response)

    assert view.data_source is DataSource.UNAVAILABLE
    assert view.mmcif_path is None
    assert view.predicted_ic50_um is None
    assert view.binding_probability_pct is None
    assert "no 3d complex" in view.note.lower() or "not in the pre-computed cache" in view.note


def test_qbd_view_carries_the_specification_it_was_held_to():
    """A saved plan has to answer 'which criterion produced this?' on its own."""
    rows = load_qbd_matrix(BotanicalFamily.EUPHORBIACEAE)
    response = qbd_service.optimize(
        request_id="t",
        rows=rows,
        family=BotanicalFamily.EUPHORBIACEAE,
        weight_purity=1.0,
        weight_yield=1.0,
        weight_bioactivity=1.0,
        temperature_ceiling_c=thermal_ceiling(rows),
        min_purity_pct=73.5,
        n_suggestions=5,
    )
    view = mcp_views.qbd_view(response)
    assert view.min_purity_pct == pytest.approx(73.5)
    assert view.thermal_ceiling_c == pytest.approx(70.0)


# ---------------------------------------------------------------------------
# The thermal ceiling comes from the data, not from a second copy of the table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("family", "expected_ceiling"),
    [
        (BotanicalFamily.EUPHORBIACEAE, 70.0),
        (BotanicalFamily.ASTERACEAE, 75.0),
        (BotanicalFamily.LAMIACEAE, 80.0),
        (BotanicalFamily.APIACEAE, 85.0),
    ],
)
def test_thermal_ceiling_is_read_from_the_matrix(family, expected_ceiling):
    """Each family's ceiling travels with the runs it shaped.

    Before this was a column, callers with no ceiling argument had to default to
    a constant, and 70 C over-constrained three families out of four.
    """
    assert thermal_ceiling(load_qbd_matrix(family)) == pytest.approx(expected_ceiling)


# ---------------------------------------------------------------------------
# The MCP surface
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_server_exposes_exactly_the_specified_tools():
    async with Client(build_server()) as client:
        names = {tool.name for tool in await client.list_tools()}
    assert names == EXPECTED_TOOLS


@pytest.mark.anyio
async def test_server_exposes_the_catalogue_resources():
    """So an agent can discover valid ids instead of guessing them."""
    async with Client(build_server()) as client:
        uris = {str(resource.uri) for resource in await client.list_resources()}
    assert {"alfa://plants", "alfa://targets"} <= uris


@pytest.mark.anyio
async def test_every_tool_declares_an_output_schema():
    """Structured content is what lets an agent read a field instead of prose."""
    async with Client(build_server()) as client:
        for tool in await client.list_tools():
            assert tool.output_schema is not None, f"{tool.name} returns unstructured output"


@pytest.mark.anyio
async def test_analyze_plant_demo_returns_structured_content():
    async with Client(build_server()) as client:
        result = await client.call_tool("analyze_plant_demo", {"plant_id": "PLT-ARTEMISIA"})
    payload = result.structured_content
    assert payload["plant_id"] == "PLT-ARTEMISIA"
    assert payload["novel_peaks"], "the golden-hit dossier must report a novel peak"
    assert 0.0 <= payload["rediscovery_rate"] <= 1.0


@pytest.mark.anyio
async def test_qbd_tool_reads_the_ceiling_from_the_family():
    """The spec's signature has no ceiling argument, so the data must supply it."""
    async with Client(build_server()) as client:
        apiaceae = await client.call_tool(
            "get_qbd_next_experiments", {"plant_family": "Apiaceae"}
        )
        euphorbia = await client.call_tool(
            "get_qbd_next_experiments", {"plant_family": "Euphorbiaceae"}
        )
    assert apiaceae.structured_content["thermal_ceiling_c"] == pytest.approx(85.0)
    assert euphorbia.structured_content["thermal_ceiling_c"] == pytest.approx(70.0)


@pytest.mark.anyio
async def test_no_proposal_exceeds_the_thermal_ceiling():
    """The red zone is a hard constraint, so nothing above it may be proposed."""
    async with Client(build_server()) as client:
        for family in BotanicalFamily:
            payload = (
                await client.call_tool(
                    "get_qbd_next_experiments", {"plant_family": family.value}
                )
            ).structured_content
            ceiling = payload["thermal_ceiling_c"]
            for experiment in payload["experiments"]:
                assert experiment["temperature_c"] <= ceiling, (
                    f"{family.value}: proposed {experiment['temperature_c']} C above the "
                    f"{ceiling} C ceiling"
                )
                assert experiment["thermal_degradation_risk"] is False


@pytest.mark.anyio
async def test_unknown_ids_name_the_valid_options():
    """An agent cannot recover from 'not found'; it can recover from a list."""
    async with Client(build_server()) as client:
        with pytest.raises(ToolError, match="PLT-ARTEMISIA"):
            await client.call_tool("analyze_plant_demo", {"plant_id": "PLT-NOPE"})
        with pytest.raises(ToolError, match="TGT-EGFR"):
            await client.call_tool(
                "run_boltz2_demo", {"target_id": "TGT-NOPE", "smiles": "CCO"}
            )
        with pytest.raises(ToolError, match="Asteraceae"):
            await client.call_tool("get_qbd_next_experiments", {"plant_family": "Rosaceae"})


@pytest.mark.anyio
async def test_unparseable_smiles_is_an_actionable_error():
    async with Client(build_server()) as client:
        with pytest.raises(ToolError, match="parse"):
            await client.call_tool("check_admet_pains", {"smiles": "not-a-molecule"})


@pytest.mark.anyio
async def test_oversized_ligand_is_refused_before_any_inference():
    """200 heavy atoms exceeds the 128 limit; the call must not reach a provider."""
    async with Client(build_server()) as client:
        with pytest.raises(ToolError):
            await client.call_tool(
                "run_boltz2_demo",
                {"target_id": "TGT-EGFR", "smiles": "C" * 200, "force_live": True},
            )


@pytest.mark.anyio
async def test_no_tool_result_leaks_the_credential(monkeypatch):
    """NGC_API_KEY must never reach an agent, in a value or in an error."""
    secret = "nvapi-test-do-not-leak-0123456789"
    monkeypatch.setenv("NGC_API_KEY", secret)

    from app.config import get_settings

    get_settings.cache_clear()
    try:
        async with Client(build_server()) as client:
            payloads = [
                str(
                    (
                        await client.call_tool("analyze_plant_demo", {"plant_id": "PLT-FERULA"})
                    ).structured_content
                ),
                str(
                    (
                        await client.call_tool("check_admet_pains", {"smiles": ARTEMISININ})
                    ).structured_content
                ),
                str(
                    (
                        await client.call_tool(
                            "get_qbd_next_experiments", {"plant_family": "Asteraceae"}
                        )
                    ).structured_content
                ),
            ]
    finally:
        get_settings.cache_clear()

    for payload in payloads:
        assert secret not in payload


async def test_an_agent_cannot_spend_the_quota_on_its_own():
    """`force_live` must be refused by default, for a model as for a browser.

    This tool is reachable over HTTP by anything that can open the port, and a
    model that decides to "just check whether the live path works" would be
    spending a quota the demo itself needs. The gate lives on the server, so
    the tool argument alone cannot open it - and the error says so plainly
    enough that a model retries with the cache instead of retrying the same
    call.
    """
    async with Client(build_server()) as client:
        with pytest.raises(ToolError) as excinfo:
            await client.call_tool(
                "run_boltz2_demo",
                {"target_id": "TGT-EGFR", "smiles": "CCO", "force_live": True},
            )

    message = str(excinfo.value)
    assert "disabled" in message.lower()
    assert "force_live=False" in message
