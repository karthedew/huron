"""Check the standalone worker's environment and isolated PostgreSQL entrypoint."""

from uuid import uuid4

import pytest

from huron.applications.polaris.worker import main

pytestmark = pytest.mark.contract


@pytest.mark.parametrize(
    ("enabled", "provision"),
    [(None, None), ("0", "false"), ("false", "1"), ("1", None), ("true", "0")],
)
async def test_disabled_worker_needs_no_configuration(
    enabled: str | None, provision: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HURON_DATABASE_URL", raising=False)
    if enabled is not None:
        monkeypatch.setenv("HURON_POLARIS_ENABLED", enabled)
    if provision is not None:
        monkeypatch.setenv("HURON_POLARIS_PROVISIONING_ENABLED", provision)
    assert await main() is None


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("HURON_POLARIS_ENABLED", "unexpected"),
        ("HURON_POLARIS_PROVISIONING_ENABLED", "unexpected"),
        ("HURON_PROVISION_REQUEST_ID", "private-token"),
        ("HURON_PROVISION_CLIENT_SECRET", None),
        ("HURON_DATABASE_URL", ""),
        ("HURON_DATABASE_URL", "postgresql://"),
        ("HURON_DATABASE_URL", "postgresql://127.0.0.1:1/"),
        ("HURON_DATABASE_URL", "invalid://secret@private.invalid"),
    ],
)
async def test_invalid_configuration_fails_without_echoing_secrets(
    key: str, value: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, "postgresql://127.0.0.1:1/test")
    if value is None:
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(key, value)
    with pytest.raises(SystemExit) as error:
        await main()
    assert str(error.value) == "Check the Polaris worker configuration."


async def test_database_errors_are_private(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(monkeypatch, "postgresql://worker:private-password@127.0.0.1:bad/test")
    with pytest.raises(SystemExit) as error:
        await main()
    assert str(error.value) == "Could not process the Polaris request."


async def test_worker_processes_one_missing_request_quietly(
    database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure(monkeypatch, database_url)
    assert await main() is None
    assert capsys.readouterr() == ("", "")


def _configure(monkeypatch: pytest.MonkeyPatch, database: str) -> None:
    monkeypatch.setenv("HURON_POLARIS_ENABLED", "1")
    monkeypatch.setenv("HURON_POLARIS_PROVISIONING_ENABLED", "true")
    monkeypatch.setenv("HURON_DATABASE_URL", database)
    monkeypatch.delenv("HURON_PROVISION_LOCATION", raising=False)
    for name, value in {
        "REQUEST_ID": str(uuid4()),
        "ENDPOINT": "http://127.0.0.1:1",
        "CLIENT_ID": "worker",
        "CLIENT_SECRET": "private-secret",
        "ROLE": "provision",
        "NAMESPACE_ID": str(uuid4()),
        "FINGERPRINT": "b" * 64,
        "KIND": "namespace",
        "NAME": "subspace",
    }.items():
        monkeypatch.setenv("HURON_PROVISION_" + name, value)
