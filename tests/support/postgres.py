"""PostgreSQL for the contract and integration tiers.

Set ``HURON_TEST_DATABASE_URL`` to a disposable PostgreSQL 18 server whose user can create
databases. Otherwise the tests start a ``postgres:18`` container. Each test session gets a
fresh database migrated to head.
"""

import asyncio
import os
import uuid
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from urllib.parse import urlsplit, urlunsplit

import asyncpg
from alembic import command
from alembic.config import Config

from huron.core.metastore.tables import SCHEMA, load_all

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@contextmanager
def server_url() -> Generator[str]:
    """Verify the server version before any caller can create a database."""
    with ExitStack() as stack:
        url = os.environ.get("HURON_TEST_DATABASE_URL")
        if not url:
            from testcontainers.community.postgres import PostgresContainer

            container = stack.enter_context(PostgresContainer("postgres:18", driver=None))
            url = container.get_connection_url()
        asyncio.run(_check_version(url))
        yield url


def with_database(url: str, database: str) -> str:
    """``url`` pointing at another database on the same server."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, f"/{database}", parts.query, parts.fragment))


def alembic_config(url: str) -> Config:
    """An Alembic configuration for ``url``."""
    config = Config(os.path.join(ROOT, "alembic.ini"))
    config.set_main_option("script_location", os.path.join(ROOT, "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


@contextmanager
def migrated_database(server: str, revision: str = "head") -> Generator[str]:
    """Create a temporary database at the requested revision."""
    name = f"huron_test_{uuid.uuid4().hex[:12]}"
    asyncio.run(_admin(server, f'create database "{name}"'))
    url = with_database(server, name)
    try:
        command.upgrade(alembic_config(url), revision)
        yield url
    finally:
        asyncio.run(_admin(server, f'drop database if exists "{name}" with (force)'))


async def truncate(url: str) -> None:
    """Empty every Huron table."""
    tables = ", ".join(f"{SCHEMA}.{table.name}" for table in load_all().sorted_tables)
    connection = await asyncpg.connect(url)
    try:
        await connection.execute(f"truncate {tables} restart identity cascade")
    finally:
        await connection.close()


async def _check_version(url: str) -> None:
    connection = await asyncpg.connect(url)
    try:
        version = int(await connection.fetchval("show server_version_num"))
    finally:
        await connection.close()
    major = version // 10000
    if major != 18:
        raise RuntimeError(
            f"Huron tests require PostgreSQL 18. The server runs PostgreSQL {major} "
            f"(server_version_num={version})."
        )


async def _admin(url: str, statement: str) -> None:
    connection = await asyncpg.connect(url)
    try:
        await connection.execute(statement)
    finally:
        await connection.close()
