"""``datalake get <noun>``: list organizations, catalogs, namespaces, collections and more."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

import typer

from huron.applications.cli.commands.common import (
    CATALOG_COLUMNS,
    COLLECTION_COLUMNS,
    NAMESPACE_COLUMNS,
    CollectionArgument,
    api,
    catalog_rows,
    current_column,
    empty_organization,
    fetch_collection,
    fetch_namespace,
    grant_sources,
    locate,
    organization_columns,
    say,
    services,
    show,
    show_list,
    table_mode,
    tree_command,
)
from huron.applications.cli.commands.hierarchy import (
    NamespaceOption,
    binding,
    catalog_url,
    parent_url,
)
from huron.applications.cli.errors import UsageError
from huron.applications.cli.identifiers import parent_candidates
from huron.applications.cli.output import Column
from huron.schema.naming import Identifier

__all__ = ["ALL_STATES", "ORGANIZATION_ROLES", "get_app", "noun", "register"]

get_app = typer.Typer(
    help="List organizations, catalogs, namespaces, collections and other resources.",
    no_args_is_help=True,
)

ALL_STATES = ("draft", "active", "incomplete")

SCHEMA_COLUMNS = [
    Column("ID", lambda s: s["id"]),
    Column("NAME", lambda s: s["name"]),
    Column("VERSION", lambda s: s["version"]),
    Column("SCOPE", lambda s: s["scope"]),
    Column("EXTENDS", lambda s: s["extends_id"]),
]
LOG_COLUMNS = [
    Column("AT", lambda e: e["at"]),
    Column("ACTOR", lambda e: e["actor"]),
    Column("ACTION", lambda e: e["action"]),
    Column("DETAIL", lambda e: e["detail"]),
]
GRANT_COLUMNS = [Column("ROLE", lambda r: r["role"]), Column("GROUPS", lambda r: r["groups"])]
#: The roles an organization grants: org_admin, and the catalog roles all its catalogs inherit.
ORGANIZATION_ROLES = ("org_admin", "catalog_admin", "contributor", "reader")


def register(app: typer.Typer, panel: str) -> None:
    """Add ``datalake get`` under the help panel ``panel``."""
    app.add_typer(get_app, name="get", rich_help_panel=panel)


def noun(plural: str, singular: str | None) -> Callable[[Callable[..., None]], Callable[..., None]]:
    """Register a ``get`` noun under its plural, and its singular as a hidden alias."""

    def decorate(command: Callable[..., None]) -> Callable[..., None]:
        get_app.command(plural)(command)
        if singular is not None:
            get_app.command(singular, hidden=True)(command)
        return command

    return decorate


@noun("orgs", "org")
def get_orgs(ctx: typer.Context) -> None:
    """List the organizations that you can see."""
    show_list(ctx, api(ctx).pages("/api/v1/organizations"), organization_columns(ctx))


@noun("catalogs", "catalog")
def get_catalogs(
    ctx: typer.Context,
    organization: Annotated[
        str | None,
        typer.Option("--org", help="List the catalogs of this organization, not the current one."),
    ] = None,
    all_organizations: Annotated[
        bool,
        typer.Option(
            "--all-orgs", "-A", help="List the catalogs of all organizations that you can see."
        ),
    ] = False,
) -> None:
    """List the catalogs of the current organization.

    With `-A`, list the catalogs of all organizations. A `*` marks the current catalog.
    """
    if organization and all_organizations:
        raise UsageError("use `--org` or `--all-orgs`, not both")
    found = services(ctx)
    scope = None if all_organizations else organization or found.organization()
    columns = [current_column(found.catalog()), *CATALOG_COLUMNS]
    rows = catalog_rows(ctx, scope)
    show_list(ctx, rows, columns)
    if not rows and organization is None and scope is not None:
        say(ctx, empty_organization(scope))


@noun("namespaces", "namespace")
def get_namespaces(
    ctx: typer.Context,
    parent: Annotated[str | None, typer.Argument(help="`catalog` or `catalog.namespace`.")] = None,
) -> None:
    """List the child namespaces of a catalog or namespace. The default is the current catalog."""
    found = services(ctx)
    if parent is None:
        target = Identifier(found.require_catalog())
    else:
        candidates = parent_candidates(parent, found.catalog())
        target, _ = locate(ctx, "catalog or namespace", candidates, lambda each: _view(ctx, each))
    path = f"/api/v1/catalogs/{target.catalog}/namespaces"
    rows = list(api(ctx).pages(path, {"parent": target.namespace}))
    show_list(ctx, rows, NAMESPACE_COLUMNS)
    if rows:
        say(
            ctx,
            "To list the collections in a namespace, run `datalake get collections <namespace>`."
            f" To see the full tree, run `{tree_command(ctx, target.catalog)}`",
        )
    else:
        say(
            ctx,
            "There are no namespaces here."
            " To create one, run `datalake create namespace <identifier>`",
        )


@noun("collections", "collection")
def get_collections(
    ctx: typer.Context,
    namespace: Annotated[
        str | None,
        typer.Argument(
            help="`catalog.namespace`. With no argument, list all collections of the catalog."
        ),
    ] = None,
) -> None:
    """List the collections directly in a namespace, or all collections of the current catalog."""
    found = services(ctx)
    if namespace is None:
        catalog = found.require_catalog()
        rows = api(ctx).pages(f"/api/v1/catalogs/{catalog}/search", {"state": list(ALL_STATES)})
    else:
        parsed, _ = fetch_namespace(ctx, namespace)
        catalog = parsed.catalog
        path = f"/api/v1/catalogs/{parsed.catalog}/namespaces/{parsed.namespace}/collections"
        rows = api(ctx).pages(path)
    listed = list(rows)
    show_list(ctx, listed, COLLECTION_COLUMNS)
    if listed:
        say(ctx, "To select a collection, run `datalake checkout <COLLECTION>`")
    else:
        say(
            ctx,
            "There are no collections here."
            f" To see the full catalog, run `{tree_command(ctx, catalog)}`."
            " To create a collection, run `datalake create collection <identifier>`",
        )


@noun("log", None)
def get_log(ctx: typer.Context, identifier: CollectionArgument = None) -> None:
    """Show the audit log of a collection, newest entry first."""
    collection = fetch_collection(ctx, identifier)
    rows = api(ctx).pages(f"/api/v1/collections/{collection['id']}/log")
    show_list(ctx, rows, LOG_COLUMNS)


@noun("schemas", "schema")
def get_schemas(
    ctx: typer.Context,
    organization: Annotated[
        str | None,
        typer.Argument(help="An organization. With no argument, list the platform schemas."),
    ] = None,
    name: Annotated[str | None, typer.Option(help="List versions of this name.")] = None,
    latest: Annotated[
        bool, typer.Option(help="Show only the latest version of each name.")
    ] = False,
) -> None:
    """List the schemas of an organization or of the platform.

    With no organization, list the platform schemas.
    """
    path = (
        f"/api/v1/organizations/{organization}/schemas"
        if organization
        else "/api/v1/platform/schemas"
    )
    params: dict[str, object] = {}
    if name:
        params["name"] = name
    if latest:
        params["latest"] = True
    show_list(ctx, api(ctx).pages(path, params), SCHEMA_COLUMNS)


@noun("grants", "grant")
def get_grants(
    ctx: typer.Context,
    organization: Annotated[
        str | None,
        typer.Option("--org", help="List the organization-wide groups of this organization."),
    ] = None,
    catalog: Annotated[
        str | None,
        typer.Option("--catalog", help="List the grants of this catalog, not the current one."),
    ] = None,
) -> None:
    """List who holds each role on a catalog and why, or list the groups of an organization.

    The default catalog is the current catalog. For a catalog, the table has one row for each
    role and group. Its `SOURCE` column shows `platform`, `organization <name>` or `catalog`.
    `organization <name>` is a grant on the organization, which all its catalogs inherit.
    `catalog` is a grant on this catalog. With `--org`, the table shows the groups of
    `org_admin` and of the catalog roles that all catalogs of the organization inherit.
    """
    if organization and catalog:
        raise UsageError("use `--org` or `--catalog`, not both")
    if organization:
        groups: dict[str, Any] = api(ctx).get(f"/api/v1/organizations/{organization}/grants")
        if not table_mode(ctx):
            show(ctx, groups)
            return
        rows = [
            {"role": role, "groups": ", ".join(groups.get(role, [])) or "-"}
            for role in ORGANIZATION_ROLES
        ]
        show_list(ctx, rows, GRANT_COLUMNS)
        return
    target = catalog or services(ctx).require_catalog()
    sources = grant_sources(ctx, target)
    owner = _owner(ctx, target, sources) if table_mode(ctx) else None
    show_list(ctx, sources, _source_columns(owner))


@get_app.command("meta")
def get_meta(ctx: typer.Context, identifier: CollectionArgument = None) -> None:
    """Show the metadata of a collection, its local draft and its schema override."""
    collection = fetch_collection(ctx, identifier)
    draft = services(ctx).state.read_draft(str(collection["id"]))
    show(
        ctx,
        {
            "metadata": collection["metadata"],
            "draft": draft,
            "schema_override": collection["schema_override"],
        },
    )


@get_app.command("user-grants")
def get_user_grants(
    ctx: typer.Context,
    organization: Annotated[str | None, typer.Option("--org")] = None,
    catalog: Annotated[str | None, typer.Option("--catalog")] = None,
    platform: Annotated[bool, typer.Option("--platform")] = False,
) -> None:
    """List direct user assignments and the scopes they come from."""
    if sum(map(bool, (organization, catalog, platform))) > 1:
        raise UsageError("select one of --platform, --org and --catalog")
    if platform:
        scope = "platform"
    elif organization:
        scope = f"organizations/{organization}"
    else:
        scope = f"catalogs/{catalog or services(ctx).require_catalog()}"
    rows = api(ctx).get(f"/api/v1/{scope}/user-grants")
    show_list(
        ctx,
        rows,
        [
            Column("USER ID", lambda r: r["user_id"]),
            Column("ROLE", lambda r: r["role"]),
            Column("SOURCE", lambda r: r["scope"]),
        ],
    )


@get_app.command("capabilities")
def get_capabilities(ctx: typer.Context) -> None:
    """Show enabled modules, role sources and file support for this service."""
    info = api(ctx).get("/api/v1/capabilities")
    if table_mode(ctx):
        info = {**info, "modules": ", ".join(info["modules"])}
    show(ctx, info)


@get_app.command("storage")
def get_storage(ctx: typer.Context, resource: UUID) -> None:
    """Show the directory status for a resource ID."""
    show(ctx, api(ctx).get(f"/api/v1/operations/{resource}"))


@get_app.command("files")
def get_files(
    ctx: typer.Context,
    identifier: CollectionArgument = None,
    path: Annotated[str, typer.Option(help="A collection-relative folder or file.")] = "",
    save_to: Annotated[
        Path | None, typer.Option(help="Download the file to a new local path.")
    ] = None,
) -> None:
    """List live files or download one file."""
    collection = fetch_collection(ctx, identifier)
    if save_to is not None:
        if not path:
            raise UsageError("specify the file with --path")
        api(ctx).download(collection["id"], path, save_to)
        say(ctx, "Download complete.")
        return
    rows = api(ctx).pages(f"/api/v1/collections/{collection['id']}/files", {"path": path})
    show_list(
        ctx,
        rows,
        [
            Column("NAME", lambda f: f["name"]),
            Column("TYPE", lambda f: "folder" if f["directory"] else "file"),
            Column("BYTES", lambda f: str(f["size"])),
            Column("READABLE", lambda f: "yes" if f["readable"] else "no"),
        ],
    )


@get_app.command("hierarchy")
def get_hierarchy(ctx: typer.Context, catalog: str, namespace: NamespaceOption = None) -> None:
    """Show the link, enabled services and your permissions.

    A registration request needs a linked namespace, provision_enabled and can_provision.
    """
    params = {} if namespace is None else {"path": namespace}
    show(ctx, api(ctx).get(f"{catalog_url(catalog)}/hierarchy", params=params))


@get_app.command("binding")
def get_binding(ctx: typer.Context, catalog: str, namespace: NamespaceOption = None) -> None:
    """Show a Polaris link and its etag."""
    binding(ctx, "GET", catalog, namespace)


@get_app.command("native")
def get_native(
    ctx: typer.Context,
    catalog: str,
    kind: Annotated[Literal["namespace", "icechunk", "iceberg"], typer.Option()],
    namespace: NamespaceOption = None,
    name: Annotated[str | None, typer.Option(help="The exact native name of one child.")] = None,
) -> None:
    """List native children or show metadata for one child."""
    root = f"{catalog_url(catalog)}/native"
    params: dict[str, str] = {"kind": kind}
    if namespace is not None:
        params["path"] = namespace
    if name is not None:
        show(ctx, api(ctx).get(f"{root}/detail", params={**params, "name": name}))
    else:
        show_list(
            ctx,
            api(ctx).pages(root, params),
            [Column("NAME", lambda row: row["name"], overflow="fold")],
        )


@get_app.command("provision")
def get_provision(
    ctx: typer.Context,
    catalog: str,
    path: str,
    request_id: Annotated[UUID | None, typer.Argument()] = None,
) -> None:
    """List requests or show one request, even when provisioning is disabled."""
    root = f"{parent_url(catalog, path)}/provision"
    if request_id is not None:
        show(ctx, api(ctx).get(f"{root}/{request_id}"))
    else:
        show_list(
            ctx,
            api(ctx).pages(root),
            [
                Column("ID", lambda row: row["id"], overflow="fold"),
                Column("KIND", lambda row: row["kind"]),
                Column("NAME", lambda row: row["name"], overflow="fold"),
                Column("STATE", lambda row: row["state"]),
                Column("OBSERVED", lambda row: row["observed"]),
            ],
        )


@get_app.command("assets")
def get_assets(ctx: typer.Context, catalog: str, path: str) -> None:
    """List asset descriptions in a namespace."""
    show_list(
        ctx,
        api(ctx).pages(f"{parent_url(catalog, path)}/assets"),
        [
            Column("ID", lambda row: row["id"], overflow="fold"),
            Column("KIND", lambda row: row["kind"]),
            Column("LEVEL", lambda row: row["level"]),
            Column("REFERENCE", lambda row: row["reference"]),
        ],
    )


@get_app.command("asset")
def get_asset(
    ctx: typer.Context,
    asset_id: UUID,
    location: Annotated[
        bool, typer.Option("--location", help="Show the catalog and namespace of this asset.")
    ] = False,
) -> None:
    """Show one asset description or its location."""
    root = f"/api/v1/assets/{asset_id}"
    show(ctx, api(ctx).get(f"{root}/location" if location else root))


@get_app.command("mappings")
def get_mappings(ctx: typer.Context, schema_id: UUID) -> None:
    """List field mappings for a schema, latest first."""
    show_list(
        ctx,
        api(ctx).pages(f"/api/v1/schemas/{schema_id}/mappings"),
        [
            Column("ID", lambda row: row["id"], overflow="fold"),
            Column("VERSION", lambda row: row["version"]),
            Column("CREATED BY", lambda row: row["created_by"]),
        ],
    )


@get_app.command("mapping")
def get_mapping(ctx: typer.Context, mapping_id: UUID) -> None:
    """Show one version of a field mapping."""
    show(ctx, api(ctx).get(f"/api/v1/mappings/{mapping_id}"))


@get_app.command("relationships")
def get_relationships(ctx: typer.Context, asset_id: UUID) -> None:
    """List visible relationships for an asset."""
    show_list(
        ctx,
        api(ctx).pages(f"/api/v1/assets/{asset_id}/relationships"),
        [
            Column("ID", lambda row: row["id"], overflow="fold"),
            Column("SOURCE", lambda row: row["source_id"]),
            Column("RELATION", lambda row: row["relation"]),
            Column("TARGET", lambda row: row["target_id"]),
        ],
    )


@get_app.command("relationship")
def get_relationship(ctx: typer.Context, relationship_id: UUID) -> None:
    """Show one relationship and its evidence."""
    show(ctx, api(ctx).get(f"/api/v1/relationships/{relationship_id}"))


def _view(ctx: typer.Context, target: Identifier) -> dict[str, Any]:
    nested = f"/namespaces/{target.namespace}" if target.namespace else ""
    view: dict[str, Any] = api(ctx).get(f"/api/v1/catalogs/{target.catalog}{nested}")
    return view


def _owner(ctx: typer.Context, catalog: str, sources: list[dict[str, Any]]) -> str | None:
    """The catalog's organization, looked up only when some group is inherited from it."""
    if not any(source["scope"] == "organization" for source in sources):
        return None
    return str(api(ctx).get(f"/api/v1/catalogs/{catalog}")["organization"])


def _source_columns(owner: str | None) -> list[Column]:
    def source(row: Mapping[str, Any]) -> str:
        scope = str(row["scope"])
        return f"organization {owner}" if scope == "organization" and owner else scope

    return [
        Column("ROLE", lambda r: r["role"]),
        Column("GROUP", lambda r: r["group"]),
        Column("SOURCE", source),
    ]
