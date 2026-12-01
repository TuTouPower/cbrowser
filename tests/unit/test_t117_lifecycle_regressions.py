"""t117 regression coverage for budget and zero-viewer media repair."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import cbrowser.supervisor.core as core_mod

from cbrowser.supervisor.core import ActiveSession, SupervisorCore
from cbrowser.supervisor.path_validator import PathValidator
from cbrowser.supervisor.port_allocator import PortAllocator


def _core(tmp_path: Path, adapter) -> SupervisorCore:
    return SupervisorCore(
        adapter,
        PortAllocator(30000, 30010),
        None,
        AsyncMock(),
        gateway_control=SimpleNamespace(),
        gateway_container_id="gw-1",
        gateway_url="ws://gw:8443",
        stream_on_demand=True,
    )


@pytest.mark.asyncio
async def test_t117_ensure_stream_honors_replacement_budget(tmp_path: Path):
    validator = PathValidator(tmp_path)
    core = _core(tmp_path, SimpleNamespace(validator=validator))
    session = ActiveSession(
        "p1",
        "inst1",
        1,
        30005,
        "browser",
        None,
        desired_state="running",
        observed_state="running",
    )
    core._sessions["p1"] = session
    core._repair_media_topology_if_needed = AsyncMock(return_value=True)
    attempts: list[bool] = []

    async def _failed_start(_profile_id, _session, *, rebuild_network):
        attempts.append(rebuild_network)
        core._record_stream_replacement("p1", "inst1")
        return False

    core._replace_stream_only = _failed_start  # type: ignore[method-assign]
    core.update_consumer_interest("p1", handshaking=True)

    results = [await core.ensure_stream_for_consumer("p1") for _ in range(6)]

    assert results == [False] * 6
    assert len(attempts) == 3
    assert core.get_consumer_interest("p1").handshaking is True


@pytest.mark.asyncio
async def test_t117_zero_viewer_repairs_media_without_stream(tmp_path: Path):
    rebuild_calls: list[str] = []
    attach_calls: list[str] = []

    def _inspect(_profile_id: str):
        return {"exists": False, "conforms": False}

    def _rebuild(profile_id: str):
        rebuild_calls.append(profile_id)

    def _attach(profile_id: str, gateway_id: str, gateway_port: int = 0):
        attach_calls.append(gateway_id)
        return {"gateway_ip": "10.0.0.2", "gateway_url": "ws://10.0.0.2:8443"}

    adapter = SimpleNamespace(
        validator=PathValidator(tmp_path),
        inspect_media_network=_inspect,
        rebuild_media_network=_rebuild,
        attach_profile_infrastructure=_attach,
    )
    core = _core(tmp_path, adapter)
    session = ActiveSession(
        "p1",
        "inst1",
        1,
        30005,
        "browser",
        None,
        desired_state="running",
        observed_state="running",
    )

    assert await core._repair_media_topology_if_needed("p1", session) is True
    assert rebuild_calls == ["p1"]
    assert attach_calls == ["gw-1"]
    assert session.stream_container_id is None


def test_t117_replacement_budget_expires_after_window(tmp_path: Path, monkeypatch):
    core = _core(tmp_path, SimpleNamespace(validator=PathValidator(tmp_path)))
    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])
    for _ in range(3):
        core._record_stream_replacement("p1", "inst1")

    assert core._stream_replacement_allowed("p1", "inst1") is False
    clock[0] += core._STREAM_REPLACE_WINDOW_SEC + 0.1
    assert core._stream_replacement_allowed("p1", "inst1") is True


@pytest.mark.asyncio
async def test_t117_attached_media_skips_redundant_attach(tmp_path: Path):
    attach_calls: list[str] = []

    def _inspect(_profile_id: str):
        return {
            "exists": True,
            "conforms": True,
            "gateway_attached_id": "gw-1",
        }

    def _attach(profile_id: str, gateway_id: str, gateway_port: int = 0):
        attach_calls.append(gateway_id)
        return {"gateway_ip": "10.0.0.2"}

    adapter = SimpleNamespace(
        validator=PathValidator(tmp_path),
        inspect_media_network=_inspect,
        attach_profile_infrastructure=_attach,
    )
    core = _core(tmp_path, adapter)
    session = ActiveSession(
        "p1",
        "inst1",
        1,
        30005,
        "browser",
        None,
        desired_state="running",
        observed_state="running",
    )

    assert await core._repair_media_topology_if_needed("p1", session) is True
    assert attach_calls == []


@pytest.mark.asyncio
async def test_t117_real_replace_path_consumes_budget_on_start(
    tmp_path: Path, monkeypatch
):
    from cbrowser.supervisor.docker_adapter import DockerSandboxError

    starts: list[str] = []

    async def _start_stream(**_kwargs):
        starts.append("start")
        raise DockerSandboxError("boom")

    browser = SimpleNamespace(id="browser-id", name="browser-name", status="running")
    adapter = SimpleNamespace(
        validator=PathValidator(tmp_path),
        get_stream_container_name=lambda _pid: "stream-name",
        cleanup_container_by_name=lambda _name: None,
        attach_profile_infrastructure=lambda _pid, _gw, gateway_port=0: {
            "gateway_ip": "10.0.0.2",
            "gateway_url": "ws://10.0.0.2:8443",
        },
        get_profile_containers=lambda _pid: {"browser": browser, "stream": None},
        start_stream_container=_start_stream,
    )
    core = _core(tmp_path, adapter)
    core._prepare_stream_secrets = lambda *_a, **_kw: (
        tmp_path / "agent_secret.txt",
        tmp_path / "selkies.json",
    )
    session = ActiveSession(
        "p1",
        "inst1",
        1,
        30005,
        "browser-id",
        None,
        desired_state="running",
        observed_state="running",
    )

    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])
    for _ in range(4):
        assert (
            await core._replace_stream_only(
                "p1", session, rebuild_network=False
            )
            is False
        )

    assert len(starts) == 3
    assert len(core._stream_replace_attempts["p1:inst1"]) == 3

    # After the bounded window the next real start is allowed again without
    # restarting the Supervisor (the attempt list is pruned in place).
    clock[0] += core._STREAM_REPLACE_WINDOW_SEC + 0.1
    assert (
        await core._replace_stream_only(
            "p1", session, rebuild_network=False
        )
        is False
    )
    assert len(starts) == 4


@pytest.mark.asyncio
async def test_t117_existing_stream_replacement_consumes_budget_even_on_success(
    tmp_path: Path, monkeypatch
):
    """p191/f023: replacing an existing stream (replacing_existing=True) records budget even if start succeeds."""
    starts: list[str] = []

    async def _start_stream(**_kwargs):
        starts.append("start")
        return SimpleNamespace(id="new-stream-id", name="stream-name")

    browser = SimpleNamespace(id="browser-id", name="browser-name", status="running")
    adapter = SimpleNamespace(
        validator=PathValidator(tmp_path),
        get_stream_container_name=lambda _pid: "stream-name",
        cleanup_container_by_name=lambda _name: None,
        attach_profile_infrastructure=lambda _pid, _gw, gateway_port=0: {
            "gateway_ip": "10.0.0.2",
            "gateway_url": "ws://10.0.0.2:8443",
        },
        get_profile_containers=lambda _pid: {"browser": browser, "stream": None},
        start_stream_container=_start_stream,
    )
    core = _core(tmp_path, adapter)
    core._prepare_stream_secrets = lambda *_a, **_kw: (
        tmp_path / "agent_secret.txt",
        tmp_path / "selkies.json",
    )
    session = ActiveSession(
        "p1",
        "inst1",
        1,
        30005,
        "browser-id",
        "existing-stream-id",
        desired_state="running",
        observed_state="running",
    )

    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])
    for _ in range(3):
        assert (
            await core._replace_stream_only("p1", session, rebuild_network=False)
            is True
        )
    assert len(core._stream_replace_attempts["p1:inst1"]) == 3
    # 4th replacement within the window is blocked before calling start_stream_container.
    assert (
        await core._replace_stream_only("p1", session, rebuild_network=False)
        is False
    )
    assert len(starts) == 3


@pytest.mark.asyncio
async def test_t117_scan_repairs_zero_viewer_media_topology(tmp_path: Path):
    rebuild_calls: list[str] = []
    attach_calls: list[str] = []
    start_calls: list[str] = []

    def _inspect(_profile_id: str):
        return {"exists": False, "conforms": False}

    def _rebuild(profile_id: str):
        rebuild_calls.append(profile_id)

    def _attach(profile_id: str, gateway_id: str, gateway_port: int = 0):
        attach_calls.append(gateway_id)
        return {"gateway_ip": "10.0.0.2"}

    async def _start(**_kwargs):
        start_calls.append("start")
        raise AssertionError("zero-viewer repair must not start Stream")

    browser_row = {
        "id": "browser-id",
        "name": "browser-name",
        "status": "running",
        "profile_id": "p1",
        "instance_id": "inst1",
        "role": "browser",
        "config_version": "1",
        "policy_ready": True,
    }
    adapter = SimpleNamespace(
        validator=PathValidator(tmp_path),
        scan_active_containers=lambda: [dict(browser_row)],
        get_profile_containers=lambda _pid: {
            "browser": SimpleNamespace(
                id="browser-id", name="browser-name", status="running"
            ),
            "stream": None,
        },
        get_stream_container_name=lambda _pid: "stream-name",
        cleanup_container_by_name=lambda _name: None,
        inspect_media_network=_inspect,
        rebuild_media_network=_rebuild,
        attach_profile_infrastructure=_attach,
        start_stream_container=_start,
    )
    core = _core(tmp_path, adapter)
    core._state_entry = AsyncMock(
        return_value={
            "profile_id": "p1",
            "display_number": 1,
            "desired_state": "running",
            "desired_state_source": "manual",
            "observed_state": "running",
            "runtime_instance_id": "inst1",
            "config_version": 1,
            "failure_count": 0,
            "restart_blocked": False,
            "state_revision": 1,
            "intent_generation": 1,
            "updated_at": "2026-01-01T00:00:00Z",
        }
    )
    core._reconcile_instance_observation = AsyncMock(return_value="running")
    core._converge_session = AsyncMock()

    await core.scan_and_reconcile_existing()

    assert rebuild_calls == ["p1"]
    assert attach_calls == ["gw-1"]
    assert start_calls == []
    session = core._sessions["p1"]
    assert session.stream_container_id is None


@pytest.mark.asyncio
async def test_t117_successful_stream_starts_do_not_consume_budget(tmp_path: Path):
    starts: list[str] = []

    async def _start_stream(**_kwargs):
        starts.append("start")
        return SimpleNamespace(id="stream-id")

    browser = SimpleNamespace(id="browser-id", name="browser-name", status="running")
    adapter = SimpleNamespace(
        validator=PathValidator(tmp_path),
        get_stream_container_name=lambda _pid: "stream-name",
        cleanup_container_by_name=lambda _name: None,
        attach_profile_infrastructure=lambda _pid, _gw, gateway_port=0: {
            "gateway_ip": "10.0.0.2",
            "gateway_url": "ws://10.0.0.2:8443",
        },
        get_profile_containers=lambda _pid: {"browser": browser, "stream": None},
        start_stream_container=_start_stream,
    )
    core = _core(tmp_path, adapter)
    core._prepare_stream_secrets = lambda *_a, **_kw: (
        tmp_path / "agent_secret.txt",
        tmp_path / "selkies.json",
    )
    session = ActiveSession(
        "p1",
        "inst1",
        1,
        30005,
        "browser-id",
        None,
        desired_state="running",
        observed_state="running",
    )
    for _ in range(6):
        session.stream_container_id = None
        assert (
            await core._replace_stream_only(
                "p1", session, rebuild_network=False
            )
            is True
        )
    assert len(starts) == 6
    assert core._stream_replace_attempts.get("p1:inst1", []) == []


@pytest.mark.asyncio
async def test_t117_topology_repair_skips_when_stream_lock_is_held(tmp_path: Path):
    rebuild_calls: list[str] = []
    adapter = SimpleNamespace(
        validator=PathValidator(tmp_path),
        inspect_media_network=lambda _pid: {"exists": False, "conforms": False},
        rebuild_media_network=lambda pid: rebuild_calls.append(pid),
    )
    core = _core(tmp_path, adapter)
    session = ActiveSession(
        "p1",
        "inst1",
        1,
        30005,
        "browser",
        None,
        desired_state="running",
        observed_state="running",
    )
    async with core._stream_lock("p1"):
        assert (
            await core._repair_media_topology_serialized("p1", session) is False
        )
    assert rebuild_calls == []


@pytest.mark.asyncio
async def test_t117_consumer_during_slow_idle_write_prevents_stopped(db_context):
    """t117 AC-006: demand arriving while a sleep transaction is preparing must roll it back."""
    from cbrowser.adapters.database.repository import ProfileRepository
    from cbrowser.domain.models import ProfileConfig
    from cbrowser.services.profile_service import ProfileService

    repo = ProfileRepository(db_context[1])
    await repo.create_profile(ProfileConfig(name="slow idle guard"), profile_id="p1")
    service = ProfileService(repo)
    await service.set_desired_state("p1", "running")
    generation = (await service.get_runtime("p1")).intent_generation
    original = repo.set_desired_state
    entered = asyncio.Event()
    release = asyncio.Event()

    async def slow_set(*args, **kwargs):
        entered.set()
        await release.wait()
        return await original(*args, **kwargs)

    repo.set_desired_state = slow_set  # type: ignore[method-assign]
    decision_at = time.time()
    write = asyncio.create_task(
        service.set_desired_state(
            "p1",
            "stopped",
            source="idle_sleep",
            expected_intent_generation=generation,
            decision_at=decision_at,
        )
    )
    await entered.wait()
    await service.note_consumer_demand("p1")
    release.set()
    runtime = await write
    assert runtime.desired_state == "running"


@pytest.mark.asyncio
async def test_t117_later_consumer_blocks_idle_sleep_decision(db_context):
    import time

    from cbrowser.adapters.database.repository import ProfileRepository
    from cbrowser.domain.models import ProfileConfig
    from cbrowser.services.profile_service import ProfileService

    repo = ProfileRepository(db_context[1])
    await repo.create_profile(ProfileConfig(name="idle guard"), profile_id="p1")
    service = ProfileService(repo)
    await service.set_desired_state("p1", "running")
    generation = (await service.get_runtime("p1")).intent_generation
    decision_at = time.time()
    await service.note_consumer_demand("p1")

    runtime = await service.set_desired_state(
        "p1",
        "stopped",
        source="idle_sleep",
        expected_intent_generation=generation,
        decision_at=decision_at,
    )

    assert runtime.desired_state == "running"


@pytest.mark.asyncio
async def test_p190_consumer_during_commit_await_compensates_to_running(db_context):
    """p190: demand arriving during the final session.commit() await must not leave desired_state=stopped."""
    from cbrowser.adapters.database.repository import ProfileRepository
    from cbrowser.domain.models import ProfileConfig
    from cbrowser.services.profile_service import ProfileService

    repo = ProfileRepository(db_context[1])
    await repo.create_profile(ProfileConfig(name="commit await guard"), profile_id="p1")
    service = ProfileService(repo)
    await service.set_desired_state("p1", "running")
    generation = (await service.get_runtime("p1")).intent_generation

    orig_session_maker = repo._session_maker
    commit_entered = asyncio.Event()
    demand_recorded = asyncio.Event()

    class _SessionProxy:
        def __init__(self, inner):
            self._inner = inner

        async def __aenter__(self):
            await self._inner.__aenter__()
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return await self._inner.__aexit__(exc_type, exc, tb)

        async def commit(self):
            if commit_entered.is_set() and not demand_recorded.is_set():
                await service.note_consumer_demand("p1")
                demand_recorded.set()
            return await self._inner.commit()

        def __getattr__(self, name):
            return getattr(self._inner, name)

    def wrapped_maker():
        return _SessionProxy(orig_session_maker())

    repo._session_maker = wrapped_maker  # type: ignore[method-assign]
    decision_at = time.time()
    commit_entered.set()
    runtime = await service.set_desired_state(
        "p1",
        "stopped",
        source="idle_sleep",
        expected_intent_generation=generation,
        decision_at=decision_at,
    )
    assert demand_recorded.is_set()
    assert runtime.desired_state == "running"
    assert (await service.get_runtime("p1")).desired_state == "running"


@pytest.mark.asyncio
async def test_p191_internal_supervisor_parses_idle_decision_at_header(monkeypatch):
    """p191/f020: PATCH /profiles/{id}/runtime/desired-state parses X-Cbrowser-Idle-Decision-At."""
    import httpx
    from fastapi import FastAPI

    from cbrowser.api import internal_supervisor
    from cbrowser.api.v1 import router as runtime_api
    from cbrowser.api.v1.deps import get_profile_service
    from cbrowser.domain.models import ProfileRuntimeResponse

    captured: dict = {}

    async def _fake_apply(
        profile_id,
        desired_state,
        request,
        response,
        service,
        *,
        op_id=None,
        source="manual",
        expected_intent_generation=None,
        decision_at=None,
    ):
        captured.update(
            profile_id=profile_id,
            desired_state=desired_state,
            source=source,
            expected_intent_generation=expected_intent_generation,
            decision_at=decision_at,
        )
        return ProfileRuntimeResponse(
            profile_id=profile_id,
            desired_state=desired_state,
            observed_state="stopped",
            runtime_instance_id=None,
            config_version=1,
            failure_count=0,
            restart_blocked=False,
            last_exit_event_id=None,
            display_number=1,
            updated_at="2026-12-02T00:00:00Z",
            config_pending=False,
        )

    monkeypatch.setattr(runtime_api, "apply_desired_state_intent", _fake_apply)
    app = FastAPI()
    app.include_router(internal_supervisor.supervisor_router)
    app.dependency_overrides[get_profile_service] = lambda: object()
    app.dependency_overrides[internal_supervisor.require_supervisor] = lambda: None

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        resp = await client.patch(
            "/api/v1/internal/supervisor/profiles/p1/runtime/desired-state",
            json={"desired_state": "stopped"},
            headers={
                "X-Cbrowser-Intent-Source": "idle_sleep",
                "X-Cbrowser-Expected-Intent-Generation": "7",
                "X-Cbrowser-Idle-Decision-At": "1796149000.25",
            },
        )
    assert resp.status_code == 200
    assert captured == {
        "profile_id": "p1",
        "desired_state": "stopped",
        "source": "idle_sleep",
        "expected_intent_generation": 7,
        "decision_at": 1796149000.25,
    }
