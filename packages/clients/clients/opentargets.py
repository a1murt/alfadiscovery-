"""Open Targets Platform GraphQL client.

Open Targets aggregates evidence linking diseases to potential drug targets
across 20+ data sources (literature, genetics, expression, drugs). We use it
as the entry point for disease-first discovery: user types a disease name,
we search EFO ontology, then pull the top targets ranked by their composite
association score.

The full schema is large; we expose two narrow operations:

* :func:`search_disease` — text search over EFO names + synonyms, returns
  ``(efo_id, name, description, therapeutic_areas)`` candidates.
* :func:`top_targets_for_disease` — paged, score-ranked
  ``Disease.associatedTargets`` query that resolves UniProt accession from
  the ``proteinIds`` cross-reference list (Open Targets keys targets by
  Ensembl gene ID; we need UniProt for the rest of the dockbench pipeline).
"""

from __future__ import annotations

import httpx
from pydantic import BaseModel, ConfigDict
from tenacity import retry

from ._base import DEFAULT_USER_AGENT, classify_response, retry_config

# Public production endpoint, versioned. v4 has been stable since 2023.
OPENTARGETS_GRAPHQL = "https://api.platform.opentargets.org/api/v4/graphql"


class DiseaseHit(BaseModel):
    """One row of a disease search result."""

    model_config = ConfigDict(frozen=True)

    efo_id: str
    name: str
    description: str | None = None
    therapeutic_areas: list[str] = []


class TargetAssociation(BaseModel):
    """One row of ``Disease.associatedTargets``.

    ``uniprot_accession`` is the SwissProt/TrEMBL accession we plumb into
    the rest of the pipeline. May be ``None`` for non-protein-coding targets
    or pseudogenes — callers should skip those.
    """

    model_config = ConfigDict(frozen=True)

    ensembl_id: str
    approved_symbol: str
    approved_name: str | None = None
    uniprot_accession: str | None = None
    score: float


_SEARCH_QUERY = """
query DiseaseSearch($q: String!, $size: Int!) {
  search(queryString: $q, entityNames: ["disease"], page: { index: 0, size: $size }) {
    hits {
      id
      name
      description
      object {
        ... on Disease {
          therapeuticAreas {
            id
            name
          }
        }
      }
    }
  }
}
"""

_TARGETS_QUERY = """
query DiseaseTargets($efoId: String!, $size: Int!, $index: Int!) {
  disease(efoId: $efoId) {
    id
    name
    associatedTargets(page: { index: $index, size: $size }, orderByScore: "score") {
      count
      rows {
        score
        target {
          id
          approvedSymbol
          approvedName
          proteinIds {
            id
            source
          }
        }
      }
    }
  }
}
"""


def _pick_uniprot(protein_ids: list[dict]) -> str | None:
    """Open Targets ``proteinIds`` is a heterogeneous list of cross-refs.

    Prefer SwissProt (manually curated) over TrEMBL (automatic) when both
    are present — the SwissProt accession is what UniProt's REST endpoint
    expects and what ChEMBL keys targets by.
    """
    swiss = next(
        (p["id"] for p in protein_ids if p.get("source") == "uniprot_swissprot"),
        None,
    )
    if swiss:
        return swiss
    trembl = next(
        (p["id"] for p in protein_ids if p.get("source") == "uniprot_trembl"),
        None,
    )
    return trembl


class OpenTargetsClient:
    """Async GraphQL client for Open Targets Platform v4."""

    def __init__(
        self,
        endpoint: str = OPENTARGETS_GRAPHQL,
        *,
        timeout: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=timeout,
            headers={"User-Agent": DEFAULT_USER_AGENT, "accept": "application/json"},
        )

    async def __aenter__(self) -> OpenTargetsClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._owns_client:
            await self._client.aclose()

    @retry(**retry_config)
    async def _post(self, query: str, variables: dict) -> dict:
        resp = await self._client.post(
            self._endpoint, json={"query": query, "variables": variables}
        )
        classify_response(resp)
        payload = resp.json()
        if "errors" in payload and payload["errors"]:
            # GraphQL-level errors come back as 200; surface the first one.
            from .errors import ClientError

            msg = payload["errors"][0].get("message", "graphql error")
            raise ClientError(502, msg, url=self._endpoint)
        return payload.get("data") or {}

    async def search_disease(self, query: str, *, size: int = 10) -> list[DiseaseHit]:
        """Free-text search over EFO disease names + synonyms."""
        data = await self._post(_SEARCH_QUERY, {"q": query, "size": size})
        hits = (data.get("search") or {}).get("hits") or []
        out: list[DiseaseHit] = []
        for h in hits:
            obj = h.get("object") or {}
            tas = obj.get("therapeuticAreas") or []
            out.append(
                DiseaseHit(
                    efo_id=h["id"],
                    name=h["name"],
                    description=h.get("description"),
                    therapeutic_areas=[ta["name"] for ta in tas if ta.get("name")],
                )
            )
        return out

    async def top_targets_for_disease(
        self, efo_id: str, *, size: int = 25, index: int = 0
    ) -> tuple[str | None, int, list[TargetAssociation]]:
        """Top targets for a disease, ranked by composite Open Targets score.

        Returns ``(disease_name, total_count, rows)``. ``disease_name`` is None
        if Open Targets doesn't recognise the EFO id (returns null for the
        ``disease`` field instead of 404 — GraphQL-style soft miss).
        """
        data = await self._post(
            _TARGETS_QUERY, {"efoId": efo_id, "size": size, "index": index}
        )
        disease = data.get("disease")
        if disease is None:
            return None, 0, []
        assoc = disease.get("associatedTargets") or {}
        rows: list[TargetAssociation] = []
        for r in assoc.get("rows") or []:
            t = r.get("target") or {}
            rows.append(
                TargetAssociation(
                    ensembl_id=t.get("id", ""),
                    approved_symbol=t.get("approvedSymbol", ""),
                    approved_name=t.get("approvedName"),
                    uniprot_accession=_pick_uniprot(t.get("proteinIds") or []),
                    score=float(r.get("score") or 0.0),
                )
            )
        return disease.get("name"), int(assoc.get("count") or 0), rows
