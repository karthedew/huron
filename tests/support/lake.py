"""A lake over the in-memory store, seeded actors and a seeded catalog."""

from dataclasses import dataclass
from datetime import timedelta

from huron.core.lake.bootstrap import Lake, LakeSettings, bootstrap, build_lake
from huron.core.lake.transaction import UnitOfWork
from huron.core.metastore.store import MemoryStore
from huron.core.security.broker import CompanyIdentity
from huron.core.security.rbac import Actor, Role
from huron.pkg.clock import FrozenClock
from tests.fakes.issuer import ISSUER
from tests.support.clock import frozen

PLATFORM_GROUP = "huron-platform-admins"
SETTINGS = LakeSettings(platform_admin_group=PLATFORM_GROUP, key_overlap=timedelta(hours=1))


def actor(subject: str, *groups: str) -> Actor:
    """An actor with the given groups."""
    identity = CompanyIdentity(f"sub-{subject}", subject, subject.title(), ISSUER)
    return Actor(subject, subject.title(), frozenset(groups), identity.user_id)


PLATFORM_ADMIN = actor("alice", PLATFORM_GROUP)
ORG_ADMIN = actor("bob", "helio-org-admins")
CATALOG_ADMIN = actor("carol", "helio-catalog-admins")
CONTRIBUTOR = actor("dave", "helio-contributors")
OTHER_CONTRIBUTOR = actor("frank", "helio-contributors")
READER = actor("erin", "helio-readers")
STRANGER = actor("mallory", "nobody")


@dataclass
class World:
    """A bootstrapped lake and its store and clock."""

    lake: Lake
    store: MemoryStore
    clock: FrozenClock


async def make_world(settings: LakeSettings = SETTINGS) -> World:
    """A bootstrapped lake; with the default settings it has no organizations."""
    store = MemoryStore()
    clock = frozen()
    await bootstrap(store, clock, settings)
    return World(build_lake(store, clock, settings), store, clock)


async def seed(world: World) -> None:
    """Organization ``helio``, catalog ``heliophysics`` with grants, namespace ``solar-wind``."""
    await seed_catalog(world.lake, world.store)


async def seed_catalog(lake: Lake, store: UnitOfWork) -> None:
    """Give either store the same accounts, grants and catalog tree."""
    async with store.transaction() as tx:
        for account in (PLATFORM_ADMIN, ORG_ADMIN, CATALOG_ADMIN, CONTRIBUTOR, OTHER_CONTRIBUTOR):
            assert account.user_id is not None
            await tx.grants.remember_user(account.user_id, ISSUER, f"sub-{account.subject}")
    await lake.organizations.create(PLATFORM_ADMIN, "helio", "Heliophysics", "Sun and wind")
    await lake.grants.set_organization_role(
        PLATFORM_ADMIN, "helio", Role.ORG_ADMIN, ["helio-org-admins"]
    )
    await lake.catalogs.create(ORG_ADMIN, "helio", "heliophysics")
    await lake.grants.set_catalog_role(
        ORG_ADMIN, "heliophysics", Role.CATALOG_ADMIN, ["helio-catalog-admins"]
    )
    await lake.grants.set_catalog_role(
        CATALOG_ADMIN, "heliophysics", Role.CONTRIBUTOR, ["helio-contributors"]
    )
    await lake.grants.set_catalog_role(
        CATALOG_ADMIN, "heliophysics", Role.READER, ["helio-readers"]
    )
    await lake.namespaces.create(CATALOG_ADMIN, "heliophysics", "", "solar-wind", True)


VALID_METADATA = {"title": "Run 7", "description": "Solar wind run seven"}
