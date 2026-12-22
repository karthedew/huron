"""Compose the lake's operations over a unit of work, and seed what every install needs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING

from huron.core.lake.assets.operations import Assets
from huron.core.lake.audit import Action, AuditWriter, ObjectType
from huron.core.lake.audit.log import AuditLog
from huron.core.lake.bindings.operations import Bindings
from huron.core.lake.browse import Explorer
from huron.core.lake.catalogs.operations import Catalogs
from huron.core.lake.collections.lifecycle import Collections
from huron.core.lake.discovery import Discovery
from huron.core.lake.keys import SigningKeys
from huron.core.lake.lookups import protect
from huron.core.lake.namespaces.operations import Namespaces
from huron.core.lake.organizations.configuration import AuthorizationConfig
from huron.core.lake.organizations.declarations import UNMANAGED, Declarations
from huron.core.lake.organizations.grants import GrantAdministration
from huron.core.lake.organizations.operations import Organizations
from huron.core.lake.organizations.reconcile import Reconciler, Reconciliation
from huron.core.lake.provision import Provisioning
from huron.core.lake.schemas.completeness import Completeness
from huron.core.lake.schemas.models import BASE_SCHEMA_NAME, SchemaEntry
from huron.core.lake.schemas.registry import SchemaRegistry, SchemaResolver
from huron.core.lake.storage.models import Backends
from huron.core.lake.storage.operations import Storage
from huron.core.security.rbac import PLATFORM, Role
from huron.pkg.canonical import document_sha256
from huron.pkg.errors import Conflict, Invalid
from huron.pkg.identifiers import new_id
from huron.schema.loader import load_document

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.discovery import SearchOptions
    from huron.core.lake.storage.models import Profile
    from huron.core.lake.transaction import Transaction, UnitOfWork
    from huron.pkg.clock import Clock

__all__ = ["BOOTSTRAP_ACTOR", "BootstrapResult", "Lake", "LakeSettings", "bootstrap", "build_lake"]

BOOTSTRAP_ACTOR = "huron-bootstrap"


@dataclass(frozen=True, slots=True)
class LakeSettings:
    """What the lake needs from configuration; ``organizations`` are the declared ones."""

    platform_admin_group: str
    key_overlap: timedelta = timedelta(hours=24)
    organizations: Declarations = UNMANAGED
    platform_admin_user_id: uuid.UUID | None = None
    profiles: tuple[Profile, ...] = ()
    authorization_revision: int = 1
    authorization_mode: str = "directory"
    policy: str | None = None
    filesystem_enabled: bool = True
    polaris_enabled: bool = False
    polaris_provisioning_enabled: bool = False

    def __post_init__(self) -> None:
        if (
            type(self.authorization_revision) is not int
            or not 1 <= self.authorization_revision <= 9007199254740991
        ):
            raise Invalid("use an authorization revision from 1 to 9007199254740991")

    @property
    def backends(self) -> Backends:
        """Use the same switches and approved profiles for startup and hierarchy changes."""
        return Backends(
            self.profiles,
            filesystem=self.filesystem_enabled,
            polaris=self.polaris_enabled,
            polaris_provisioning=self.polaris_provisioning_enabled,
        )

    def fingerprint(self) -> str:
        """Identify the reconciled settings independently of declaration order."""
        entries = [
            (org.name, org.title, org.description, org.groups.as_dict())
            for org in sorted(self.organizations, key=lambda org: org.name)
        ]
        return document_sha256(
            {
                "organizations": entries if self.organizations.managed else None,
                "group": self.platform_admin_group,
                "account": str(self.platform_admin_user_id)
                if self.platform_admin_user_id
                else None,
                "mode": self.authorization_mode,
                "policy": self.policy,
            }
        )


@dataclass(frozen=True, slots=True)
class Lake:
    """Every lake operation, sharing one unit of work, clock and schema resolver."""

    organizations: Organizations
    grants: GrantAdministration
    schemas: SchemaRegistry
    catalogs: Catalogs
    explorer: Explorer
    discovery: Discovery
    assets: Assets
    bindings: Bindings
    provision: Provisioning
    storage: Storage
    namespaces: Namespaces
    collections: Collections
    audit: AuditLog
    keys: SigningKeys


@dataclass(frozen=True, slots=True)
class BootstrapResult:
    """What a bootstrap run created, and how it reconciled the declared organizations."""

    base_schema: bool
    platform_grant: bool
    signing_key: bool
    organizations: Reconciliation = field(default_factory=Reconciliation)


def build_lake(
    uow: UnitOfWork, clock: Clock, settings: LakeSettings, *, search: SearchOptions | None = None
) -> Lake:
    """Assemble the operations."""
    resolver = SchemaResolver()
    completeness = Completeness(resolver, clock)
    backends = settings.backends
    return Lake(
        organizations=Organizations(uow, clock, settings.organizations),
        grants=GrantAdministration(uow, clock, settings.organizations),
        discovery=Discovery(uow, search),
        assets=Assets(uow, clock, resolver),
        bindings=Bindings(uow, clock, backends),
        provision=Provisioning(uow, clock, backends),
        storage=Storage(uow, clock, backends),
        schemas=SchemaRegistry(uow, clock, resolver),
        catalogs=Catalogs(uow, clock, resolver, completeness, backends),
        explorer=Explorer(uow),
        namespaces=Namespaces(uow, clock, backends),
        collections=Collections(uow, clock, resolver, backends),
        audit=AuditLog(uow),
        keys=SigningKeys(uow, clock, settings.key_overlap),
    )


async def bootstrap(uow: UnitOfWork, clock: Clock, settings: LakeSettings) -> BootstrapResult:
    """Ensure the base schema, the platform admin grant, a current signing key and the declared
    organizations exist, in one transaction under the bootstrap lock.

    Idempotent: a second run writes nothing.
    """
    async with uow.transaction() as tx:
        await tx.lock_bootstrap()
        await protect(tx, exclusive=True)
        backends = settings.backends
        if backends.filesystem:
            for binding in await tx.directories.bindings():
                backends.profile(binding)
        previous = await tx.grants.configuration()
        reconciler = Reconciler(clock, BOOTSTRAP_ACTOR, settings.authorization_mode)
        if previous and settings.authorization_revision <= previous.revision:
            if settings.authorization_revision < previous.revision:
                raise Conflict("the authorization revision is older than the active revision")
            if settings.fingerprint() != previous.fingerprint:
                raise Conflict("increase the authorization revision for changed settings")
            report = await reconciler.report(tx, settings.organizations)
            return BootstrapResult(False, False, False, report)
        base_created = await _ensure_base_schema(tx, clock)
        grant_created = await _apply_configuration(tx, clock, settings, previous)
        key = await SigningKeys(uow, clock, settings.key_overlap).ensure_current(tx)
        reconciled = await reconciler.run(tx, settings.organizations)
        return BootstrapResult(base_created, grant_created, key is not None, reconciled)


async def _ensure_base_schema(tx: Transaction, clock: Clock) -> bool:
    if await tx.schemas.latest(None, BASE_SCHEMA_NAME) is not None:
        return False
    await tx.schemas.insert(
        SchemaEntry(
            id=new_id(),
            organization_id=None,
            name=BASE_SCHEMA_NAME,
            version=1,
            extends_id=None,
            document=load_document("huron-base-v1"),
            created_at=clock.now(),
            created_by=BOOTSTRAP_ACTOR,
        )
    )
    return True


async def _apply_configuration(
    tx: Transaction, clock: Clock, settings: LakeSettings, previous: AuthorizationConfig | None
) -> bool:
    group = settings.platform_admin_group
    granted = await tx.grants.groups_for_scope(PLATFORM)
    current = set(granted.get(Role.PLATFORM_ADMIN, []))
    wanted = current.copy()
    if previous and previous.owns_group:
        wanted.discard(previous.platform_admin_group)
    if group:
        wanted.add(group)
    if wanted != current:
        await tx.grants.replace(PLATFORM, Role.PLATFORM_ADMIN, sorted(wanted), BOOTSTRAP_ACTOR)
    names = tuple(sorted(org.name for org in settings.organizations))
    config = AuthorizationConfig(
        revision=settings.authorization_revision,
        fingerprint=settings.fingerprint(),
        platform_admin_group=group,
        platform_admin_user_id=settings.platform_admin_user_id,
        policy=settings.policy,
        declared_names=names if settings.organizations.managed else None,
        owns_group=await _owns_group(tx, group, current, previous),
    )
    await tx.grants.save_configuration(config)
    if previous:
        await AuditWriter(tx.audit, clock).record(
            BOOTSTRAP_ACTOR,
            Action.AUTHORIZATION_CHANGE,
            ObjectType.PLATFORM,
            None,
            detail={
                "previous_revision": previous.revision,
                "revision": config.revision,
                "previous_group": previous.platform_admin_group,
                "group": group,
                "previous_account": str(previous.platform_admin_user_id or ""),
                "account": str(config.platform_admin_user_id or ""),
            },
        )
    return bool(wanted - current)


async def _owns_group(
    tx: Transaction, group: str, current: set[str], previous: AuthorizationConfig | None
) -> bool:
    if not group:
        return False
    if group not in current:
        return True
    if previous is None:
        # Adopt the original bootstrap grant on the first revision after upgrade.
        return await tx.grants.platform_group_creator(group) == BOOTSTRAP_ACTOR
    return group == previous.platform_admin_group and previous.owns_group
