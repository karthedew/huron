"""Discovery across all visible catalogs of one organization."""

from __future__ import annotations

import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import LakeDep
from huron.applications.api.routes.pagination import Cursor
from huron.applications.api.routes.v1.schema.discovery import DiscoveryOut, MatchOut
from huron.core.lake.discovery import Query as DiscoveryQuery
from huron.core.lake.discovery import Results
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
    facets: bool = False,
    cursor: Cursor = None,
    limit: Annotated[int, Query(ge=1, le=25)] = 25,
) -> DiscoveryOut:
    """Find visible records in one organization. Optionally count matches by kind."""
    query = DiscoveryQuery(org, q, catalog, kind, _labels(label or []), drafts, schema_id, facets)
    page = await lake.discovery.search(actor, query, cursor, limit)
    return _response(page, facets)


@router.get("/search/suggestions")
async def suggestions(
    request: Request,
    org: str,
    actor: ActorDep,
    lake: LakeDep,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=5)] = 5,
) -> DiscoveryOut:
    """Complete visible identifiers, names and titles in one organization."""
    work = asyncio.create_task(lake.discovery.suggest(actor, org, q, limit))

    async def stop_if_disconnected() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass
        work.cancel()

    watch = asyncio.create_task(stop_if_disconnected())
    try:
        return _response(await work)
    except asyncio.CancelledError:
        if watch.done() and not watch.cancelled():
            raise HTTPException(status_code=499, detail="the client disconnected") from None
        raise
    finally:
        watch.cancel()
        await asyncio.gather(watch, return_exceptions=True)


def _response(page: Results, facets: bool = False) -> DiscoveryOut:
    return DiscoveryOut(
        items=[MatchOut.model_validate(hit, from_attributes=True) for hit in page.items],
        suggestion=page.suggestion,
        next_cursor=page.next_cursor,
        drafts_allowed=page.drafts_allowed,
        facets=dict(page.facets) if facets else None,
    )


def _labels(filters: list[str]) -> tuple[tuple[str, str], ...]:
    result: dict[str, str] = {}
    for item in filters:
        k, sep, v = item.partition("=")
        if not sep or k in result:
            raise Invalid("use each label key once in key=value form")
        result[k] = v
    return tuple(sorted(result.items()))
