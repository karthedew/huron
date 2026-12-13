"""``datalake adm``: roles and schemas."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import typer

from huron.applications.cli.commands.common import (
    api,
    grant_sources,
    read_document,
    say,
    services,
    set_groups,
    show,
)
from huron.applications.cli.errors import ApiError, UsageError

__all__ = ["adm_app", "declared_groups_hint", "register"]

ACCESS = "Access"
SCHEMAS = "Schemas"

adm_app = typer.Typer(
    help="Run administration tasks: roles and schemas.",
    no_args_is_help=True,
)
publish_app = typer.Typer(help="Publish a schema.", no_args_is_help=True)
assign_app = typer.Typer(help="Assign a schema to a catalog.", no_args_is_help=True)
adm_app.add_typer(publish_app, name="publish", rich_help_panel=SCHEMAS)
adm_app.add_typer(assign_app, name="assign", rich_help_panel=SCHEMAS)

Role = Literal["platform_admin", "org_admin", "catalog_admin", "contributor", "reader"]
RoleArgument = Annotated[Role, typer.Argument(help="The role to grant or revoke.")]
GroupArgument = Annotated[str | None, typer.Argument(help="An LDAP group. Omit it with --user.")]
UserOption = Annotated[
    UUID | None, typer.Option("--user", help="The account ID from `datalake whoami`.")
]
OrgOption = Annotated[
    str | None,
    typer.Option(
        "--org",
        help="The organization, for `org_admin` or for a catalog role in all its catalogs.",
    ),
]
CatalogOption = Annotated[
    str | None,
    typer.Option(
        "--catalog", help="The catalog, for a catalog role. The default is the current catalog."
    ),
]


def register(app: typer.Typer, panel: str) -> None:
    """Add ``datalake adm`` under the help panel ``panel``."""
    app.add_typer(adm_app, name="adm", rich_help_panel=panel)


@adm_app.command("bind-storage", rich_help_panel="Storage")
def bind_storage(ctx: typer.Context, organization: str, profile: str) -> None:
    """Bind an empty organization to one approved NFS profile."""
    org = api(ctx).get(f"/api/v1/organizations/{organization}")
    show(
        ctx,
        api(ctx).put(
            f"/api/v1/organizations/{organization}/bindings",
            json={"organization_id": org["id"], "profile": profile},
        ),
    )


@adm_app.command("retry-storage", rich_help_panel="Storage")
def retry_storage(ctx: typer.Context, resource: UUID) -> None:
    """Retry a blocked directory after its cause is resolved."""
    show(ctx, api(ctx).post(f"/api/v1/operations/{resource}/retry"))


@adm_app.command("grant", rich_help_panel=ACCESS)
def grant(
    ctx: typer.Context,
    role: RoleArgument,
    group: GroupArgument = None,
    organization: OrgOption = None,
    catalog: CatalogOption = None,
    user: UserOption = None,
) -> None:
    """Give a role to an LDAP group or a signed-in user (`--user`).

    You can grant `org_admin` only on an organization. A catalog role on an organization applies
    to all its catalogs, existing and future. A grant on a catalog adds to those grants.
    """
    if user is not None:
        path = _user_grant_path(ctx, organization, catalog, role, group, user)
        api(ctx).put(path)
        say(ctx, f"granted {role} to user {user}")
        return
    if group is None:
        raise UsageError("specify an LDAP group or --user")
    target = _grant_target(ctx, role, organization, catalog)
    _set_role(ctx, role, target, sorted({*target.groups, group}))


@adm_app.command("revoke", rich_help_panel=ACCESS)
def revoke(
    ctx: typer.Context,
    role: RoleArgument,
    group: GroupArgument = None,
    organization: OrgOption = None,
    catalog: CatalogOption = None,
    user: UserOption = None,
) -> None:
    """Revoke a role from an LDAP group or a signed-in user (`--user`).

    A group that holds a catalog role through the organization of the catalog keeps that role in
    all catalogs of the organization. To take that role from the group, revoke it on the
    organization with `--org`.
    """
    if user is not None:
        path = _user_grant_path(ctx, organization, catalog, role, group, user)
        api(ctx).delete(path)
        say(ctx, f"revoked {role} from user {user}")
        return
    if group is None:
        raise UsageError("specify an LDAP group or --user")
    target = _grant_target(ctx, role, organization, catalog)
    if group not in target.groups and group in target.inherited:
        raise _inherited(ctx, role, group, target)
    _set_role(ctx, role, target, [g for g in target.groups if g != group])


def declared_groups_hint(role: str) -> str:
    """The hint for a 409 ``ORGANIZATION_DECLARED`` on an organization-wide ``role``."""
    return (
        "the service configuration declares the groups of this organization."
        f" Edit `groups.{role}` there. Restart the service."
    )


@publish_app.command("schema")
def publish_schema(
    ctx: typer.Context,
    organization: Annotated[str, typer.Argument(help="An organization, or `platform`.")],
    name: str,
    file: Path,
    extends: Annotated[
        str | None, typer.Option("--extends", help="Inherit rules from this exact version ID.")
    ] = None,
    expected_version: Annotated[
        int,
        typer.Option(min=0, help="The latest version number you reviewed. Zero starts a series."),
    ] = 0,
    preview: Annotated[
        bool,
        typer.Option(
            "--preview", help="Show resolved changes and current uses without publishing."
        ),
    ] = False,
    validate: Annotated[
        bool,
        typer.Option(help="Show the resolved document without checking history or publishing."),
    ] = False,
) -> None:
    """Publish a new schema version from a JSON file. Existing assignments stay in place.

    Omit `--extends` for an independent organization schema. For a new version,
    use the same name and set `--expected-version` to the latest version number.
    Repeat `--extends` to keep a parent.
    """
    if validate and preview:
        raise UsageError("Choose either `--validate` or `--preview`.")
    document = read_document(file)
    body: dict[str, object] = {"name": name, "extends_id": extends, "document": document}
    path = (
        "/api/v1/platform/schemas"
        if organization == "platform"
        else f"/api/v1/organizations/{organization}/schemas"
    )
    if validate:
        show(ctx, api(ctx).post(path + "/validate", json=body))
        return
    body["expected_version"] = expected_version
    try:
        entry = api(ctx).post(path + ("/preview" if preview else ""), json=body)
    except ApiError as error:
        if error.code == "VERSION_CONFLICT":
            error.hint = (
                "Review the latest version. Run `--preview` again with its `--expected-version`."
            )
        raise
    if preview:
        show(ctx, entry)
        return
    say(ctx, f"published {entry['name']} v{entry['version']} ({entry['id']})")


@assign_app.command("schema")
def assign_schema(
    ctx: typer.Context,
    schema_id: str,
    catalog: Annotated[
        str | None, typer.Option("--catalog", help="The default is the current catalog.")
    ] = None,
    preview: Annotated[
        bool, typer.Option("--preview", help="Show the impact without saving.")
    ] = False,
) -> None:
    """Assign a schema to a catalog and check its collections again."""
    target = catalog or services(ctx).require_catalog()
    client = api(ctx)
    path = f"/api/v1/catalogs/{target}"
    tag = client.request("GET", path).headers["etag"]
    result = client.put(
        f"{path}/schema",
        json={"schema_id": schema_id},
        params={"preview": str(preview).lower()},
        headers={"If-Match": tag},
    )
    counts = result["recompute"]
    say(
        ctx,
        f"{target} {'would use' if preview else 'now uses'} {result['assigned']['schema']['name']}"
        f" v{result['assigned']['schema']['version']}:"
        f" {counts['active']} active, {counts['incomplete']} incomplete,"
        f" {counts['changed']} changed",
    )


def _grant_target(
    ctx: typer.Context, role: str, organization: str | None, catalog: str | None
) -> _GrantTarget:
    """Where ``role`` is granted (--org or --catalog) and the groups holding it there."""
    if organization is not None and catalog is not None:
        raise UsageError("use `--org` or `--catalog`, not both")
    if role == "platform_admin":
        _require_platform(organization, catalog)
        groups = tuple(api(ctx).get("/api/v1/platform/grants")["ldap_groups"])
        return _GrantTarget("/api/v1/platform/grants/platform_admin", groups)
    if organization is not None:
        path = f"/api/v1/organizations/{organization}/grants"
        groups = tuple(api(ctx).get(path)[role])
        return _GrantTarget(f"{path}/{role}", groups, organization=organization)
    if role == "org_admin":
        raise UsageError(
            "you can grant `org_admin` only on an organization", hint="use `--org <name>`"
        )
    target = catalog or services(ctx).require_catalog()
    sources = grant_sources(ctx, target)

    def held(scope: str) -> tuple[str, ...]:
        return tuple(s["group"] for s in sources if s["role"] == role and s["scope"] == scope)

    return _GrantTarget(
        f"/api/v1/catalogs/{target}/grants/{role}",
        held("catalog"),
        catalog=target,
        inherited=held("organization"),
    )


def _user_grant_path(
    ctx: typer.Context,
    organization: str | None,
    catalog: str | None,
    role: str,
    group: str | None,
    user: UUID,
) -> str:
    if group is not None:
        raise UsageError("specify either a group or --user")
    if role == "platform_admin":
        _require_platform(organization, catalog)
        return f"/api/v1/platform/user-grants/{role}/{user}"
    if organization and catalog:
        raise UsageError("use `--org` or `--catalog`, not both")
    scope = (
        f"organizations/{organization}"
        if organization
        else f"catalogs/{catalog or services(ctx).require_catalog()}"
    )
    return f"/api/v1/{scope}/user-grants/{role}/{user}"


def _require_platform(organization: str | None, catalog: str | None) -> None:
    if organization or catalog:
        raise UsageError("grant the platform_admin role without --org or --catalog")


def _inherited(ctx: typer.Context, role: str, group: str, target: _GrantTarget) -> UsageError:
    """The refusal to revoke on a catalog a role the group holds through the organization."""
    organization = api(ctx).get(f"/api/v1/catalogs/{target.catalog}")["organization"]
    return UsageError(
        f"{group} holds {role} on {target.catalog} through organization {organization},"
        " not through a grant on the catalog",
        hint=(
            "to revoke it on the organization,"
            f" run `datalake adm revoke {role} {group} --org {organization}`"
        ),
    )


def _set_role(ctx: typer.Context, role: str, target: _GrantTarget, groups: list[str]) -> None:
    try:
        set_groups(ctx, target.path, groups, target.groups)
    except ApiError as error:
        if target.organization is not None and error.code == "ORGANIZATION_DECLARED":
            error.hint = declared_groups_hint(role)
        raise


@dataclass(frozen=True, slots=True)
class _GrantTarget:
    """Where a role is granted, the groups holding it there and, on a catalog, those inherited.

    ``path`` is the ``PUT`` route; exactly one of ``organization`` and ``catalog`` is set.
    """

    path: str
    groups: tuple[str, ...]
    organization: str | None = None
    catalog: str | None = None
    inherited: tuple[str, ...] = ()
