"""Address a Huron parent and use its reviewed binding revision for changes."""

import re
from pathlib import Path
from typing import Annotated, Literal

import typer

from huron.applications.cli.commands.common import api, read_document, show
from huron.applications.cli.errors import CliError, UsageError
from huron.schema.naming import NamingError, check_segment, namespace_identifier

__all__ = [
    "BackendOption",
    "BindingTag",
    "NamespaceOption",
    "binding",
    "binding_headers",
    "catalog_url",
    "parent_url",
]

BackendOption = Annotated[
    Literal["inherit", "filesystem", "polaris"],
    typer.Option(help="Select the storage backend for new resources."),
]
BindingTag = Annotated[str, typer.Option(help="The etag from `datalake get binding`.")]
NamespaceOption = Annotated[
    str | None, typer.Option(help="The dotted namespace path inside the catalog.")
]


def catalog_url(catalog: str) -> str:
    """Check the catalog name before using it in a URL."""
    try:
        check_segment(catalog)
    except NamingError as error:
        raise UsageError("invalid catalog name") from error
    return f"/api/v1/catalogs/{catalog}"


def parent_url(catalog: str, path: str | None) -> str:
    """The local catalog or namespace URL, independent of the current CLI selection."""
    root = catalog_url(catalog)
    if path is None:
        return root
    try:
        namespace_identifier(f"{catalog}.{path}")
    except NamingError as error:
        raise UsageError("invalid namespace path") from error
    return f"{root}/namespaces/{path}"


def binding_headers(etag: str) -> dict[str, str]:
    """Quote one strong binding ETag for If-Match."""
    if not re.fullmatch("[a-f0-9]{64}", etag):
        raise UsageError("use the 64 hexadecimal digits from `datalake get binding`")
    return {"If-Match": f'"{etag}"'}


def binding(
    ctx: typer.Context,
    method: Literal["GET", "PUT", "DELETE"],
    catalog: str,
    namespace: str | None,
    etag: str | None = None,
    file: Path | None = None,
) -> None:
    """Show the binding and its ETag after a read, link or unlink."""
    response = api(ctx).request(
        method,
        f"{parent_url(catalog, namespace)}/binding",
        headers=binding_headers(etag) if etag is not None else None,
        json=read_document(file) if file is not None else None,
    )
    tag = response.headers.get("ETag", "")
    if not re.fullmatch('"[a-f0-9]{64}"', tag):
        raise CliError("the server did not return a valid binding tag")
    show(ctx, {**response.json(), "etag": tag[1:-1]})
