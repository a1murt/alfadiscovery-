from __future__ import annotations

from typing import Any

import httpx
import structlog
from pydantic import BaseModel, Field
from tenacity import retry

from ._base import DEFAULT_USER_AGENT, classify_response, retry_config

log = structlog.get_logger(__name__)

# ChEMBL's `page_meta.next` links are server-root relative: "/chembl/api/data/activity.json?..."
# Our httpx base_url already ends with /chembl/api/data, so we strip this prefix before reusing.
_CHEMBL_PATH_PREFIX = "/chembl/api/data"


class ChEMBLTarget(BaseModel):
    target_chembl_id: str
    pref_name: str | None = None
    organism: str | None = None
    target_type: str | None = None
    uniprot_accession: str | None = None


class Activity(BaseModel):
    activity_id: int | None = None
    molecule_chembl_id: str
    canonical_smiles: str | None = None
    standard_type: str
    standard_relation: str | None = None
    standard_value: float | None = None
    standard_units: str | None = None
    pchembl_value: float | None = None
    target_chembl_id: str
    assay_chembl_id: str | None = None


class MoleculeProperties(BaseModel):
    mw: float | None = None
    qed: float | None = None
    alogp: float | None = None
    psa: float | None = None
    hba: int | None = None
    hbd: int | None = None
    aromatic_rings: int | None = None
    heavy_atoms: int | None = None
    num_ro5_violations: int | None = None
    rtb: int | None = None


class Molecule(BaseModel):
    chembl_id: str
    pref_name: str | None = None
    canonical_smiles: str | None = None
    properties: MoleculeProperties = Field(default_factory=MoleculeProperties)


def _as_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


def _as_int(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(float(v))
    except (ValueError, TypeError):
        return None


def _parse_activity(raw: dict[str, Any], fallback_target: str) -> Activity | None:
    try:
        return Activity(
            activity_id=_as_int(raw.get("activity_id")),
            molecule_chembl_id=raw["molecule_chembl_id"],
            canonical_smiles=raw.get("canonical_smiles"),
            standard_type=raw["standard_type"],
            standard_relation=raw.get("standard_relation"),
            standard_value=_as_float(raw.get("standard_value")),
            standard_units=raw.get("standard_units"),
            pchembl_value=_as_float(raw.get("pchembl_value")),
            target_chembl_id=raw.get("target_chembl_id") or fallback_target,
            assay_chembl_id=raw.get("assay_chembl_id"),
        )
    except (KeyError, ValueError, TypeError) as e:
        log.warning("skip_malformed_activity", error=str(e), raw_keys=list(raw.keys())[:6])
        return None


def _parse_molecule(m: dict[str, Any]) -> Molecule:
    structs = m.get("molecule_structures") or {}
    props = m.get("molecule_properties") or {}
    return Molecule(
        chembl_id=m["molecule_chembl_id"],
        pref_name=m.get("pref_name"),
        canonical_smiles=structs.get("canonical_smiles"),
        properties=MoleculeProperties(
            mw=_as_float(props.get("mw_freebase")),
            qed=_as_float(props.get("qed_weighted")),
            alogp=_as_float(props.get("alogp")),
            psa=_as_float(props.get("psa")),
            hba=_as_int(props.get("hba")),
            hbd=_as_int(props.get("hbd")),
            aromatic_rings=_as_int(props.get("aromatic_rings")),
            heavy_atoms=_as_int(props.get("heavy_atoms")),
            num_ro5_violations=_as_int(props.get("num_ro5_violations")),
            rtb=_as_int(props.get("rtb")),
        ),
    )


class ChEMBLClient:
    """Async ChEMBL REST client. See https://www.ebi.ac.uk/chembl/api/data/docs."""

    def __init__(
        self,
        base_url: str = "https://www.ebi.ac.uk/chembl/api/data",
        timeout: float = 60.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._own_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=self._base,
            timeout=timeout,
            headers={"Accept": "application/json", "User-Agent": DEFAULT_USER_AGENT},
        )

    async def __aenter__(self) -> "ChEMBLClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._own_client:
            await self._client.aclose()

    @retry(**retry_config)
    async def _get(self, path: str, params: dict[str, Any] | None = None) -> httpx.Response:
        resp = await self._client.get(path, params=params)
        classify_response(resp)
        return resp

    async def get_target_by_uniprot(self, accession: str) -> ChEMBLTarget | None:
        resp = await self._get(
            "/target.json",
            {"target_components__accession": accession, "limit": 5},
        )
        data = resp.json()
        targets = data.get("targets") or []
        # Prefer SINGLE PROTEIN entries when multiple matches exist.
        ordered = sorted(
            targets,
            key=lambda t: 0 if t.get("target_type") == "SINGLE PROTEIN" else 1,
        )
        if not ordered:
            return None
        t = ordered[0]
        return ChEMBLTarget(
            target_chembl_id=t["target_chembl_id"],
            pref_name=t.get("pref_name"),
            organism=t.get("organism"),
            target_type=t.get("target_type"),
            uniprot_accession=accession,
        )

    async def get_activities(
        self, target_chembl_id: str, limit: int = 500
    ) -> list[Activity]:
        acts: list[Activity] = []
        page_size = min(limit, 200)
        path: str | None = "/activity.json"
        params: dict[str, Any] | None = {
            "target_chembl_id": target_chembl_id,
            "standard_type__in": "IC50,Ki,Kd",
            "standard_relation": "=",
            "standard_units": "nM",
            "pchembl_value__isnull": "false",
            "order_by": "-pchembl_value",
            "limit": page_size,
        }
        while path and len(acts) < limit:
            resp = await self._get(path, params)
            data = resp.json()
            for raw in data.get("activities", []) or []:
                parsed = _parse_activity(raw, target_chembl_id)
                if parsed is not None:
                    acts.append(parsed)
                if len(acts) >= limit:
                    break

            next_url = (data.get("page_meta") or {}).get("next")
            if next_url and len(acts) < limit:
                if next_url.startswith(_CHEMBL_PATH_PREFIX):
                    path = next_url[len(_CHEMBL_PATH_PREFIX):]
                else:
                    path = next_url
                params = None  # query already baked into next_url
            else:
                path = None
        return acts

    async def get_molecule(self, chembl_id: str) -> Molecule:
        resp = await self._get(f"/molecule/{chembl_id}.json")
        return _parse_molecule(resp.json())

    async def get_approved_drugs(self, limit: int = 200) -> list[Molecule]:
        """FDA-approved (or equivalent regulator) drugs with SMILES.

        Drives the de-novo / drug-repurposing fallback in ``run_screen`` for
        targets without ChEMBL bioactivity data. Filters by ``max_phase=4``;
        skips entries without canonical SMILES.
        """
        out: list[Molecule] = []
        page_size = min(limit, 200)
        path: str | None = "/molecule.json"
        params: dict[str, Any] | None = {
            "max_phase": 4,
            "molecule_structures__canonical_smiles__isnull": "false",
            "limit": page_size,
        }
        while path and len(out) < limit:
            resp = await self._get(path, params)
            data = resp.json()
            for raw in data.get("molecules", []) or []:
                mol = _parse_molecule(raw)
                if not mol.canonical_smiles:
                    continue
                out.append(mol)
                if len(out) >= limit:
                    break
            next_url = (data.get("page_meta") or {}).get("next")
            if next_url and len(out) < limit:
                path = (
                    next_url[len(_CHEMBL_PATH_PREFIX):]
                    if next_url.startswith(_CHEMBL_PATH_PREFIX)
                    else next_url
                )
                params = None
            else:
                path = None
        return out
