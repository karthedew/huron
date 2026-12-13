"""Configuration for PostgreSQL search and the internal embedding service."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from huron.core.lake.discovery import SearchOptions

if TYPE_CHECKING:
    import httpx

    from huron.pkg.cache import Cache
    from huron.pkg.metrics import Metrics


class SearchSettings(BaseModel):
    """Use an operator-selected, versioned model for optional semantic discovery."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    fuzzy: bool = True
    ranking: Literal["lexical", "hybrid"] = "lexical"
    endpoint: HttpUrl | None = None
    model: str = Field(default="", max_length=128)
    dimensions: int = Field(384, ge=1, le=16000)
    rrf_k: int = Field(60, ge=1, le=10000)
    timeout_seconds: float = Field(0.25, gt=0, le=30)
    min_similarity: float = Field(0.5, ge=-1, le=1)

    @model_validator(mode="after")
    def _validate(self) -> SearchSettings:
        if self.ranking == "hybrid" and not (self.endpoint and self.model.strip()):
            raise ValueError("set the embedding endpoint and versioned model for hybrid ranking")
        if self.endpoint and (
            self.endpoint.username
            or self.endpoint.password
            or self.endpoint.query
            or self.endpoint.fragment
        ):
            raise ValueError("use an embedding URL without credentials or query parameters")
        return self

    def options(
        self, client: httpx.AsyncClient, cache: Cache | None = None, metrics: Metrics | None = None
    ) -> SearchOptions:
        """Build a policy for full searches and a separate shortcut for suggestions."""
        embeddings = None
        if self.ranking == "hybrid":
            from huron.applications.embeddings import InternalEmbeddings

            embeddings = InternalEmbeddings(client, self, cache=cache, metrics=metrics)
        return SearchOptions(self.fuzzy, embeddings, self.rrf_k, self.min_similarity, metrics)
