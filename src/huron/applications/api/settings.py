"""Service configuration: ``HURON_*`` environment variables over an optional YAML file.

``HURON_CONFIG_FILE`` names a YAML file whose top-level keys are the :class:`Settings` field
names. An environment variable wins over the file, and the file over the defaults. The file is
strict: a missing file, a top-level value that is not a mapping, an unknown key (a typo such as
``organisations``), a key given twice, an ``organizations`` key without a list or an invalid
organization fails startup.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

from huron.applications.api.caching import CacheSettings
from huron.applications.api.readers import ReaderSettings
from huron.applications.api.search import SearchSettings
from huron.applications.storage.volume import Volume
from huron.core.lake.organizations.declarations import Declarations, DeclaredOrganization
from huron.core.lake.organizations.models import OrganizationGroups
from huron.core.lake.storage.models import Profile
from huron.pkg.canonical import document_sha256
from huron.pkg.errors import HuronError

if TYPE_CHECKING:
    from importlib.abc import Traversable

__all__ = [
    "CONFIG_FILE_VARIABLE",
    "DEFAULT_DATALAKE_NAME",
    "LogLevel",
    "OrganizationEntry",
    "RoleGroupsEntry",
    "Settings",
    "StrictYamlSource",
]

CONFIG_FILE_VARIABLE = "HURON_CONFIG_FILE"
DEFAULT_DATALAKE_NAME = "Datalake"

#: The level names ``log_level`` accepts, in any case; the value is kept upper-case.
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class RoleGroupsEntry(BaseModel):
    """An organization's LDAP groups per organization-scope role; every role is optional.

    ``org_admin`` administers the organization. ``catalog_admin``, ``contributor`` and ``reader``
    hold their role in every catalog of the organization, existing and future.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    org_admin: list[str] = []
    catalog_admin: list[str] = []
    contributor: list[str] = []
    reader: list[str] = []

    @model_validator(mode="before")
    @classmethod
    def _known_roles(cls, data: Any) -> Any:
        if isinstance(data, dict):
            unknown = sorted(str(key) for key in data if key not in cls.model_fields)
            if unknown:
                raise ValueError(
                    f"groups has unknown roles: {', '.join(unknown)};"
                    f" the roles are {', '.join(cls.model_fields)}"
                )
        return data

    def declared(self) -> OrganizationGroups:
        """The lake's value: groups de-duplicated and sorted per role."""
        return OrganizationGroups(
            org_admin=tuple(self.org_admin),
            catalog_admin=tuple(self.catalog_admin),
            contributor=tuple(self.contributor),
            reader=tuple(self.reader),
        )


class OrganizationEntry(BaseModel):
    """One declared organization in the configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    display_name: str = ""
    description: str = ""
    groups: RoleGroupsEntry = RoleGroupsEntry()
    # Accept storage settings from older deployments during upgrade. Huron ignores them.
    root: str | None = None
    export: str = ""

    @model_validator(mode="before")
    @classmethod
    def _no_admin_groups(cls, data: Any) -> Any:
        if isinstance(data, dict) and "admin_groups" in data:
            raise ValueError(
                "admin_groups is no longer read; declare the Org Admin groups as"
                " groups.org_admin (groups: {org_admin: [...]})"
            )
        return data

    def declared(self) -> DeclaredOrganization:
        """The lake's value for this entry; raises a ``HuronError`` when it breaks a rule."""
        return DeclaredOrganization(
            name=self.name,
            display_name=self.display_name,
            description=self.description,
            groups=self.groups.declared(),
        )


class RawProfile(BaseModel):
    """An operator-approved export. The reader secret is resolved only in its service and API."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    filesystem: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,100}$")
    source: str = Field(pattern=r"^[^\s]+:/[^\s]*$")
    mount: str = Field(pattern=r"^/[^\s]+$")
    owner_uid: int = Field(gt=0, lt=2**31)
    reader_uid: int = Field(gt=0, lt=2**31)
    writer_gid: int = Field(gt=0, lt=2**31)
    writer_group: str = Field(min_length=1, max_length=255)
    reader_url: str = Field(pattern=r"^https://[A-Za-z0-9.-]+(:[0-9]+)?$")
    reader_secret_env: str = Field(pattern=r"^HURON_READER_[A-Z0-9_]+$")

    @model_validator(mode="after")
    def _check(self) -> RawProfile:
        if (
            self.owner_uid == self.reader_uid
            or ".." in Path(self.mount).parts
            or self.mount != str(Path(self.mount))
        ):
            raise ValueError("use distinct service identities and a canonical mount")
        return self

    def volume(self) -> Volume:
        """Map the operator settings to the expected filesystem."""
        return Volume(
            self.filesystem,
            self.source,
            self.mount,
            self.owner_uid,
            self.reader_uid,
            self.writer_gid,
            self.writer_group,
        )

    def identity(self, name: str) -> Profile:
        """Build the non-secret binding for the lake."""
        return Profile(name, self.volume().signature, self.writer_group)

    def reader_secret(self) -> str:
        """Read the separate credential for this private reader."""
        secret = os.environ.get(self.reader_secret_env, "")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{32,256}", secret):
            raise ValueError("missing or invalid private reader credential")
        return secret


class Settings(BaseSettings):
    """Everything the service reads from its environment and its configuration file.

    ``organizations`` present (even an empty list) puts the service in managed mode: the
    configuration declares the organizations. ``HURON_ORGANIZATIONS`` (a JSON list) replaces
    the file's list. ``log_level`` is a standard level name in any case; another value fails
    startup.
    """

    model_config = SettingsConfigDict(env_prefix="HURON_", extra="ignore")

    raw_profiles: dict[str, RawProfile] = {}
    filesystem_enabled: bool | None = None
    polaris_enabled: bool = False
    polaris_provisioning_enabled: bool = False
    polaris_readers: tuple[ReaderSettings, ...] = ()
    database_url: str = ""
    store: Literal["postgres", "memory"] = "postgres"
    instance_id: uuid.UUID
    datalake_name: str = Field(DEFAULT_DATALAKE_NAME, max_length=80)
    issuer: str
    audience: str = "huron"
    token_ttl_seconds: int = 8 * 3600
    key_overlap_hours: int = 24
    key_cache_seconds: int = 60
    company_issuer: str
    company_audience: str
    company_client_ids: tuple[str, ...] = ()
    group_directory_url: str = ""
    authorization_mode: Literal["directory", "internal", "oidc_groups"] = "directory"
    authorization_revision: int = Field(1, ge=1, le=9007199254740991)
    groups_pointer: str | None = None
    platform_admin_group: str = ""
    platform_admin_user_id: uuid.UUID | None = None
    pool_size: int = Field(10, ge=1)
    pool_min_size: int = Field(1, ge=1)
    pool_acquire_timeout_seconds: float = Field(8.0, gt=0, allow_inf_nan=False)
    statement_cache_size: int = Field(100, ge=0)
    search: SearchSettings = SearchSettings()
    cache: CacheSettings = CacheSettings()
    cache_url: SecretStr = SecretStr("")
    metrics_token: SecretStr = SecretStr("")

    log_level: LogLevel = "INFO"
    log_format: Literal["console", "json"] = "console"
    telemetry_enabled: bool = False
    organizations: list[OrganizationEntry] | None = None

    _declarations: Declarations = PrivateAttr(default_factory=Declarations)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Arguments, then ``HURON_*`` variables, then the ``HURON_CONFIG_FILE`` file."""
        sources: list[PydanticBaseSettingsSource] = [init_settings, env_settings]
        path = os.environ.get(CONFIG_FILE_VARIABLE, "")
        if path:
            sources.append(StrictYamlSource(settings_cls, Path(path)))
        return tuple(sources)

    @field_validator("authorization_revision", mode="before")
    @classmethod
    def _revision(cls, value: object) -> int:
        if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
            return int(value)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("use a positive integer for authorization_revision")
        return value

    @field_validator("datalake_name")
    @classmethod
    def _display_name(cls, value: str) -> str:
        # FastAPI puts the title directly in the Swagger UI and ReDoc HTML.
        if not value.strip() or re.search(r"[<>\x00-\x1f\x7f-\x9f]", value):
            raise ValueError("use a nonblank name without angle brackets or control characters")
        return value.strip()

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_case_level(cls, value: Any) -> Any:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _pool_limits(self) -> Settings:
        if self.pool_min_size > self.pool_size:
            raise ValueError("pool_min_size must not exceed pool_size")
        return self

    @field_validator("polaris_readers")
    @classmethod
    def _readers(cls, readers: tuple[ReaderSettings, ...]) -> tuple[ReaderSettings, ...]:
        for key in ("catalog_id", "client_id", "client_secret_env"):
            if len({getattr(reader, key) for reader in readers}) != len(readers):
                raise ValueError("select a separate Polaris principal for each catalog")
        roles = [
            (r.endpoint.rstrip("/").lower(), r.realm, role) for r in readers for role in r.roles
        ]
        if len(set(roles)) != len(roles):
            raise ValueError("select a separate Polaris principal role for each catalog")
        return readers

    @model_validator(mode="after")
    def _filesystem(self) -> Settings:
        if self.filesystem_enabled and not self.raw_profiles:
            raise ValueError("set raw_profiles when you enable the filesystem")
        return self

    @model_validator(mode="after")
    def _declare(self) -> Settings:
        if any(not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", key) for key in self.raw_profiles):
            raise ValueError("choose a valid profile name")
        for attr in ("source", "filesystem", "reader_url", "reader_secret_env"):
            if len({getattr(p, attr) for p in self.raw_profiles.values()}) != len(
                self.raw_profiles
            ):
                raise ValueError("use a distinct volume, export and reader for each profile")
        entries = self.organizations
        try:
            declared = None if entries is None else [entry.declared() for entry in entries]
            self._declarations = Declarations.of(declared)
        except HuronError as error:
            raise ValueError(error.message) from error
        return self

    @model_validator(mode="after")
    def _identity_source(self) -> Settings:
        if self.authorization_mode == "oidc_groups":
            self._validate_group_source()
        elif self.groups_pointer is not None:
            raise ValueError("groups_pointer requires oidc_groups")
        if self.authorization_mode == "internal" and (
            self.platform_admin_group or not self.platform_admin_user_id
        ):
            raise ValueError("set only platform_admin_user_id for internal grants")
        if self.authorization_mode != "directory" and self.group_directory_url:
            raise ValueError("remove group_directory_url when selecting a new authorization mode")
        return self

    def _validate_group_source(self) -> None:
        pointer = self.groups_pointer
        if not pointer or not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
            raise ValueError("set groups_pointer to a JSON Pointer")
        if not self.platform_admin_group.strip() or self.platform_admin_user_id:
            raise ValueError("set only platform_admin_group for group grants")

    @property
    def active_raw_profiles(self) -> dict[str, RawProfile]:
        """Return legacy Raw profiles unless the operator disabled the filesystem."""
        return {} if self.filesystem_enabled is False else self.raw_profiles

    @property
    def policy(self) -> str | None:
        """Bind tokens to one issuer, claim and authorization mode."""
        if self.authorization_mode == "directory":
            return None
        return document_sha256(
            [
                self.authorization_mode,
                self.company_issuer,
                self.company_audience,
                list(self.company_client_ids),
                self.groups_pointer,
            ]
        )

    @property
    def declarations(self) -> Declarations:
        """The declared organizations; unmanaged when ``organizations`` is absent."""
        return self._declarations

    @property
    def token_ttl(self) -> timedelta:
        """How long a Huron token is valid."""
        return timedelta(seconds=self.token_ttl_seconds)

    @property
    def key_overlap(self) -> timedelta:
        """How long a retired signing key still verifies tokens."""
        return timedelta(hours=self.key_overlap_hours)


class StrictYamlSource(YamlConfigSettingsSource):
    """A YAML settings source that refuses a missing file, a non-mapping and unknown keys.

    It also refuses a key given twice (YAML would keep the last one) and an ``organizations``
    key without a value (every entry commented out): ``[]`` is an empty managed list, and
    unmanaged mode is the key removed.
    """

    def __init__(self, settings_cls: type[BaseSettings], path: Path) -> None:
        if not path.is_file():
            raise ValueError(f"{CONFIG_FILE_VARIABLE} names {str(path)!r}, which is not a file")
        self._known = frozenset(settings_cls.model_fields)
        super().__init__(settings_cls, yaml_file=path)

    def _read_file(self, file_path: Path | Traversable) -> dict[str, Any]:
        with file_path.open(encoding="utf-8") as stream:
            try:
                loaded = yaml.load(stream, Loader=_UniqueKeyLoader)  # a SafeLoader subclass
            except yaml.constructor.ConstructorError as error:
                raise ValueError(f"{file_path}: {error}") from error
        if loaded is None:
            return {}
        if not isinstance(loaded, dict):
            raise ValueError(f"{file_path} must hold a mapping of setting names")
        unknown = sorted(str(key) for key in loaded if key not in self._known)
        if unknown:
            raise ValueError(f"{file_path} has unknown settings: {', '.join(unknown)}")
        if "organizations" in loaded and loaded["organizations"] is None:
            raise ValueError(
                f"{file_path}: organizations has no list; write [] to declare none,"
                " or remove the key for unmanaged organizations"
            )
        return loaded


class _UniqueKeyLoader(yaml.SafeLoader):
    """A safe loader that refuses a mapping key given twice, at any depth."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found the key {key!r} twice",
                    key_node.start_mark,
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)
