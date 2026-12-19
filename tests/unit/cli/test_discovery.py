"""Asset matches and facet counts come from permission-filtered discovery."""

import json

import httpx
import pytest

from tests.support.cli import Cli


def test_find_includes_asset_fields_only_when_a_page_contains_assets(cli: Cli) -> None:
    cli.login_as("alice")
    calls = []

    def serve(request: httpx.Request) -> httpx.Response:
        args = dict(request.url.params)
        calls.append(args)
        hit = {"path": "daily", "title": "Morning run", "reason": "title"}
        if "cursor" not in args:
            return httpx.Response(
                200, json={"items": [dict(hit, kind="collection")], "next_cursor": "next"}
            )
        return httpx.Response(
            200, json={"items": [dict(hit, kind="asset", asset_kind="icechunk", level="summary")]}
        )

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        cli.http.close()
        cli.http = client
        output = cli.ok("find", "run", "--org", "lab", "--label", "site=coast").stdout
        assert "icechunk" in output and "summary" in output and "collection" in output
        assert "ASSET KIND" in output and "LEVEL" in output
    first = {"org": "lab", "q": "run", "drafts": "false", "label": "site=coast"}
    assert calls == [first, {**first, "cursor": "next"}]


@pytest.mark.parametrize("counts", [{"asset": 3}, {}])
def test_facet_counts_use_one_request_and_preserve_query_filters(
    cli: Cli, counts: dict[str, int]
) -> None:
    cli.login_as("alice")
    calls = []

    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/search"
        calls.append(dict(request.url.params))
        return httpx.Response(200, json={"facets": counts, "items": [], "next_cursor": "later"})

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        cli.http.close()
        cli.http = client
        result = cli.ok(
            "-o",
            "json",
            "find",
            "wind",
            "--org",
            "helio",
            "--catalog",
            "solar",
            "--type",
            "asset",
            "--facets",
        )
        assert json.loads(result.stdout) == counts
    assert calls == [
        {
            "org": "helio",
            "catalog": "solar",
            "q": "wind",
            "type": "asset",
            "drafts": "false",
            "facets": "true",
            "limit": "1",
        }
    ]


def test_older_server_cannot_report_empty_counts_as_success(cli: Cli) -> None:
    cli.login_as("alice")
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"items": []}))
    with httpx.Client(transport=transport) as client:
        cli.http.close()
        cli.http = client
        result = cli.run("find", "wind", "--org", "lab", "--facets")
    assert result.exit_code == 1 and "match counts" in result.stderr
