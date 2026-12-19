"""Protect application servers and existing reports during hybrid measurements."""

import pathlib

import pytest
from scripts.performance.hybrid import main, valkey_url


def test_hybrid_runner_requires_a_dedicated_loopback_primary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in ("HURON_CACHE_URL", "HURON_WEB_SESSION_URL", "HURON_TEST_WEB_VALKEY_URL"):
        monkeypatch.delenv(key, raising=False)
    for invalid in (
        "",
        "redis://127.0.0.1",
        "redis://127.0.0.1:0",
        "redis://cache.example:6666",
        "http://127.0.0.1:6666",
        "redis://127.0.0.1:6666/1",
        "redis://127.0.0.1:6666?db=1",
    ):
        monkeypatch.setenv("HURON_PERF_VALKEY_URL", invalid)
        with pytest.raises(ValueError, match="HURON_PERF_VALKEY_URL"):
            valkey_url()
    isolated = "redis://:temporary@127.0.0.1:6666"
    monkeypatch.setenv("HURON_PERF_VALKEY_URL", isolated)
    assert valkey_url() == isolated
    for key in ("HURON_CACHE_URL", "HURON_WEB_SESSION_URL", "HURON_TEST_WEB_VALKEY_URL"):
        monkeypatch.setenv(key, "redis://localhost:6666")
        with pytest.raises(ValueError, match="separate"):
            valkey_url()
        monkeypatch.delenv(key)


def test_hybrid_runner_rejects_invalid_runs_before_connecting(tmp_path: pathlib.Path) -> None:
    existing = tmp_path / "report.json"
    existing.write_text("saved")
    for args in (
        ["--output", str(existing)],
        ["--output", str(tmp_path / "new"), "--samples", "0"],
        ["--output", str(tmp_path / "new"), "--size", "9999"],
    ):
        with pytest.raises(SystemExit) as exc:
            main(args)
        assert exc.value.code == 2
    assert existing.read_text() == "saved"
