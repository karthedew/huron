"""Discovery across all visible catalogs of one organization."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import LakeDep
from huron.applications.api.routes.pagination import Cursor
from huron.applications.api.routes.v1.schema.discovery import DiscoveryOut, MatchOut
from huron.core.lake.discovery import Query as DiscoveryQuery
from huron.pkg.errors import Invalid

__all__ = ["router"]

router = APIRouter(tags=["search"])


@router.get("/search")
async def search(
    org: str,
    actor: ActorDep,
    lake: LakeDep,
    q: Annotated[str, Query(max_length=200)] = "",
    catalog: str | None = None,
    kind: Annotated[str | None, Query(alias="type")] = None,
    label: Annotated[list[str] | None, Query(max_length=10)] = None,
    drafts: bool = False,
    schema_id: UUID | None = None,
    cursor: Cursor = None,
    limit: Annotated[int, Query(ge=1, le=25)] = 25,
) -> DiscoveryOut:
    """Find visible catalogs, namespaces, collections and schema versions in one organization."""
    query = DiscoveryQuery(org, q, catalog, kind, _labels(label or []), drafts, schema_id)
    page = await lake.discovery.search(actor, query, cursor, limit)
    return DiscoveryOut(
        items=[MatchOut.model_validate(hit, from_attributes=True) for hit in page.items],
        suggestion=page.suggestion,
        next_cursor=page.next_cursor,
        drafts_allowed=page.drafts_allowed,
    )


def _labels(filters: list[str]) -> tuple[tuple[str, str], ...]:
    result: dict[str, str] = {}
    for item in filters:
        k, sep, v = item.partition("=")
        if not sep or k in result:
            raise Invalid("use each label key once in key=value form")
        result[k] = v
    return tuple(sorted(result.items()))
