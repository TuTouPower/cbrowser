"""Unit tests for RuntimeCoordinator in cbrowser/api/runtime_coordinator.py."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from cbrowser.adapters.database.migrations import run_database_migrations
from cbrowser.adapters.database.repository import ProfileRepository
from cbrowser.adapters.database.session import create_engine_and_maker
from cbrowser.api.runtime_coordinator import (
    ReconcileOutcome,
    RuntimeCoordinator,
    RuntimeEventBroadcaster,
)
from cbrowser.domain.models import ProfileConfig
from cbrowser.services.profile_service import ProfileService
from pydantic import SecretStr


async def _wait_until(predicate, timeout: float = 5.0) -> None:
    """Yield to the loop until predicate is true, without fixed sleeps."""

    async def poll() -> None:
        while True:
            result = predicate()
            if asyncio.iscoroutine(result):
                result = await result
            if result:
                return
            await asyncio.sleep(0)

    await asyncio.wait_for(poll(), timeout)


async def _no_error(coord, svc, pid: str) -> bool:
    return coord.get_last_error(
        pid, runtime=await svc.get_runtime(pid)
    ) is None


class ManualClock:
    """Deterministic sleep seam injected into the coordinator module."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def sleep(self, delay: float) -> None:
        self.delays.append(delay)
        await asyncio.sleep(0)


class _ClockAsyncio:
    def __init__(self, clock: ManualClock) -> None:
        self._clock = clock

    def __getattr__(self, name: str):
        return getattr(asyncio, name)

    async def sleep(self, delay: float) -> None:
        await self._clock.sleep(delay)


def _inject_clock(monkeypatch) -> ManualClock:
    import cbrowser.api.runtime_coordinator as coordinator_module

    clock = ManualClock()
    monkeypatch.setattr(coordinator_module, "asyncio", _ClockAsyncio(clock))
    return clock


class RecordingBroadcaster(RuntimeEventBroadcaster):
    """Signals publish completion through the public broadcaster contract."""

    def __init__(self) -> None:
        super().__init__()
        self.published = asyncio.Event()

    async def publish(self, data):
        try:
            return await super().publish(data)
        finally:
            self.published.set()


@pytest.fixture
async def profile_service(tmp_path: Path):
    db_path = tmp_path / "coord_test.db"
    run_database_migrations(db_path)
    engine, maker = create_engine_and_maker(db_path)
    repo = ProfileRepository(maker)
    svc = ProfileService(repo)
    yield svc
    await engine.dispose()


@pytest.mark.asyncio
async def test_coordinator_require_supervisor_raises(profile_service):
    with pytest.raises(
        RuntimeError, match="Supervisor URL and token must be configured"
    ):
        RuntimeCoordinator(
            supervisor_url=None,
            supervisor_token=None,
            profile_service=profile_service,
            require_supervisor=True,
        )


@pytest.mark.asyncio
async def test_reconcile_loop_keeps_retrying_until_convergence(
    profile_service, monkeypatch
):
    """With the default (unbounded) retry policy, backoff is bounded but retries
    continue until the Supervisor converges, well past any fixed attempt count."""
    clock = _inject_clock(monkeypatch)
    await profile_service.create_profile(ProfileConfig(name="warmup"))
    p = await profile_service.create_profile(ProfileConfig(name="p_unbounded"))
    await profile_service.set_desired_state(p.id, "running")

    attempts = 0
    converged = asyncio.Event()

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 15:
            raise httpx.ConnectError("supervisor down")
        converged.set()
        return httpx.Response(
            200,
            json={
                "profile_id": p.id,
                "status": "running",
                "runtime_instance_id": "inst_late",
                "udp_mux_port": 30005,
                "browser_container": "c_browser",
                "stream_container": "c_stream",
            },
        )

    coord = RuntimeCoordinator(
        supervisor_url="http://supervisor.internal:8005",
        supervisor_token=SecretStr("A" * 32),
        profile_service=profile_service,
        transport=httpx.MockTransport(mock_handler),
        initial_backoff=0.001,
        max_backoff=0.002,
        backoff_factor=1.0,
    )
    assert coord.max_retries is None
    await coord.start()
    try:
        await asyncio.wait_for(converged.wait(), timeout=5.0)
        await _wait_until(lambda: _no_error(coord, profile_service, p.id))
        assert attempts >= 15, f"expected continued retries, saw {attempts}"
        assert await _no_error(coord, profile_service, p.id)
        assert clock.delays
    finally:
        await coord.stop()


async def test_preview_retry_reuses_request_id(profile_service):
    bodies = []

    async def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(503 if len(bodies) == 1 else 200)

    coord = RuntimeCoordinator(supervisor_url="http://supervisor", supervisor_token=SecretStr("test"), profile_service=profile_service, transport=httpx.MockTransport(handler))
    try:
        await coord.request_preview_policy("p", True, 7, "instance")
        assert coord.has_pending_preview_policy("p")
        await coord.flush_pending_preview_policy("p")
        assert bodies[0]["request_id"] == bodies[1]["request_id"]
        assert not coord.has_pending_preview_policy("p")
    finally:
        await coord.stop()


async def test_preview_old_success_cannot_remove_new_pending(profile_service):
    old_started, release_old = asyncio.Event(), asyncio.Event()
    bodies = []

    async def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if body["epoch"] == 6:
            old_started.set()
            await release_old.wait()
            return httpx.Response(200)
        return httpx.Response(503)

    coord = RuntimeCoordinator(supervisor_url="http://supervisor", supervisor_token=SecretStr("test"), profile_service=profile_service, transport=httpx.MockTransport(handler))
    try:
        old = asyncio.create_task(coord.request_preview_policy("p", True, 6, "instance"))
        await asyncio.wait_for(old_started.wait(), 1)
        await coord.request_preview_policy("p", False, 7, "instance")
        release_old.set()
        await old
        assert coord.has_pending_preview_policy("p")
        await coord.flush_pending_preview_policy("p")
        assert [b["epoch"] for b in bodies] == [6, 7, 7]
        assert bodies[1]["request_id"] == bodies[2]["request_id"]
    finally:
        release_old.set()
        await coord.stop()


@pytest.mark.asyncio
async def test_t112_coordinator_never_commands_start_or_stop(profile_service):
    """AC-002/003: observation only; no command RPC, no transport error banner."""
    p = await profile_service.create_profile(ProfileConfig(name="cold_start"))
    await profile_service.set_desired_state(p.id, "running")

    recorded: list[httpx.Request] = []

    async def slow_handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        await asyncio.sleep(0.01)
        return httpx.Response(200, json={"status": "ok"})

    coord = RuntimeCoordinator(
        supervisor_url="http://supervisor.internal:8005",
        supervisor_token=SecretStr("A" * 32),
        profile_service=profile_service,
        transport=httpx.MockTransport(slow_handler),
        event_broadcaster=RuntimeEventBroadcaster(),
    )
    outcome = await coord.reconcile_profile_now(p.id)
    assert outcome is ReconcileOutcome.RETRYABLE
    assert not any(
        r.url.path
        in ("/supervisor/v1/profiles/start", "/supervisor/v1/profiles/stop")
        for r in recorded
    )
    assert await _no_error(coord, profile_service, p.id)


@pytest.mark.asyncio
async def test_t112_slow_success_never_surfaces_error(profile_service):
    """AC-001: a slow authoritative observation is progress, not failure."""
    p = await profile_service.create_profile(ProfileConfig(name="slow_boot"))
    await profile_service.set_desired_state(p.id, "running")
    await profile_service.bind_runtime_instance(p.id, "inst-slow")
    await profile_service.report_observed_state(p.id, "inst-slow", "starting")

    delays: list[float] = []
    original_get_runtime = profile_service.get_runtime

    async def slow_get_runtime(profile_id):
        delay = 0.02
        delays.append(delay)
        await asyncio.sleep(delay)
        return await original_get_runtime(profile_id)

    profile_service.get_runtime = slow_get_runtime  # type: ignore[method-assign]

    coord = RuntimeCoordinator(
        supervisor_url="http://supervisor.internal:8005",
        supervisor_token=SecretStr("A" * 32),
        profile_service=profile_service,
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
        event_broadcaster=RuntimeEventBroadcaster(),
    )
    assert await coord.reconcile_profile_now(p.id) is ReconcileOutcome.RETRYABLE
    assert sum(delays) > 0.0, "slow authoritative read must actually happen"
    assert await _no_error(coord, profile_service, p.id)
    assert (await original_get_runtime(p.id)).failure_count == 0

    await profile_service.report_observed_state(p.id, "inst-slow", "running")
    assert await coord.reconcile_profile_now(p.id) is ReconcileOutcome.CONVERGED
    assert await _no_error(coord, profile_service, p.id)


@pytest.mark.asyncio
async def test_t112_delivery_driver_fenced_backoff_and_expiry():
    """AC-006: side-effect retries are owned by a fenced driver with
    explicit backoff and expiry, not by the convergence loop."""
    from cbrowser.services.pending_delivery import PendingDeliveryDriver

    now = [0.0]
    calls: list[int] = []

    async def deliver(payload: object) -> bool:
        calls.append(payload)  # type: ignore[arg-type]
        return len(calls) >= 2  # first attempt fails, second confirms

    driver = PendingDeliveryDriver(
        clock=lambda: now[0],
        initial_backoff=2.0,
        max_backoff=10.0,
        expiry=20.0,
    )
    driver.register(key="close:p1", generation=3, payload=7, deliver=deliver)

    assert await driver.drive("close:p1") is False  # first attempt fails
    assert not await driver.drive("close:p1")  # backoff: not due
    now[0] = 2.0
    assert await driver.drive("close:p1") is True  # second confirms
    assert not driver.has_pending("close:p1")

    # Generation fence: an older registration cannot supersede a newer one.
    driver.register(key="close:p2", generation=5, payload=1, deliver=deliver)
    driver.register(key="close:p2", generation=4, payload=2, deliver=deliver)
    now[0] = 4.0
    await driver.drive("close:p2")
    assert calls[-1] == 1  # generation 5 payload, not stale generation 4

    # Expiry drops a never-confirming delivery.
    async def never(_payload: object) -> bool:
        return False

    driver.register(key="preview:p3", generation=1, payload=0, deliver=never)
    now[0] += 21.0
    assert await driver.drive("preview:p3") is False
    assert not driver.has_pending("preview:p3")


@pytest.mark.asyncio
async def test_t112_convergence_deadline_generation_fenced(profile_service):
    """AC-003/007: business-level timeout is keyed by persisted state_revision."""
    p = await profile_service.create_profile(ProfileConfig(name="deadline"))
    await profile_service.set_desired_state(p.id, "running")
    await profile_service.bind_runtime_instance(p.id, "inst-deadline")
    await profile_service.report_observed_state(p.id, "inst-deadline", "starting")

    now = [1000.0]
    coord = RuntimeCoordinator(
        supervisor_url="http://supervisor.internal:8005",
        supervisor_token=SecretStr("A" * 32),
        profile_service=profile_service,
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
        event_broadcaster=RuntimeEventBroadcaster(),
        convergence_clock=lambda: now[0],
    )

    rt = await profile_service.get_runtime(p.id)
    gen1 = rt.state_revision

    async def visible_error() -> str | None:
        return coord.get_last_error(
            p.id, runtime=await profile_service.get_runtime(p.id)
        )

    # Before deadline: no visible error.
    assert await coord.reconcile_profile_now(p.id) is ReconcileOutcome.RETRYABLE
    assert await visible_error() is None

    # Cross deadline: visible error for the current generation.
    now[0] += 400.0
    await coord.reconcile_profile_now(p.id)
    assert await visible_error() is not None
    assert "deadline" in await visible_error()

    # A newer intent generation resets the timer and invalidates the stale error.
    await profile_service.set_desired_state(p.id, "stopped")
    now[0] += 1.0
    rt2 = await profile_service.get_runtime(p.id)
    assert rt2.state_revision > gen1
    await coord.reconcile_profile_now(p.id)
    assert await visible_error() is None


@pytest.mark.asyncio
async def test_t112_delivery_expiry_clears_persistent_pending():
    """AC-006: an expired delivery fails open and clears the durable flag."""
    from cbrowser.services.pending_delivery import PendingDeliveryDriver

    now = [0.0]
    cleared: list[str] = []

    async def on_expired(key: str) -> None:
        cleared.append(key)

    async def never(_payload: object) -> bool:
        return False

    driver = PendingDeliveryDriver(
        clock=lambda: now[0], expiry=10.0, on_expired=on_expired
    )
    driver.register(key="close:p1", generation=1, payload=0, deliver=never)
    now[0] = 11.0
    await driver.drive("close:p1")
    assert cleared == ["close:p1"]
    assert not driver.has_pending("close:p1")
