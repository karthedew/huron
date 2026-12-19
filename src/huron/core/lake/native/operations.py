"""Intersect the live list and exact grants, then recheck the local snapshot."""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from huron.core.lake.lookups import find_catalog, find_namespace
from huron.core.security.rbac import Authorizer
from huron.pkg.errors import Conflict, Invalid, NotFound, Unavailable
from huron.pkg.paging import InvalidCursor, Page
from huron.schema.naming import check_segment, namespace_identifier

if TYPE_CHECKING:
    from datetime import datetime

    from huron.core.lake.bindings.models import Binding, NativeTarget
    from huron.core.lake.native.models import BrowseKind, NativeDetail, NativeReader, Reader
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor
    from huron.pkg.clock import Clock

__all__ = ["NativeMetadata"]

_UNAVAILABLE = "Polaris metadata is unavailable"


class NativeMetadata:
    """Serve a bounded, approved catalog through its own metadata principal."""

    def __init__(
        self, store: UnitOfWork, clock: Clock, enabled: bool, readers: tuple[Reader, ...] = ()
    ) -> None:
        self._store = store
        self._clock = clock
        self._enabled = enabled
        self._readers = {reader.catalog_id: reader for reader in readers}
        self._cursors: dict[str, tuple[_Query, str, datetime]] = {}

    async def listing(
        self,
        actor: Actor,
        catalog: str,
        path: str | None,
        kind: BrowseKind,
        limit: int,
        cursor: str | None,
    ) -> Page[str]:
        """Return only visible names. Never expose native tokens or hidden page boundaries."""
        if not 1 <= limit <= 100:
            raise Invalid("select a page size from 1 through 100")
        query = await self._query(actor, catalog, path, kind, limit)
        after = self._consume(query, cursor) if cursor is not None else ""
        rows = await self._visible(query, after)
        names = [row.name for row in rows[:limit]]
        return Page(names, self._issue(query, names[-1]) if len(rows) > limit else None)

    async def detail(
        self, actor: Actor, catalog: str, path: str | None, kind: BrowseKind, name: str
    ) -> NativeDetail:
        """Require both list and detail access for this exact registration."""
        query = await self._query(actor, catalog, path, kind, 1)
        if name in query.approved:
            rows = await self._visible(query, "", name)
            if rows:
                return rows[0]
        raise NotFound("native resource not found")

    async def _visible(
        self, query: _Query, after: str, name: str | None = None
    ) -> list[NativeDetail]:
        try:
            async with asyncio.timeout(10):
                rows = await _read(query, after, name)
        except TimeoutError:
            raise Unavailable(_UNAVAILABLE) from None
        current = await self._query(query.actor, query.catalog, query.path, query.kind, query.limit)
        if current != query:
            raise Conflict("the Polaris link changed")
        return rows

    async def _query(
        self, actor: Actor, catalog: str, path: str | None, kind: BrowseKind, limit: int
    ) -> _Query:
        check_segment(catalog)
        if path is not None:
            namespace_identifier(f"{catalog}.{path}")
        async with self._store.transaction(snapshot=True) as tx:
            local = await find_catalog(tx, Authorizer(tx.grants), actor, catalog)
            ns = await find_namespace(tx, local, path) if path is not None else None
            if not self._enabled:
                raise Conflict("Polaris is disabled")
            if ns is None and kind != "namespace":
                raise Invalid("select a namespace for this format")
            binding = await tx.bindings.get(local.id, ns.id if ns else None)
            if binding.target is None:
                raise Conflict("the resource has no Polaris link")
            reader = self._readers.get(local.id)
            if reader is None:
                raise Unavailable(_UNAVAILABLE)
            proof = await _proof(tx, binding, reader, kind)
            return _Query(actor, catalog, path, kind, limit, reader, binding.target, proof)

    def _consume(self, query: _Query, cursor: str) -> str:
        # No await between validation and removal. Each process owns its random handles.
        saved = self._cursors.get(cursor)
        if saved is None or saved[0] != query or saved[2] <= self._clock.now():
            raise InvalidCursor("start a new native listing")
        del self._cursors[cursor]
        return saved[1]

    def _issue(self, query: _Query, after: str) -> str:
        if len(self._cursors) >= 1024:
            del self._cursors[next(iter(self._cursors))]
        handle = secrets.token_urlsafe(32)
        self._cursors[handle] = (query, after, self._clock.now() + timedelta(minutes=2))
        return handle


@dataclass(frozen=True, slots=True)
class _Query:
    actor: Actor
    catalog: str
    path: str | None
    kind: BrowseKind
    limit: int
    reader: Reader
    target: NativeTarget
    proof: tuple[Binding, ...]

    def verifier(self, parts: tuple[str, ...]) -> NativeReader:
        ns = next(item for item in self.reader.namespaces if item.target.namespace == parts)
        return ns.verifier or self.reader.client

    @property
    def approved(self) -> dict[str, str | None]:
        if self.kind == "namespace":
            return {
                item.target.namespace[-1]: None
                for item in self.proof
                if item.target
                and item.target.namespace[:-1] == self.target.namespace
                and item.target.namespace
            }
        space = next(ns for ns in self.reader.namespaces if ns.target == self.target)
        if self.kind == "iceberg":
            return dict(space.iceberg)
        return dict.fromkeys(space.icechunk)


async def _proof(
    tx: Transaction, binding: Binding, reader: Reader, kind: BrowseKind
) -> tuple[Binding, ...]:
    root = await tx.bindings.get(reader.catalog_id)
    if root.target != reader.target:
        raise Unavailable(_UNAVAILABLE)
    assert binding.target is not None
    path = binding.target.namespace
    rows = [root]
    for ns in reader.namespaces:
        parts = ns.target.namespace
        ancestor = path[: len(parts)] == parts
        if not ancestor and not (kind == "namespace" and parts[:-1] == path):
            continue
        current = await tx.bindings.get(reader.catalog_id, ns.namespace_id)
        if current.target == ns.target:
            rows.append(current)
    if binding not in rows or not _complete(path, rows):
        raise Unavailable(_UNAVAILABLE)
    return tuple(rows)


def _complete(path: tuple[str, ...], rows: list[Binding]) -> bool:
    approved = {row.target.namespace for row in rows if row.target}
    return all(path[:depth] in approved for depth in range(1, len(path)))


async def _read(query: _Query, after: str, name: str | None) -> list[NativeDetail]:
    names = await _candidates(query)
    expected = query.approved
    rows = []
    candidates = names.intersection(expected if name is None else {name})
    for candidate in sorted(candidates):
        if candidate <= after:
            continue
        client = query.reader.client
        if query.kind == "namespace":
            client = query.verifier((*query.target.namespace, candidate))
        row = await client.detail(query.target, query.kind, candidate)
        if row is None or row.name != candidate or row.table_uuid != expected[candidate]:
            continue
        rows.append(row)
        if len(rows) > query.limit:
            break
    return rows


async def _candidates(query: _Query) -> set[str]:
    if parts := query.target.namespace:
        parent = next(
            item.target
            for item in query.proof
            if item.target and item.target.namespace == parts[:-1]
        )
        if await query.verifier(parts).detail(parent, "namespace", parts[-1]) is None:
            raise Unavailable(_UNAVAILABLE)
    names: set[str] = set()
    seen: set[str] = set()
    token = None
    for _ in range(16):
        page = await query.reader.client.listing(query.target, query.kind, 100, token)
        names.update(page.names)
        token = page.token
        if token is None:
            return names
        if token in seen:
            break
        seen.add(token)
    raise Unavailable(_UNAVAILABLE)
