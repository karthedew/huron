"""A wrong search result or session must stop a trial, even after a successful HTTP response."""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from urllib.parse import parse_qs

import httpx
import pytest
from scripts.performance.client import Incomplete, Incorrect, Session, Traffic
from scripts.performance.data import Case, Dataset
from scripts.performance.stack import Stack

_DATA = Dataset(10_000, 123)
_STACK = Stack("http://api.test", "http://issuer.test", "http://web.test", {})


@pytest.mark.parametrize("web", [False, True])
async def test_login_checks_owner_and_keeps_authentication_out_of_measurements(web: bool) -> None:
    if web:
        replies = [
            httpx.Response(303, headers={"location": _STACK.issuer + "/authorize?state=test"}),
            httpx.Response(200, text='<input name="request" value="nonce">'),
            httpx.Response(303, headers={"location": _STACK.web + "/auth/callback?code=one"}),
            httpx.Response(303, headers={"set-cookie": "huron_session=opaque; Path=/"}),
            httpx.Response(200, text="<p>perf001</p>"),
            httpx.Response(200, text="<script>perf001</script><p>perf0010</p>"),
        ]
    else:
        replies = [
            httpx.Response(200, json={"id_token": "one"}),
            httpx.Response(200, json={"huron_token": "two"}),
            httpx.Response(200, json={"subject": "perf001"}),
            httpx.Response(200, json={"subject": "perf002"}),
        ]
    async with _session(web, *replies) as (session, calls):
        assert await session.login() >= 0
        if web:
            assert "huron_session=opaque" in calls[-1].headers["cookie"]
            assert parse_qs(calls[2].content.decode())["request"] == ["nonce"]
        else:
            assert calls[-1].headers["authorization"] == "Bearer two"
        with pytest.raises(Incorrect, match="switched"):
            await session.verify()
        assert session.traffic.requests == 0


@pytest.mark.parametrize("web", [False, True])
async def test_browse_and_detail_detect_hidden_catalogs_and_wrong_targets(web: bool) -> None:
    catalogs = _items("type", "name")
    collection = _items("exact", "identifier")[0]
    if web:
        catalog = '<a href="../catalogs/atlas">atlas</a>'
        replies = [
            httpx.Response(200, text=catalog),
            httpx.Response(200, text=f'<input readonly value="{_DATA.detail}">'),
            httpx.Response(200, text=catalog + '<a href="/catalogs/abyss">hidden</a>'),
            httpx.Response(200, text=f"<script>{_DATA.detail}</script>"),
        ]
    else:
        replies = [
            httpx.Response(200, json={"items": catalogs}),
            httpx.Response(200, json=collection),
            httpx.Response(200, json={"items": [*catalogs, {"id": "hidden", "name": "abyss"}]}),
            httpx.Response(200, json={**collection, "id": "hidden"}),
        ]
    async with _session(web, *replies) as (session, _):
        await session.perform("browse", None)
        await session.perform("detail", None)
        for operation in ("browse", "detail"):
            with pytest.raises(Incorrect):
                await session.perform(operation, None)


@pytest.mark.parametrize(
    ("first", "second"), [("common", "second"), ("catalog-text", "catalog-second")]
)
async def test_pagination_checks_both_pages_and_forwards_the_real_cursor(
    first: str, second: str
) -> None:
    replies = [
        httpx.Response(200, json={"items": _items(first), "next_cursor": "opaque"}),
        httpx.Response(200, json={"items": _items(second)}),
        httpx.Response(200, json={"items": _items(first)[::-1], "next_cursor": "opaque"}),
        httpx.Response(200, json={"items": _items(first), "next_cursor": None}),
    ]
    async with _session(False, *replies) as (session, calls):
        await session.perform("search", _case(second))
        assert "cursor" not in calls[0].url.params
        assert calls[1].url.params["cursor"] == "opaque"
        for message in ["unexpected results", "missing second page"]:
            with pytest.raises(Incorrect, match=message):
                await session.perform("search", _case(second))
        assert session.traffic.requests == 4 and session.traffic.inflight == 0


@pytest.mark.parametrize(
    "extra",
    [
        '<a href="/catalogs/abyss">secret</a>',
        '<a href="catalogs/atlas/namespaces/runs">unexpected</a>',
        '<a href="/schemas/00000000-0000-0000-0000-000000000001">other</a>',
        '<select name="catalog"><option value="abyss">restricted</option></select>',
        '<p>Did you mean <a href="/search?q=quarantine">quarantine</a>?</p>',
    ],
)
async def test_empty_web_search_rejects_extra_records_and_suggestions(extra: str) -> None:
    async with _session(True, httpx.Response(200, text=extra)) as (session, _):
        case = next(c for c in session.cases if c.name == "restricted-typo")
        with pytest.raises(Incorrect, match="unexpected web record"):
            await session.perform("search", case)


async def test_web_search_checks_relative_links_suggestions_and_partial_results() -> None:
    catalog = '<a href="catalogs/atlas">atlas</a>'
    rows = [
        f'<a href="catalogs/atlas/collections/{p.split(".", 1)[1]}">row</a>'
        for p in _case("fanout").paths
    ]
    replies = [
        httpx.Response(200, text=catalog),
        httpx.Response(200, text=catalog + "".join(rows)),
        httpx.Response(200, text=catalog + "".join(rows[::-1])),
        httpx.Response(200, text="One catalog did not answer in time."),
        httpx.Response(200, text='<p>Did you mean <a href="/search">observation</a>?</p>'),
        httpx.Response(200, json=_items("suggest")),
        httpx.Response(200, json=_items("suggest")),
    ]
    async with _session(True, *replies) as (session, calls):
        await session.perform("search", _case("type"))
        await session.perform("search", _case("fanout"))
        assert calls[-1].url.params["match"] == "exact"
        with pytest.raises(Incorrect, match="wrong web order"):
            await session.perform("search", _case("fanout"))
        with pytest.raises(Incomplete):
            await session.perform("search", _case("fanout"))
        await session.perform("search", _case("typo"))
        await session.perform("search", _case("suggest"))
        assert calls[-1].url.path == "/search/all/suggestions"
        with pytest.raises(Incorrect):
            await session.perform("search", _case("suggest-restricted"))


async def test_web_edit_submits_original_form_then_checks_the_redirected_document() -> None:
    uid = _DATA.edit_id(1)
    form = (
        f'<input name="id" value="{uid}"><input name="csrf" value="token">'
        '<input name="tag" value="&quot;4&quot;">'
    )
    target = "/catalogs/edits/collections/runs.row1/metadata"
    replies = [
        httpx.Response(200, text=form),
        httpx.Response(303, headers={"location": target}),
        httpx.Response(200, text="<dd>perf001-5</dd>"),
        httpx.Response(303, headers={"location": target}),
        httpx.Response(200, text="<script>perf001-5</script><dd>old</dd>"),
        httpx.Response(303, headers={"location": _STACK.api + target}),
        httpx.Response(412),
    ]
    async with _session(True, *replies) as (session, calls):
        await session.perform("edit", None)
        assert calls[1].headers["origin"] == _STACK.web
        fields = parse_qs(calls[1].content.decode())
        assert fields["csrf"] == ["token"] and fields["tag"] == ['"4"']
        assert json.loads(fields["document"][0]) == {"measurement": "perf001-5"}
        assert calls[-1].url.path == target
        assert session.traffic.requests == 3
        with pytest.raises(Incorrect, match="did not persist"):
            await session.save(1, {"tag": '"4"'})
        with pytest.raises(Incorrect, match="redirect"):
            await session.save(1, {"tag": '"4"'})
        assert await session.save(0, {"tag": '"4"'}) == 412


async def test_api_edit_verifies_target_version_and_value_and_distinguishes_conflicts() -> None:
    uid = _DATA.edit_id(1)
    updated = {"id": uid, "version": 3, "metadata": {"measurement": "perf001-3"}}
    async with _session(
        False,
        httpx.Response(200, json={"id": uid}, headers={"etag": '"2"'}),
        httpx.Response(200, json=updated),
        httpx.Response(200, json={**updated, "version": 2}),
        httpx.Response(412),
        httpx.Response(412),
        httpx.Response(401),
    ) as (session, calls):
        await session.perform("edit", None)
        assert calls[-1].headers["if-match"] == '"2"'
        assert json.loads(calls[-1].content)["metadata"] == updated["metadata"]
        with pytest.raises(Incorrect, match="did not persist"):
            await session.save(1, {"tag": '"2"'})
        assert await session.save(0, {"tag": '"2"'}) == 412
        with pytest.raises(httpx.HTTPStatusError):
            await session.save(1, {"tag": '"2"'})
        with pytest.raises(Incorrect, match="session change"):
            await session.prepare(1)


def _case(name: str) -> Case:
    return next(c for c in _DATA.cases("reader") if c.name == name)


def _items(name: str, field: str = "path") -> list[dict[str, str]]:
    case = _case(name)
    return [{"id": uid, field: path} for uid, path in zip(case.ids, case.paths, strict=True)]


@asynccontextmanager
async def _session(
    web: bool, *replies: httpx.Response
) -> AsyncGenerator[tuple[Session, list[httpx.Request]]]:
    calls: list[httpx.Request] = []
    responses = iter(replies)

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return next(responses)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        yield Session(_STACK, _DATA, web, 0, "perf001", "reader", http, Traffic()), calls
