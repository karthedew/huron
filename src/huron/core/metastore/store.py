"""The in-memory unit of work: serializable transactions over plain dictionaries."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from huron.core.metastore.assets.store import MemoryAssets
from huron.core.metastore.audit.memory import MemoryAudit
from huron.core.metastore.bindings.store import MemoryBindings
from huron.core.metastore.catalogs.memory import MemoryCatalogs
from huron.core.metastore.collections.memory import MemoryCollections
from huron.core.metastore.discovery import MemoryDiscovery
from huron.core.metastore.grants.memory import MemoryGrants
from huron.core.metastore.keys.memory import MemoryKeys
from huron.core.metastore.memory import MemoryState
from huron.core.metastore.namespaces.memory import MemoryNamespaces
from huron.core.metastore.organizations.memory import MemoryOrganizations
from huron.core.metastore.provision.store import MemoryProvision
from huron.core.metastore.schemas.memory import MemorySchemas
from huron.core.metastore.storage.store import MemoryDirectories

if TYPE_CHECKING:
    import uuid
    from collections.abc import AsyncGenerator

    from huron.core.security.rbac import Scope

__all__ = ["MemoryStore", "MemoryTransaction"]


class MemoryTransaction:
    """Every area's in-memory store over one working copy of the state."""

    def __init__(self, state: MemoryState) -> None:
        self.state = state
        self.assets = MemoryAssets(state)
        self.bindings = MemoryBindings(state)
        self.provision = MemoryProvision(state)
        self.organizations = MemoryOrganizations(state)
        self.catalogs = MemoryCatalogs(state)
        self.namespaces = MemoryNamespaces(state)
        self.collections = MemoryCollections(state)
        self.directories = MemoryDirectories(state)
        self.discovery = MemoryDiscovery(state)
        self.schemas = MemorySchemas(state)
        self.audit = MemoryAudit(state)
        self.grants = MemoryGrants(state)
        self.keys = MemoryKeys(state)

    async def lock_authority(self, scope: Scope, *, exclusive: bool = False) -> None:
        """The transaction already excludes all concurrent grant changes and writes."""

    async def lock_organization(self, organization_id: uuid.UUID) -> None:
        """The transaction already excludes concurrent organization changes."""

    async def lock_catalog(self, catalog_id: uuid.UUID) -> None:
        """Transactions are already serialized; nothing to do."""

    async def lock_bootstrap(self) -> None:
        """Transactions are already serialized; nothing to do."""


class MemoryStore:
    """A unit of work whose transactions run one at a time and commit by swapping state."""

    def __init__(self, state: MemoryState | None = None) -> None:
        self.state = state or MemoryState()
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def transaction(self, *, snapshot: bool = False) -> AsyncGenerator[MemoryTransaction]:
        """Read snapshots discard their copy. Successful writes replace the state."""
        async with self._lock:
            working = self.state.copy()
            yield MemoryTransaction(working)
            if not snapshot:
                self.state = working

    async def close(self) -> None:
        """Nothing to release."""
