"""Keyset pages for immutable local records that need a fresh visibility check."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from huron.pkg.errors import NotFound
from huron.pkg.paging import InvalidCursor, Page, clamp_limit, decode_cursor, encode_cursor

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

__all__ = ["visible_page"]


async def visible_page[T: _Record, V](
    scope: str,
    limit: int | None,
    cursor: str | None,
    fetch: Callable[[UUID | None, int], Awaitable[list[T]]],
    visible: Callable[[T], Awaitable[V]],
) -> Page[V]:
    """Continue past hidden records. Only a visible row can supply the next cursor."""
    size = clamp_limit(limit, 20, 50)
    before = _position(scope, cursor)
    items: list[V] = []
    last = None
    while True:
        rows = await fetch(before, size + 1)
        for row in rows:
            try:
                view = await visible(row)
            except NotFound:
                continue
            if len(items) == size:
                return Page(items, encode_cursor([scope, str(last)]))
            items.append(view)
            last = row.id
        if len(rows) <= size:
            return Page(items)
        before = rows[-1].id


def _position(scope: str, cursor: str | None) -> UUID | None:
    if cursor is None:
        return None
    match decode_cursor(cursor):
        case [key, str(value)] if key == scope:
            try:
                return UUID(value)
            except ValueError:
                pass
    raise InvalidCursor("the cursor does not belong to this listing")


class _Record(Protocol):
    @property
    def id(self) -> UUID: ...
