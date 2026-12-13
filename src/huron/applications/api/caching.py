"""Construct the optional API cache independently of web session storage."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from huron.pkg.cache import Backend, Cache, LocalCache
from huron.pkg.metrics import Metrics
from huron.pkg.valkey import ValkeyCache


class CacheSettings(BaseModel):
    """Bounds for one process. Keep the Valkey URL in a separate secret."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: Literal["disabled", "local", "valkey"] = "disabled"
    ttl_seconds: int = Field(300, ge=1, le=86400)
    max_bytes: int = Field(262144, ge=1, le=4194304)
    entries: int = Field(512, ge=1)
    pool_size: int = Field(4, ge=1)
    timeout_seconds: float = Field(0.05, gt=0, le=5)

    def build(self, namespace: str, url: SecretStr, metrics: Metrics) -> Cache:
        """Create a lazy cache with isolated keys for this service."""
        backend: Backend | None = None
        if self.provider == "local":
            backend = LocalCache(self.entries)
        if self.provider == "valkey":
            backend = ValkeyCache(
                url.get_secret_value(), self.pool_size, self.timeout_seconds, self.max_bytes
            )
        return Cache(
            backend,
            namespace=namespace,
            ttl=self.ttl_seconds,
            max_bytes=self.max_bytes,
            metrics=metrics,
        )
