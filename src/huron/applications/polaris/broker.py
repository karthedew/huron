"""Private tool boundary. Never run this with the metadata principal or expose it by API."""

from __future__ import annotations

from typing import TYPE_CHECKING

from huron.applications.polaris.access import ToolAccess
from huron.core.lake.access import GrantGuard

if TYPE_CHECKING:
    import httpx

    from huron.core.lake.access import ToolGrant
    from huron.core.lake.transaction import UnitOfWork
    from huron.core.security.rbac import Actor

__all__ = ["ToolBroker"]


class ToolBroker:
    """Hold one dedicated principal in a trusted process, separate from untrusted callers."""

    def __init__(
        self,
        store: UnitOfWork,
        grant: ToolGrant,
        client: httpx.AsyncClient,
        endpoint: str,
        client_id: str,
        client_secret: str,
        *,
        exclusive_registration: bool = False,
    ) -> None:
        self._store = store
        self._grant = grant
        self._client = client
        self._endpoint = endpoint
        self._client_id = client_id
        self._secret = client_secret
        self._exclusive = exclusive_registration

    def session(self, actor: Actor) -> ToolAccess:
        """Bind a verified account to one grant. Only the storage lease can leave the broker."""
        approval = self._grant
        target = approval.binding.target
        assert target is not None
        return ToolAccess(
            self._client,
            self._endpoint,
            self._client_id,
            self._secret,
            approval.role,
            target=target,
            kind=approval.kind,
            name=approval.name,
            mode=approval.mode,
            location=approval.location,
            table_uuid=approval.table_uuid,
            max_lifetime_seconds=12,
            exclusive_registration=self._exclusive,
            authorize=GrantGuard(self._store, actor, approval),
        )
