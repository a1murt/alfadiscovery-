from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel, Field
from tenacity import retry

from ._base import DEFAULT_USER_AGENT, classify_response, retry_config


class PfamDomain(BaseModel):
    pfam_id: str
    name: str | None = None


class DiseaseAssociation(BaseModel):
    disease_id: str
    accession: str | None = None
    description: str | None = None


class UniProtEntry(BaseModel):
    accession: str
    uniprot_id: str | None = None
    gene_name: str | None = None
    gene_synonyms: list[str] = Field(default_factory=list)
    protein_name: str | None = None
    organism_scientific: str | None = None
    organism_common: str | None = None
    taxon_id: int | None = None
    sequence: str
    sequence_length: int
    function_summary: str | None = None
    pfam_domains: list[PfamDomain] = Field(default_factory=list)
    diseases: list[DiseaseAssociation] = Field(default_factory=list)


def _parse_entry(raw: dict[str, Any]) -> UniProtEntry:
    """Parse a UniProtKB JSON entry into a typed model."""
    genes = raw.get("genes") or []
    gene_name: str | None = None
    synonyms: list[str] = []
    if genes:
        gn = genes[0].get("geneName") or {}
        gene_name = gn.get("value")
        synonyms = [s["value"] for s in genes[0].get("synonyms", []) or [] if s.get("value")]

    recommended = (raw.get("proteinDescription") or {}).get("recommendedName") or {}
    protein_name = (recommended.get("fullName") or {}).get("value")

    org = raw.get("organism") or {}
    seq = raw.get("sequence") or {}

    function_texts: list[str] = []
    diseases: list[DiseaseAssociation] = []
    for comment in raw.get("comments") or []:
        ctype = comment.get("commentType")
        if ctype == "FUNCTION":
            for t in comment.get("texts") or []:
                v = t.get("value")
                if v:
                    function_texts.append(v)
        elif ctype == "DISEASE":
            d = comment.get("disease") or {}
            if d.get("diseaseId"):
                diseases.append(
                    DiseaseAssociation(
                        disease_id=d["diseaseId"],
                        accession=d.get("diseaseAccession"),
                        description=d.get("description"),
                    )
                )

    pfams: list[PfamDomain] = []
    for xref in raw.get("uniProtKBCrossReferences") or []:
        if xref.get("database") == "Pfam":
            props = {p["key"]: p.get("value") for p in xref.get("properties", []) or [] if "key" in p}
            pfams.append(PfamDomain(pfam_id=xref["id"], name=props.get("EntryName")))

    return UniProtEntry(
        accession=raw["primaryAccession"],
        uniprot_id=raw.get("uniProtkbId"),
        gene_name=gene_name,
        gene_synonyms=synonyms,
        protein_name=protein_name,
        organism_scientific=org.get("scientificName"),
        organism_common=org.get("commonName"),
        taxon_id=org.get("taxonId"),
        sequence=seq.get("value", ""),
        sequence_length=int(seq.get("length", 0) or 0),
        function_summary=" ".join(function_texts) or None,
        pfam_domains=pfams,
        diseases=diseases,
    )


class UniProtClient:
    """Async UniProtKB REST client. See https://www.uniprot.org/help/api."""

    def __init__(
        self,
        base_url: str = "https://rest.uniprot.org",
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

    async def __aenter__(self) -> UniProtClient:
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

    async def search(
        self, query: str, size: int = 10, *, reviewed_only: bool = False
    ) -> list[UniProtEntry]:
        if reviewed_only:
            query = f"({query}) AND (reviewed:true)"
        resp = await self._get(
            "/uniprotkb/search",
            params={"query": query, "format": "json", "size": size},
        )
        data = resp.json()
        return [_parse_entry(e) for e in data.get("results", [])]

    async def get_by_accession(self, accession: str) -> UniProtEntry:
        resp = await self._get(f"/uniprotkb/{accession}", params={"format": "json"})
        return _parse_entry(resp.json())
