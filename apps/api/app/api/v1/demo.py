"""`/v1/demo/*` - the four interactive tabs of ALFA DISCOVERY v1.

Read-only by construction. There is no upload route in this module and no write
path to add one by accident: every endpoint names a preloaded dossier, molecule
or target by id, and the only free-text input is a SMILES string that is parsed
by RDKit before it reaches anything else.

That is not laziness about file handling - it is the single decision that keeps
a 48-hour demo standing. Parsing arbitrary .mzML and user Excel is where sprints
and live demos go to die.
"""

from __future__ import annotations

from urllib.parse import urlencode

import structlog
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import PlainTextResponse

from ...config import Settings
from ...middleware.request_id import request_id
from ...schemas.demo import (
    AdmetRequest,
    AdmetResponse,
    CoFoldingRequest,
    CoFoldingResponse,
    ComputeBackend,
    DataSource,
    DemoMeta,
    MetabolomicsRequest,
    MetabolomicsResponse,
    PlantDetailResponse,
    PlantListResponse,
    QbDRequest,
    QbDResponse,
    TargetListResponse,
)
from ...services.demo import admet as admet_service
from ...services.demo import cofolding as cofolding_service
from ...services.demo import metabolomics as metabolomics_service
from ...services.demo import qbd as qbd_service
from ...services.demo.chemistry import ChemistryError
from ...services.demo.fixtures import (
    DemoBundle,
    FixtureError,
    load_bundle,
    load_qbd_matrix,
    thermal_ceiling,
)
from ...services.demo.providers import GuardrailViolation, ProviderError, get_provider
from ...services.demo.qbd_export import render_qbd_xlsx
from .deps import settings_dep

_log = structlog.get_logger(__name__)

router = APIRouter()


def demo_bundle(settings: Settings = Depends(settings_dep)) -> DemoBundle:
    """Load (once) and share the curated dossiers."""
    try:
        return load_bundle(settings.demo_data_dir)
    except FixtureError as exc:
        # A broken fixture is a deployment fault, not a client fault.
        raise HTTPException(status_code=500, detail=f"demo fixtures are invalid: {exc}") from exc


def _meta_only(runtime_ms: int = 0) -> DemoMeta:
    return DemoMeta(
        data_source=DataSource.CURATED_DEMO,
        backend=ComputeBackend.FIXTURE,
        runtime_ms=runtime_ms,
    )


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------


@router.get("/plants", response_model=PlantListResponse)
async def list_plants(
    rid: str = Depends(request_id),
    bundle: DemoBundle = Depends(demo_bundle),
) -> PlantListResponse:
    return PlantListResponse(
        request_id=rid,
        plants=[metabolomics_service.plant_summary(p) for p in bundle.plants.values()],
        meta=_meta_only(),
    )


@router.get("/plants/{plant_id}", response_model=PlantDetailResponse)
async def get_plant(
    plant_id: str,
    rid: str = Depends(request_id),
    bundle: DemoBundle = Depends(demo_bundle),
) -> PlantDetailResponse:
    plant = bundle.plants.get(plant_id)
    if plant is None:
        raise HTTPException(status_code=404, detail=f"unknown plant_id {plant_id!r}")
    return PlantDetailResponse(
        request_id=rid,
        dossier=metabolomics_service.plant_dossier(plant),
        meta=_meta_only(),
    )


@router.get("/targets", response_model=TargetListResponse)
async def list_targets(
    rid: str = Depends(request_id),
    bundle: DemoBundle = Depends(demo_bundle),
) -> TargetListResponse:
    return TargetListResponse(
        request_id=rid,
        targets=list(bundle.targets.values()),
        meta=DemoMeta(
            data_source=DataSource.CURATED_DEMO,
            backend=ComputeBackend.FIXTURE,
            runtime_ms=0,
            notes=[
                note
                for note in bundle.target_notes.values()
            ],
        ),
    )


# ---------------------------------------------------------------------------
# Tab 1 - Plant X-Ray
# ---------------------------------------------------------------------------


@router.post("/metabolomics", response_model=MetabolomicsResponse)
async def metabolomics(
    body: MetabolomicsRequest,
    rid: str = Depends(request_id),
    bundle: DemoBundle = Depends(demo_bundle),
) -> MetabolomicsResponse:
    try:
        return metabolomics_service.analyze(
            request_id=rid,
            bundle=bundle,
            plant_id=body.plant_id,
            min_intensity=body.min_intensity,
            verdicts=body.verdicts,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"unknown plant_id {exc}") from exc


# ---------------------------------------------------------------------------
# Tab 2 - Safety & ADMET gate
# ---------------------------------------------------------------------------


@router.post("/admet", response_model=AdmetResponse)
async def admet(
    body: AdmetRequest,
    rid: str = Depends(request_id),
    bundle: DemoBundle = Depends(demo_bundle),
    settings: Settings = Depends(settings_dep),
) -> AdmetResponse:
    if not body.molecule_id and not body.smiles:
        raise HTTPException(status_code=422, detail="molecule_id or smiles is required")

    try:
        return admet_service.evaluate(
            request_id=rid,
            bundle=bundle,
            smiles=body.smiles,
            molecule_id=body.molecule_id,
            data_dir=settings.demo_data_dir,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"unknown molecule_id {exc}") from exc
    except ChemistryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Tab 3 - 3D co-folding & affinity
# ---------------------------------------------------------------------------


@router.post("/boltz", response_model=CoFoldingResponse)
async def boltz(
    body: CoFoldingRequest,
    rid: str = Depends(request_id),
    bundle: DemoBundle = Depends(demo_bundle),
    settings: Settings = Depends(settings_dep),
) -> CoFoldingResponse:
    if not body.molecule_id and not body.smiles:
        raise HTTPException(status_code=422, detail="molecule_id or smiles is required")

    provider = None
    if body.force_live:
        # The only paid operation in a read-only demo, and the only one that
        # writes. There is no login here, so whoever reaches this port could
        # otherwise spend the project's free NIM quota and fill the cache
        # directory at will - and that quota is what the demo itself runs on an
        # hour later. The server decides, not the request body.
        if not settings.demo_allow_live_inference:
            # The name of the setting goes to the operator's log, not to the page:
            # whoever pressed the button cannot act on it.
            _log.info("live_inference_refused", enable_with="DEMO_ALLOW_LIVE_INFERENCE=true")
            raise HTTPException(
                status_code=403,
                detail=(
                    "Live inference is disabled on this server. It serves "
                    "pre-computed structures only."
                ),
            )
        try:
            provider = get_provider(settings.structural_provider)
        except ProviderError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    try:
        return await cofolding_service.cofold(
            request_id=rid,
            bundle=bundle,
            target_id=body.target_id,
            smiles=body.smiles,
            molecule_id=body.molecule_id,
            force_live=body.force_live,
            provider=provider,
            data_dir=settings.demo_data_dir,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"unknown id {exc}") from exc
    except GuardrailViolation as exc:
        # 422, not 500: the request was well-formed but outside what Boltz-2
        # accepts, and the response carries the limits so the UI can explain it.
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"Boltz-2 payload guardrail: {exc}",
                "guardrails": exc.guardrails.model_dump(),
            },
        ) from exc
    except ChemistryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/structures/{cache_key}.mmcif", response_class=PlainTextResponse)
async def structure(
    cache_key: str,
    settings: Settings = Depends(settings_dep),
) -> PlainTextResponse:
    """Serve a cached mmCIF to the Mol* viewer."""
    # The key is content-addressed hex; refusing anything else keeps this from
    # becoming a path-traversal read of the server's filesystem.
    if not cache_key.isalnum() or len(cache_key) > 64:
        raise HTTPException(status_code=400, detail="malformed structure key")

    path = settings.demo_data_dir / "precomputed" / "boltz" / f"{cache_key}.mmcif"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="no cached structure for that key")

    return PlainTextResponse(
        path.read_text(encoding="utf-8"),
        media_type="chemical/x-mmcif",
    )


# ---------------------------------------------------------------------------
# Tab 4 - Task 5 QbD optimiser
# ---------------------------------------------------------------------------


def _run_qbd(body: QbDRequest, rid: str, settings: Settings) -> QbDResponse:
    """The optimisation itself, shared by the JSON route and the .xlsx route.

    Both must produce the same plan: the workbook a technician carries to the
    bench has to be the plan the chemist approved on screen, not a second run
    that happened to land somewhere else. The optimiser is seeded, so calling it
    twice with one request is reproducible - but only if there is exactly one
    place that builds the call, which is this function.
    """
    try:
        rows = load_qbd_matrix(body.plant_family, settings.demo_data_dir)
    except FixtureError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    # An omitted ceiling means "the one this matrix was measured under", which the
    # data carries. Defaulting to a constant here would quietly over-constrain every
    # family whose marker survives more heat than Euphorbia's ingenane diterpenes.
    ceiling = body.temperature_ceiling_c
    if ceiling is None:
        ceiling = thermal_ceiling(rows)

    return qbd_service.optimize(
        request_id=rid,
        rows=rows,
        family=body.plant_family,
        weight_purity=body.weight_purity,
        weight_yield=body.weight_yield,
        weight_bioactivity=body.weight_bioactivity,
        temperature_ceiling_c=ceiling,
        min_purity_pct=body.min_purity_pct,
        n_suggestions=body.n_suggestions,
    )


def _export_url(body: QbDRequest) -> str:
    """The GET address that regenerates this exact plan as a workbook.

    A path on the API server rather than a path on its filesystem: the client is
    a browser, and a server-side path would be both unusable and a small leak of
    the deployment's layout.
    """
    query = urlencode(
        {
            "plant_family": body.plant_family.value,
            "weight_purity": body.weight_purity,
            "weight_yield": body.weight_yield,
            "weight_bioactivity": body.weight_bioactivity,
            "min_purity_pct": body.min_purity_pct,
            "n_suggestions": body.n_suggestions,
            **(
                {"temperature_ceiling_c": body.temperature_ceiling_c}
                if body.temperature_ceiling_c is not None
                else {}
            ),
        }
    )
    return f"/v1/discovery/qbd/export.xlsx?{query}"


@router.post("/qbd", response_model=QbDResponse)
async def qbd(
    body: QbDRequest,
    rid: str = Depends(request_id),
    settings: Settings = Depends(settings_dep),
) -> QbDResponse:
    result = _run_qbd(body, rid, settings)
    # Offer the download only when there is a plan to download. An export button
    # over an empty plan would hand the technician a sheet with no runs in it.
    if result.next_experiments:
        result.xlsx_export_path = _export_url(body)
    return result


@router.get("/qbd/export.xlsx")
async def qbd_export(
    body: QbDRequest = Depends(),
    rid: str = Depends(request_id),
    settings: Settings = Depends(settings_dep),
) -> Response:
    """The same plan as `POST /qbd`, as the workbook a lab runs from."""
    result = _run_qbd(body, rid, settings)
    if not result.next_experiments:
        raise HTTPException(
            status_code=409,
            detail=(
                "The optimiser proposed no runs under these constraints, so there "
                "is nothing to export. Relax the purity criterion or the ceiling."
            ),
        )

    payload = render_qbd_xlsx(result, plant_family=body.plant_family.value)
    filename = f"alfa-qbd-{body.plant_family.value.lower()}-{result.request_id[:8]}.xlsx"
    return Response(
        content=payload,
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
