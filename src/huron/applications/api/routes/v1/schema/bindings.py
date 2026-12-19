"""Local links to Polaris catalogs and namespaces."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from huron.core.lake.bindings.models import NativeTarget

__all__ = ["BindingOut", "PolarisTarget"]


class PolarisTarget(BaseModel):
    """A native name and its expected identity in a Polaris deployment."""

    model_config = ConfigDict(extra="forbid")

    deployment: str = Field(min_length=1, max_length=64)
    realm: str = Field(min_length=1, max_length=64)
    catalog: str = Field(min_length=1, max_length=1024)
    namespace: tuple[str, ...] = Field(
        max_length=16,
        description="Supply the native components in order. Use an empty array for a catalog.",
    )
    identity: str = Field(min_length=1, max_length=128)

    def native(self) -> NativeTarget:
        """Keep every native component and identity digit intact."""
        return NativeTarget(
            self.deployment, self.realm, self.catalog, self.namespace, self.identity
        )


class BindingOut(BaseModel):
    """The local binding revision and the target that still needs verification."""

    catalog_id: UUID
    namespace_id: UUID | None
    revision: int
    parent_revision: int | None
    target: PolarisTarget | None
    state: Literal["unlinked", "unverified"]
