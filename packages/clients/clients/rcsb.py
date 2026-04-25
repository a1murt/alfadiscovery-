from __future__ import annotations

import asyncio
import math
from typing import Any

import httpx
from pydantic import BaseModel, Field
from tenacity import retry

from ._base import DEFAULT_USER_AGENT, classify_response, retry_config
from .errors import ClientError, NotFoundError


class StructureRef(BaseModel):
    pdb_id: str
    has_ligand: bool
    resolution: float | None = None
    ligand_ids: list[str] = Field(default_factory=list)
    method: str | None = None


class StructureMetadata(BaseModel):
    pdb_id: str
    resolution: float | None = None
    method: str | None = None
    chains: int = 0
    ligand_ids: list[str] = Field(default_factory=list)
    has_ligand: bool = False


class BindingSiteRef(BaseModel):
    pdb_id: str
    ligand_id: str
    num_heavy_atoms: int
    centroid: tuple[float, float, float]
    box_min: tuple[float, float, float]
    box_max: tuple[float, float, float]


def _parse_ligand_coords(
    pdb_text: str, ligand_id: str
) -> list[tuple[float, float, float]]:
    """Extract heavy-atom coords for a HETATM residue from a PDB file."""
    target = ligand_id.strip().upper()
    coords: list[tuple[float, float, float]] = []
    for line in pdb_text.splitlines():
        if not line.startswith("HETATM") or len(line) < 54:
            continue
        resname = line[17:20].strip().upper()
        if resname != target:
            continue
        element = line[76:78].strip().upper() if len(line) >= 78 else ""
        if element == "H":
            continue
        try:
            x = float(line[30:38])
            y = float(line[38:46])
            z = float(line[46:54])
        except ValueError:
            continue
        coords.append((x, y, z))
    return coords


class RCSBClient:
    """Async RCSB PDB client covering search, data, and file APIs."""

    def __init__(
        self,
        search_url: str = "https://search.rcsb.org/rcsbsearch/v2/query",
        data_url: str = "https://data.rcsb.org",
        files_url: str = "https://files.rcsb.org",
        timeout: float = 30.0,
        max_concurrent_metadata: int = 8,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._search_url = search_url
        self._data_url = data_url.rstrip("/")
        self._files_url = files_url.rstrip("/")
        self._own_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=timeout,
            headers={"Accept": "application/json", "User-Agent": DEFAULT_USER_AGENT},
        )
        self._sem = asyncio.Semaphore(max_concurrent_metadata)

    async def __aenter__(self) -> "RCSBClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._own_client:
            await self._client.aclose()

    @retry(**retry_config)
    async def _post(self, url: str, json_body: dict[str, Any]) -> httpx.Response:
        resp = await self._client.post(url, json=json_body)
        classify_response(resp)
        return resp

    @retry(**retry_config)
    async def _get(self, url: str) -> httpx.Response:
        resp = await self._client.get(url)
        classify_response(resp)
        return resp

    async def find_structures_for_uniprot(self, accession: str) -> list[StructureRef]:
        query = {
            "query": {
                "type": "terminal",
                "service": "text",
                "parameters": {
                    "operator": "exact_match",
                    "value": accession,
                    "attribute": "rcsb_polymer_entity_container_identifiers.reference_sequence_identifiers.database_accession",
                },
            },
            "return_type": "entry",
            "request_options": {"paginate": {"start": 0, "rows": 50}},
        }
        try:
            resp = await self._post(self._search_url, query)
        except NotFoundError:
            return []
        # RCSB's search endpoint returns 204 with an empty body when there are
        # zero hits (e.g. for non-human UniProt accessions with no PDB entries).
        # Treat anything we can't parse as JSON the same as "no hits".
        if not resp.content:
            return []
        try:
            data = resp.json()
        except ValueError:
            return []
        ids = [hit["identifier"] for hit in data.get("result_set", [])]
        if not ids:
            return []

        async def fetch(pdb_id: str) -> StructureRef | None:
            try:
                md = await self.get_structure_metadata(pdb_id)
            except ClientError:
                return None
            return StructureRef(
                pdb_id=md.pdb_id,
                has_ligand=md.has_ligand,
                resolution=md.resolution,
                ligand_ids=md.ligand_ids,
                method=md.method,
            )

        gathered = await asyncio.gather(*(fetch(pid) for pid in ids))
        refs = [r for r in gathered if r is not None]
        inf = math.inf
        refs.sort(
            key=lambda r: (
                0 if r.has_ligand else 1,
                r.resolution if r.resolution is not None else inf,
            )
        )
        return refs

    async def get_structure_metadata(self, pdb_id: str) -> StructureMetadata:
        async with self._sem:
            resp = await self._get(f"{self._data_url}/rest/v1/core/entry/{pdb_id.upper()}")
        data = resp.json()
        info = data.get("rcsb_entry_info") or {}
        res_list = info.get("resolution_combined") or []
        resolution = float(res_list[0]) if res_list else None
        bound = info.get("nonpolymer_bound_components") or []
        ligand_ids = [str(x) for x in bound]
        return StructureMetadata(
            pdb_id=pdb_id.upper(),
            resolution=resolution,
            method=info.get("experimental_method"),
            chains=int(info.get("deposited_polymer_entity_instance_count") or 0),
            ligand_ids=ligand_ids,
            has_ligand=bool(ligand_ids),
        )

    async def download_pdb(self, pdb_id: str) -> bytes:
        resp = await self._get(f"{self._files_url}/download/{pdb_id.upper()}.pdb")
        return resp.content

    async def get_native_ligand_coords(
        self, pdb_id: str, ligand_id: str
    ) -> BindingSiteRef:
        pdb_bytes = await self.download_pdb(pdb_id)
        text = pdb_bytes.decode("utf-8", errors="replace")
        coords = _parse_ligand_coords(text, ligand_id)
        if not coords:
            raise ValueError(f"ligand {ligand_id!r} not found in {pdb_id}")
        xs = [c[0] for c in coords]
        ys = [c[1] for c in coords]
        zs = [c[2] for c in coords]
        n = len(coords)
        centroid = (sum(xs) / n, sum(ys) / n, sum(zs) / n)
        box_min = (min(xs), min(ys), min(zs))
        box_max = (max(xs), max(ys), max(zs))
        return BindingSiteRef(
            pdb_id=pdb_id.upper(),
            ligand_id=ligand_id.upper(),
            num_heavy_atoms=n,
            centroid=centroid,
            box_min=box_min,
            box_max=box_max,
        )
