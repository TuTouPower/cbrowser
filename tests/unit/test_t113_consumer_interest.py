"""t113 AC-004/005: single consumer-interest source of truth."""

from cbrowser.supervisor.consumer_interest import ConsumerInterest


def test_no_signals_means_no_consumer():
    interest = ConsumerInterest()
    assert not interest.has_consumer
    assert not interest.wants_media


def viewer_interest():
    return ConsumerInterest().with_signal("viewer", True)


def test_viewer_and_handshake_want_media():
    assert viewer_interest().wants_media
    assert ConsumerInterest().with_signal("handshaking", True).wants_media


def test_automation_and_preview_are_consumers_but_not_media():
    for name in ("automation", "preview"):
        interest = ConsumerInterest().with_signal(name, True)
        assert interest.has_consumer
        assert not interest.wants_media


def test_unknown_signal_never_tears_down():
    interest = ConsumerInterest().with_signal("viewer", None)
    assert interest.has_consumer  # fail-safe: never sleep on a guess
    assert not interest.wants_media


def test_signals_compose_and_clear_unknown():
    interest = (
        ConsumerInterest()
        .with_signal("viewer", None)
        .with_signal("viewer", True)
        .with_signal("automation", True)
    )
    assert interest.has_consumer
    assert interest.wants_media
    assert interest.unknown_signals == ()


def test_idle_sleep_decision():
    from cbrowser.supervisor.consumer_interest import should_idle_sleep, should_wake

    none = ConsumerInterest()
    assert not should_idle_sleep(none, idle_seconds=10, threshold_seconds=60)
    assert should_idle_sleep(none, idle_seconds=61, threshold_seconds=60)
    # A consumer or unknown signal blocks sleep regardless of idle time.
    assert not should_idle_sleep(
        ConsumerInterest().with_signal("automation", True),
        idle_seconds=999,
        threshold_seconds=60,
    )
    assert not should_idle_sleep(
        ConsumerInterest().with_signal("viewer", None),
        idle_seconds=999,
        threshold_seconds=60,
    )
    # Manual stop is never auto-sleep.
    assert not should_idle_sleep(
        none, idle_seconds=999, threshold_seconds=60, manually_stopped=True
    )
    assert should_wake(ConsumerInterest().with_signal("viewer", True))


def test_t113_consumer_interest_composition_all_signals():
    from cbrowser.supervisor.consumer_interest import should_idle_sleep, should_wake

    # Handshaking/automation/preview all count as consumers and block sleep.
    for name in ("handshaking", "automation", "preview"):
        interest = ConsumerInterest().with_signal(name, True)
        assert interest.has_consumer
        assert not should_idle_sleep(interest, idle_seconds=9999, threshold_seconds=1)
    # A wake request is any consumer signal.
    assert should_wake(ConsumerInterest().with_signal("automation", True))


async def test_t113_concurrent_demand_dedups_stream_and_idle_teardown(tmp_path, monkeypatch):
    """t113 AC-004: concurrent consumer demand builds Stream exactly once via
    singleflight lock, and idle grace tears down Stream only while keeping Browser."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock
    import cbrowser.supervisor.core as core_mod
    from cbrowser.supervisor.core import ActiveSession, SupervisorCore
    from cbrowser.supervisor.path_validator import PathValidator
    from cbrowser.supervisor.port_allocator import PortAllocator

    validator = PathValidator(tmp_path)
    secret_dir = validator.get_secret_dir("p1")
    secret_dir.mkdir(parents=True, exist_ok=True)
    (secret_dir / "agent_secret.txt").write_text("a" * 40, encoding="utf-8")
    (secret_dir / "selkies_tokens_inst1.json").write_text("{}", encoding="utf-8")

    browser_c = MagicMock()
    browser_c.name = "cbrowser-p1-browser"
    stream_starts = []
    stream_cleanups = []

    async def slow_start_stream(**kwargs):
        await asyncio.sleep(0.03)
        stream_starts.append(kwargs)
        return SimpleNamespace(id=f"stream-{len(stream_starts)}", status="running")

    adapter = SimpleNamespace(
        validator=validator,
        resolve_gateway_container_id=lambda: "gw-1",
        attach_profile_infrastructure=MagicMock(
            return_value={"gateway_ip": "10.0.0.2", "gateway_url": "ws://10.0.0.2:8443"}
        ),
        get_stream_container_name=lambda pid: f"cbrowser-{pid}-stream",
        get_profile_containers=lambda _pid: {"browser": browser_c, "stream": None},
        cleanup_container_by_name=lambda name: stream_cleanups.append(name),
        start_stream_container=slow_start_stream,
    )
    core = SupervisorCore(
        adapter,
        PortAllocator(30000, 30010),
        None,
        AsyncMock(),
        gateway_url="ws://10.0.0.2:8443",
        gateway_control=SimpleNamespace(has_foreground_viewers=AsyncMock(return_value=False)),
        gateway_container_id="gw-1",
        stream_on_demand=True,
    )
    core.stream_idle_grace_seconds = 30.0
    core._sessions["p1"] = ActiveSession(
        "p1", "inst1", 1, 30005, "browser-cid", None, desired_state="running", observed_state="running"
    )
    # Concurrent handshake requests must only launch one Stream container.
    core.update_consumer_interest("p1", handshaking=True)
    results = await asyncio.gather(
        core.ensure_stream_for_consumer("p1"),
        core.ensure_stream_for_consumer("p1"),
        core.ensure_stream_for_consumer("p1"),
    )
    assert results == [True, True, True]
    assert len(stream_starts) == 1
    assert core._sessions["p1"].stream_container_id == "stream-1"
    stream_cleanups.clear()

    # Drop media demand -> idle grace prevents immediate teardown, then past
    # grace tears down Stream cleanly without dropping Browser session.
    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])
    core.update_consumer_interest("p1", handshaking=False, viewer=False)
    assert await core._maybe_teardown_idle_stream("p1", core._sessions["p1"], core.get_consumer_interest("p1")) is False
    assert stream_cleanups == []
    clock[0] = 135.0
    assert await core._maybe_teardown_idle_stream("p1", core._sessions["p1"], core.get_consumer_interest("p1")) is True
    assert stream_cleanups == ["cbrowser-p1-stream"]
    assert core._sessions["p1"].stream_container_id is None
    assert core.get_transport_observation("p1").stream_state == "stopped"


async def test_t113_automation_signal_lifts_throttle_even_with_unknown_viewer(tmp_path):
    """t113 AC-008 / f014: when viewer visibility is unknown (503 / no stream),
    SupervisorCore.set_automation_interest(True) + sample_resources() evaluates
    without dropping the profile and clears max_fps_cap=None within latency."""
    import time
    from unittest.mock import AsyncMock, MagicMock
    import httpx
    from cbrowser.supervisor.core import ActiveSession, SupervisorCore
    from cbrowser.supervisor.path_validator import PathValidator
    from cbrowser.supervisor.port_allocator import PortAllocator
    from cbrowser.supervisor.resource_monitor import ResourceMonitor
    from cbrowser.supervisor.resource_policy import ResourcePolicyConfig, ResourcePolicyService

    fake_container = MagicMock()
    fake_container.attrs = {"HostConfig": {"NanoCpus": 1_000_000_000}}
    fake_container.stats.return_value = {
        "cpu_stats": {"cpu_usage": {"total_usage": 100_000_000}, "system_cpu_usage": 10_000_000_000, "online_cpus": 4},
        "precpu_stats": {"cpu_usage": {"total_usage": 90_000_000}, "system_cpu_usage": 9_000_000_000},
    }
    docker_client = MagicMock()
    docker_client.containers.get.return_value = fake_container

    policy = ResourcePolicyService(
        docker_client=docker_client,
        config=ResourcePolicyConfig(min_measurement_interval_sec=0.0),
    )
    monitor = ResourceMonitor(policy=policy, send_quota=AsyncMock())

    # Gateway returns 503 (visible=None) while Stream is present/unknown.
    class FailingGw:
        async def has_foreground_viewers(self, _pid, _inst):
            raise httpx.ConnectError("gateway down")

        async def set_quota(self, *_args, **_kwargs):
            return None

    core = SupervisorCore(
        MagicMock(validator=PathValidator(tmp_path)),
        PortAllocator(30000, 30010),
        None,
        AsyncMock(),
        gateway_control=FailingGw(),
        stream_on_demand=False,
    )
    core.resource_monitor = monitor
    core.idle_sleep_enabled = False
    core._sessions["p1"] = ActiveSession(
        "p1", "inst1", 1, 30005, "browser-cid", "stream-cid", desired_state="running", observed_state="running"
    )
    core.sync_consumer_browser_state = AsyncMock()  # type: ignore[method-assign]

    # First become background-throttled explicitly via no-consumer state.
    core.update_consumer_interest("p1", viewer=False, automation=False)
    policy.evaluate_profile("p1", has_foreground_viewers=False)
    assert policy.get_decision("p1").is_throttled is True

    # Even when gateway visibility fails (visible=None), active automation lifts throttle!
    t0 = time.monotonic()
    core.set_automation_interest("p1", True)
    await core.sample_resources()
    elapsed = time.monotonic() - t0
    decision = policy.get_decision("p1")
    assert decision is not None
    assert decision.is_throttled is False
    assert decision.max_fps_cap is None
    assert elapsed < 1.0


async def test_t113_preview_unfreezes_and_demand_stream_arms_registration_grace(tmp_path):
    """Preview arrival unfreezes Browser immediately; demand Stream gets registration grace."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock
    import cbrowser.supervisor.core as core_mod
    from cbrowser.supervisor.core import ActiveSession, SupervisorCore
    from cbrowser.supervisor.path_validator import PathValidator
    from cbrowser.supervisor.port_allocator import PortAllocator

    validator = PathValidator(tmp_path)
    secret_dir = validator.get_secret_dir("p1")
    secret_dir.mkdir(parents=True, exist_ok=True)
    (secret_dir / "agent_secret.txt").write_text("x" * 40)

    browser_c = MagicMock()
    browser_c.id = "browser-cid"
    browser_c.name = "cbrowser-p1-browser"
    stream_starts = []
    stream_cleanups = []

    async def start_stream(**kwargs):
        stream_starts.append(kwargs)
        return SimpleNamespace(id=f"stream-{len(stream_starts)}", status="running")

    adapter = SimpleNamespace(
        validator=validator,
        resolve_gateway_container_id=lambda: "gw-1",
        attach_profile_infrastructure=MagicMock(
            return_value={"gateway_ip": "10.0.0.2", "gateway_url": "ws://10.0.0.2:8443"}
        ),
        inspect_media_network=MagicMock(
            return_value={"exists": True, "conforms": True, "gateway_attached_id": "gw-1"}
        ),
        get_stream_container_name=lambda pid: f"cbrowser-{pid}-stream",
        get_profile_containers=lambda _pid: {
            "browser": browser_c,
            "stream": SimpleNamespace(id=core._sessions["p1"].stream_container_id, status="running")
            if core._sessions.get("p1") and core._sessions["p1"].stream_container_id
            else None,
        },
        cleanup_container_by_name=lambda name: stream_cleanups.append(name),
        start_stream_container=start_stream,
        inspect_browser_network_policy=MagicMock(return_value={"conforms": True}),
        browser_policy_spec=MagicMock(return_value=SimpleNamespace()),
        verify_container_policy=MagicMock(return_value=True),
    )

    class UnregisteredGw:
        async def agent_registered(self, _pid, _inst):
            return False

        async def registration_status(self, _pid):
            return {}

        async def has_foreground_viewers(self, _pid, _inst):
            return False

    posted_controls = []

    class FakeUdsClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, path, json=None):
            posted_controls.append((path, json))
            return SimpleNamespace(status_code=200)

    core = SupervisorCore(
        adapter,
        PortAllocator(30000, 30010),
        None,
        AsyncMock(),
        gateway_url="ws://10.0.0.2:8443",
        gateway_control=UnregisteredGw(),
        gateway_container_id="gw-1",
        stream_on_demand=True,
    )
    core._agent_uds_client = lambda _pid: FakeUdsClient()  # type: ignore[method-assign]
    session = ActiveSession(
        "p1", "inst1", 1, 30005, "browser-cid", None, desired_state="running", observed_state="running"
    )
    core._sessions["p1"] = session

    await core.set_preview_interest("p1", True)
    assert any(
        payload.get("action") == "consumer_state" and payload.get("params", {}).get("active") is True
        for _, payload in posted_controls
    )

    core.update_consumer_interest("p1", handshaking=True)
    assert await core.ensure_stream_for_consumer("p1") is True
    assert len(stream_starts) == 1
    assert core._registration["p1"].recovery_armed is True
    assert core._registration["p1"].lost_at is not None
    stream_cleanups.clear()

    # Immediate convergence while newly launched Stream is still registering
    # must stay in registration_recovery_grace instead of killing Stream!
    roles = {
        "browser": {"id": "browser-cid", "status": "running", "labels": {}},
        "stream": {"id": "stream-1", "status": "running", "labels": {}},
    }
    await core._converge_session("p1", session, roles)
    assert len(stream_starts) == 1
    assert stream_cleanups == []
    assert core.get_transport_observation("p1").last_error == "registration_recovery_grace"


async def test_t113_scan_does_not_clobber_concurrent_or_stale_on_demand_stream(tmp_path):
    """scan_and_reconcile_existing must share _stream_start_locks and ignore snapshots captured before stream start."""
    import asyncio
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock
    from cbrowser.supervisor.core import ActiveSession, SupervisorCore
    from cbrowser.supervisor.path_validator import PathValidator
    from cbrowser.supervisor.port_allocator import PortAllocator

    validator = PathValidator(tmp_path)
    secret_dir = validator.get_secret_dir("p1")
    secret_dir.mkdir(parents=True, exist_ok=True)
    secret_file = secret_dir / "agent_secret.txt"
    secret_file.write_text("s" * 32, encoding="utf-8")
    secret_file.chmod(0o600)
    token_file = secret_dir / "selkies_tokens_inst1.json"
    token_file.write_text('{"viewer": "v"}', encoding="utf-8")
    token_file.chmod(0o600)
    run_dir = validator.get_runtime_dir("p1")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "snapshot.json").write_text('{"version": 1, "config": {}}', encoding="utf-8")

    started_event = asyncio.Event()
    release_event = asyncio.Event()
    stream_starts = []
    stream_cleanups = []
    browser_c = SimpleNamespace(id="browser-cid", name="cbrowser-0001-browser", status="running")

    async def start_stream(**_kwargs):
        stream_starts.append("start")
        started_event.set()
        await release_event.wait()
        return SimpleNamespace(id=f"stream-{len(stream_starts)}", status="running")

    scan_rows = [
        {
            "id": "browser-cid",
            "name": "cbrowser-0001-browser",
            "status": "running",
            "profile_id": "p1",
            "instance_id": "inst1",
            "role": "browser",
            "config_version": "1",
            "policy_ready": True,
        }
    ]

    adapter = SimpleNamespace(
        validator=validator,
        resolve_gateway_container_id=lambda: "gw-1",
        attach_profile_infrastructure=MagicMock(
            return_value={"gateway_ip": "10.0.0.2", "gateway_url": "ws://10.0.0.2:8443"}
        ),
        inspect_media_network=MagicMock(
            return_value={"exists": True, "conforms": True, "gateway_attached_id": "gw-1"}
        ),
        get_stream_container_name=lambda pid: f"cbrowser-{pid}-stream",
        get_profile_containers=lambda _pid: {"browser": browser_c, "stream": None},
        cleanup_container_by_name=lambda name: stream_cleanups.append(name),
        start_stream_container=start_stream,
        inspect_browser_network_policy=MagicMock(return_value={"conforms": True}),
        browser_policy_spec=MagicMock(return_value=SimpleNamespace()),
        verify_container_policy=MagicMock(return_value=True),
        scan_active_containers=lambda: list(scan_rows),
    )

    class GwCtrl:
        async def agent_registered(self, _pid, _inst):
            return False

        async def registration_status(self, _pid):
            return {}

        async def has_foreground_viewers(self, _pid, _inst):
            return False

    core = SupervisorCore(
        adapter,
        PortAllocator(30000, 30010),
        None,
        AsyncMock(),
        gateway_url="ws://10.0.0.2:8443",
        gateway_control=GwCtrl(),
        gateway_container_id="gw-1",
        stream_on_demand=True,
    )
    core._state_entry = AsyncMock(  # type: ignore[method-assign]
        return_value={
            "profile_id": "p1",
            "desired_state": "running",
            "desired_state_source": "manual",
            "runtime_instance_id": "inst1",
            "config_version": 1,
            "failure_count": 0,
        }
    )
    session = ActiveSession(
        "p1", "inst1", 1, 30005, "browser-cid", None, desired_state="running", observed_state="running"
    )
    core._sessions["p1"] = session
    core.update_consumer_interest("p1", handshaking=True)

    # Part A: concurrent scan during in-flight ensure_stream_for_consumer must skip replacement.
    demand_task = asyncio.create_task(core.ensure_stream_for_consumer("p1"))
    try:
        await asyncio.wait_for(started_event.wait(), timeout=2.0)
        await asyncio.wait_for(core.scan_and_reconcile_existing(), timeout=0.5)
    finally:
        release_event.set()
    assert await demand_task is True
    assert len(stream_starts) == 1
    assert len(stream_cleanups) == 1  # Only initial pre-create cleanup inside ensure_stream_for_consumer.

    # Part B: scan captures snapshot with missing stream BEFORE ensure_stream_for_consumer runs,
    # then resumes after ensure_stream_for_consumer finishes; must not clobber the new stream.
    stream_starts.clear()
    stream_cleanups.clear()
    session.stream_container_id = None
    core._stream_replace_attempts.clear()

    async def delayed_state_entry(_pid):
        await asyncio.sleep(0.05)
        return {
            "profile_id": "p1",
            "desired_state": "running",
            "desired_state_source": "manual",
            "runtime_instance_id": "inst1",
            "config_version": 1,
            "failure_count": 0,
        }

    core._state_entry = delayed_state_entry  # type: ignore[method-assign]
    scan_task = asyncio.create_task(core.scan_and_reconcile_existing())
    await asyncio.sleep(0.01)  # scan_active_containers already ran (s_c is None), waiting in _state_entry.
    assert await core.ensure_stream_for_consumer("p1") is True
    await scan_task
    assert len(stream_starts) == 1
    assert len(stream_cleanups) == 1


async def test_t113_consumer_state_control_maps_non_ok_outcomes_to_error(tmp_path):
    """t113 f031: /control consumer_state only reports ok when
    set_consumer_active actually succeeded; every other outcome (including
    'disconnected') is an error so SupervisorCore never caches an
    unapplied consumer state."""
    from unittest.mock import AsyncMock, MagicMock

    import httpx
    from cbrowser.runtime_agent.agent import create_agent_app

    fake_cdp = MagicMock()
    for outcome, expected in (
        ({"status": "ok", "active": True, "targets": 1}, "ok"),
        ({"status": "error", "error": "TimeoutError", "targets": 0}, "error"),
        ({"status": "disconnected", "targets": 0}, "error"),
    ):
        fake_cdp.set_consumer_active = AsyncMock(return_value=outcome)
        app = create_agent_app(
            run_dir=tmp_path,
            default_download_dir=tmp_path / "downloads",
            cdp_proxy=fake_cdp,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://agent"
        ) as client:
            resp = await client.post(
                "/control",
                json={"action": "consumer_state", "params": {"active": True}},
            )
        assert resp.status_code == 200
        assert resp.json()["status"] == expected, outcome
