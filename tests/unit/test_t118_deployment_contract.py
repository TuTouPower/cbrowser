"""t118 AC-007: t113 runtime tuning deployment and consumption contract.

The five variables must be present in the Supervisor compose environment,
documented in .env.example, recorded by a release, and consumed by both
the API automation wake wait and the Supervisor demand retention with one
shared wake-timeout default (45 seconds).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import cbrowser.supervisor.core as core_mod
from cbrowser.api.v1.automation_router import wake_wait_budget_seconds
from cbrowser.shared import runtime_tuning as tuning
from cbrowser.supervisor.core import SupervisorCore
from cbrowser.supervisor.path_validator import PathValidator
from cbrowser.supervisor.port_allocator import PortAllocator

ROOT = Path(__file__).resolve().parents[2]

TUNING_ENV = (
    tuning.STREAM_ON_DEMAND_ENV,
    tuning.IDLE_SLEEP_ENV,
    tuning.IDLE_SLEEP_THRESHOLD_ENV,
    tuning.STREAM_IDLE_GRACE_ENV,
    tuning.WAKE_TIMEOUT_ENV,
)


def _compose_text() -> str:
    return (ROOT / "compose.yaml").read_text(encoding="utf-8")


def _service_block(text: str, service: str, next_service: str) -> str:
    start = text.index(f"\n  {service}:")
    end = text.index(f"\n  {next_service}:", start)
    return text[start:end]


def _core(tmp_path: Path) -> SupervisorCore:
    return SupervisorCore(
        SimpleNamespace(validator=PathValidator(tmp_path)),
        PortAllocator(30000, 30010),
        None,
        None,
    )


@pytest.fixture
def clean_tuning_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in TUNING_ENV:
        monkeypatch.delenv(name, raising=False)


def test_compose_documents_supervisor_tuning_and_api_wake_timeout() -> None:
    text = _compose_text()
    supervisor = _service_block(text, "supervisor", "caddy")
    api = _service_block(text, "api", "gateway")

    expected = {
        tuning.STREAM_ON_DEMAND_ENV: "1",
        tuning.IDLE_SLEEP_ENV: "1",
        tuning.IDLE_SLEEP_THRESHOLD_ENV: "900",
        tuning.STREAM_IDLE_GRACE_ENV: "30",
        tuning.WAKE_TIMEOUT_ENV: "45",
    }
    for name, default in expected.items():
        assert f"{name}: ${{{name}:-{default}}}" in supervisor, name
    assert "CBROWSER_WAKE_TIMEOUT_SEC: ${CBROWSER_WAKE_TIMEOUT_SEC:-45}" in api


def test_env_example_documents_names_units_and_defaults() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    expected = {
        tuning.STREAM_ON_DEMAND_ENV: "1",
        tuning.IDLE_SLEEP_ENV: "1",
        tuning.IDLE_SLEEP_THRESHOLD_ENV: "900",
        tuning.STREAM_IDLE_GRACE_ENV: "30",
        tuning.WAKE_TIMEOUT_ENV: "45",
    }
    for name, default in expected.items():
        assert f"{name}={default}" in text, name
    assert "seconds" in text
    assert "API automation" in text


def test_release_env_fixes_values_and_rollback_adopts_target_release() -> None:
    text = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
    for name, default in (
        (tuning.STREAM_ON_DEMAND_ENV, "1"),
        (tuning.IDLE_SLEEP_ENV, "1"),
        (tuning.IDLE_SLEEP_THRESHOLD_ENV, "900"),
        (tuning.STREAM_IDLE_GRACE_ENV, "30"),
        (tuning.WAKE_TIMEOUT_ENV, "45"),
    ):
        assert f"{name}=${{{name}:-{default}}}" in text, name
    start = text.index("load_release_identity() {")
    end = text.index("\n}\n", start)
    load_identity = text[start:end]
    for name in TUNING_ENV:
        assert f"{name}=*" in load_identity, name


def test_unset_tuning_uses_documented_defaults(
    tmp_path: Path, clean_tuning_env: None
) -> None:
    core = _core(tmp_path)

    assert core.stream_on_demand is True
    assert core.idle_sleep_enabled is True
    assert core.idle_sleep_threshold_seconds == 900.0
    assert core.stream_idle_grace_seconds == 30.0
    assert wake_wait_budget_seconds() == 45.0


def test_explicit_switches_can_disable_media_tuning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(tuning.STREAM_ON_DEMAND_ENV, "0")
    monkeypatch.setenv(tuning.IDLE_SLEEP_ENV, "false")
    core = _core(tmp_path)

    assert core.stream_on_demand is False
    assert core.idle_sleep_enabled is False


@pytest.mark.asyncio
async def test_supervisor_demand_retention_consumes_default_wake_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clean_tuning_env: None
) -> None:
    core = _core(tmp_path)
    core._state_entry = AsyncMock(return_value=None)  # type: ignore[method-assign]
    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])

    await core.handle_consumer_demand("p1", automation=True)

    assert core._automation_demand_until["p1"] == 160.0  # 45s wake + 15s retention


@pytest.mark.asyncio
async def test_non_default_values_are_consumed_by_supervisor_and_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(tuning.STREAM_ON_DEMAND_ENV, "1")
    monkeypatch.setenv(tuning.IDLE_SLEEP_ENV, "1")
    monkeypatch.setenv(tuning.IDLE_SLEEP_THRESHOLD_ENV, "1234")
    monkeypatch.setenv(tuning.STREAM_IDLE_GRACE_ENV, "7.5")
    monkeypatch.setenv(tuning.WAKE_TIMEOUT_ENV, "12.5")
    core = _core(tmp_path)
    core._state_entry = AsyncMock(return_value=None)  # type: ignore[method-assign]
    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])

    assert core.idle_sleep_threshold_seconds == 1234.0
    assert core.stream_idle_grace_seconds == 7.5
    assert wake_wait_budget_seconds() == 12.5
    await core.handle_consumer_demand("p1", automation=True)
    assert core._automation_demand_until["p1"] == 127.5  # 12.5s wake + 15s retention
