from __future__ import annotations

import httpx
from pydantic import BaseModel
from tenacity import retry

from ._base import DEFAULT_USER_AGENT, classify_response, retry_config
from .errors import NotFoundError


class AlphaFoldPrediction(BaseModel):
    entry_id: str
    uniprot_accession: str
    pdb_url: str
    cif_url: str | None = None
    avg_plddt: float | None = None
    uniprot_start: int | None = None
    uniprot_end: int | None = None
    latest_version: int | None = None


class AlphaFoldClient:
    """Async AlphaFold DB client. See https://alphafold.ebi.ac.uk/api-docs."""

    def __init__(
        self,
        base_url: str = "https://alphafold.ebi.ac.uk/api",
        timeout: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._own_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=self._base,
            timeout=timeout,
            headers={"Accept": "application/json", "User-Agent": DEFAULT_USER_AGENT},
        )

    async def __aenter__(self) -> "AlphaFoldClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._own_client:
            await self._client.aclose()

    @retry(**retry_config)
    async def _get(self, url: str) -> httpx.Response:
        # httpx lets absolute URLs override the configured base_url, so this handles
        # both /prediction/X and the file-server URL returned in pdbUrl.
        resp = await self._client.get(url)
        classify_response(resp)
        return resp

    async def get_prediction(self, accession: str) -> AlphaFoldPrediction | None:
        try:
            resp = await self._get(f"/prediction/{accession}")
        except NotFoundError:
            return None
        data = resp.json()
        if not isinstance(data, list) or not data:
            return None
        first = data[0]
        return AlphaFoldPrediction(
            entry_id=first["entryId"],
            uniprot_accession=first["uniprotAccession"],
            pdb_url=first["pdbUrl"],
            cif_url=first.get("cifUrl"),
            avg_plddt=first.get("globalMetricValue"),
            uniprot_start=first.get("uniprotStart"),
            uniprot_end=first.get("uniprotEnd"),
            latest_version=first.get("latestVersion"),
        )

    async def download_pdb(self, accession: str) -> bytes:
        pred = await self.get_prediction(accession)
        if pred is None:
            raise NotFoundError(404, f"no AlphaFold prediction for {accession}")
        resp = await self._get(pred.pdb_url)
        return resp.content
