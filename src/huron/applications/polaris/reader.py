"""Read only the reviewed namespace, Iceberg and Icechunk metadata fields."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import quote
from uuid import UUID

from huron.applications.polaris.transport import PolarisSession
from huron.core.lake.native import NativeDetail, NativePage
from huron.pkg.errors import Unavailable

if TYPE_CHECKING:
    import httpx

    from huron.core.lake.bindings.models import NativeTarget
    from huron.core.lake.native import BrowseKind

__all__ = ["PolarisReader"]

_UNAVAILABLE = "Polaris metadata is unavailable"
_SEPARATOR = "\x1f"


class PolarisReader:
    """Read one page of candidates or verify access to a single child."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        client_id: str,
        client_secret: str,
        role: str,
    ) -> None:
        self._session = PolarisSession(client, endpoint, client_id, client_secret, role)

    async def listing(
        self, target: NativeTarget, kind: BrowseKind, limit: int, token: str | None
    ) -> NativePage:
        """Request explicit pagination even on the first or an empty page."""
        if not 1 <= limit <= 100:
            raise Unavailable(_UNAVAILABLE)
        params = _params(target, kind, limit, token)
        status, page = await self._session.request(target.realm, _path(target, kind), params=params)
        if status != 200:
            raise Unavailable(_UNAVAILABLE)
        entries = page.get("namespaces" if kind == "namespace" else "identifiers")
        if not isinstance(entries, list) or len(entries) > limit:
            raise Unavailable(_UNAVAILABLE)
        names = tuple(_child(entry, kind, target.namespace) for entry in entries)
        following = _token(page.get("next-page-token"))
        if len(set(names)) != len(names) or (following and following == token):
            raise Unavailable(_UNAVAILABLE)
        return NativePage(names, following)

    async def detail(
        self, target: NativeTarget, kind: BrowseKind, name: str
    ) -> NativeDetail | None:
        """Hide denied or missing children. Fail closed on any other service error."""
        child = _name(name)
        key = _SEPARATOR.join((*target.namespace, child)) if kind == "namespace" else child
        path = _path(target, kind) + "/" + quote(key, safe="")
        status, document = await self._session.request(target.realm, path)
        if status in {403, 404}:
            return None
        if status != 200:
            raise Unavailable(_UNAVAILABLE)
        if kind == "iceberg":
            return _iceberg(child, document.get("metadata"))
        if kind == "icechunk":
            _check_repository(child, document.get("repository"))
        elif document.get("namespace") != [*target.namespace, child]:
            raise Unavailable(_UNAVAILABLE)
        return NativeDetail(child)


def _params(
    target: NativeTarget, kind: BrowseKind, limit: int, token: str | None
) -> dict[str, str]:
    params = {"pageSize": str(limit), "pageToken": _token(token) or ""}
    if kind == "namespace" and target.namespace:
        params["parent"] = _SEPARATOR.join(target.namespace)
    return params


def _check_repository(name: str, repository: object) -> None:
    if not isinstance(repository, dict) or repository.get("name") != name:
        raise Unavailable(_UNAVAILABLE)
    location = repository.get("location")
    if not isinstance(location, str) or not location.strip():
        raise Unavailable(_UNAVAILABLE)


def _iceberg(name: str, metadata: object) -> NativeDetail:
    if not isinstance(metadata, dict):
        raise Unavailable(_UNAVAILABLE)
    identity = metadata.get("table-uuid")
    version = metadata.get("format-version")
    schema = metadata.get("current-schema-id")
    if not isinstance(identity, str) or type(version) is not int or not 1 <= version <= 3:
        raise Unavailable(_UNAVAILABLE)
    try:
        table_uuid = str(UUID(identity))
    except ValueError:
        raise Unavailable(_UNAVAILABLE) from None
    if schema is not None and (type(schema) is not int or not 0 <= schema < 2**31):
        raise Unavailable(_UNAVAILABLE)
    return NativeDetail(
        name,
        table_uuid,
        version,
        schema,
        _digits(metadata.get("last-updated-ms"), 0),
        _digits(metadata.get("current-snapshot-id"), -1),
    )


def _digits(number: object, minimum: int) -> str | None:
    if number is None:
        return None
    if type(number) is not int or not minimum <= number < 2**63:
        raise Unavailable(_UNAVAILABLE)
    return str(number)


def _child(entry: object, kind: BrowseKind, parent: tuple[str, ...]) -> str:
    if kind == "namespace":
        if not isinstance(entry, list) or not entry or entry[:-1] != list(parent):
            raise Unavailable(_UNAVAILABLE)
        return _name(entry[-1])
    if not isinstance(entry, dict) or entry.get("namespace") != list(parent):
        raise Unavailable(_UNAVAILABLE)
    return _name(entry.get("name"))


def _path(target: NativeTarget, kind: BrowseKind) -> str:
    catalog = quote(_name(target.catalog), safe="")
    levels = [quote(_name(level), safe="") for level in target.namespace]
    root = f"/v1/{catalog}/namespaces"
    if kind == "namespace":
        return root
    if not levels:
        raise Unavailable(_UNAVAILABLE)
    namespace = "%1F".join(levels)
    if kind == "icechunk":
        return f"/polaris{root}/{namespace}/icechunk-repositories"
    return f"{root}/{namespace}/tables"


def _name(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise Unavailable(_UNAVAILABLE)
    if value in {".", ".."} or "/" in value or "\\" in value or len(value.encode()) > 1024:
        raise Unavailable(_UNAVAILABLE)
    return value


def _token(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise Unavailable(_UNAVAILABLE)
    if len(value.encode()) > 2048:
        raise Unavailable(_UNAVAILABLE)
    return value
