"""Organizations the service configuration declares: their organization-wide role groups."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from huron.core.lake.organizations.errors import (
    DeclarationInvalid,
    OrganizationDeclared,
    OrganizationsManaged,
)
from huron.core.lake.organizations.models import OrganizationGroups
from huron.schema.naming import check_segment

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

__all__ = ["UNMANAGED", "Declarations", "DeclaredOrganization"]


@dataclass(frozen=True, slots=True)
class DeclaredOrganization:
    """One organization of the configuration.

    ``groups`` are the LDAP groups holding each organization-wide role.
    """

    name: str
    display_name: str = ""
    description: str = ""
    groups: OrganizationGroups = field(default_factory=OrganizationGroups)

    def __post_init__(self) -> None:
        check_segment(self.name)
        for role, groups in self.groups.items():
            for group in groups:
                if not group or group != group.strip():
                    raise DeclarationInvalid(
                        f"organization {self.name!r}: groups.{role}: an LDAP group name must not be"
                        " empty or start or end with white space",
                        {"organization": self.name, "role": str(role), "ldap_group": group},
                    )

    @property
    def title(self) -> str:
        """The display name the organization gets: the declared one, else its name."""
        return self.display_name or self.name


@dataclass(frozen=True, slots=True)
class Declarations:
    """The declared organizations, or ``None`` when the service does not manage organizations.

    Managed mode (an ``organizations`` list, even an empty one) makes the configuration the
    source of organizations: creating one through the API is refused, declared ones cannot be
    deleted and their organization-scope role groups cannot be edited.
    """

    entries: tuple[DeclaredOrganization, ...] | None = None
    _by_name: dict[str, DeclaredOrganization] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        by_name: dict[str, DeclaredOrganization] = {}
        for entry in self.entries or ():
            if entry.name in by_name:
                raise DeclarationInvalid(
                    f"the service configuration declares organization {entry.name!r} twice",
                    {"organization": entry.name},
                )
            by_name[entry.name] = entry
        object.__setattr__(self, "_by_name", by_name)

    @classmethod
    def of(cls, entries: Iterable[DeclaredOrganization] | None) -> Declarations:
        """Declarations from any iterable; ``None`` is unmanaged."""
        return cls(None if entries is None else tuple(entries))

    @property
    def managed(self) -> bool:
        """Whether the configuration declares the organizations."""
        return self.entries is not None

    def __iter__(self) -> Iterator[DeclaredOrganization]:
        return iter(self.entries or ())

    def get(self, name: str) -> DeclaredOrganization | None:
        """The declaration of organization ``name``."""
        return self._by_name.get(name)

    def require_unmanaged(self) -> None:
        """Raise :class:`OrganizationsManaged` in managed mode."""
        if self.managed:
            raise OrganizationsManaged(
                "the service configuration declares the organizations,"
                " so the API cannot create an organization",
                {},
            )

    def require_undeclared(self, organization: str, what: str) -> None:
        """Raise :class:`OrganizationDeclared` when ``organization`` is declared."""
        if self.get(organization) is not None:
            raise OrganizationDeclared(
                f"the service configuration declares organization {organization!r}. {what}",
                {"organization": organization},
            )


UNMANAGED = Declarations()
