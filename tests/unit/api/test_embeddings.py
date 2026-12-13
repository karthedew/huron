"""Internal inference rejects unsafe configuration and malformed network replies."""

import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from huron.applications.api.search import SearchSettings
from huron.applications.embeddings import InternalEmbeddings
from huron.core.lake.discovery import Discovery, Query
from huron.core.metastore.store import MemoryStore
from huron.core.security.rbac import Role, Scope
from huron.pkg.cache import Cache, LocalCache
from huron.pkg.errors import NotFound
from huron.pkg.metrics import Metrics
from tests.support.catalog import tree
from tests.support.lake import actor

_CONFIG = {
    "ranking": "hybrid",
    "endpoint": "https://model.example/embed",
    "model": "solar-v3",
    "dimensions": 2,
}


def test_hybrid_settings_require_a_versioned_model_and_clean_endpoint() -> None:
    for change in [
        {"model": ""},
        {"endpoint": None},
        {"endpoint": "http://user:pass@model"},
        {"endpoint": "https://model/?token=private"},
        {"endpoint": "file:///private"},
        {"rrf_k": 0},
        {"dimensions": 0},
        {"timeout_seconds": 0},
        {"min_similarity": 2},
        {"ranking": "unknown"},
        {"unknown": 1},
    ]:
        with pytest.raises(ValidationError):
            SearchSettings.model_validate({**_CONFIG, **change})


async def test_check_scope_before_inference_and_recheck_after_grant_revocation() -> None:
    store = MemoryStore()
    org, cat, _ = await tree(store)
    calls = []
    reader = actor("erin", "team")
    query = Query(org.name, "wind")

    async def change_access(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["input"])
        async with store.transaction() as tx:
            await tx.grants.replace(Scope.catalog(cat.id), Role.READER, [], "admin")
        return httpx.Response(200, json={"model": "solar-v3", "embedding": [1, 2]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(change_access)) as client:
        search = Discovery(store, SearchSettings.model_validate(_CONFIG).options(client))
        with pytest.raises(NotFound):
            await search.search(reader, query)
        assert not calls
        async with store.transaction() as tx:
            await tx.grants.replace(Scope.catalog(cat.id), Role.READER, ["team"], "admin")
        assert (await search.suggest(reader, org.name, "solar")).items
        assert not calls
        with pytest.raises(NotFound):
            await search.search(reader, query)
        assert calls == ["wind"]


async def test_cache_is_for_query_vectors_only_and_contains_no_authority() -> None:
    seen = []

    def reply(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers and "cookie" not in request.headers
        body = json.loads(request.content)
        seen.append(body)
        return httpx.Response(200, json={"model": body["model"], "embedding": [3, -4]})

    metrics = Metrics()
    settings = SearchSettings.model_validate(_CONFIG)
    cache = Cache(LocalCache(2))
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(reply),
        headers={"Authorization": "secret"},
        cookies={"session": "secret"},
    ) as client:
        options = settings.options(client, cache, metrics)
        assert await options.vector(Query("h", "")) is None
        assert await options.vector(Query("h", "plasma", kind="schema")) is None
        for _ in range(2):
            assert await options.vector(Query("h", "plasma")) == (0.6, -0.8)
        assert seen == [{"model": "solar-v3", "input": "plasma"}]
        changed = settings.model_copy(update={"model": "solar-v4"})
        assert await changed.options(client, cache).vector(Query("h", "plasma")) == (0.6, -0.8)
        worker = InternalEmbeddings(client, settings, cache=cache, metrics=metrics, indexing=True)
        for _ in range(2):
            assert await worker.embed("plasma") == (0.6, -0.8)
        assert await worker.embed(" ") is None
        assert len(seen) == 4
        assert not SearchSettings().options(client).embeddings
        with pytest.raises(ValueError):
            InternalEmbeddings(client, SearchSettings())
    data = metrics.render()
    assert b'operation="index"' in data and b'operation="query"' in data
    assert b"plasma" not in data and b"secret" not in data


@pytest.mark.parametrize(
    "bad",
    [
        b"[]",
        b"bad",
        b"x" * (1024 * 1024 + 1),
        b'{"model":"stale","embedding":[1,2]}',
        b'{"model":"solar-v3","embedding":[1,2,3]}',
        b'{"model":"solar-v3","embedding":[1,true]}',
        b'{"model":"solar-v3","embedding":[0,0]}',
        b'{"model":"solar-v3","embedding":[1,NaN]}',
    ],
)
async def test_invalid_embeddings_never_disable_lexical_search(bad: bytes) -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=bad)

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        provider = InternalEmbeddings(client, SearchSettings.model_validate(_CONFIG))
        assert await provider.embed("solar wind") is None


async def test_timeout_and_http_failure_are_measured_and_not_cached() -> None:
    calls = 0

    async def reply(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            await asyncio.sleep(1)
        return httpx.Response(503)

    metrics = Metrics()
    settings = SearchSettings.model_validate({**_CONFIG, "timeout_seconds": 0.05})
    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        provider = InternalEmbeddings(client, settings, cache=Cache(LocalCache(1)), metrics=metrics)
        assert await provider.embed("solar wind") is None
        assert await provider.embed("solar wind") is None
    assert calls == 2
    assert b'huron_embedding_failures_total{operation="query"} 2.0' in metrics.render()


async def test_worker_metrics_require_the_same_credential_as_the_api() -> None:
    from huron.applications.indexer import metrics_app

    metrics = Metrics()
    metrics.observe("embedding_seconds", 0.25, "index")
    app = metrics_app("private", metrics)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        assert (await c.get("/metrics")).status_code == 404
        assert (await c.get("/openapi.json")).status_code == 404
        result = await c.get("/metrics", headers={"Authorization": "Bearer private"})
        assert result.status_code == 200 and "private" not in result.text
        assert 'huron_embedding_seconds_count{operation="index"} 1.0' in result.text
