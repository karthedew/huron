"""``activate``, ``edit``, ``validate``, ``publish``, ``set`` and ``unset``: change what exists."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import typer

from huron.applications.cli.client import if_match
from huron.applications.cli.commands.common import (
    CollectionArgument,
    activate,
    api,
    fetch_collection,
    fetch_namespace,
    read_document,
    say,
    services,
    show,
)
from huron.applications.cli.commands.hierarchy import (
    BindingTag,
    NamespaceOption,
    binding,
    binding_headers,
    parent_url,
)
from huron.applications.cli.errors import CliError, ExitCode, UsageError
from huron.applications.cli.state import MetadataDraft
from huron.applications.cli.sync import checkout
from huron.applications.cli.walkthrough import fill, merge_diff, review
from huron.schema.validator import SchemaInvalid, check_schema_document

__all__ = [
    "activate_app",
    "edit_app",
    "publish_app",
    "register",
    "set_app",
    "unset_app",
    "validate_app",
]

activate_app = typer.Typer(help="Activate a draft collection.", no_args_is_help=True)
edit_app = typer.Typer(help="Edit the metadata draft of a collection.", no_args_is_help=True)
validate_app = typer.Typer(help="Check a metadata draft against its schema.", no_args_is_help=True)
publish_app = typer.Typer(help="Publish a metadata draft.", no_args_is_help=True)
set_app = typer.Typer(
    help="Change a setting, link a Polaris target or retry a provision request.",
    no_args_is_help=True,
)
unset_app = typer.Typer(
    help="Clear a schema pin, inline override or Polaris link.", no_args_is_help=True
)


def register(app: typer.Typer, panels: Mapping[str, str]) -> None:
    """Add the change verbs, each under its help panel in ``panels`` (verb to panel)."""
    for name, verb in (
        ("activate", activate_app),
        ("edit", edit_app),
        ("validate", validate_app),
        ("publish", publish_app),
        ("set", set_app),
        ("unset", unset_app),
    ):
        app.add_typer(verb, name=name, rich_help_panel=panels[name])


@activate_app.command("collection")
def activate_collection(ctx: typer.Context, identifier: CollectionArgument = None) -> None:
    """Activate a draft collection."""
    collection = fetch_collection(ctx, identifier)
    activated = activate(ctx, collection)
    say(ctx, f"collection {activated['identifier']} is active")


@edit_app.command("meta")
def edit_meta(
    ctx: typer.Context,
    identifier: CollectionArgument = None,
    from_scratch: Annotated[
        bool,
        typer.Option("--from-scratch", help="Start from an empty document."),
    ] = False,
    file: Annotated[
        Path | None,
        typer.Option("--file", help="Use this JSON document as the draft. Do not ask questions."),
    ] = None,
    reviewed_version: Annotated[
        int | None,
        typer.Option("--reviewed-version", min=1, help="Base a reviewed file on this version."),
    ] = None,
) -> None:
    """Ask for each field of the schema. Start from the draft or the published metadata.

    With `--file`, the CLI asks no questions. The JSON document becomes the draft without
    changes.
    """
    if file is not None and from_scratch:
        raise UsageError("use `--file` or `--from-scratch`, not both")
    if reviewed_version is not None and file is None:
        raise UsageError("use --reviewed-version with --file")
    document = None if file is None else read_document(file)
    collection = fetch_collection(ctx, identifier)
    found = services(ctx)
    base = _edit_base(ctx, collection, from_scratch, reviewed_version)
    schema = api(ctx).get(f"/api/v1/collections/{collection['id']}/schema")
    draft = fill(found.prompter, schema, base.document) if document is None else document
    found.state.write_edit(MetadataDraft(base.collection_id, base.version, base.original, draft))
    problems = review(schema, draft)
    say(
        ctx,
        f"Draft saved with {len(problems)} problems. To publish it, run `datalake publish meta`",
    )


@validate_app.command("meta")
def validate_meta(ctx: typer.Context, identifier: CollectionArgument = None) -> None:
    """Check the draft against the schema of the collection.

    With no draft, check the published metadata.
    """
    collection = fetch_collection(ctx, identifier)
    draft = services(ctx).state.read_draft(str(collection["id"]))
    document = collection["metadata"] if draft is None else draft
    checked = "the published metadata" if draft is None else "the draft"
    schema = api(ctx).get(f"/api/v1/collections/{collection['id']}/schema")
    problems = review(schema, document)
    if problems:
        raise CliError(
            f"{checked} has {len(problems)} problems",
            ExitCode.VALIDATION,
            problem={"context": {"problems": [p.as_dict() for p in problems]}},
        )
    say(ctx, "The metadata is valid")


@publish_app.command("meta")
def publish_meta(ctx: typer.Context, identifier: CollectionArgument = None) -> None:
    """Publish the draft as a metadata merge patch."""
    collection = fetch_collection(ctx, identifier)
    updated = _patch_with_draft(ctx, collection, {})
    say(ctx, f"published {updated['identifier']} at version {updated['version']}")


@set_app.command("override")
def set_override(
    ctx: typer.Context,
    file: Annotated[Path, typer.Argument(help="A JSON Schema document.")],
    identifier: CollectionArgument = None,
) -> None:
    """Set the schema override of the collection. Send the metadata draft too, if one exists."""
    document = read_document(file)
    try:
        check_schema_document(document)
    except SchemaInvalid as error:
        raise CliError(
            error.message, ExitCode.VALIDATION, code=error.code, problem=error.problem()
        ) from error
    collection = fetch_collection(ctx, identifier)
    updated = _patch_with_draft(ctx, collection, {"schema_override": document})
    say(ctx, f"schema override set on {updated['identifier']}")


@set_app.command("schema")
def set_schema(ctx: typer.Context, schema_id: str, identifier: CollectionArgument = None) -> None:
    """Assign a registered schema version. Include the local metadata draft if present."""
    collection = fetch_collection(ctx, identifier)
    updated = _patch_with_draft(ctx, collection, {"schema_id": schema_id})
    say(ctx, f"schema assigned to {updated['identifier']}")


@unset_app.command("schema")
def unset_schema(ctx: typer.Context, identifier: CollectionArgument = None) -> None:
    """Return a collection to its catalog schema and keep its inline override."""
    updated = _patch_with_draft(ctx, fetch_collection(ctx, identifier), {"schema_id": None})
    say(ctx, f"schema assignment cleared on {updated['identifier']}")


@set_app.command("catalog")
def set_catalog(
    ctx: typer.Context,
    name: str,
    display_name: Annotated[
        str | None, typer.Option(help="Change the catalog display name.")
    ] = None,
    description: Annotated[
        str | None, typer.Option(help="Use an empty string to clear the description.")
    ] = None,
) -> None:
    """Change a catalog display name or description. Keep its identifier."""
    _details(ctx, "catalogs", name, display_name, description)


@set_app.command("org")
def set_organization(
    ctx: typer.Context,
    name: str,
    display_name: str | None = None,
    description: str | None = None,
) -> None:
    """Edit organization details."""
    _details(ctx, "organizations", name, display_name, description)


@set_app.command("namespace")
def set_namespace(
    ctx: typer.Context,
    identifier: Annotated[str, typer.Argument(help="`catalog.namespace[.child…]`.")],
    allow_collections: Annotated[
        bool,
        typer.Option(
            "--allow-collections/--no-allow-collections",
            help="Allow or forbid collections in this namespace.",
        ),
    ],
) -> None:
    """Allow or forbid collections in a namespace."""
    parsed, _ = fetch_namespace(ctx, identifier)
    client = api(ctx)
    path = f"/api/v1/catalogs/{parsed.catalog}/namespaces/{parsed.namespace}"
    tag = client.request("GET", path).headers["etag"]
    view = client.patch(
        path,
        headers={"If-Match": tag},
        json={"collections_allowed": allow_collections},
    )
    state = "allows" if allow_collections else "does not allow"
    say(ctx, f"namespace {view['identifier']} {state} collections")


@unset_app.command("override")
def unset_override(ctx: typer.Context, identifier: CollectionArgument = None) -> None:
    """Clear the schema override of the collection."""
    collection = fetch_collection(ctx, identifier)
    updated = _patch(ctx, collection, {"schema_override": None})
    say(ctx, f"schema override cleared on {updated['identifier']}")


@set_app.command("binding")
def set_binding(
    ctx: typer.Context,
    catalog: str,
    file: Annotated[Path, typer.Option(help="The Polaris target as a JSON object.")],
    etag: BindingTag,
    namespace: NamespaceOption = None,
) -> None:
    """Link a catalog or namespace to a Polaris target."""
    binding(ctx, "PUT", catalog, namespace, etag, file)


@unset_app.command("binding")
def unset_binding(
    ctx: typer.Context,
    catalog: str,
    etag: BindingTag,
    namespace: NamespaceOption = None,
) -> None:
    """Remove the local link. The Polaris resource stays in place."""
    binding(ctx, "DELETE", catalog, namespace, etag)


@set_app.command("provision")
def set_provision(
    ctx: typer.Context,
    catalog: str,
    path: str,
    request_id: UUID,
    etag: BindingTag,
    retry: Annotated[bool, typer.Option("--retry", help="Retry this request.")] = False,
) -> None:
    """Retry a provision request after you correct the problem."""
    if not retry:
        raise UsageError("use --retry to retry this request")
    show(
        ctx,
        api(ctx).post(
            f"{parent_url(catalog, path)}/provision/{request_id}/retry",
            headers=binding_headers(etag),
        ),
    )


def _details(
    ctx: typer.Context, resource: str, name: str, display_name: str | None, description: str | None
) -> None:
    body = {}
    if display_name is not None:
        body["display_name"] = display_name
    if description is not None:
        body["description"] = description
    if not body:
        raise UsageError("supply --display-name or --description")
    path = f"/api/v1/{resource}/{name}"
    client = api(ctx)
    tag = client.request("GET", path).headers.get("etag")
    if not tag:
        raise CliError("the server does not support these edits")
    result = client.patch(path, json=body, headers={"If-Match": tag})
    say(ctx, f"updated {name} at version {result['version']}")


def _edit_base(
    ctx: typer.Context, collection: dict[str, Any], fresh: bool, reviewed: int | None
) -> MetadataDraft:
    cid = str(collection["id"])
    if reviewed is not None and reviewed != collection["version"]:
        raise CliError("the reviewed version changed", ExitCode.CONFLICT)
    previous = services(ctx).state.read_edit(cid)
    if previous is not None and not fresh and reviewed is None:
        return previous
    original = collection["metadata"]
    return MetadataDraft(cid, collection["version"], original, {} if fresh else original)


def _patch(ctx: typer.Context, collection: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    found = services(ctx)
    updated: dict[str, Any] = api(ctx).patch(
        f"/api/v1/collections/{collection['id']}",
        json=body,
        headers=if_match(int(collection["version"])),
    )
    copy = found.state.read_copy(str(collection["id"]))
    if copy is not None and copy.version == int(collection["version"]):
        checkout(found, updated)
    return updated


def _patch_with_draft(
    ctx: typer.Context, collection: dict[str, Any], body: dict[str, Any]
) -> dict[str, Any]:
    state = services(ctx).state
    draft = state.read_edit(collection["id"])
    if draft is None:
        if not body:
            raise UsageError("there is no draft", hint="run `datalake edit meta`")
        return _patch(ctx, collection, body)
    if draft.version != collection["version"]:
        raise CliError(
            "the draft has no matching base version. Your local edits remain available",
            ExitCode.CONFLICT,
            code="VERSION_CONFLICT",
            hint=(
                "compare both documents with `datalake -o json get meta`. "
                "Run `datalake edit meta --file reviewed.json "
                f"--reviewed-version {collection['version']}`"
            ),
        )
    changes = merge_diff(draft.original, draft.document)
    if changes:
        body["metadata"] = changes
    updated = _patch(ctx, collection, body) if body else collection
    state.delete_draft(collection["id"])
    return updated
