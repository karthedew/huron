"""``datalake delete <noun>``: organizations, catalogs, namespaces and collections."""

from __future__ import annotations

from dataclasses import replace
from typing import Annotated
from uuid import UUID

import typer

from huron.applications.cli.client import if_match
from huron.applications.cli.commands.common import (
    api,
    fetch_catalog,
    fetch_collection,
    fetch_namespace,
    say,
    services,
    show,
)
from huron.applications.cli.commands.hierarchy import BindingTag, binding_headers, parent_url
from huron.applications.cli.errors import ApiError, CliError, ExitCode

__all__ = ["DECLARED_HINT", "delete_app", "register"]

DECLARED_HINT = (
    "the service configuration declares this organization. First delete its entry from the"
    " service configuration. Then, when it has no catalogs, delete it here"
)

delete_app = typer.Typer(
    help="Delete a resource or cancel a provision request.",
    no_args_is_help=True,
)


def register(app: typer.Typer, panel: str) -> None:
    """Add ``datalake delete`` under the help panel ``panel``."""
    app.add_typer(delete_app, name="delete", rich_help_panel=panel)


@delete_app.command("org")
def delete_org(ctx: typer.Context, name: str) -> None:
    """Delete an organization with no catalogs."""
    found = services(ctx)
    try:
        api(ctx).delete(f"/api/v1/organizations/{name}")
    except ApiError as error:
        if error.code == "ORGANIZATION_DECLARED":
            error.hint = DECLARED_HINT
        raise
    say(ctx, f"organization {name} deleted")
    if found.organization() == name:
        found.save_config(replace(found.config, current_organization=None))
        say(
            ctx,
            "There is no current organization now. To select one, run `datalake org <name>`",
        )


@delete_app.command("catalog")
def delete_catalog(ctx: typer.Context, name: str) -> None:
    """Delete an empty catalog."""
    fetch_catalog(ctx, name)
    api(ctx).delete(f"/api/v1/catalogs/{name}")
    say(ctx, f"catalog {name} deleted")


@delete_app.command("namespace")
def delete_namespace(ctx: typer.Context, identifier: str) -> None:
    """Delete an empty namespace."""
    parsed, view = fetch_namespace(ctx, identifier)
    api(ctx).delete(f"/api/v1/catalogs/{parsed.catalog}/namespaces/{parsed.namespace}")
    say(ctx, f"namespace {view['identifier']} deleted")


@delete_app.command("collection")
def delete_collection(
    ctx: typer.Context,
    identifier: str,
    yes: Annotated[bool, typer.Option("--yes", help="Do not ask for confirmation.")] = False,
) -> None:
    """Delete the collection record. Raw data stays in its storage system."""
    found = services(ctx)
    collection = fetch_collection(ctx, identifier)
    if not yes and not found.prompter.confirm(f"Delete {collection['identifier']}?"):
        raise CliError("cancelled", ExitCode.INTERRUPTED)
    version = int(str(collection["version"]))
    path = f"/api/v1/collections/{collection['id']}"
    api(ctx).delete(path, headers=if_match(version))
    if found.config.current_collection == collection["id"]:
        found.save_config(replace(found.config, current_collection=None))
    say(ctx, f"collection {collection['identifier']} deleted")


@delete_app.command("provision")
def delete_provision(
    ctx: typer.Context,
    catalog: str,
    path: str,
    request_id: UUID,
    etag: BindingTag,
) -> None:
    """Cancel a provision request. This keeps all Polaris resources."""
    response = api(ctx).request(
        "DELETE",
        f"{parent_url(catalog, path)}/provision/{request_id}",
        headers=binding_headers(etag),
    )
    show(ctx, response.json())
