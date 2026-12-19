"""``datalake tree`` and ``datalake search``: find collections in the current catalog."""

from __future__ import annotations

from typing import Annotated, Literal

import typer

from huron.applications.cli.commands.common import (
    COLLECTION_COLUMNS,
    api,
    fetch_namespace,
    say,
    services,
    show,
    show_list,
    table_mode,
)
from huron.applications.cli.errors import CliError
from huron.applications.cli.output import Column
from huron.applications.cli.tree import build_tree, render_tree

__all__ = ["find", "register", "search", "tree"]


def register(app: typer.Typer, panel: str) -> None:
    """Add ``datalake tree`` and ``datalake search`` under the help panel ``panel``."""
    app.command("tree", rich_help_panel=panel)(tree)
    app.command("find", rich_help_panel=panel)(find)
    app.command("search", rich_help_panel=panel)(search)


def tree(
    ctx: typer.Context,
    namespace: Annotated[
        str | None, typer.Argument(help="Show only the subtree below this namespace.")
    ] = None,
) -> None:
    """Show the namespace tree of the current catalog, with its collections as leaves."""
    found = services(ctx)
    if namespace is None:
        built = build_tree(api(ctx), found.require_catalog())
    else:
        parsed, view = fetch_namespace(ctx, namespace)
        built = build_tree(api(ctx), parsed.catalog, view)
    if not table_mode(ctx):
        show(ctx, built)
        return
    found.out.print(render_tree(built), highlight=False)
    if not built["namespaces"] and not built["collections"]:
        say(
            ctx,
            "There is nothing here yet."
            " To create a namespace, run `datalake create namespace <identifier>`",
        )
    else:
        say(ctx, "To select a collection, run `datalake checkout <COLLECTION>`")


def search(
    ctx: typer.Context,
    query: Annotated[
        str | None, typer.Option("-q", "--query", help="Search for this text.")
    ] = None,
    label: Annotated[
        list[str] | None, typer.Option("-l", "--label", help="A label, as `key=value`.")
    ] = None,
    state: Annotated[
        list[str] | None,
        typer.Option("--state", help="A collection state: `draft`, `active` or `incomplete`."),
    ] = None,
) -> None:
    """Search the current catalog by text, labels and state."""
    target = services(ctx).require_catalog()
    params: dict[str, object] = {}
    if query:
        params["q"] = query
    if label:
        params["label"] = label
    if state:
        params["state"] = state
    show_list(ctx, api(ctx).pages(f"/api/v1/catalogs/{target}/search", params), COLLECTION_COLUMNS)


def find(
    ctx: typer.Context,
    text: Annotated[str, typer.Argument(help="Words or a full identifier.")],
    organization: Annotated[
        str, typer.Option("--org", help="Search every visible catalog in the organization.")
    ],
    kind: Annotated[
        Literal["catalog", "namespace", "collection", "schema", "asset"] | None,
        typer.Option("--type", help="Limit the search to one kind of resource."),
    ] = None,
    catalog: Annotated[
        str | None, typer.Option("--catalog", help="Limit the search to one catalog.")
    ] = None,
    label: Annotated[
        list[str] | None,
        typer.Option("--label", "-l", help="Require a label as key=value."),
    ] = None,
    drafts: Annotated[
        bool, typer.Option("--drafts", help="Include drafts that you can edit.")
    ] = False,
    schema_id: Annotated[
        str | None,
        typer.Option(
            help="Find catalogs, collection pins and asset descriptions that use this schema ID."
        ),
    ] = None,
    facets: Annotated[
        bool, typer.Option("--facets", help="Show visible match counts by resource kind.")
    ] = False,
) -> None:
    """Find catalogs, namespaces, collections, schemas and asset descriptions by relevance."""
    params: dict[str, object] = {"org": organization, "q": text, "drafts": drafts}
    if schema_id:
        params["schema_id"] = schema_id
    if kind:
        params["type"] = kind
    if label:
        params["label"] = label
    if catalog:
        params["catalog"] = catalog
    if facets:
        page = api(ctx).get("/api/v1/search", params={**params, "facets": True, "limit": 1})
        if not isinstance(page.get("facets"), dict):
            raise CliError("the server did not return match counts")
        show(ctx, page["facets"])
        return
    hits = list(api(ctx).pages("/api/v1/search", params))
    columns = [
        Column("KIND", lambda h: h["kind"]),
        Column("PATH", lambda h: h["path"]),
        Column("TITLE", lambda h: h["title"]),
        Column("MATCH", lambda h: h["reason"]),
    ]
    if any(hit["kind"] == "asset" for hit in hits):
        columns.extend(
            [
                Column("ASSET KIND", lambda h: h.get("asset_kind")),
                Column("LEVEL", lambda h: h.get("level")),
            ]
        )
    show_list(ctx, hits, columns)
