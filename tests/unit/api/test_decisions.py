"""Operator pins for the separate private Polaris callback server."""

import json
import secrets
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from huron.applications.decisions import create_app
from huron.applications.decisions.models import DecisionConfig, DecisionRequest
from tests.support.api import INSTANCE_ID, settings

PIN = {
    "realm": "test",
    "catalog": "wind",
    "namespace": ["ns"],
    "name": "data",
    "format": "icechunk",
    "registration_id": "123",
    "table_uuid": None,
    "location": "s3://trial/samples/",
    "binding_fingerprint": "a" * 64,
}
CONFIG = {
    "instance_id": str(INSTANCE_ID),
    "audience": "dedicated",
    "deployment": "test",
    "client_ids": ["tool"],
    "registrations": [PIN],
}


@pytest.mark.parametrize(
    "invalid",
    [
        {"registration_id": "0123"},
        {"registration_id": "9223372036854775808"},
        {"registration_id": 123},
        {"registration_id": " "},
        {"name": "../table"},
        {"namespace": []},
        {"format": "iceberg"},
        {"table_uuid": str(uuid4())},
        {"location": "s3://trial/"},
        {"location": "s3://trial/grid/*"},
        {"location": "s3://trial/grid/../other"},
        {"location": "s3://trial/gr%69d"},
        {"location": "s3://trial/grid//other"},
        {"location": "s3://trial/grid?x"},
    ],
)
def test_incomplete_or_ambiguous_registration_evidence_is_rejected(
    invalid: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        DecisionConfig.model_validate({**CONFIG, "registrations": [{**PIN, **invalid}]})


@pytest.mark.parametrize(
    "change",
    [
        {"name": "data"},
        {"registration_id": "123"},
        {"location": "s3://trial/samples"},
        {"location": "s3://trial/samples/child"},
    ],
)
def test_approvals_cannot_overlap_or_reassign_an_original_identity(change: dict[str, str]) -> None:
    second = {
        **PIN,
        "name": "other",
        "registration_id": "124",
        "location": "s3://trial/other",
        **change,
    }
    with pytest.raises(ValidationError):
        DecisionConfig.model_validate({**CONFIG, "registrations": [PIN, second]})


def test_iceberg_commits_require_exact_uuids_and_write_mode() -> None:
    iceberg = {**PIN, "format": "iceberg", "table_uuid": str(uuid4())}
    config = DecisionConfig.model_validate({**CONFIG, "registrations": [iceberg]})
    body = {
        **iceberg,
        "request_id": str(uuid4()),
        "subject": "user",
        "action": "commit",
        "mode": "write",
    }
    del body["binding_fingerprint"]
    assert config.approved(DecisionRequest.model_validate(body))
    assert not config.approved(DecisionRequest.model_validate({**body, "table_uuid": str(uuid4())}))
    for invalid in ({"mode": "read"}, {"table_uuid": None}, {"table_uuid": "0" * 32}):
        with pytest.raises(ValidationError):
            DecisionRequest.model_validate({**body, **invalid})


def test_startup_fails_closed_on_identity_or_configuration_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = settings(
        authorization_mode="oidc_groups",
        group_directory_url="",
        groups_pointer="/groups",
        company_client_ids=("web", "cli"),
        polaris_enabled=True,
    )
    file = tmp_path / "private.json"
    monkeypatch.setenv("HURON_DECISION_FILE", str(file))
    secret = secrets.token_hex(32)
    monkeypatch.setenv("HURON_DECISION_SECRET", secret)
    overrides: list[dict[str, object]] = [
        {"instance_id": str(uuid4())},
        {"audience": config.company_audience},
        {"client_ids": ["cli"]},
        {"client_ids": []},
        {"audience": " "},
        {"client_ids": [""]},
        {"registrations": []},
    ]
    for invalid in overrides:
        file.write_text(json.dumps({**CONFIG, **invalid}))
        with pytest.raises(ValueError, match="Check the private decision") as failure:
            create_app(settings=config)
        assert secret not in str(failure.value)
        assert "s3://" not in str(failure.value)
    file.write_text(json.dumps(CONFIG))
    create_app(settings=config)
    for override in (
        {"polaris_enabled": False},
        {"authorization_mode": "internal"},
        {"company_issuer": "http://untrusted.test"},
    ):
        with pytest.raises(ValueError):
            create_app(settings=config.model_copy(update=override))
    monkeypatch.setenv("HURON_DECISION_SECRET", "bad")
    with pytest.raises(ValueError):
        create_app(settings=config)


async def test_the_listener_refuses_an_absent_database_without_logging_the_dsn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "private.json"
    file.write_text(json.dumps(CONFIG))
    monkeypatch.setenv("HURON_DECISION_FILE", str(file))
    monkeypatch.setenv("HURON_DECISION_SECRET", secrets.token_hex(32))
    current = settings(
        authorization_mode="oidc_groups",
        group_directory_url="",
        groups_pointer="/groups",
        polaris_enabled=True,
        store="postgres",
        database_url="",
    )
    missing = create_app(settings=current)
    with pytest.raises(ValueError, match="Set the decision database URL"):
        async with missing.router.lifespan_context(missing):
            pytest.fail("Unexpected startup without a database")

    url = f"postgresql://user:private@/trial?host={tmp_path}/absent"
    unavailable = create_app(settings=current.model_copy(update={"database_url": url}))
    with pytest.raises(RuntimeError, match="The decision database is unavailable") as failure:
        async with unavailable.router.lifespan_context(unavailable):
            pytest.fail("Unexpected startup without a connection")
    assert "private" not in str(failure.value)
