"""``datalake create <noun>``: organizations, catalogs, namespaces and collections."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from huron.applications.cli.client import if_match
from huron.applications.cli.commands.common import (
    activate,
    api,
    explain_missing_organization,
    read_document,
    say,
    services,
)
from huron.applications.cli.errors import ApiError, UsageError
from huron.applications.cli.identifiers import resolve_collection, resolve_namespace
from huron.applications.cli.sync import checkout
from huron.applications.cli.walkthrough import fill

__all__ = ["create_app", "register"]

create_app = typer.Typer(
    help="Create an organization, catalog, namespace or collection.",
    no_args_is_help=True,
)


def register(app: typer.Typer, panel: str) -> None:
    """Add ``datalake create`` under the help panel ``panel``."""
    app.add_typer(create_app, name="create", rich_help_panel=panel)


@create_app.command("org")
def create_org(
    ctx: typer.Context,
    name: str,
    display_name: Annotated[str, typer.Option(help="A human-readable name.")] = "",
    description: Annotated[str, typer.Option(help="A description of the organization.")] = "",
) -> None:
    """Create an organization (Platform Admin)."""
    body = {"name": name, "display_name": display_name, "description": description}
    try:
        api(ctx).post("/api/v1/organizations", json=body)
    except ApiError as error:
        if error.code != "NAME_TAKEN":
            raise
        api(ctx).get(f"/api/v1/organizations/{name}")
    say(ctx, f"organization {name} ready")


@create_app.command("catalog")
def create_catalog(
    ctx: typer.Context,
    name: str,
    organization: Annotated[
        str | None,
        typer.Option(
            "--org",
            help="The organization of the catalog. The default is the current organization.",
        ),
    ] = None,
    schema: Annotated[
        str | None, typer.Option("--schema", help="The ID of the schema to assign.")
    ] = None,
    display_name: Annotated[str, typer.Option(help="A human-readable name.")] = "",
    description: Annotated[str, typer.Option(help="A description of what the catalog holds.")] = "",
) -> None:
    """Create a catalog (Org Admin)."""
    owner = organization or services(ctx).organization()
    if owner is None:
        raise UsageError(
            "there is no current organization",
            hint="use `--org <org>`, or run `datalake org <name>`",
        )
    body = {
        "name": name,
        "schema_id": schema,
        "display_name": display_name,
        "description": description,
    }
    try:
        view = api(ctx).post(f"/api/v1/organizations/{owner}/catalogs", json=body)
    except ApiError as error:
        explain_missing_organization(ctx, owner, error)
        if error.code != "NAME_TAKEN":
            raise
        view = api(ctx).get(f"/api/v1/catalogs/{name}")
        if view["organization"] != owner:
            raise
    if view.get("storage"):
        say(ctx, f"Check the directory with `datalake get storage {view['id']}`.")
        return
    say(ctx, f"Catalog {name} is ready. To select it, run `datalake catalog {name}`")


@create_app.command("namespace")
def create_namespace(
    ctx: typer.Context,
    identifier: Annotated[str, typer.Argument(help="`catalog.namespace[.child…]`.")],
    allow_collections: Annotated[
        bool,
        typer.Option(
            "--allow-collections", help="Contributors may create collections in this namespace."
        ),
    ] = False,
    parents: Annotated[
        bool, typer.Option("--parents", help="Create missing ancestor namespaces.")
    ] = False,
) -> None:
    """Create a namespace (Catalog Admin)."""
    parsed = resolve_namespace(identifier, services(ctx).catalog())
    segments = parsed.namespace_path
    for depth in range(1, len(segments)):
        ancestor = ".".join(segments[:depth])
        if parents:
            parent = _ensure(ctx, parsed.catalog, ancestor, False)
            if parent.get("storage"):
                operation = api(ctx).get(f"/api/v1/operations/{parent['id']}")
                if operation["state"] != "ready":
                    raise UsageError(
                        f"check `datalake get storage {parent['id']}` before continuing"
                    )
        else:
            api(ctx).get(f"/api/v1/catalogs/{parsed.catalog}/namespaces/{ancestor}")
    view = _ensure(ctx, parsed.catalog, parsed.namespace, allow_collections)
    if view.get("storage"):
        say(ctx, f"Check the directory with `datalake get storage {view['id']}`.")
        return
    say(ctx, f"namespace {view['identifier']} ready")


@create_app.command("collection")
def create_collection(
    ctx: typer.Context,
    identifier: Annotated[str, typer.Argument(help="`catalog.namespace.name`.")],
    metadata: Annotated[
        Path | None,
        typer.Option(
            "--metadata", help="Read the metadata from this JSON file. Do not ask for each field."
        ),
    ] = None,
    draft: Annotated[
        bool, typer.Option("--draft", help="Stop before the CLI activates the collection.")
    ] = False,
    schema: Annotated[str | None, typer.Option("--schema", help="A registry schema ID.")] = None,
) -> None:
    """Reserve a collection, fill its metadata, then activate it."""
    found = services(ctx)
    parsed = resolve_collection(identifier, found.catalog())
    document = read_document(metadata) if metadata else None
    base = f"/api/v1/catalogs/{parsed.catalog}/namespaces/{parsed.namespace}"
    collection = api(ctx).post(
        f"{base}/collections", json={"name": parsed.name, "metadata": document, "schema_id": schema}
    )
    if document is None:
        collection = _walk_through(ctx, collection)
    if collection.get("storage") in {"pending", "blocked"}:
        checkout(found, collection)
        say(
            ctx,
            f"Draft reserved. Check the directory with `datalake get storage {collection['id']}`. "
            "When it is ready, run `datalake activate collection`.",
        )
        return
    if draft:
        checkout(found, collection)
        say(
            ctx,
            f"Draft {collection['identifier']} is reserved."
            " To activate it, run `datalake activate collection`",
        )
        return
    activated = activate(ctx, collection)
    say(ctx, f"collection {activated['identifier']} is active")


def _walk_through(ctx: typer.Context, collection: dict[str, Any]) -> dict[str, Any]:
    schema = api(ctx).get(f"/api/v1/collections/{collection['id']}/schema")
    filled = fill(services(ctx).prompter, schema, collection["metadata"])
    updated: dict[str, Any] = api(ctx).patch(
        f"/api/v1/collections/{collection['id']}",
        json={"metadata": filled},
        headers=if_match(collection["version"]),
    )
    return updated


def _ensure(
    ctx: typer.Context,
    catalog: str,
    path: str,
    allow: bool,
) -> dict[str, object]:
    parent, _, name = path.rpartition(".")
    base = f"/api/v1/catalogs/{catalog}/namespaces"
    try:
        view: dict[str, object] = api(ctx).post(
            base, json={"parent": parent, "name": name, "collections_allowed": allow}
        )
    except ApiError as error:
        if error.code != "NAME_TAKEN":
            raise
        view = api(ctx).get(f"{base}/{path}")
    return view
