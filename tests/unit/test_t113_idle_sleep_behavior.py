"""t113 AC-005 / f013: monitor-loop idle sleep, wake, manual priority & fences."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import cbrowser.supervisor.core as core_mod
from cbrowser.supervisor.core import ActiveSession, SupervisorCore
from cbrowser.supervisor.gateway_client import ViewerPresence
from cbrowser.supervisor.path_validator import PathValidator
from cbrowser.supervisor.port_allocator import PortAllocator


def _core(tmp_path: Path, *, desired_state="running", desired_source="manual", gen=3):
    class FakeApi:
        def __init__(self):
            self.patches = []

        async def patch(self, url, **kwargs):
            self.patches.append((url, kwargs))

            class Resp:
                def raise_for_status(self):
                    return None

            return Resp()

    api = FakeApi()
    core = SupervisorCore(
        SimpleNamespace(validator=PathValidator(tmp_path)),
        PortAllocator(30000, 30010),
        None,
        api,
        gateway_control=SimpleNamespace(has_foreground_viewers=AsyncMock(return_value=False)),
        stream_on_demand=False,
        idle_sleep_enabled=True,
    )
    core.idle_sleep_threshold_seconds = 60
    core._auth_headers = lambda: {}
    core.resource_monitor = SimpleNamespace(sample=AsyncMock())
    core.sync_consumer_browser_state = AsyncMock()
    core._sessions["p1"] = ActiveSession(
        "p1", "i1", 1, 30000, "browser", "stream", desired_state=desired_state, observed_state="running"
    )

    async def fake_snapshot(_cursor, _limit):
        from cbrowser.shared.state_protocol import StateSnapshot

        return StateSnapshot(
            api_epoch="e1",
            profiles=[
                {
                    "profile_id": "p1",
                    "display_number": 1,
                    "desired_state": desired_state,
                    "desired_state_source": desired_source,
                    "intent_generation": gen,
                    "observed_state": "running",
                    "runtime_instance_id": "i1",
                    "config_version": 1,
                    "failure_count": 0,
                    "state_revision": 1,
                    "updated_at": "2026-01-01T00:00:00Z",
                }
            ],
            next_cursor=None,
        )

    core.state_cache._fetch = fake_snapshot  # type: ignore[method-assign]
    return core, api


@pytest.mark.asyncio
async def test_t113_sample_resources_accumulates_idle_and_writes_sourced_sleep(
    tmp_path: Path, monkeypatch
):
    core, api = _core(tmp_path, gen=7)
    await core.state_cache.sync_now()
    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])

    # First idle tick starts the _idle_since clock without sleeping.
    await core.sample_resources()
    assert api.patches == []
    assert core._idle_since["p1"] == 100.0

    # At 59s elapsed -> still below threshold.
    clock[0] = 159.0
    await core.sample_resources()
    assert api.patches == []

    # At 61s elapsed -> emits desired_state=stopped with idle_sleep source + generation fence.
    clock[0] = 161.0
    await core.sample_resources()
    assert len(api.patches) == 1
    url, kwargs = api.patches[0]
    assert url.endswith("/p1/runtime/desired-state")
    assert kwargs["json"]["desired_state"] == "stopped"
    assert kwargs["headers"]["X-Cbrowser-Intent-Source"] == "idle_sleep"
    assert kwargs["headers"]["X-Cbrowser-Expected-Intent-Generation"] == "7"


@pytest.mark.asyncio
async def test_t113_grace_boundary_demand_resets_idle_timer_and_prevents_sleep(
    tmp_path: Path, monkeypatch
):
    core, api = _core(tmp_path)
    await core.state_cache.sync_now()
    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])

    await core.sample_resources()
    clock[0] = 155.0
    await core.sample_resources()
    assert api.patches == []

    # Handshaking / automation demand arrives right before the 60s boundary!
    core.update_consumer_interest("p1", handshaking=True)
    clock[0] = 158.0
    await core.sample_resources()
    assert "p1" not in core._idle_since
    assert api.patches == []

    # Demand releases at t=159 -> new timer starts at t=159, NOT premature sleep at t=165!
    core.update_consumer_interest("p1", handshaking=False, viewer=False)
    clock[0] = 159.0
    await core.sample_resources()
    clock[0] = 165.0
    await core.sample_resources()
    assert api.patches == []
    assert core._idle_since["p1"] == 159.0


@pytest.mark.asyncio
@pytest.mark.parametrize("signal_name", ["handshaking", "automation", "preview"])
async def test_t113_non_viewer_consumers_and_unknown_viewer_block_sleep(
    tmp_path: Path, monkeypatch, signal_name: str
):
    core, api = _core(tmp_path)
    await core.state_cache.sync_now()
    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])

    core.update_consumer_interest("p1", **{signal_name: True})
    await core.sample_resources()
    clock[0] = 9999.0
    await core.sample_resources()
    assert api.patches == []

    # Clear that signal, then simulate Gateway 503 (viewer=None unknown) -> fail-safe, never sleep!
    core.update_consumer_interest("p1", **{signal_name: False})
    core.gateway_control.has_foreground_viewers = AsyncMock(side_effect=httpx.ConnectError("down"))
    await core.sample_resources()
    clock[0] = 19999.0
    await core.sample_resources()
    assert api.patches == []


@pytest.mark.asyncio
async def test_t113_manual_stop_priority_vs_auto_wake_and_manual_sleep_block(
    tmp_path: Path, monkeypatch
):
    # 1) Manual stop blocks BOTH idle_sleep AND auto-wake on viewer/automation demand.
    core, api = _core(tmp_path, desired_state="stopped", desired_source="manual", gen=5)
    await core.state_cache.sync_now()
    res_manual = await core.handle_consumer_demand("p1", viewer_handshake=True, active=True)
    assert res_manual["waking"] is False
    assert res_manual["status"] == "manually_stopped"
    assert api.patches == []

    # 2) idle_sleep stop IS eligible for auto-wake when valid consumer arrives!
    core_wake, api_wake = _core(tmp_path, desired_state="stopped", desired_source="idle_sleep", gen=8)
    await core_wake.state_cache.sync_now()
    res_wake = await core_wake.handle_consumer_demand("p1", automation=True, active=True)
    assert res_wake["waking"] is True
    assert res_wake["status"] == "waking"
    url, kwargs = api_wake.patches[-1]
    assert url.endswith("/p1/runtime/desired-state")
    assert kwargs["json"]["desired_state"] == "running"
    assert kwargs["headers"]["X-Cbrowser-Intent-Source"] == "wake"

    # 3) Late-arriving consumer event between decision/read & RPC aborts idle sleep cleanly.
    core_late, api_late = _core(tmp_path, desired_state="running", desired_source="manual", gen=9)
    await core_late.state_cache.sync_now()

    orig_should_idle_sleep = None
    import cbrowser.supervisor.consumer_interest as ci_mod

    orig_should_idle_sleep = ci_mod.should_idle_sleep

    def race_consumer_arrival(*args, **kwargs):
        res = orig_should_idle_sleep(*args, **kwargs)
        # Simulate a viewer handshake arriving right as maybe_idle_sleep checked should_idle_sleep!
        core_late.update_consumer_interest("p1", handshaking=True)
        return res

    monkeypatch.setattr(ci_mod, "should_idle_sleep", race_consumer_arrival)
    assert await core_late.maybe_idle_sleep("p1", idle_seconds=9999) is False
    assert api_late.patches == []


@pytest.mark.asyncio
async def test_t113_start_commits_session_before_reporting_running(
    tmp_path: Path, monkeypatch
):
    """Supervisor must commit core._sessions[pid] as running BEFORE reporting
    observed_state='running' to the API so immediate CDP wakes never hit 4404."""
    from cbrowser.domain.models import ProfileConfig

    core, _api = _core(tmp_path)
    core._sessions.pop("p1", None)
    core.stream_on_demand = True
    core.agent_credentials = tmp_path / "agent.key"
    core._assert_start_intent = AsyncMock()
    core._bind_runtime_instance = AsyncMock()
    core._prepare_start_artifacts = AsyncMock()
    core._prepare_secret_dir = lambda _pid: tmp_path / "sec"
    core._prepare_stream_secrets = lambda *_a, **_kw: (tmp_path / "s_key", tmp_path / "tokens.json")
    core._resolve_gateway_id = lambda: None
    core.ports.allocate = AsyncMock(return_value=30005)
    core.ports.release = AsyncMock()
    core.docker.prepare_profile_directories = lambda _pid: {"runtime": tmp_path / "rt"}
    core.docker.create_profile_network = AsyncMock()
    core.docker.teardown_profile = AsyncMock()
    core.docker.start_browser_container = AsyncMock(
        return_value=SimpleNamespace(id="b_cid", name="b_name", reload=lambda: None, status="running")
    )
    monkeypatch.setattr(core_mod, "browser_runtime_ready", lambda *_a, **_kw: True)

    observed_events = []

    async def spy_report(pid, inst, state, cfg_ver, *, reason=None):
        sess = core._sessions.get(pid)
        observed_events.append(
            (state, sess is not None, sess.observed_state if sess is not None else None)
        )
        return True

    core._report_observed = spy_report  # type: ignore[method-assign]
    (tmp_path / "sec").mkdir(parents=True, exist_ok=True)
    (tmp_path / "rt").mkdir(parents=True, exist_ok=True)

    await core.start_profile("p1", ProfileConfig(), 1)
    running_snapshots = [item for item in observed_events if item[0] == "running"]
    assert running_snapshots == [("running", True, "running")]


@pytest.mark.asyncio
async def test_t113_f026_handle_consumer_demand_passes_generation_and_respects_active_tunnels(
    tmp_path: Path,
):
    """t113 AC-005 f026/f025: wake sends expected intent generation and inactive demand
    never clears automation interest while an active Supervisor CDP tunnel remains."""
    core, api = _core(tmp_path, desired_state="stopped", desired_source="idle_sleep", gen=11)

    class OkResp:
        status_code = 200

    async def ok_patch(url, **kwargs):
        api.patches.append((url, kwargs))
        return OkResp()

    api.patch = ok_patch
    await core.state_cache.sync_now()

    res = await core.handle_consumer_demand("p1", automation=True, active=True)
    assert res["status"] == "waking"
    assert api.patches
    _, patch_kwargs = api.patches[0]
    assert patch_kwargs["headers"]["X-Cbrowser-Intent-Source"] == "wake"
    assert patch_kwargs["headers"]["X-Cbrowser-Expected-Intent-Generation"] == "11"

    # Active tunnel count > 0 prevents pre-handoff/stale active=False from dropping automation.
    core._cdp_tunnel_counts["p1"] = 1
    await core.handle_consumer_demand("p1", automation=True, active=False)
    assert core.get_consumer_interest("p1").automation is True

    core._cdp_tunnel_counts.pop("p1", None)
    await core.handle_consumer_demand("p1", automation=True, active=False)
    assert core.get_consumer_interest("p1").automation is False


@pytest.mark.asyncio
async def test_t117_viewer_release_clears_handshaking_from_presence(tmp_path: Path):
    core, _api = _core(tmp_path)
    core.gateway_control = SimpleNamespace(
        viewer_presence=AsyncMock(
            return_value=ViewerPresence(
                active_viewer_sockets=0,
                handshaking=0,
                foreground=False,
                agent_present=False,
            )
        )
    )
    core._state_entry = AsyncMock(return_value=None)
    core.sync_consumer_browser_state = AsyncMock()
    core.update_consumer_interest("p1", handshaking=True, viewer=True)

    await core.handle_consumer_demand("p1", viewer_handshake=False, active=False)

    interest = core.get_consumer_interest("p1")
    assert interest.handshaking is False
    assert interest.viewer is False
    assert not interest.has_consumer


@pytest.mark.asyncio
async def test_t117_non_authoritative_state_never_sleeps(tmp_path: Path):
    core, api = _core(tmp_path)
    await core.state_cache.sync_now()
    core.state_cache._last_contact = None

    assert await core.maybe_idle_sleep("p1", idle_seconds=9999) is False
    assert api.patches == []


@pytest.mark.asyncio
async def test_t117_unknown_presence_keeps_consumer_alive(tmp_path: Path):
    core, _api = _core(tmp_path)

    async def _fail(_pid, _instance=None):
        raise httpx.ConnectError("gateway down")

    core.gateway_control = SimpleNamespace(viewer_presence=_fail)
    core._state_entry = AsyncMock(return_value=None)
    core.sync_consumer_browser_state = AsyncMock()
    core.update_consumer_interest("p1", handshaking=True)

    await core.handle_consumer_demand("p1", viewer_handshake=False, active=False)

    assert core.get_consumer_interest("p1").has_consumer


@pytest.mark.asyncio
async def test_t117_late_release_does_not_clear_newer_viewer(tmp_path: Path):
    core, _api = _core(tmp_path)
    core.gateway_control = SimpleNamespace(
        viewer_presence=AsyncMock(
            return_value=ViewerPresence(
                active_viewer_sockets=1,
                handshaking=0,
                foreground=True,
                agent_present=True,
            )
        )
    )
    core._state_entry = AsyncMock(return_value=None)
    core.sync_consumer_browser_state = AsyncMock()
    core.update_consumer_interest("p1", handshaking=True)

    await core.handle_consumer_demand("p1", viewer_handshake=False, active=False)

    interest = core.get_consumer_interest("p1")
    assert interest.viewer is True
    assert interest.handshaking is False
    assert interest.has_consumer


@pytest.mark.asyncio
async def test_t117_supervisor_expires_preview_interest_lease(tmp_path: Path, monkeypatch):
    from contextlib import asynccontextmanager

    core, _api = _core(tmp_path)
    await core.state_cache.sync_now()
    clock = [100.0]
    monkeypatch.setattr(core_mod.time, "monotonic", lambda: clock[0])
    core.idle_sleep_threshold_seconds = 9999

    @asynccontextmanager
    async def _no_client(_pid):
        yield None

    core._agent_uds_client = _no_client  # type: ignore[method-assign]
    core.sync_consumer_browser_state = AsyncMock()
    await core.set_preview_interest("p1", True, ttl_seconds=5.0)
    assert core._preview_interest_expiry["p1"] == 105.0

    clock[0] = 106.0
    await core.sample_resources()

    assert core.get_consumer_interest("p1").preview is False
    assert "p1" not in core._preview_interest_expiry


@pytest.mark.asyncio
async def test_t117_inflight_presence_snapshot_does_not_clear_new_demand(tmp_path: Path):
    import asyncio

    core, _api = _core(tmp_path)
    started = asyncio.Event()
    release = asyncio.Event()

    async def _slow_presence(_pid, _instance=None):
        started.set()
        await release.wait()
        return ViewerPresence(
            active_viewer_sockets=0,
            handshaking=0,
            foreground=False,
            agent_present=False,
        )

    core.gateway_control = SimpleNamespace(viewer_presence=_slow_presence)
    task = asyncio.create_task(core._sync_viewer_presence("p1"))
    await started.wait()
    core.update_consumer_interest("p1", handshaking=True)
    release.set()
    await task

    assert core.get_consumer_interest("p1").handshaking is True


@pytest.mark.asyncio
async def test_t117_presence_foreground_and_gateway_epoch(tmp_path: Path):
    core, _api = _core(tmp_path)

    async def _fg(_pid, _instance=None):
        return ViewerPresence(0, 0, True, True, "gw-epoch-1")

    core.gateway_control = SimpleNamespace(viewer_presence=_fg)
    viewer, handshaking, foreground = await core._viewer_presence_signals(
        "p1", "i1"
    )
    assert viewer is True  # foreground consumer is not zero viewers
    assert handshaking is False
    assert foreground is True

    async def _zero(_pid, _instance=None):
        return ViewerPresence(0, 0, False, False, "gw-epoch-2")

    core.gateway_control = SimpleNamespace(viewer_presence=_zero)
    assert await core._viewer_presence_signals("p1", "i1") == (
        None,
        None,
        None,
    )
    # A second stable snapshot from the new Gateway epoch is a valid zero proof.
    assert await core._viewer_presence_signals("p1", "i1") == (
        False,
        False,
        False,
    )
