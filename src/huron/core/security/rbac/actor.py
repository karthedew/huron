"""The authenticated caller of an operation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid

__all__ = ["Actor"]


@dataclass(frozen=True, slots=True)
class Actor:
    """A user identified by their subject, with the LDAP groups captured at login."""

    subject: str
    display_name: str
    groups: frozenset[str]
    user_id: uuid.UUID | None = None
    configured_admin: bool = False
    authorization_mode: str = "directory"
