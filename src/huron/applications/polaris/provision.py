"""Create and inspect one approved registration in an exclusively managed subtree."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote, urlsplit

from huron.applications.polaris.transport import PolarisSession
from huron.core.lake.provision.models import valid_native_name
from huron.pkg.errors import Unavailable

if TYPE_CHECKING:
    from urllib.parse import SplitResult
    from uuid import UUID

    import httpx

    from huron.core.lake.bindings.models import NativeTarget
    from huron.core.lake.provision import Intent

__all__ = ["PolarisProvisioner"]

_RECEIPT = "huron-request-id"
_UNAVAILABLE = "Polaris registration is unavailable"


class PolarisProvisioner:
    """Restrict a worker identity to one operation and one parent generation."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        client_id: str,
        client_secret: str,
        role: str,
        namespace_id: UUID,
        fingerprint: str,
        kind: str,
        name: str,
        location: str | None = None,
    ) -> None:
        if kind not in {"namespace", "icechunk"} or not valid_native_name(name):
            raise ValueError("select a namespace or Icechunk repository with a valid native name")
        if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
            raise ValueError("supply the parent binding fingerprint")
        self._location = _location(kind, location)
        self._session = PolarisSession(client, endpoint, client_id, client_secret, role)
        self._namespace_id = namespace_id
        self._fingerprint = fingerprint
        self._kind = kind
        self._name = name

    def approves(self, request: Intent) -> bool:
        """Require the approved parent ID, binding, kind and exact child name."""
        return (
            request.binding.namespace_id == self._namespace_id
            and request.binding.fingerprint() == self._fingerprint
            and request.kind == self._kind
            and request.name == self._name
        )

    async def create(self, request: Intent) -> None:
        """Submit once without delegation. The worker checks the outcome separately."""
        target = self._parent(request)
        collection, _ = _paths(target, request)
        body: dict[str, object] = {"properties": {_RECEIPT: request.receipt}}
        if request.kind == "namespace":
            body["namespace"] = [*target.namespace, request.name]
        else:
            body.update(name=request.name, location=self._location)
        status, _ = await self._session.request(target.realm, collection, body=body)
        if status != 200:
            raise Unavailable(_UNAVAILABLE)

    async def inspect(self, request: Intent) -> Literal["missing", "conflict", "matched"]:
        """Check the live marker and destination. Denial never establishes absence."""
        target = self._parent(request)
        _, item = _paths(target, request)
        status, document = await self._session.request(target.realm, item)
        if status == 404:
            return "missing"
        if status != 200:
            raise Unavailable(_UNAVAILABLE)
        if request.kind == "namespace":
            matched = document.get("namespace") == [*target.namespace, request.name] and _marked(
                document, request.receipt
            )
        else:
            repository = document.get("repository")
            matched = (
                isinstance(repository, dict)
                and repository.get("name") == request.name
                and repository.get("location") == self._location
                and _marked(repository, request.receipt)
            )
        return "matched" if matched else "conflict"

    def _parent(self, request: Intent) -> NativeTarget:
        target = request.binding.target
        if (
            not self.approves(request)
            or target is None
            or not target.namespace
            or not request.receipt
        ):
            raise Unavailable(_UNAVAILABLE)
        return target


def _marked(document: dict[str, object], receipt: str) -> bool:
    properties = document.get("properties")
    return isinstance(properties, dict) and properties.get(_RECEIPT) == receipt


def _paths(target: NativeTarget, request: Intent) -> tuple[str, str]:
    if not all(valid_native_name(level) for level in (target.catalog, *target.namespace)):
        raise Unavailable(_UNAVAILABLE)
    base = f"/v1/{quote(target.catalog, safe='')}/namespaces"
    namespace = "%1F".join(quote(level, safe="") for level in target.namespace)
    name = quote(request.name, safe="")
    if request.kind == "namespace":
        return base, f"{base}/{namespace}%1F{name}"
    repositories = f"/polaris{base}/{namespace}/icechunk-repositories"
    return repositories, f"{repositories}/{name}"


def _location(kind: str, value: str | None) -> str | None:
    if kind == "namespace" and value is None:
        return None
    if kind != "icechunk" or not value or len(value) > 2048:
        raise ValueError("supply a location for an Icechunk repository only")
    parts = urlsplit(value)
    if not _storage(value, parts):
        raise ValueError("use an absolute Icechunk location")
    if re.search(r"[?#\\%\s\x00-\x1f\x7f]", value):
        raise ValueError("omit credentials, escapes and query parameters from the location")
    path = parts.path.removeprefix("/").removesuffix("/")
    if {"", ".", ".."} & set(path.split("/")):
        raise ValueError("use a complete repository path without relative components")
    return value if value.endswith("/") else value + "/"


def _storage(value: str, parts: SplitResult) -> bool:
    if not value.startswith(parts.scheme + "://"):
        return False
    if parts.scheme == "file":
        return not parts.netloc and parts.path.startswith("/")
    if parts.scheme in {"abfs", "abfss", "wasb", "wasbs"}:
        return re.fullmatch(r"[\w.-]+@[\w.-]+", parts.netloc) is not None
    return (
        parts.scheme in {"gs", "s3", "s3a", "s3n"}
        and re.fullmatch(r"[\w.-]+", parts.netloc) is not None
    )
