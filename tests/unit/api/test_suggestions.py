"""The toolbar has its own authenticated, bounded search operation."""

import asyncio

import pytest
from fastapi import HTTPException, Request
from starlette.types import Message

from huron.applications.api.routes.v1.endpoints.discovery import suggestions
from tests.support.api import Service
from tests.support.lake import actor


async def test_disconnect_cancels_a_suggestion_blocked_on_a_connection(seeded_api: Service) -> None:
    async def disconnect() -> Message:
        return {"type": "http.disconnect"}

    request = Request({"type": "http"}, receive=disconnect)
    runtime = seeded_api.runtime
    # Holding the memory store transaction blocks the next one indefinitely.
    async with runtime.store.transaction(), asyncio.timeout(1):
        with pytest.raises(HTTPException) as error:
            await suggestions(request, "helio", actor("erin", "helio-readers"), runtime.lake, "sol")
    assert error.value.status_code == 499


async def test_suggestions_bound_input_and_recheck_access(seeded_api: Service) -> None:
    url = "/api/v1/search/suggestions"
    client = seeded_api.client
    reader = await seeded_api.headers("erin")
    params = {"org": "helio", "q": "solar"}
    assert (await client.get(url, params=params)).status_code == 401
    result = await client.get(url, params=params, headers=reader)
    assert result.status_code == 200
    body = result.json()
    assert [hit["path"] for hit in body["items"]] == ["heliophysics.solar-wind"]
    assert body["suggestion"] is body["next_cursor"] is None
    assert not body["drafts_allowed"]
    for bad in [{"limit": "0"}, {"limit": "6"}, {"q": ""}, {"q": " "}, {"q": "x" * 201}]:
        response = await client.get(url, params={**params, **bad}, headers=reader)
        assert response.status_code == 422
    await client.put(
        "/api/v1/catalogs/heliophysics/grants/reader",
        json={"ldap_groups": []},
        headers=await seeded_api.headers("carol"),
    )
    assert (await client.get(url, params=params, headers=reader)).status_code == 404


async def test_parent_cancellation_propagates_when_the_caller_is_connected(
    seeded_api: Service,
) -> None:
    waiting = asyncio.Event()

    async def connected() -> Message:
        waiting.set()
        await asyncio.Event().wait()
        return {"type": "http.disconnect"}

    request = Request({"type": "http"}, receive=connected)
    runtime = seeded_api.runtime
    async with runtime.store.transaction(), asyncio.timeout(2):
        task = asyncio.create_task(
            suggestions(request, "helio", actor("erin", "helio-readers"), runtime.lake, "sol")
        )
        await waiting.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
