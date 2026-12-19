"""Visible search projections for the in-memory and PostgreSQL catalogs."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any
from uuid import UUID

from huron.core.lake.collections.models import State
from huron.core.lake.discovery import Candidate
from huron.core.lake.discovery.ranking import Ranking
from huron.core.metastore.search.postgres import PostgresDiscovery

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncIterator, Iterator

    from huron.core.lake.assets.models import Asset
    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.discovery import Query, Results, SearchPage, SearchScope
    from huron.core.metastore.memory import MemoryState

__all__ = ["MemoryDiscovery", "PostgresDiscovery"]


class MemoryDiscovery:
    """Project only authorized objects from the current transaction."""

    def __init__(self, state: MemoryState) -> None:
        self._state = state

    async def organization_id(self, name: str) -> uuid.UUID | None:
        """Find the organization ID in the current transaction."""
        return next((o.id for o in self._state.organizations.values() if o.name == name), None)

    async def search(self, scope: SearchScope, query: Query, page: SearchPage) -> Results:
        """Rank the visible projections in memory."""
        ranked = Ranking(
            query, page.limit, page.after, suggestions=page.suggestions, fuzzy=page.options.fuzzy
        )
        digest = None if page.suggestions else hashlib.sha256()
        async for item in self._candidates(scope, query):
            if digest:
                digest.update(item.id.bytes)
                digest.update(item.version.to_bytes(8, "big"))
            ranked.consider(item)
        stamp = page.fingerprint(digest.hexdigest()) if digest else ""
        return ranked.results(stamp, scope.drafts != ())

    async def _candidates(self, scope: SearchScope, query: Query) -> AsyncIterator[Candidate]:
        """Return visible projections ordered by ID, matching the SQL stream."""
        catalogs = {
            c.id: c
            for c in self._state.catalogs.values()
            if c.organization_id == scope.organization_id
            and (scope.catalogs is None or c.id in scope.catalogs)
        }
        rows = list(self._collections(scope, query, catalogs))
        rows.extend(self._assets(catalogs, query))
        if not query.labels:
            rows.extend(self._objects(scope, catalogs, query.schema_id))
        for item in sorted(rows, key=lambda row: (row.id, row.kind)):
            yield item

    def _objects(
        self, scope: SearchScope, catalogs: dict[uuid.UUID, Catalog], schema_id: uuid.UUID | None
    ) -> Iterator[Candidate]:
        for cat in catalogs.values():
            if schema_id and cat.schema_id != schema_id:
                continue
            yield Candidate(
                cat.id,
                cat.version,
                "catalog",
                cat.name,
                cat.name,
                cat.display_name or cat.name,
                cat.description,
            )
        if schema_id:
            return
        for ns in self._state.namespaces.values():
            if ns.catalog_id in catalogs:
                catalog = catalogs[ns.catalog_id].name
                yield Candidate(
                    ns.id, ns.version, "namespace", catalog, catalog + "." + ns.path, ns.name
                )
        if scope.include_schemas:
            yield from self._schemas(scope)

    def _schemas(self, scope: SearchScope) -> Iterator[Candidate]:
        for schema in self._state.schemas.values():
            if schema.organization_id in {None, scope.organization_id}:
                name = schema.name + " v" + str(schema.version)
                prefix = "platform" if schema.organization_id is None else "organization"
                yield Candidate(
                    schema.id,
                    schema.version,
                    "schema",
                    "",
                    prefix + "." + schema.name + ".v" + str(schema.version),
                    name,
                    _text(schema.document.get("description")),
                )

    def _assets(self, catalogs: dict[uuid.UUID, Catalog], query: Query) -> Iterator[Candidate]:
        for asset in self._state.assets.values():
            if asset.catalog_id not in catalogs or not self._current(asset):
                continue
            schema_id = self._state.concept_maps[asset.mapping_id].schema_id
            if query.schema_id and query.schema_id != schema_id:
                continue
            metadata = asset.metadata
            if query.labels and not _matches(metadata.get("labels"), query):
                continue
            catalog = catalogs[asset.catalog_id].name
            ns = self._state.namespaces[asset.namespace_id]
            yield Candidate(
                asset.id,
                asset.revision,
                "asset",
                catalog,
                f"{catalog}.{ns.path}.{asset.id}",
                _text(metadata.get("title")) or asset.reference,
                _text(metadata.get("description")),
                "",
                _asset_words(asset),
                asset.kind,
                asset.level,
            )

    def _current(self, asset: Asset) -> bool:
        if asset.kind == "collection":
            row = self._state.collections.get(UUID(asset.reference))
            return bool(
                row
                and row.settled
                and row.catalog_id == asset.catalog_id
                and row.namespace_id == asset.namespace_id
            )
        link = self._state.bindings.get(asset.namespace_id)
        return bool(
            link
            and link.target
            and link.catalog_id == asset.catalog_id
            and link.revision == asset.revision
        )

    def _collections(
        self, scope: SearchScope, query: Query, catalogs: dict[uuid.UUID, Catalog]
    ) -> Iterator[Candidate]:
        for c in self._state.collections.values():
            if c.catalog_id not in catalogs or (query.schema_id and c.schema_id != query.schema_id):
                continue
            if c.state == State.DRAFT and not _include_draft(scope, query, c.catalog_id):
                continue
            labels = c.metadata.get("labels", {})
            if query.labels and not _matches(labels, query):
                continue
            yield Candidate(
                c.id,
                c.version,
                "collection",
                catalogs[c.catalog_id].name,
                c.identifier,
                _text(c.metadata.get("title")) or c.name,
                _text(c.metadata.get("description")),
                str(c.state),
                _keywords(c.metadata.get("keywords")),
            )


def _asset_words(asset: Asset) -> str:
    metadata = asset.metadata
    labels = metadata.get("labels")
    words = [asset.kind, asset.level, asset.reference, _keywords(metadata.get("keywords"))]
    words.extend(
        _text(value) for key, value in metadata.items() if key not in ("title", "description")
    )
    if isinstance(labels, dict):
        words.extend(map(_text, labels.values()))
    return " ".join(words)


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _keywords(value: Any) -> str:
    return " ".join(_text(t) for t in value) if isinstance(value, list) else ""


def _matches(labels: Any, query: Query) -> bool:
    return isinstance(labels, dict) and all(labels.get(k) == v for k, v in query.labels)


def _include_draft(scope: SearchScope, query: Query, catalog_id: uuid.UUID) -> bool:
    return query.drafts and (scope.drafts is None or catalog_id in scope.drafts)
