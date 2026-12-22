"""Service settings: the YAML configuration file, its strictness and its precedence."""

import json
import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError

from huron.applications.api.app import create_app
from huron.applications.api.settings import CONFIG_FILE_VARIABLE, Settings
from huron.core.lake.organizations.declarations import DeclaredOrganization
from huron.core.lake.organizations.models import OrganizationGroups
from tests.support.api import INSTANCE_ID, service
from tests.support.api import settings as api_settings

REQUIRED = {
    "HURON_INSTANCE_ID": str(INSTANCE_ID),
    "HURON_ISSUER": "https://huron.test",
    "HURON_COMPANY_ISSUER": "https://company.test",
    "HURON_COMPANY_AUDIENCE": "huron",
    "HURON_GROUP_DIRECTORY_URL": "https://groups.test",
    "HURON_PLATFORM_ADMIN_GROUP": "admins",
}

FILE = """\
instance_id: 0192b6a0-0000-7000-8000-0000000000ff
issuer: https://file.test
company_issuer: https://company.test
company_audience: huron
group_directory_url: https://groups.test
platform_admin_group: file-admins
pool_size: 3
organizations:
  - name: helio
    display_name: Heliophysics
    groups:
      org_admin: [helio-org-admins]
      catalog_admin: [helio-catalog-admins]
      contributor: [helio-contributors, helio-contributors]
      reader: [helio-readers, helio-guests]
    root: /data1/huron
  - {name: geo, display_name: Geoscience, groups: {org_admin: [geo-org-admins]}, root: /data2/huron,
     export: "nfs2:/export/geo"}
"""


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """No ``HURON_*`` variable leaks into these tests."""
    import os

    for name in list(os.environ):
        if name.startswith("HURON_"):
            monkeypatch.delenv(name)


def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> Path:
    path = tmp_path / "huron.yaml"
    path.write_text(text)
    monkeypatch.setenv(CONFIG_FILE_VARIABLE, str(path))
    return path


def test_backend_switches_keep_legacy_profiles_and_allow_metadata_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support.volume import profile

    raw = profile(tmp_path)
    assert api_settings().active_raw_profiles == {}
    assert api_settings(raw_profiles={"solar": raw}).active_raw_profiles == {"solar": raw}
    config(tmp_path, monkeypatch, FILE + "filesystem_enabled: false\npolaris_enabled: true\n")
    disabled = api_settings(raw_profiles={"solar": raw})
    assert disabled.polaris_enabled and not disabled.active_raw_profiles
    assert not disabled.polaris_provisioning_enabled
    monkeypatch.setenv("HURON_POLARIS_PROVISIONING_ENABLED", "true")
    assert api_settings().polaris_provisioning_enabled
    monkeypatch.setenv("HURON_POLARIS_PROVISIONING_ENABLED", "sometimes")
    with pytest.raises(ValidationError, match="polaris_provisioning_enabled"):
        api_settings()
    monkeypatch.delenv("HURON_POLARIS_PROVISIONING_ENABLED")
    monkeypatch.setenv("HURON_FILESYSTEM_ENABLED", "true")
    monkeypatch.setenv("HURON_POLARIS_ENABLED", "false")
    enabled = api_settings(raw_profiles={"solar": raw})
    assert not enabled.polaris_enabled and enabled.active_raw_profiles == {"solar": raw}
    with pytest.raises(ValidationError, match="raw_profiles"):
        api_settings()
    with pytest.raises(ValidationError, match="polaris_enabled"):
        api_settings(polaris_enabled="sometimes", filesystem_enabled=False)


def test_authorization_revision_uses_an_exact_integer_from_the_environment_or_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert api_settings().authorization_revision == 1
    config(tmp_path, monkeypatch, FILE + "authorization_revision: 17\n")
    assert api_settings().authorization_revision == 17
    monkeypatch.setenv("HURON_AUTHORIZATION_REVISION", "9007199254740991")
    assert api_settings().authorization_revision == 9007199254740991


@pytest.mark.parametrize("revision", [True, -1, 0, 1.0, "1.5", 2**53])
def test_invalid_authorization_revisions_fail_startup(revision: object) -> None:
    with pytest.raises(ValidationError):
        api_settings(authorization_revision=revision)


def test_invalid_configurations_cannot_select_a_different_source_or_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support.volume import profile

    raw = profile(tmp_path)
    monkeypatch.delenv(raw.reader_secret_env, raising=False)
    with pytest.raises(ValueError, match="reader credential"):
        raw.reader_secret()
    with pytest.raises(ValidationError, match="valid profile name"):
        api_settings(raw_profiles={"Bad": raw})
    with pytest.raises(ValidationError, match="distinct volume"):
        api_settings(raw_profiles={"first": raw, "second": raw})
    with pytest.raises(ValidationError, match="groups_pointer requires"):
        api_settings(groups_pointer="/roles")
    with pytest.raises(ValidationError, match="platform_admin_group"):
        api_settings(
            authorization_mode="oidc_groups",
            groups_pointer="/roles",
            group_directory_url="",
            platform_admin_group="",
        )


def test_the_file_supplies_settings_and_declares_organizations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config(tmp_path, monkeypatch, FILE)
    settings = Settings()  # type: ignore[call-arg]
    assert settings.instance_id == uuid.UUID("0192b6a0-0000-7000-8000-0000000000ff")
    assert (settings.pool_size, settings.platform_admin_group) == (3, "file-admins")
    declarations = settings.declarations
    assert declarations.managed
    groups = OrganizationGroups(
        org_admin=("helio-org-admins",),
        catalog_admin=("helio-catalog-admins",),
        contributor=("helio-contributors",),
        reader=("helio-guests", "helio-readers"),
    )
    assert declarations.get("helio") == DeclaredOrganization("helio", "Heliophysics", "", groups)
    geo = declarations.get("geo")
    assert geo is not None and geo.name == "geo"
    assert geo.groups == OrganizationGroups(org_admin=("geo-org-admins",))


def test_an_organization_without_groups_declares_none(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HURON_ORGANIZATIONS", json.dumps([{"name": "bare", "groups": {}}]))
    declared = Settings().declarations.get("bare")  # type: ignore[call-arg]
    assert declared is not None and declared.groups == OrganizationGroups()


def test_the_removed_admin_groups_key_names_its_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    config(tmp_path, monkeypatch, "organizations:\n  - {name: helio, admin_groups: [a]}\n")
    with pytest.raises(ValidationError, match=r"admin_groups.*groups\.org_admin"):
        Settings()  # type: ignore[call-arg]


def test_environment_variables_win_over_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config(tmp_path, monkeypatch, FILE)
    monkeypatch.setenv("HURON_POOL_SIZE", "7")
    monkeypatch.setenv("HURON_DATABASE_URL", "postgresql://secret")
    monkeypatch.setenv("HURON_ORGANIZATIONS", json.dumps([{"name": "only"}]))
    settings = Settings()  # type: ignore[call-arg]
    assert (settings.pool_size, settings.database_url) == (7, "postgresql://secret")
    assert [d.name for d in settings.declarations] == ["only"]
    assert settings.issuer == "https://file.test"


def test_defaults_apply_below_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config(tmp_path, monkeypatch, FILE)
    settings = Settings()  # type: ignore[call-arg]
    assert (settings.store, settings.audience, settings.log_level) == ("postgres", "huron", "INFO")
    assert settings.log_format == "console"
    assert settings.datalake_name == create_app().title == "Datalake"


def test_log_format_uses_the_environment_before_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config(tmp_path, monkeypatch, FILE + "log_format: json\n")
    assert Settings().log_format == "json"  # type: ignore[call-arg]
    monkeypatch.setenv("HURON_LOG_FORMAT", "console")
    assert Settings().log_format == "console"  # type: ignore[call-arg]
    monkeypatch.setenv("HURON_LOG_FORMAT", "xml")
    with pytest.raises(ValidationError, match="log_format"):
        Settings()  # type: ignore[call-arg]


async def test_the_site_name_changes_only_the_display_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config(tmp_path, monkeypatch, FILE + "datalake_name: '  Research & Data  '\n")
    configured = Settings()  # type: ignore[call-arg]
    assert create_app(configured).openapi()["info"]["title"] == "Research & Data"
    monkeypatch.setenv("HURON_DATALAKE_NAME", "湖" * 80)
    async with service() as api:
        document = (await api.client.get("/openapi.json")).json()
        assert document["info"]["title"] == "湖" * 80
        assert api.runtime.settings.audience == "huron"


@pytest.mark.parametrize("name", ["", "   ", "\nLake", "La\x80ke", "</title>", "湖" * 81])
def test_display_name_rejects_invalid_text(name: str) -> None:
    with pytest.raises(ValidationError, match="datalake_name"):
        api_settings(datalake_name=name)


async def test_site_file_selects_the_verified_group_claim_for_both_oidc_clients(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config(
        tmp_path,
        monkeypatch,
        """\
authorization_mode: oidc_groups
company_client_ids: [huron-cli, huron-web]
groups_pointer: /https:~1~1example.org~1groups
""",
    )
    async with service(group_directory_url="") as api:
        for client in ("huron-web", "huron-cli", "unlisted"):
            token = api.issuer.sign(
                "dave",
                now=api.clock.now().timestamp(),
                aud=sorted({"huron-cli", client}),
                azp=client,
                groups=["ignored"],
                **{"https://example.org/groups": ["science"]},
            )
            answer = await api.client.post("/api/v1/auth/exchange", json={"company_token": token})
            if client == "unlisted":
                assert answer.status_code == 401
            else:
                assert answer.status_code == 200 and answer.json()["groups"] == ["science"]


def test_without_a_file_or_list_the_service_is_unmanaged(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    settings = Settings()  # type: ignore[call-arg]
    assert settings.organizations is None
    assert not settings.declarations.managed


def test_an_empty_list_is_managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    config(tmp_path, monkeypatch, "organizations: []\n")
    settings = Settings()  # type: ignore[call-arg]
    assert settings.declarations.managed
    assert list(settings.declarations) == []


def test_an_empty_file_sets_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    config(tmp_path, monkeypatch, "")
    assert not Settings().declarations.managed  # type: ignore[call-arg]


def test_an_unknown_top_level_key_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    config(tmp_path, monkeypatch, "organisations: []\n")
    with pytest.raises(ValueError, match="organisations"):
        Settings()  # type: ignore[call-arg]


def test_an_organizations_key_without_a_list_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    config(tmp_path, monkeypatch, "organizations:\n#  - {name: helio, root: /data1/huron}\n")
    with pytest.raises(ValueError, match="organizations has no list"):
        Settings()  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "text",
    [
        "organizations: [{name: helio}]\norganizations: [{name: geo}]\n",
        "organizations:\n  - {name: helio, root: /data1/huron, root: /data2/huron}\n",
    ],
)
def test_a_key_given_twice_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    config(tmp_path, monkeypatch, text)
    with pytest.raises(ValueError, match="twice"):
        Settings()  # type: ignore[call-arg]


def test_a_missing_file_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CONFIG_FILE_VARIABLE, str(tmp_path / "absent.yaml"))
    with pytest.raises(ValueError, match="not a file"):
        Settings()  # type: ignore[call-arg]


def test_a_file_that_is_not_a_mapping_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config(tmp_path, monkeypatch, "- just\n- a list\n")
    with pytest.raises(ValueError, match="mapping"):
        Settings()  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("organizations", "message"),
    [
        ([{"name": "helio"}, {"name": "helio"}], "declares organization .helio. twice"),
        ([{"name": "Bad Name"}], "naming rule"),
        ([{"name": "helio", "groups": {"org_admin": [" x"]}}], "groups.org_admin.*white space"),
        ([{"name": "helio", "groups": {"reader": [""]}}], "groups.reader.*white space"),
        ([{"name": "helio", "groups": {"readers": ["x"]}}], "unknown roles: readers"),
        ([{"name": "helio", "groups": {"platform_admin": ["x"]}}], "unknown roles"),
        ([{"name": "helio", "groups": ["x"]}], "groups"),
        ([{"name": "helio", "groups": {"reader": "x"}}], "groups.reader"),
        ([{"name": "helio", "rooot": "/data1"}], "rooot"),
    ],
)
def test_invalid_organizations_fail(
    monkeypatch: pytest.MonkeyPatch, organizations: list[dict[str, object]], message: str
) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HURON_ORGANIZATIONS", json.dumps(organizations))
    with pytest.raises(ValidationError, match=message):
        Settings()  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("given", "kept"),
    [("debug", "DEBUG"), ("Info", "INFO"), ("WARNING", "WARNING"), ("error", "ERROR")],
)
def test_the_log_level_is_read_in_any_case(
    monkeypatch: pytest.MonkeyPatch, given: str, kept: str
) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HURON_LOG_LEVEL", given)
    assert Settings().log_level == kept  # type: ignore[call-arg]


def test_the_file_sets_the_log_level(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config(tmp_path, monkeypatch, FILE + "log_level: critical\n")
    assert Settings().log_level == "CRITICAL"  # type: ignore[call-arg]


@pytest.mark.parametrize("level", ["verbose", "WARN", "", "info "])
def test_an_unknown_log_level_fails(monkeypatch: pytest.MonkeyPatch, level: str) -> None:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HURON_LOG_LEVEL", level)
    with pytest.raises(ValidationError, match="log_level"):
        Settings()  # type: ignore[call-arg]
