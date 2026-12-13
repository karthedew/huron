"""Public, non-secret storage status and file listings."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BindStorage(BaseModel):
    """A selection of one deployment-approved profile for an empty organization."""

    model_config = ConfigDict(extra="forbid")
    organization_id: UUID
    profile: str = Field(min_length=1, max_length=63)


class OperationOut(BaseModel):
    """An operation reference and safe instructions for the current user."""

    id: UUID
    organization_id: UUID
    catalog_id: UUID | None
    kind: str
    state: str
    path: str
    writer_group: str


class FileOut(BaseModel):
    """One immediate item on the collection's read-only export."""

    name: str = Field(max_length=255)
    directory: bool
    readable: bool
    size: int = Field(ge=0)


class FilesOut(BaseModel):
    """A bounded page from a live directory."""

    items: list[FileOut] = Field(max_length=50)
    next_cursor: str | None
