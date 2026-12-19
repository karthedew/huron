"""Token exchange and the caller's identity."""

from __future__ import annotations

from fastapi import APIRouter

from huron.applications.api.authorization import ActorDep
from huron.applications.api.dependencies import RuntimeDep
from huron.applications.api.routes.v1.schema.auth import ExchangeIn, ExchangeOut, RoleOut, WhoAmI
from huron.applications.api.settings import Settings
from huron.core.lake.organizations.configuration import current_declarations
from huron.core.security.rbac import Actor, Authorizer, Role, Scope

__all__ = ["router", "whoami_view"]

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/exchange")
async def exchange(body: ExchangeIn, runtime: RuntimeDep) -> ExchangeOut:
    """Exchange a company ID token for a bearer token with the user's groups."""
    result = await (await runtime.exchange()).exchange(body.company_token)
    claims = result.claims
    identity = result.identity
    async with runtime.store.transaction() as tx:
        await tx.grants.remember_user(identity.user_id, identity.issuer, identity.subject)
    return ExchangeOut(
        huron_token=result.token,
        expires_at=claims.exp,
        subject=claims.sub,
        name=claims.name,
        groups=list(claims.groups),
    )


@router.get("/whoami")
async def whoami(actor: ActorDep, runtime: RuntimeDep) -> WhoAmI:
    """The caller's account, groups and current roles."""
    async with runtime.store.transaction(snapshot=True) as tx:
        roles = await Authorizer(tx.grants).roles_for(actor)
        declarations = await current_declarations(tx, runtime.declarations)
    return whoami_view(actor, runtime.settings, roles, managed=declarations.managed)


def whoami_view(
    actor: Actor, settings: Settings, roles: frozenset[tuple[Scope, Role]], *, managed: bool
) -> WhoAmI:
    """Render the caller's current assignments and deployment settings."""
    return WhoAmI(
        user_id=actor.user_id,
        subject=actor.subject,
        name=actor.display_name,
        groups=sorted(actor.groups),
        authorization_mode=actor.authorization_mode,
        organizations_managed=managed,
        raw_profiles=sorted(settings.active_raw_profiles)
        if any(role is Role.PLATFORM_ADMIN for _, role in roles)
        else [],
        roles=[
            RoleOut(
                scope=str(scope.type),
                scope_id=None if scope.id is None else str(scope.id),
                role=str(role),
            )
            for scope, role in sorted(
                roles, key=lambda pair: (str(pair[0].type), str(pair[0].id), pair[1])
            )
        ],
    )
