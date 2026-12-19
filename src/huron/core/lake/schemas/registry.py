"""The schema registry: publishing, reading and resolving schema entries."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from huron.core.lake.assets.models import ConceptMap
from huron.core.lake.audit import Action, AuditWriter, ObjectType
from huron.core.lake.errors import NameTaken, VersionConflict
from huron.core.lake.lookups import (
    check_version,
    find_organization,
    locked_organization,
    page_of,
    protect,
)
from huron.core.lake.schemas.changes import Comparison, SchemaPreview, compare
from huron.core.lake.schemas.errors import SchemaScope
from huron.core.lake.schemas.models import BASE_SCHEMA_NAME, SchemaEntry, SchemaIdentity
from huron.core.lake.schemas.resolver import SchemaResolver, check_lineage
from huron.core.security.rbac import PLATFORM, Authorizer, Privilege, Scope
from huron.pkg.errors import Invalid, NotFound
from huron.pkg.identifiers import new_id
from huron.pkg.paging import InvalidCursor, Page, clamp_limit, decode_cursor, encode_cursor
from huron.schema.composition import SchemaIncompatible, compose
from huron.schema.naming import check_segment
from huron.schema.validator import check_schema_document

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.schemas.ports import SchemaStore
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.core.security.rbac import Actor
    from huron.pkg.cache import Cache
    from huron.pkg.clock import Clock

__all__ = ["SchemaRegistry", "SchemaResolver", "visible_mapping"]


class SchemaRegistry:
    """Publishes and reads registry entries."""

    def __init__(self, uow: UnitOfWork, clock: Clock, resolver: SchemaResolver) -> None:
        self._uow = uow
        self._clock = clock
        self._resolver = resolver

    async def publish(
        self,
        actor: Actor,
        organization: str | None,
        name: str,
        extends_id: uuid.UUID | None,
        document: dict[str, Any],
        *,
        expected_version: int = 0,
    ) -> SchemaEntry:
        """Publish only after the reviewed version. Zero starts a new series."""
        async with self._uow.transaction() as tx:
            organization_id, _ = await self._prepare(
                tx, actor, organization, name, extends_id, document, publishing=True
            )
            latest = await _reviewed_latest(tx.schemas, organization_id, name, expected_version)
            entry = SchemaEntry(
                id=new_id(),
                organization_id=organization_id,
                name=name,
                version=1 if latest is None else latest.version + 1,
                extends_id=extends_id,
                document=document,
                created_at=self._clock.now(),
                created_by=actor.subject,
            )
            try:
                await tx.schemas.insert(entry)
            except NameTaken as error:
                # Another publisher won the unique (scope, name, version) slot after our read.
                raise VersionConflict(entry.version) from error
            await AuditWriter(tx.audit, self._clock).record(
                actor,
                Action.SCHEMA_PUBLISH,
                ObjectType.SCHEMA,
                entry.id,
                organization_id=organization_id,
                detail={"name": name, "version": entry.version},
            )
            return entry

    async def publish_mapping(
        self,
        actor: Actor,
        schema_id: uuid.UUID,
        fields: dict[str, str],
        *,
        expected_version: int = 0,
    ) -> ConceptMap:
        """Publish a reviewed mapping for one immutable profile, including inherited fields."""
        async with self._uow.transaction() as tx:
            entry = await _visible_schema(
                tx, actor, schema_id, await tx.schemas.identity(schema_id)
            )
            await protect(tx, entry.organization_id)
            current = await _visible_schema(
                tx, actor, schema_id, await tx.schemas.identity(schema_id)
            )
            authz = Authorizer(tx.grants)
            if current.organization_id is None:
                await authz.require(actor, Privilege.PLATFORM_SCHEMA_PUBLISH, PLATFORM)
            else:
                await authz.require(
                    actor, Privilege.SCHEMA_PUBLISH, Scope.organization(current.organization_id)
                )
            check_version(await tx.assets.latest_version(schema_id), expected_version)
            document = await self._resolver.resolve(tx.schemas, schema_id)
            _check_mapping(fields, document)
            mapping = ConceptMap(
                new_id(),
                schema_id,
                expected_version + 1,
                dict(fields),
                self._clock.now(),
                actor.subject,
            )
            await tx.assets.insert_mapping(mapping)
            await AuditWriter(tx.audit, self._clock).record(
                actor,
                Action.MAPPING_PUBLISH,
                ObjectType.MAPPING,
                mapping.id,
                organization_id=current.organization_id,
                detail={"schema_id": str(schema_id), "version": mapping.version},
            )
            return mapping

    async def mapping(self, actor: Actor, mapping_id: uuid.UUID) -> ConceptMap:
        """Authorize the original profile before returning its field names."""
        async with self._uow.transaction(snapshot=True) as tx:
            return await visible_mapping(tx, actor, mapping_id)

    async def mappings(
        self, actor: Actor, schema_id: uuid.UUID, limit: int | None, cursor: str | None
    ) -> Page[ConceptMap]:
        """Return the latest mapping first for one visible schema version."""
        async with self._uow.transaction(snapshot=True) as tx:
            await _visible_schema(tx, actor, schema_id, await tx.schemas.get(schema_id))
            before = None
            if cursor is not None:
                match decode_cursor(cursor):
                    case ["maps", key, int(version)] if (
                        key == str(schema_id)
                        and type(version) is int
                        and 0 < version <= 9007199254740991
                    ):
                        before = version
                    case _:
                        raise InvalidCursor("the cursor does not belong to this listing")
            size = clamp_limit(limit, 20, 50)
            rows = await tx.assets.mappings(schema_id, before, size + 1)
            token = (
                encode_cursor(["maps", str(schema_id), rows[size - 1].version])
                if len(rows) > size
                else None
            )
            return Page(rows[:size], token)

    async def preview(
        self,
        actor: Actor,
        organization: str | None,
        name: str,
        extends_id: uuid.UUID | None,
        document: dict[str, Any],
        *,
        expected_version: int = 0,
    ) -> SchemaPreview:
        """Compare the proposal with the latest publication, independent of its parent."""
        async with self._uow.transaction() as tx:
            organization_id, resolved = await self._prepare(
                tx, actor, organization, name, extends_id, document
            )
            latest = await _reviewed_latest(tx.schemas, organization_id, name, expected_version)
            if latest is None:
                return SchemaPreview(resolved, Comparison(None, 1, ()), None, 0, 0, 0)
            before = await self._resolver.resolve(tx.schemas, latest.id)
            usage = await tx.schemas.usage(latest.id)
            return SchemaPreview(
                resolved,
                compare(latest.version, latest.version + 1, before, resolved),
                str(latest.id),
                usage.catalogs,
                usage.pins,
                usage.children,
            )

    async def validate(
        self,
        actor: Actor,
        organization: str | None,
        name: str,
        extends_id: uuid.UUID | None,
        document: dict[str, Any],
    ) -> dict[str, Any]:
        """Check publication permissions and return the resolved document without a write."""
        async with self._uow.transaction() as tx:
            _, resolved = await self._prepare(tx, actor, organization, name, extends_id, document)
            return resolved

    async def get(self, actor: Actor, schema_id: uuid.UUID) -> SchemaEntry:
        """An entry the actor may see: platform entries are public, others need the organization."""
        async with self._uow.transaction() as tx:
            return await _visible_schema(tx, actor, schema_id, await tx.schemas.get(schema_id))

    async def changes(
        self, actor: Actor, schema_id: uuid.UUID, previous_id: uuid.UUID | None = None
    ) -> Comparison:
        """Compare two visible versions of one schema, defaulting to the prior publication."""
        current = await self.get(actor, schema_id)
        previous = await self.get(actor, previous_id) if previous_id is not None else None
        async with self._uow.transaction() as tx:
            if previous is None:
                entries = await tx.schemas.list(
                    current.organization_id, (current.name, current.version), 1, current.name
                )
                if not entries:
                    return Comparison(None, current.version, ())
                previous = entries[0]
            if (previous.organization_id, previous.name) != (current.organization_id, current.name):
                raise Invalid("choose two versions of the same schema in one scope")
            return compare(
                previous.version,
                current.version,
                await self._resolver.resolve(tx.schemas, previous.id),
                await self._resolver.resolve(tx.schemas, current.id),
            )

    async def resolved(
        self, actor: Actor, schema_id: uuid.UUID, *, cache: Cache | None = None
    ) -> dict[str, Any]:
        """Authorize each read before sharing immutable resolved documents."""
        async with self._uow.transaction() as tx:
            entry = await _visible_schema(
                tx, actor, schema_id, await tx.schemas.identity(schema_id)
            )
            if cache is None or not cache.enabled:
                return deepcopy(await self._resolver.resolve(tx.schemas, schema_id))

        async def load() -> bytes:
            return json.dumps(await self._document(schema_id)).encode()

        key = f"resolved:1:{entry.organization_id}:{entry.id}:{entry.version}"
        data = await cache.get_or_load(key, load)
        try:
            result = json.loads(data)
            if isinstance(result, dict):
                return result
        except (ValueError, RecursionError):
            pass
        await cache.invalidate(key)
        return await self._document(schema_id)

    async def _document(self, schema_id: uuid.UUID) -> dict[str, Any]:
        async with self._uow.transaction() as tx:
            return deepcopy(await self._resolver.resolve(tx.schemas, schema_id))

    async def list(
        self,
        actor: Actor,
        organization: str | None,
        cursor: str | None,
        limit: int | None,
        *,
        name: str | None = None,
        latest: bool = False,
    ) -> Page[SchemaEntry]:
        """Entries of one organization (or the platform), by name then newest version."""
        size = clamp_limit(limit)
        after = _schema_cursor(cursor)
        async with self._uow.transaction() as tx:
            organization_id = None
            if organization is not None:
                organization_id = (
                    await find_organization(tx, Authorizer(tx.grants), actor, organization)
                ).id
            rows = await tx.schemas.list(organization_id, after, size + 1, name, latest)
        page = page_of(rows, size, lambda entry: entry.name)
        if page.next_cursor is not None:
            last = page.items[-1]
            page = Page(page.items, encode_cursor([last.name, last.version]))
        return page

    async def _prepare(
        self,
        tx: Transaction,
        actor: Actor,
        organization: str | None,
        name: str,
        extends_id: uuid.UUID | None,
        document: dict[str, Any],
        *,
        publishing: bool = False,
    ) -> tuple[uuid.UUID | None, dict[str, Any]]:
        organization_id = None
        if organization is None:
            if publishing:
                await protect(tx)
            await Authorizer(tx.grants).require(actor, Privilege.PLATFORM_SCHEMA_PUBLISH, PLATFORM)
        else:
            if publishing:
                found, authz = await locked_organization(tx, actor, organization)
            else:
                authz = Authorizer(tx.grants)
                found = await find_organization(tx, authz, actor, organization)
            await authz.require(actor, Privilege.SCHEMA_PUBLISH, Scope.organization(found.id))
            organization_id = found.id
        if name != BASE_SCHEMA_NAME:
            check_segment(name)
        check_schema_document(document)
        resolved = await self._check_parent(tx.schemas, organization_id, name, extends_id, document)
        return organization_id, resolved

    async def _check_parent(
        self,
        store: SchemaStore,
        organization_id: uuid.UUID | None,
        name: str,
        extends_id: uuid.UUID | None,
        document: dict[str, Any],
    ) -> dict[str, Any]:
        if extends_id is None:
            if organization_id is None and name != BASE_SCHEMA_NAME:
                raise SchemaIncompatible("select a platform parent version", {"name": name})
            return compose({}, document)
        if name == BASE_SCHEMA_NAME:
            raise SchemaScope("huron-base cannot have a parent", {})
        parent = await store.get(extends_id)
        if parent is None:
            raise NotFound("parent schema not found", {"schema": str(extends_id)})
        if parent.organization_id not in (None, organization_id):
            raise SchemaScope(
                "a schema can extend only platform schemas or the schemas of its own organization",
                {"extends_id": str(extends_id)},
            )
        if organization_id is not None:
            await check_lineage(store, organization_id, parent)
        return compose(await self._resolver.resolve(store, extends_id), document)


async def visible_mapping(tx: Transaction, actor: Actor, mapping_id: uuid.UUID) -> ConceptMap:
    """Return a mapping to callers who may see its original registry entry."""
    mapping = await tx.assets.get_mapping(mapping_id)
    if mapping is None:
        raise NotFound("mapping not found")
    try:
        await _visible_schema(
            tx, actor, mapping.schema_id, await tx.schemas.identity(mapping.schema_id)
        )
    except NotFound:
        raise NotFound("mapping not found") from None
    return mapping


def _check_mapping(fields: dict[str, str], document: dict[str, Any]) -> None:
    if not 1 <= len(fields) <= 256:
        raise Invalid("map between 1 and 256 descriptive fields")
    if fields.keys() - document.get("properties", {}).keys():
        raise Invalid("map only fields in the selected schema")
    for concept in fields.values():
        if not concept.strip() or len(concept) > 256 or not concept.isprintable():
            raise Invalid("supply a nonblank concept ID of at most 256 characters")


async def _reviewed_latest(
    store: SchemaStore, organization_id: uuid.UUID | None, name: str, expected_version: int
) -> SchemaEntry | None:
    latest = await store.latest(organization_id, name)
    check_version(latest.version if latest else 0, expected_version)
    return latest


def _schema_cursor(cursor: str | None) -> tuple[str, int] | None:
    if cursor is None:
        return None
    values = decode_cursor(cursor)
    if len(values) != 2 or not isinstance(values[0], str) or not isinstance(values[1], int):
        raise InvalidCursor("the cursor does not belong to this listing", {"cursor": cursor})
    return values[0], values[1]


async def _visible_schema[T: (SchemaEntry, SchemaIdentity)](
    tx: Transaction, actor: Actor, schema_id: uuid.UUID, entry: T | None
) -> T:
    if entry is None or (
        entry.organization_id is not None
        and not await Authorizer(tx.grants).can_see_organization(actor, entry.organization_id)
    ):
        raise NotFound("schema not found", {"schema": str(schema_id)})
    return entry
