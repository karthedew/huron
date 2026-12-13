"""Helpers shared by the PostgreSQL adapters."""

from __future__ import annotations

from typing import TYPE_CHECKING

import asyncpg
import asyncpg.pool

from huron.core.lake.errors import NameTaken
from huron.pkg.errors import Invalid

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

__all__ = ["Db", "unique"]

type Db = asyncpg.Connection[asyncpg.Record] | asyncpg.pool.PoolConnectionProxy[asyncpg.Record]


async def unique[T](call: Callable[[], Awaitable[T]], name: str) -> T:
    """Run ``call``, turning a unique violation into :class:`NameTaken` for ``name``."""
    try:
        return await call()
    except asyncpg.ForeignKeyViolationError as error:
        if (
            error.constraint_name
            in {"fk_collections_catalog_parent", "fk_namespaces_catalog_parent"}
            or error.message == "parent namespace belongs to another catalog"
        ):
            raise Invalid("the parent namespace must be in the same catalog") from error
        raise
    except asyncpg.UniqueViolationError as error:
        raise NameTaken(f"{name!r} is in use", {"name": name}) from error
