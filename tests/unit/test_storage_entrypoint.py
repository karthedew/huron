"""Check startup of the separate filesystem owner and reader processes."""

import json
import os
import sys
from pathlib import Path
from unittest.mock import ANY, AsyncMock, Mock

import asyncpg
import pytest
import uvicorn

from huron.applications.storage.__main__ import main
from huron.pkg.errors import Unavailable
from tests.support.api import INSTANCE_ID
from tests.support.volume import profile


@pytest.fixture(autouse=True)
def storage_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use one local profile and leave the private reader credential unset."""
    for name in tuple(os.environ):
        if name.startswith("HURON_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HURON_INSTANCE_ID", str(INSTANCE_ID))
    monkeypatch.setenv("HURON_ISSUER", "https://huron.test")
    monkeypatch.setenv("HURON_COMPANY_ISSUER", "https://company.test")
    monkeypatch.setenv("HURON_COMPANY_AUDIENCE", "huron")
    monkeypatch.setenv("HURON_DATABASE_URL", "postgresql://database.test/huron")
    monkeypatch.setenv("HURON_RAW_PROFILES", json.dumps({"helio": profile(tmp_path).model_dump()}))


@pytest.mark.parametrize("service", ["owner", "reader"])
@pytest.mark.parametrize(("enabled", "name"), [("false", "helio"), ("true", "unknown")])
def test_storage_requires_an_active_profile_before_connecting_or_reading_credentials(
    service: str,
    enabled: str,
    name: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Reject disabled or unknown profiles without starting either service."""
    monkeypatch.setenv("HURON_FILESYSTEM_ENABLED", enabled)
    monkeypatch.setattr(sys, "argv", ["storage", service, name])
    connect = AsyncMock(side_effect=AssertionError("unexpected database connection"))
    monkeypatch.setattr(asyncpg, "create_pool", connect)
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert "active storage profile" in capsys.readouterr().err
    connect.assert_not_called()


def test_legacy_profile_starts_the_owner_without_reader_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An existing installation can still start its owner with no filesystem switch."""
    monkeypatch.setattr(sys, "argv", ["storage", "owner", "helio"])
    connect = AsyncMock(side_effect=OSError("database offline"))
    monkeypatch.setattr(asyncpg, "create_pool", connect)
    with pytest.raises(Unavailable, match="database is unreachable"):
        main()
    assert connect.await_args and connect.await_args.args[0] == "postgresql://database.test/huron"


def test_enabled_reader_listens_only_on_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    """The private reader accepts the configured credential and disables access logs."""
    monkeypatch.setenv("HURON_FILESYSTEM_ENABLED", "true")
    monkeypatch.setenv("HURON_READER_SECRET", "a" * 48)
    monkeypatch.setattr(sys, "argv", ["storage", "reader", "helio"])
    serve = Mock()
    monkeypatch.setattr(uvicorn, "run", serve)
    main()
    serve.assert_called_once_with(ANY, host="127.0.0.1", port=8091, access_log=False)
