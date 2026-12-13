"""Fixtures for CLI tests: the CLI over an in-process service and an in-memory share."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.cli import Cli
from tests.support.lake import World, seed


@pytest.fixture
def cli(tmp_path: Path) -> Iterator[Cli]:
    """A CLI with no user signed in."""
    running = Cli(tmp_path)
    yield running
    running.close()


@pytest.fixture
def seeded_cli(cli: Cli) -> Cli:
    """The helio organization, catalog, grants and namespace, created through the domain."""
    runtime = cli.runtime
    cli.loop.call(seed(World(runtime.lake, runtime.store, cli.clock)))  # type: ignore[arg-type]
    return cli
