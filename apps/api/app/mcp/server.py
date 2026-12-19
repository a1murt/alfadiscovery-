"""The four MCP tools of the Interactive Expert Demo.

    python -m app.mcp                      # stdio, for a local agent client
    python -m app.mcp --transport http     # streamable HTTP on :8765

WHY THE TOOLS CALL SERVICES, NOT THE HTTP API
---------------------------------------------
Each tool invokes the same service function the corresponding ``/v1/demo/*``
route invokes, then flattens the result with ``services.demo.mcp_views``. There is
therefore exactly one implementation of every scientific decision in the system,
and the agent and the UI cannot disagree about a verdict - only about how much
detail they show. Re-implementing the pipeline behind a second interface would
produce exactly the quiet divergence this whole demo is built to avoid.

WRITING FOR A READER WHO IS A MODEL
-----------------------------------
The docstrings below are the tool descriptions an agent actually reads, so they
say what the tool refuses as well as what it does, and they name the honesty
badges explicitly. A tool whose description omits "this structure is a proposal"
will be quoted as though it were a fact.

NO SECRETS CROSS THIS BOUNDARY
------------------------------
``NGC_API_KEY`` is read by the provider from the backend environment and never
appears in a tool argument, a return value, a log line or an error message. An
agent can ask for live inference; it can never see or set the credential.
"""

from __future__ import annotations

import argparse
import uuid

import structlog
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from ..config import Settings, get_settings
from ..schemas.demo import (
    BotanicalFamily,
    McpAdmetCheck,
    McpBoltzResult,
    McpPlantAnalysis,
    McpQbDPlan,
)
from ..services.demo import admet as admet_service
from ..services.demo import cofolding as cofolding_service
from ..services.demo import mcp_views
from ..services.demo import metabolomics as metabolomics_service
from ..services.demo import qbd as qbd_service
from ..services.demo.chemistry import ChemistryError
from ..services.demo.fixtures import (
    FixtureError,
    load_bundle,
    load_qbd_matrix,
    thermal_ceiling,
)
from ..services.demo.providers import GuardrailViolation, ProviderError, get_provider

_log = structlog.get_logger(__name__)

INSTRUCTIONS = """\
Read-only access to the ALFA DISCOVERY expert demo: four preloaded Kazakh plant
dossiers and five oncology targets. Nothing here uploads, stores or mutates data.

Call the tools in pipeline order when you are screening a plant:
  1. analyze_plant_demo       - which peaks are genuinely new
  2. check_admet_pains        - whether a new one is worth any further work
  3. run_boltz2_demo          - whether it plausibly binds a target
  4. get_qbd_next_experiments - how to extract more of it

Every result carries `data_source` and `note`. Quote the note. A peak with a
`candidate_smiles` is a PROPOSED structure derived from a mass shift, not an
isolated compound, and must be described that way.
"""


def _request_id() -> str:
    return f"mcp-{uuid.uuid4().hex[:12]}"


def build_server(settings: Settings | None = None) -> FastMCP:
    """Construct the server. Separated from ``main`` so tests can drive it."""
    config = settings or get_settings()

    # mask_error_details hides unexpected exceptions from the agent; everything
    # it *should* be able to act on is raised as an explicit ToolError below.
    mcp: FastMCP = FastMCP(
        "alfa-discovery-demo",
        instructions=INSTRUCTIONS,
        mask_error_details=True,
    )

    # -- resources: the catalogues, so an agent never has to guess an id -----

    @mcp.resource("alfa://plants", mime_type="application/json")
    def plants() -> dict:
        """The four preloaded plant dossiers and their demo storylines."""
        bundle = load_bundle(config.demo_data_dir)
        return {
            "plants": [
                {
                    "plant_id": plant.plant_id,
                    "scientific_name": plant.summary.scientific_name,
                    "family": plant.summary.family.value,
                    "storyline": plant.summary.storyline.value,
                    "peak_count": plant.summary.peak_count,
                    "novel_peak_count": plant.summary.novel_peak_count,
                }
                for plant in bundle.plants.values()
            ]
        }

    @mcp.resource("alfa://targets", mime_type="application/json")
    def targets() -> dict:
        """The five preloaded oncology targets, each trimmed to a <=600 aa domain."""
        bundle = load_bundle(config.demo_data_dir)
        return {
            "targets": [
                {
                    "target_id": target.target_id,
                    "gene_name": target.gene_name,
                    "uniprot_accession": target.uniprot_accession,
                    "domain": target.domain_label,
                    "residue_span": list(target.residue_span),
                    "indication": target.indication,
                    "sequence_available": target.sequence_available,
                }
                for target in bundle.targets.values()
            ]
        }

    # -- tools ---------------------------------------------------------------

    @mcp.tool
    def analyze_plant_demo(plant_id: str) -> McpPlantAnalysis:
        """Dereplicate one preloaded plant extract and split new from known.

        Returns every peak sorted into `novel_peaks` and `known_peaks`, plus the
        `rediscovery_rate` - the share of the extract that is already in the
        literature, which is the number that justifies filtering before isolation.

        Peaks classed `ambiguous` are grouped with the novel ones: dereplication
        could not settle them, and calling them known is the costlier mistake.

        A peak carrying `candidate_smiles` has a PROPOSED structure inferred from
        its mass shift against a known reference. It has not been isolated or
        characterised. Say so whenever you quote one.

        Valid ids come from the `alfa://plants` resource.
        """
        try:
            bundle = load_bundle(config.demo_data_dir)
        except FixtureError as exc:
            raise ToolError(f"The demo fixtures could not be loaded: {exc}") from exc

        try:
            response = metabolomics_service.analyze(
                request_id=_request_id(), bundle=bundle, plant_id=plant_id
            )
        except KeyError as exc:
            known = ", ".join(sorted(bundle.plants)) or "none"
            raise ToolError(f"Unknown plant_id {plant_id!r}. Available: {known}.") from exc

        return mcp_views.plant_view(response)

    @mcp.tool
    def check_admet_pains(smiles: str) -> McpAdmetCheck:
        """Run the safety gate on one structure: PAINS, Brenk, NIH and ADMET.

        Returns a `verdict` of pass, caution or fail, the structural alerts behind
        it, and an `ood_status` applicability-domain badge.

        Two things to read carefully before you quote this:

        * An alert is not automatically a reason to stop. Assay-interference
          alerts (catechols, polyphenols) mean the screening readout cannot be
          trusted. Mechanism alerts (a peroxide bridge, a Michael acceptor) mark a
          covalent warhead, which is how several approved drugs work - artemisinin
          trips `BRENK:peroxide`. The verdict already weighs the difference; the
          alert names let you explain it.
        * `out_of_distribution` means the model is extrapolating. Treat its numbers
          as a hypothesis, not a measurement.

        Endpoints reported as null were not computed in this deployment. They are
        never defaulted to zero, because a zero probability is a claim.
        """
        try:
            bundle = load_bundle(config.demo_data_dir)
        except FixtureError as exc:
            raise ToolError(f"The demo fixtures could not be loaded: {exc}") from exc

        try:
            response = admet_service.evaluate(
                request_id=_request_id(),
                bundle=bundle,
                smiles=smiles,
                data_dir=config.demo_data_dir,
            )
        except ChemistryError as exc:
            raise ToolError(f"{smiles!r} is not a structure RDKit can parse: {exc}") from exc

        return mcp_views.admet_view(response)

    @mcp.tool
    async def run_boltz2_demo(
        target_id: str,
        smiles: str,
        force_live: bool = False,
    ) -> McpBoltzResult:
        """Co-fold a ligand into a target and estimate the binding affinity.

        Serves a cached complex when one exists. `force_live=True` calls the
        hosted Boltz-2 endpoint instead: that takes tens of seconds and consumes
        the project's free inference quota, so prefer the cache unless the point
        is to show that the live path works. The server may refuse it outright -
        live inference is off unless an operator enabled it, and asking again
        will not change that.

        Hard limits, enforced before anything runs: at most 128 heavy atoms in the
        ligand, one affinity ligand per call, and a target construct of at most
        600 residues. A request outside them is refused rather than truncated.

        If no complex is available - no cache entry and no provider configured -
        the result says so and leaves the scores null. It never returns a
        structure it did not compute.

        `binding_probability_pct` is the model's own binder/non-binder estimate.
        Read it next to the interface confidence in `note`: a confident-looking
        affinity on a low-ipTM interface is not evidence of anything.

        Valid ids come from the `alfa://targets` resource.
        """
        try:
            bundle = load_bundle(config.demo_data_dir)
        except FixtureError as exc:
            raise ToolError(f"The demo fixtures could not be loaded: {exc}") from exc

        provider = None
        if force_live:
            # Same gate as the REST route, for the same reason: this tool is
            # reachable over HTTP by anything that can open the port, and a
            # model that decides to "just check the live path" would be spending
            # a quota the demo needs. The operator enables it server-side.
            if not config.demo_allow_live_inference:
                raise ToolError(
                    "Live inference is disabled on this server, so force_live "
                    "cannot be honoured. Call again with force_live=False to "
                    "use the pre-computed cache."
                )
            try:
                provider = get_provider(config.structural_provider)
            except ValueError as exc:
                raise ToolError(str(exc)) from exc

        try:
            response = await cofolding_service.cofold(
                request_id=_request_id(),
                bundle=bundle,
                target_id=target_id,
                smiles=smiles,
                force_live=force_live,
                provider=provider,
                data_dir=config.demo_data_dir,
            )
        except KeyError as exc:
            known = ", ".join(sorted(bundle.targets)) or "none"
            raise ToolError(f"Unknown target_id {target_id!r}. Available: {known}.") from exc
        except GuardrailViolation as exc:
            raise ToolError(f"Refused by the payload guardrails: {exc}") from exc
        except ChemistryError as exc:
            raise ToolError(f"{smiles!r} is not a structure RDKit can parse: {exc}") from exc
        except ProviderError as exc:
            raise ToolError(f"The structural provider could not answer: {exc}") from exc

        return mcp_views.boltz_view(response)

    @mcp.tool
    def get_qbd_next_experiments(
        plant_family: str,
        min_purity: float = 80.0,
    ) -> McpQbDPlan:
        """Propose the next extraction runs for a botanical family (Task 5, ICH Q8).

        Fits a response surface to the family's 60-run matrix and returns ranked
        conditions, each with predicted purity, yield and bioactive content.

        `min_purity` is a hard specification, not a preference: the optimiser will
        not trade purity away for yield to make a proposal look good. If no
        condition in the design space can reach it, the plan comes back with the
        best achievable purity and a note saying the criterion is unreachable.
        That refusal is the correct answer, not a failure - report it as such
        rather than lowering the bar and presenting the result as a success.

        `thermal_ceiling_c` is read from the matrix itself (70 C for Euphorbiaceae,
        85 C for Apiaceae, and so on), because the ceiling is a property of the
        marker compound. Conditions above it are flagged
        `thermal_degradation_risk` and are excluded from proposals.

        Families: Asteraceae, Lamiaceae, Euphorbiaceae, Apiaceae.
        """
        try:
            family = BotanicalFamily(plant_family)
        except ValueError as exc:
            known = ", ".join(f.value for f in BotanicalFamily)
            raise ToolError(f"Unknown plant_family {plant_family!r}. Available: {known}.") from exc

        if not 0.0 <= min_purity <= 100.0:
            raise ToolError(f"min_purity must be a percentage in [0, 100], got {min_purity}.")

        try:
            rows = load_qbd_matrix(family, config.demo_data_dir)
        except FixtureError as exc:
            raise ToolError(f"The Task-5 matrix for {family.value} is unavailable: {exc}") from exc

        response = qbd_service.optimize(
            request_id=_request_id(),
            rows=rows,
            family=family,
            weight_purity=1.0,
            weight_yield=1.0,
            weight_bioactivity=1.0,
            temperature_ceiling_c=thermal_ceiling(rows),
            min_purity_pct=min_purity,
            n_suggestions=5,
        )
        return mcp_views.qbd_view(response)

    _log.info(
        "mcp_server_built",
        data_dir=str(config.demo_data_dir),
        structural_provider=config.structural_provider,
        tools=["analyze_plant_demo", "check_admet_pains", "run_boltz2_demo",
               "get_qbd_next_experiments"],
    )
    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the ALFA DISCOVERY demo MCP server.")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    server = build_server()
    if args.transport == "http":
        server.run(transport="http", host=args.host, port=args.port)
    else:
        server.run()


if __name__ == "__main__":
    main()
