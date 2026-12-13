"""A private registry for one process. Callers supply only fixed operation names."""

from __future__ import annotations

from collections import OrderedDict
from time import monotonic

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

__all__ = ["Metrics"]

_BUCKETS = (0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)


class Metrics:
    """Collect process-local Prometheus metrics without request or account identifiers."""

    def __init__(self) -> None:
        self._registry = CollectorRegistry()
        self._active: OrderedDict[int, float] = OrderedDict()
        self._responses = Counter(
            "huron_http_requests",
            "HTTP responses by operation and status",
            ["operation", "status"],
            registry=self._registry,
        )
        self._counts: dict[str, Counter] = {}
        self._times: dict[str, Histogram] = {}
        self._values: dict[str, Gauge] = {}

    def active(self, principal: str) -> None:
        """Count recent principals per process. Never retain their names or use them as labels."""
        key = hash(principal)
        self._active[key] = monotonic()
        self._active.move_to_end(key)
        if len(self._active) > 100_000:
            self._active.popitem(last=False)

    def response(self, operation: str, status: int) -> None:
        """Count HTTP responses by operation and status class."""
        self._responses.labels(operation, f"{status // 100}xx").inc()

    def count(self, name: str, amount: int = 1, operation: str = "") -> None:
        """Count events for a fixed operation."""
        if name not in self._counts:
            self._counts[name] = Counter(
                f"huron_{name}", name, ["operation"], registry=self._registry
            )
        self._counts[name].labels(operation).inc(amount)

    def observe(self, name: str, seconds: float, operation: str = "") -> None:
        """Record the distribution of elapsed time."""
        if name not in self._times:
            self._times[name] = Histogram(
                f"huron_{name}", name, ["operation"], registry=self._registry, buckets=_BUCKETS
            )
        self._times[name].labels(operation).observe(seconds)

    def gauge(self, name: str, value: float) -> None:
        """Set a current value such as queue depth."""
        if name not in self._values:
            self._values[name] = Gauge(f"huron_{name}", name, registry=self._registry)
        self._values[name].set(value)

    def render(self) -> bytes:
        """Return a Prometheus text snapshot."""
        cutoff = monotonic() - 300
        while self._active and next(iter(self._active.values())) <= cutoff:
            self._active.popitem(last=False)
        self.gauge("active_users", len(self._active))
        return generate_latest(self._registry)
