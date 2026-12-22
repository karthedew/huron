"""The authenticated caller of an operation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from datetime import datetime

__all__ = ["Actor"]


@dataclass(frozen=True, slots=True)
class Actor:
    """A user identified by their subject, with the LDAP groups captured at login."""

    subject: str
    display_name: str
    groups: frozenset[str]
    user_id: uuid.UUID | None = None
    authorization_mode: str = "directory"
    policy: str | None = None
    group_deadline: datetime | None = None
