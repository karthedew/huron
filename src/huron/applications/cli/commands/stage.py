"""Select a collection for metadata commands."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated

import typer

from huron.applications.cli.commands.common import (
    api,
    fetch_collection,
    say,
    services,
    table_mode,
    tree_command,
)
from huron.applications.cli.errors import UsageError
from huron.applications.cli.picker import CollectionPicker
from huron.applications.cli.sync import (
    checkout as record_checkout,
)

__all__ = ["register"]


def register(app: typer.Typer, panels: Mapping[str, str]) -> None:
    """Register the collection selector."""
    app.command("checkout", rich_help_panel=panels["checkout"])(checkout)


def checkout(
    ctx: typer.Context,
    identifier: Annotated[
        str | None,
        typer.Argument(
            help="`catalog.namespace.name`. With no argument, the CLI asks you to choose one."
        ),
    ] = None,
) -> None:
    """Select a collection for metadata commands."""
    if identifier is None:
        identifier = _pick(ctx)
    collection = fetch_collection(ctx, identifier)
    copy = record_checkout(services(ctx), collection)
    say(ctx, f"The current collection is now {copy.identifier} at version {copy.version}")


def _pick(ctx: typer.Context) -> str:
    found = services(ctx)
    if not table_mode(ctx) or not found.prompter.interactive:
        raise UsageError(
            "`huron checkout` needs a collection identifier when it cannot ask you to choose one",
            hint=(
                f"to see the collections, run `{tree_command(ctx)}`."
                " Then run `huron checkout <identifier>`"
            ),
        )
    return CollectionPicker(api(ctx), found.prompter).pick(found.require_catalog())
