"""The unit of work every lake operation runs in."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from huron.core.security.rbac.ports import GrantReader, GrantWriter

if TYPE_CHECKING:
    import uuid
    from contextlib import AbstractAsyncContextManager

    from huron.core.lake.assets.ports import AssetStore
    from huron.core.lake.audit.ports import AuditStore
    from huron.core.lake.bindings.models import BindingStore
    from huron.core.lake.catalogs.ports import CatalogStore
    from huron.core.lake.collections.ports import CollectionStore
    from huron.core.lake.discovery import DiscoveryStore
    from huron.core.lake.namespaces.ports import NamespaceStore
    from huron.core.lake.organizations.configuration import AuthorizationConfig
    from huron.core.lake.organizations.ports import OrganizationStore
    from huron.core.lake.provision import ProvisionStore
    from huron.core.lake.schemas.ports import SchemaStore
    from huron.core.lake.storage.models import DirectoryStore
    from huron.core.security.broker.keys import KeyStore
    from huron.core.security.rbac.grants import Scope
    from huron.core.security.rbac.roles import Role

__all__ = ["GrantStore", "Transaction", "UnitOfWork"]


class GrantStore(GrantReader, GrantWriter, Protocol):
    """Reads and writes grants."""

    async def configuration(self) -> AuthorizationConfig | None:
        """Return the applied authorization configuration, if any."""
        ...

    async def save_configuration(self, config: AuthorizationConfig) -> None:
        """Accept only a later revision while holding exclusive platform authority."""
        ...

    async def platform_group_creator(self, group: str) -> str | None:
        """Identify the source of a platform group when upgrading an existing database."""
        ...

    async def remember_user(self, user_id: uuid.UUID, issuer: str, subject: str) -> None:
        """Record an account after a successful token exchange."""
        ...

    async def user_exists(self, user_id: uuid.UUID) -> bool:
        """Whether this account has signed in."""
        ...

    async def change_user_role(
        self, scope: Scope, role: Role, user_id: uuid.UUID, grant: bool
    ) -> bool:
        """Grant or revoke one assignment. Return whether it changed."""
        ...

    async def users_at(self, scope: Scope) -> list[tuple[Role, uuid.UUID]]:
        """The direct assignments at exactly this scope."""
        ...

    async def delete_scope(self, scope: Scope) -> None:
        """Remove every grant at ``scope``."""
        ...


class Transaction(Protocol):
    """One database transaction: every area's store sharing one connection."""

    @property
    def organizations(self) -> OrganizationStore:
        """The organizations store."""
        ...

    @property
    def catalogs(self) -> CatalogStore:
        """The catalogs store."""
        ...

    @property
    def namespaces(self) -> NamespaceStore:
        """The namespaces store."""
        ...

    @property
    def assets(self) -> AssetStore:
        """Local asset descriptions, concept maps and relationships."""
        ...

    @property
    def bindings(self) -> BindingStore:
        """Explicit Polaris claims for catalogs and namespaces."""
        ...

    @property
    def provision(self) -> ProvisionStore:
        """Durable requests for changes to the remote hierarchy."""
        ...

    @property
    def directories(self) -> DirectoryStore:
        """Reservations for organizations with a Raw binding."""
        ...

    @property
    def discovery(self) -> DiscoveryStore:
        """Visible search candidates."""
        ...

    @property
    def collections(self) -> CollectionStore:
        """The collections store."""
        ...

    @property
    def schemas(self) -> SchemaStore:
        """The schemas store."""
        ...

    @property
    def audit(self) -> AuditStore:
        """The audit store."""
        ...

    @property
    def grants(self) -> GrantStore:
        """The grants store."""
        ...

    @property
    def keys(self) -> KeyStore:
        """The keys store."""
        ...

    async def lock_authority(self, scope: Scope, *, exclusive: bool = False) -> None:
        """Lock exactly one grant scope until the transaction ends.

        Use a shared lock for protected writes and an exclusive lock for grant changes.
        Callers acquire any necessary ancestor scopes first.
        """
        ...

    async def lock_organization(self, organization_id: uuid.UUID) -> None:
        """Serialize changes to one organization independently of its grants."""
        ...

    async def lock_catalog(self, catalog_id: uuid.UUID) -> None:
        """Serialize catalog-wide changes until the transaction ends."""
        ...

    async def lock_bootstrap(self) -> None:
        """Serialize bootstraps (of replicas starting together) until the transaction ends."""
        ...


class UnitOfWork(Protocol):
    """Opens transactions; leaving the context commits, an exception rolls back."""

    def transaction(self, *, snapshot: bool = False) -> AbstractAsyncContextManager[Transaction]:
        """Open a transaction. A read-only snapshot keeps all reads at one point in time."""
        ...
