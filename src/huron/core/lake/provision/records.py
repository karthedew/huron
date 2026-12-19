"""Shared checks for the original namespace and safe audit events."""

from dataclasses import replace
from typing import TYPE_CHECKING

from huron.core.lake.audit import Action, AuditWriter, ObjectType

if TYPE_CHECKING:
    from huron.core.lake.bindings.models import Binding
    from huron.core.lake.catalogs.models import Catalog
    from huron.core.lake.namespaces.models import Namespace
    from huron.core.lake.provision.models import Intent
    from huron.core.lake.transaction import Transaction
    from huron.core.security.rbac import Actor
    from huron.pkg.clock import Clock

__all__ = ["audit", "current_binding"]


async def current_binding(tx: "Transaction", ns: "Namespace") -> "Binding":
    """Include the parent revision in the binding precondition."""
    binding = await tx.bindings.get(ns.catalog_id, ns.id)
    parent = await tx.bindings.get(ns.catalog_id, ns.parent_id)
    return replace(binding, parent_revision=parent.revision)


async def audit(
    tx: "Transaction",
    clock: "Clock",
    catalog: "Catalog",
    actor: "Actor|str",
    action: Action,
    request: "Intent",
) -> None:
    """Record the transition and both identities without credentials or remote payloads."""
    await AuditWriter(tx.audit, clock).record(
        actor,
        action,
        ObjectType.NAMESPACE,
        request.binding.namespace_id,
        catalog_id=catalog.id,
        organization_id=catalog.organization_id,
        detail={
            "request_id": str(request.id),
            "kind": request.kind,
            "revision": request.binding.revision,
            "requester": request.actor.subject,
            "state": request.state,
            "observed": request.observed,
        },
    )
