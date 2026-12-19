"""The in-memory state shared by the in-memory adapters."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

    from huron.core.lake.assets.models import Asset, ConceptMap, Relationship
    from huron.core.lake.audit.models import AuditEntry
    from huron.core.lake.bindings.models import Binding
    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.collections.models import Collection
    from huron.core.lake.namespaces.models import Namespace
    from huron.core.lake.organizations.configuration import AuthorizationConfig
    from huron.core.lake.organizations.models import Organization
    from huron.core.lake.provision import Intent
    from huron.core.lake.schemas.models import SchemaEntry
    from huron.core.lake.storage.models import Directory
    from huron.core.security.broker.keys import SigningKey
    from huron.core.security.rbac import Role, Scope

__all__ = ["MemoryState"]


@dataclass(slots=True)
class MemoryState:
    """Every table as a dictionary keyed by primary key."""

    concept_maps: dict[uuid.UUID, ConceptMap] = field(default_factory=dict)
    assets: dict[uuid.UUID, Asset] = field(default_factory=dict)
    relationships: dict[uuid.UUID, Relationship] = field(default_factory=dict)
    bindings: dict[uuid.UUID, Binding] = field(default_factory=dict)
    provision: dict[uuid.UUID, Intent] = field(default_factory=dict)
    directories: dict[uuid.UUID, Directory] = field(default_factory=dict)
    organizations: dict[uuid.UUID, Organization] = field(default_factory=dict)
    catalogs: dict[uuid.UUID, Catalog] = field(default_factory=dict)
    namespaces: dict[uuid.UUID, Namespace] = field(default_factory=dict)
    collections: dict[uuid.UUID, Collection] = field(default_factory=dict)
    schemas: dict[uuid.UUID, SchemaEntry] = field(default_factory=dict)
    grants: dict[tuple[Scope, Role, str], str] = field(default_factory=dict)
    authorization_config: AuthorizationConfig | None = None
    users: dict[uuid.UUID, tuple[str, str]] = field(default_factory=dict)
    user_grants: set[tuple[Scope, Role, uuid.UUID]] = field(default_factory=set)
    audit: list[AuditEntry] = field(default_factory=list)
    keys: dict[str, SigningKey] = field(default_factory=dict)

    def copy(self) -> MemoryState:
        """A copy whose tables can change without touching this state."""
        return replace(
            self,
            concept_maps=dict(self.concept_maps),
            assets=dict(self.assets),
            relationships=dict(self.relationships),
            bindings=dict(self.bindings),
            provision=dict(self.provision),
            directories=dict(self.directories),
            organizations=dict(self.organizations),
            catalogs=dict(self.catalogs),
            namespaces=dict(self.namespaces),
            collections=dict(self.collections),
            schemas=dict(self.schemas),
            grants=dict(self.grants),
            users=dict(self.users),
            user_grants=set(self.user_grants),
            audit=list(self.audit),
            keys=dict(self.keys),
        )
