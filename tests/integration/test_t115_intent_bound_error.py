"""t115: intent-bound error persistence against a real migrated database."""
from __future__ import annotations

from pathlib import Path

import pytest
from cbrowser.adapters.database.migrations import run_database_migrations
from cbrowser.adapters.database.repository import ProfileRepository
from cbrowser.adapters.database.session import create_engine_and_maker
from cbrowser.api.runtime_coordinator import RuntimeCoordinator
from cbrowser.domain.models import ProfileConfig
from cbrowser.services.profile_service import ProfileService
from pydantic import SecretStr


@pytest.fixture
async def service(tmp_path: Path):
    db_path = tmp_path / "t115.db"
    run_database_migrations(db_path)
    engine, maker = create_engine_and_maker(db_path)
    yield ProfileService(ProfileRepository(maker))
    await engine.dispose()


def _coord(svc: ProfileService) -> RuntimeCoordinator:
    return RuntimeCoordinator(
        supervisor_url="http://127.0.0.1:9",
        supervisor_token=SecretStr("A" * 32),
        profile_service=svc,
    )


async def _prepare(svc: ProfileService, name: str = "p1"):
    p = await svc.create_profile(ProfileConfig(name=name))
    await svc.set_desired_state(p.id, "running")
    await svc.bind_runtime_instance(p.id, "inst-1")
    return p


async def test_error_observation_writes_intent_bound_error(service) -> None:
    p = await _prepare(service)
    await service.report_observed_state(p.id, "inst-1", "error", reason="crash")
    rt = await service.get_runtime(p.id)
    assert rt.last_error == "Runtime start failed"
    assert rt.last_error_intent_generation == rt.intent_generation
    assert rt.last_error_config_version == rt.config_version
    assert _coord(service).get_last_error(p.id, runtime=rt) == rt.last_error


async def test_new_intent_invalidates_error(service) -> None:
    p = await _prepare(service)
    await service.report_observed_state(p.id, "inst-1", "error", reason="crash")
    old_rt = await service.get_runtime(p.id)
    old_error = old_rt.last_error
    await service.set_desired_state(p.id, "stopped")
    rt = await service.get_runtime(p.id)
    assert rt.intent_generation > old_rt.intent_generation
    assert rt.last_error == old_error  # 历史保留；无清除路径，读取即失效
    assert _coord(service).get_last_error(p.id, runtime=rt) is None


async def test_target_version_running_settles_error(service) -> None:
    p = await _prepare(service)
    await service.report_observed_state(p.id, "inst-1", "error", reason="crash")
    await service.bind_runtime_instance(p.id, "inst-2")
    await service.report_observed_state(p.id, "inst-2", "running")
    rt = await service.get_runtime(p.id)
    assert _coord(service).get_last_error(p.id, runtime=rt) is None


async def test_retry_required_only_when_budget_exhausted(service) -> None:
    p = await _prepare(service)
    await service.report_observed_state(p.id, "inst-1", "error", reason="crash")
    rt = await service.get_runtime(p.id)
    assert rt.last_error == "Runtime start failed"
    assert "retry required" not in rt.last_error

    await service.bind_runtime_instance(p.id, "inst-2")
    await service.report_observed_state(p.id, "inst-2", "error", reason="crash")
    rt = await service.get_runtime(p.id)
    assert rt.failure_count == 2
    assert rt.last_error == "Runtime start failed"

    for n in (3, 4):
        instance_id = f"inst-{n}"
        await service.bind_runtime_instance(p.id, instance_id)
        await service.report_observed_state(p.id, instance_id, "error", reason="crash")
    rt = await service.get_runtime(p.id)
    assert rt.failure_count == 4
    assert rt.restart_blocked is True
    assert "retry required" in rt.last_error


async def test_retry_limit_never_traps_error_permanently(service) -> None:
    p = await _prepare(service)
    await service.report_observed_state(p.id, "inst-1", "error", reason="crash")
    coord = _coord(service)
    for _ in range(6):
        await coord.reconcile_profile_now(p.id)
    rt = await service.get_runtime(p.id)
    assert coord.get_last_error(p.id, runtime=rt) == rt.last_error
    await service.set_desired_state(p.id, "stopped")
    rt = await service.get_runtime(p.id)
    assert coord.get_last_error(p.id, runtime=rt) is None


async def test_repeat_running_intent_invalidates_error_by_generation(service) -> None:
    p = await _prepare(service)
    await service.report_observed_state(p.id, "inst-1", "error", reason="crash")
    rt = await service.get_runtime(p.id)
    generation = rt.intent_generation
    coord = _coord(service)
    assert coord.get_last_error(p.id, runtime=rt) is not None

    await service.set_desired_state(p.id, "running")
    rt = await service.get_runtime(p.id)
    assert rt.intent_generation > generation
    assert coord.get_last_error(p.id, runtime=rt) is None


async def test_late_error_after_stop_does_not_reappear(service) -> None:
    p = await _prepare(service)
    await service.report_observed_state(p.id, "inst-1", "starting")
    rt = await service.get_runtime(p.id)
    await service.set_desired_state(
        p.id,
        "stopped",
        source="idle_sleep",
        expected_intent_generation=rt.intent_generation,
    )
    await service.report_observed_state(p.id, "inst-1", "error", reason="late")
    rt = await service.get_runtime(p.id)
    assert rt.last_error is None
    assert _coord(service).get_last_error(p.id, runtime=rt) is None


async def test_explicit_retry_after_block_clears_error(service) -> None:
    p = await _prepare(service)
    for n in (1, 2, 3, 4):
        instance_id = "inst-1" if n == 1 else f"inst-{n}"
        if n > 1:
            await service.bind_runtime_instance(p.id, instance_id)
        await service.report_observed_state(p.id, instance_id, "error", reason="crash")
    rt = await service.get_runtime(p.id)
    assert rt.restart_blocked is True
    assert "retry required" in rt.last_error
    coord = _coord(service)
    assert coord.get_last_error(p.id, runtime=rt) == rt.last_error

    await service.set_desired_state(p.id, "running")
    rt = await service.get_runtime(p.id)
    assert rt.restart_blocked is False
    assert coord.get_last_error(p.id, runtime=rt) is None


async def test_error_survives_new_coordinator_instance(service) -> None:
    p = await _prepare(service)
    await service.report_observed_state(p.id, "inst-1", "error", reason="crash")
    first = _coord(service)
    second = _coord(service)
    rt = await service.get_runtime(p.id)
    assert first.get_last_error(p.id, runtime=rt) == rt.last_error
    assert second.get_last_error(p.id, runtime=rt) == rt.last_error


async def test_runtime_alerts_excludes_stopped_profile(service) -> None:
    p = await _prepare(service)
    await service.report_observed_state(p.id, "inst-1", "error", reason="crash")
    coord = _coord(service)
    assert len(await service.list_coordinator_errors(coord)) == 1
    await service.set_desired_state(p.id, "stopped")
    assert await service.list_coordinator_errors(coord) == []
