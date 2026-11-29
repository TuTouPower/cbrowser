import pytest
from cbrowser.supervisor.resource_policy import (
    HostCpuSample,
    ResourcePolicyConfig,
    ResourcePolicyService,
    calculate_host_cpu_percent,
    parse_linux_proc_stat_cpu,
)

# --- 1. 保留旧测试原样语义 ---


def test_resource_policy_overload_and_hysteresis():
    config = ResourcePolicyConfig(
        overload_cpu_threshold_pct=80.0,
        recovery_cpu_threshold_pct=50.0,
        overload_window_samples=2,
        recovery_window_samples=2,
        throttled_fps_cap=8.0,
        min_measurement_interval_sec=0.0,
    )
    service = ResourcePolicyService(docker_client=None, config=config)
    profile_id = "test_profile_01"
    container_id = "c_001"
    limit = 1_000_000_000  # 1 core limit

    stats_0 = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 1_000_000_000},
            "system_cpu_usage": 10_000_000_000,
            "online_cpus": 10,
        },
        "precpu_stats": {
            "cpu_usage": {"total_usage": 1_000_000_000},
            "system_cpu_usage": 10_000_000_000,
        },
    }
    decision = service.record_stats(
        profile_id, container_id, stats_0, nano_cpus_limit=limit
    )
    assert decision.max_fps_cap is None
    assert not decision.is_throttled

    stats_1 = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 1_900_000_000},
            "system_cpu_usage": 20_000_000_000,
            "online_cpus": 10,
        },
        "precpu_stats": {
            "cpu_usage": {"total_usage": 1_000_000_000},
            "system_cpu_usage": 10_000_000_000,
        },
    }
    decision = service.record_stats(
        profile_id, container_id, stats_1, nano_cpus_limit=limit
    )
    assert decision.max_fps_cap is None
    assert not decision.is_throttled
    assert "pending_overload" in decision.reason

    stats_2 = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 2_800_000_000},
            "system_cpu_usage": 30_000_000_000,
            "online_cpus": 10,
        },
        "precpu_stats": {
            "cpu_usage": {"total_usage": 1_900_000_000},
            "system_cpu_usage": 20_000_000_000,
        },
    }
    decision = service.record_stats(
        profile_id, container_id, stats_2, nano_cpus_limit=limit
    )
    assert decision.max_fps_cap == 8.0
    assert decision.is_throttled
    assert "overload" in decision.reason

    stats_3 = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 3_400_000_000},
            "system_cpu_usage": 40_000_000_000,
            "online_cpus": 10,
        },
        "precpu_stats": {
            "cpu_usage": {"total_usage": 2_800_000_000},
            "system_cpu_usage": 30_000_000_000,
        },
    }
    decision = service.record_stats(
        profile_id, container_id, stats_3, nano_cpus_limit=limit
    )
    assert decision.max_fps_cap == 8.0
    assert decision.is_throttled
    assert "hysteresis" in decision.reason

    stats_4 = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 3_600_000_000},
            "system_cpu_usage": 50_000_000_000,
            "online_cpus": 10,
        },
        "precpu_stats": {
            "cpu_usage": {"total_usage": 3_400_000_000},
            "system_cpu_usage": 40_000_000_000,
        },
    }
    decision = service.record_stats(
        profile_id, container_id, stats_4, nano_cpus_limit=limit
    )
    assert decision.max_fps_cap == 8.0
    assert decision.is_throttled
    assert "pending_recovery" in decision.reason

    stats_5 = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 3_800_000_000},
            "system_cpu_usage": 60_000_000_000,
            "online_cpus": 10,
        },
        "precpu_stats": {
            "cpu_usage": {"total_usage": 3_600_000_000},
            "system_cpu_usage": 50_000_000_000,
        },
    }
    decision = service.record_stats(
        profile_id, container_id, stats_5, nano_cpus_limit=limit
    )
    assert decision.max_fps_cap is None
    assert not decision.is_throttled
    assert "recovered" in decision.reason


# NOTE (t113 AC-008): retired test_resource_policy_background_or_low_load
# because pre-t113 expected zero-viewer background profiles to remain uncapped
# (max_fps_cap is None); AC-008 now actively throttles zero-consumer instances.
# Replaced below with exact cap assertions for background vs viewer vs automation.
def test_t113_resource_policy_background_zero_consumer_is_capped():
    config = ResourcePolicyConfig(min_measurement_interval_sec=0.0)
    service = ResourcePolicyService(docker_client=None, config=config)
    profile_id = "test_profile_bg"
    container_id = "c_bg"
    limit = 1_000_000_000

    for i in range(5):
        stats = {
            "cpu_stats": {
                "cpu_usage": {"total_usage": 1_000_000_000 + i * 50_000_000},
                "system_cpu_usage": 10_000_000_000 + i * 10_000_000_000,
                "online_cpus": 10,
            },
            "precpu_stats": {
                "cpu_usage": {
                    "total_usage": 1_000_000_000 + (i - 1) * 50_000_000
                    if i > 0
                    else 1_000_000_000
                },
                "system_cpu_usage": 10_000_000_000 + (i - 1) * 10_000_000_000
                if i > 0
                else 10_000_000_000,
            },
        }
        decision = service.record_stats(
            profile_id,
            container_id,
            stats,
            nano_cpus_limit=limit,
            has_foreground_viewers=False,
        )
        assert decision.max_fps_cap == config.throttled_fps_cap
        assert decision.is_throttled is True
        assert "background" in decision.reason


# --- 2. 新增定向缺口验证用例 ---


def test_config_validation():
    with pytest.raises(ValueError, match="NaN"):
        ResourcePolicyConfig(overload_cpu_threshold_pct=float("nan"))

    with pytest.raises(
        ValueError, match="recovery.*must be strictly less than overload"
    ):
        ResourcePolicyConfig(
            overload_cpu_threshold_pct=50.0, recovery_cpu_threshold_pct=60.0
        )

    with pytest.raises(ValueError, match="window.*must be >= 1"):
        ResourcePolicyConfig(overload_window_samples=0)

    with pytest.raises(ValueError, match="throttled_fps_cap.*between 8.0 and 30.0"):
        ResourcePolicyConfig(throttled_fps_cap=5.0)
    with pytest.raises(ValueError, match="throttled_fps_cap.*between 8.0 and 30.0"):
        ResourcePolicyConfig(throttled_fps_cap=35.0)


def test_parse_linux_proc_stat_cpu():
    line = "cpu  9873557 90303 4083584 953548416 1555937 0 1972478 0 0 0\n"
    sample = parse_linux_proc_stat_cpu(line)
    assert sample.user == 9873557
    assert sample.nice == 90303
    assert sample.system == 4083584
    assert sample.idle == 953548416
    assert sample.iowait == 1555937
    assert sample.irq == 0
    assert sample.softirq == 1972478
    assert sample.total_ticks == (
        9873557 + 90303 + 4083584 + 953548416 + 1555937 + 0 + 1972478
    )
    assert sample.busy_ticks == sample.total_ticks - (953548416 + 1555937)


def test_calculate_host_cpu_percent():
    s1 = HostCpuSample(
        total_ticks=1000, busy_ticks=200, idle_ticks=800, timestamp_monotonic=1.0
    )
    s2 = HostCpuSample(
        total_ticks=2000, busy_ticks=700, idle_ticks=1300, timestamp_monotonic=2.0
    )
    pct = calculate_host_cpu_percent(s2, s1)
    assert pytest.approx(pct, 0.1) == 50.0


def test_10cpu_no_quota_low_total_load_no_false_positive():
    """One fully busy core is only 10% host load on this ten-core VM."""
    config = ResourcePolicyConfig(
        overload_cpu_threshold_pct=75.0,
        recovery_cpu_threshold_pct=40.0,
        overload_window_samples=2,
        throttled_fps_cap=8.0,
        min_measurement_interval_sec=0.0,
    )
    service = ResourcePolicyService(docker_client=None, config=config)
    profile_id = "prof_10cpu_unlimited"
    container_id = "c_unlimited"

    # One busy core: 1e9 ns usage over 10e9 ns aggregate system time.
    # nano_cpus_limit = 0 (unlimited)
    for i in range(1, 4):
        stats = {
            "cpu_stats": {
                "cpu_usage": {"total_usage": (i + 1) * 1_000_000_000},
                "system_cpu_usage": (i + 1) * 10_000_000_000,
                "online_cpus": 10,
            },
            "precpu_stats": {
                "cpu_usage": {"total_usage": i * 1_000_000_000},
                "system_cpu_usage": i * 10_000_000_000,
            },
        }
        decision = service.record_stats(
            profile_id,
            container_id,
            stats,
            nano_cpus_limit=0,
            has_foreground_viewers=True,
        )
        # Observed CPU percent on total host capacity is only 10.0%
        assert pytest.approx(decision.observed_cpu_pct, 0.1) == 10.0
        assert decision.is_throttled is False
        assert decision.max_fps_cap is None


def test_container_quota_overload_vs_host_scope_disclosure():
    """Quota pressure reports its actual container scope and reason."""
    config = ResourcePolicyConfig(
        overload_cpu_threshold_pct=80.0,
        recovery_cpu_threshold_pct=40.0,
        overload_window_samples=2,
        min_measurement_interval_sec=0.0,
    )
    service = ResourcePolicyService(docker_client=None, config=config)
    profile_id = "prof_quota"
    container_id = "c_quota"
    limit = 500_000_000  # 0.5 core quota

    for i in range(1, 4):
        stats = {
            # Consuming 0.45 core = 90% of its 0.5 core quota
            "cpu_stats": {
                "cpu_usage": {"total_usage": (i + 1) * 450_000_000},
                "system_cpu_usage": (i + 1) * 10_000_000_000,
                "online_cpus": 10,
            },
            "precpu_stats": {
                "cpu_usage": {"total_usage": i * 450_000_000},
                "system_cpu_usage": i * 10_000_000_000,
            },
        }
        decision = service.record_stats(
            profile_id,
            container_id,
            stats,
            nano_cpus_limit=limit,
            has_foreground_viewers=True,
        )

    assert decision.is_throttled is True
    assert decision.max_fps_cap == 8.0
    assert "container_quota_overload" in decision.reason
    assert decision.observed_scope == "container_quota"
    assert pytest.approx(decision.observed_cpu_pct, 0.1) == 90.0


def test_monotonic_and_min_measurement_interval_dedup():
    """Duplicate counters and rapid polling must not advance pressure windows."""
    config = ResourcePolicyConfig(
        overload_cpu_threshold_pct=80.0,
        overload_window_samples=2,
        min_measurement_interval_sec=0.5,
    )
    service = ResourcePolicyService(docker_client=None, config=config)
    profile_id = "prof_rate_limit"
    container_id = "c_fast"
    limit = 1_000_000_000

    stats = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 1_900_000_000},
            "system_cpu_usage": 20_000_000_000,
            "online_cpus": 10,
        },
        "precpu_stats": {
            "cpu_usage": {"total_usage": 1_000_000_000},
            "system_cpu_usage": 10_000_000_000,
        },
    }

    # First record
    d1 = service.record_stats(
        profile_id, container_id, stats, nano_cpus_limit=limit, current_monotonic=1.0
    )
    assert d1.sample_count == 1

    # Immediate second call with same timestamp/counter (< 0.5s interval)
    d2 = service.record_stats(
        profile_id, container_id, stats, nano_cpus_limit=limit, current_monotonic=1.1
    )
    assert d2.sample_count == 1
    assert not d2.is_throttled


def test_missing_or_corrupt_stats_preserves_state():
    """Corrupt or missing stats must not be treated as 0% load to falsely unthrottle."""
    config = ResourcePolicyConfig(
        overload_window_samples=1,
        throttled_fps_cap=8.0,
        min_measurement_interval_sec=0.0,
    )
    service = ResourcePolicyService(docker_client=None, config=config)
    profile_id = "prof_corrupt"
    container_id = "c_err"

    stats_overload = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 1_900_000_000},
            "system_cpu_usage": 20_000_000_000,
            "online_cpus": 10,
        },
        "precpu_stats": {
            "cpu_usage": {"total_usage": 1_000_000_000},
            "system_cpu_usage": 10_000_000_000,
        },
    }
    d1 = service.record_stats(
        profile_id, container_id, stats_overload, nano_cpus_limit=1_000_000_000
    )
    assert d1.is_throttled is True

    d2 = service.record_stats(
        profile_id, container_id, {}, nano_cpus_limit=1_000_000_000
    )
    assert d2.is_throttled is True
    assert "invalid_stats_retained" in d2.reason


def test_t113_background_throttle_recovers_when_viewer_arrives():
    """t113 AC-008: background is capped; a foreground viewer lifts it completely."""
    config = ResourcePolicyConfig(min_measurement_interval_sec=0.0)
    service = ResourcePolicyService(docker_client=None, config=config)
    bg = service.evaluate_profile("bg-recovery", has_foreground_viewers=False)
    assert bg.is_throttled is True
    assert bg.max_fps_cap == config.throttled_fps_cap
    fg = service.evaluate_profile("bg-recovery", has_foreground_viewers=True)
    assert fg.is_throttled is False
    assert fg.max_fps_cap is None


@pytest.mark.asyncio
async def test_t113_cdp_proxy_consumer_toggle_and_renderer_limit(tmp_path, monkeypatch):
    """t113 AC-008 / f014: CdpProxyManager freezes/throttles tabs on consumer
    absence and restores foreground state on consumer arrival, while
    BrowserRunner configures --renderer-process-limit."""
    import json
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from cbrowser.runtime_agent.cdp_proxy import CdpProxyManager
    import cbrowser.runtime_agent.runner as runner_mod

    sent_commands = []
    proxy = CdpProxyManager.__new__(CdpProxyManager)
    proxy.agent_ws = object()
    proxy.shutting_down = False

    async def fake_send_command(method, params=None, timeout=3.0):
        sent_commands.append((None, method, params))
        if method == "Target.getTargets":
            return {"result": {"targetInfos": [{"type": "page", "targetId": "target-1"}]}}
        if method == "Target.attachToTarget":
            return {"result": {"sessionId": "sess-1"}}
        return {"result": {}}

    async def fake_send_session_command(session_id, method, params=None, timeout=3.0):
        sent_commands.append((session_id, method, params))
        return {}

    proxy.send_command = fake_send_command  # type: ignore[method-assign]
    proxy._send_session_command = fake_send_session_command  # type: ignore[method-assign]

    # NOTE (t113 Round 4 f027): replaced Page.setWebLifecycleState assertions
    # per ADR 20261128_idle_instance_resource_lifecycle (irreversible freeze on Chromium 146);
    # assert reversible Focus/CPU throttling only and zero Page.setWebLifecycleState calls.
    res_idle = await proxy.set_consumer_active(False)
    assert res_idle["status"] == "ok"
    assert res_idle["throttling_rate"] == 4.0
    assert ("sess-1", "Emulation.setFocusEmulationEnabled", {"enabled": False}) in sent_commands
    assert ("sess-1", "Emulation.setCPUThrottlingRate", {"rate": 4.0}) in sent_commands
    assert not any(m == "Page.setWebLifecycleState" for _, m, _ in sent_commands)

    sent_commands.clear()
    res_active = await proxy.set_consumer_active(True)
    assert res_active["status"] == "ok"
    assert res_active["throttling_rate"] == 1.0
    assert ("sess-1", "Emulation.setFocusEmulationEnabled", {"enabled": True}) in sent_commands
    assert ("sess-1", "Emulation.setCPUThrottlingRate", {"rate": 1.0}) in sent_commands
    assert not any(m == "Page.setWebLifecycleState" for _, m, _ in sent_commands)

    # Verify BrowserRunner injects --renderer-process-limit from env.
    monkeypatch.setenv("CBROWSER_RENDERER_PROCESS_LIMIT", "3")
    captured = {}

    async def fake_native_launch(*, wrapper_path, user_data_dir, spec, env, browser_ws_url_ready):
        captured["spec"] = spec
        (Path(user_data_dir).parent / "run" / "chrome.pid").write_text("99999")
        (Path(user_data_dir) / "DevToolsActivePort").write_text("9222\n/devtools/browser/x\n")
        await browser_ws_url_ready(SimpleNamespace(pid=99999, returncode=None))
        return SimpleNamespace(pages=[], close=AsyncMock())

    run_dir = tmp_path / "run"
    user_dir = tmp_path / "profile"
    run_dir.mkdir()
    user_dir.mkdir()
    snap = tmp_path / "snapshot.json"
    snap.write_text(json.dumps({
        "id": "s1",
        "profile_id": "p1",
        "version": 1,
        "config": {"name": "N", "fingerprint_platform": "windows", "font_set_id": "a" * 64, "geoip": False},
        "created_at": "2026-01-01T00:00:00Z",
    }))
    monkeypatch.setattr(runner_mod, "launch_stealth_native", fake_native_launch)
    monkeypatch.setattr(runner_mod, "seed_widevine_hint", lambda *_a, **_kw: None)
    monkeypatch.setattr(runner_mod, "profile_font_dirs", lambda *_a, **_kw: [tmp_path / "f"])
    monkeypatch.setattr(runner_mod, "prepare_profile_fontconfig", lambda *_a, **_kw: tmp_path / "fonts.conf")
    monkeypatch.setattr(runner_mod, "verify_mounted_font_set", lambda **_kw: {"status": "verified"})
    runner = runner_mod.BrowserRunner(
        "p1", "inst-1", snap, run_dir, user_dir, engine_cache_dir=tmp_path / "eng"
    )
    chrome_bin = tmp_path / "chrome"
    chrome_bin.write_text("")
    monkeypatch.setattr(runner, "resolve_engine_binary", lambda: chrome_bin)
    monkeypatch.setattr(runner, "setup_pulse", lambda: (run_dir / "pulse.sock", run_dir / "cookie"))
    monkeypatch.setattr(runner, "setup_display", lambda *_a: None)
    monkeypatch.setattr(runner, "_resolve_browser_version", AsyncMock(return_value=("Chrome/146", "UA")))
    monkeypatch.setattr(runner, "_configure_window", AsyncMock())

    class _FakeWsResp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self) -> bytes:
            return b'{"webSocketDebuggerUrl":"ws://127.0.0.1:9222/devtools/browser/x"}'

    monkeypatch.setattr(runner_mod.urllib.request, "urlopen", lambda *_a, **_kw: _FakeWsResp())
    monkeypatch.setattr(runner_mod, "CdpGuard", lambda _p: SimpleNamespace(start=AsyncMock(return_value=19222)))
    monkeypatch.setattr(runner_mod, "run_search_defaults_initialization", AsyncMock(return_value="disabled"))
    monkeypatch.setattr(runner_mod.asyncio, "create_task", lambda c: (c.close() or None) if hasattr(c, "close") else None)
    await runner.start()
    assert "--renderer-process-limit=3" in captured["spec"]["native_args"]


@pytest.mark.asyncio
async def test_t113_cdp_proxy_retains_throttle_session_and_restores_window_bounds():
    """AC-008: idle hold keeps Emulation session attached, minimizes window, and active restores bounds to un-hide Blink visibility."""
    from cbrowser.runtime_agent.cdp_proxy import CdpProxyManager

    sent_commands: list[tuple[str | None, str, dict | None]] = []
    proxy = CdpProxyManager.__new__(CdpProxyManager)
    proxy.agent_ws = object()
    proxy.shutting_down = False

    window_state = "maximized"

    async def fake_send_command(method, params=None, timeout=3.0):
        nonlocal window_state
        sent_commands.append((None, method, params))
        if method == "Target.getTargets":
            return {"result": {"targetInfos": [{"type": "page", "targetId": "target-1"}]}}
        if method == "Target.attachToTarget":
            return {"result": {"sessionId": "sess-persist"}}
        if method == "Browser.getWindowForTarget":
            return {
                "result": {
                    "windowId": 77,
                    "bounds": {
                        "left": 0,
                        "top": 0,
                        "width": 1920,
                        "height": 1080,
                        "windowState": window_state,
                    },
                }
            }
        if method == "Browser.setWindowBounds":
            window_state = params["bounds"].get("windowState", window_state)
            return {"result": {}}
        return {"result": {}}

    async def fake_send_session_command(session_id, method, params=None, timeout=3.0):
        sent_commands.append((session_id, method, params))
        return {}

    proxy.send_command = fake_send_command  # type: ignore[method-assign]
    proxy._send_session_command = fake_send_session_command  # type: ignore[method-assign]

    await proxy.set_consumer_active(False)
    assert window_state == "minimized"
    # Session must stay attached across idle period so Emulation.setCPUThrottlingRate stays effective.
    assert not any(m == "Target.detachFromTarget" for _, m, _ in sent_commands)
    assert ("sess-persist", "Emulation.setCPUThrottlingRate", {"rate": 4.0}) in sent_commands

    sent_commands.clear()
    await proxy.set_consumer_active(True)
    # Reuses retained session to lift throttling & restore WebContents visibility, then detaches.
    # NOTE (t113 Round 4 f027): Page.setWebLifecycleState removed (irreversible freeze on Chromium 146).
    assert not any(m == "Target.attachToTarget" for _, m, _ in sent_commands)
    assert ("sess-persist", "Emulation.setCPUThrottlingRate", {"rate": 1}) in sent_commands
    assert not any(m == "Page.setWebLifecycleState" for _, m, _ in sent_commands)
    assert (None, "Target.detachFromTarget", {"sessionId": "sess-persist"}) in sent_commands
    bounds_seq = [
        p["bounds"].get("windowState")
        for _, m, p in sent_commands
        if m == "Browser.setWindowBounds"
    ]
    assert bounds_seq == ["normal", "maximized"]
    assert window_state == "maximized"


@pytest.mark.asyncio
async def test_t113_f027_cdp_proxy_rejects_session_error_and_fails_closed(tmp_path):
    """t113 AC-008 f027: _send_session_command raises on JSON-RPC CDP error so
    stale-session re-attach runs; zero updated pages returns status=error."""
    import asyncio
    import json
    from cbrowser.runtime_agent.cdp_proxy import CdpProxyManager
    from cbrowser.runtime_agent.event_storage import EventStorage

    class ErrorSessionWs:
        def __init__(self):
            self.sent = []
            self._queue: asyncio.Queue[str] = asyncio.Queue()

        async def send(self, text):
            msg = json.loads(text)
            self.sent.append(msg)
            req_id = msg["id"]
            if msg["method"] == "Target.getTargets":
                reply = {"id": req_id, "result": {"targetInfos": [{"targetId": "t1", "type": "page"}]}}
            elif msg["method"] == "Target.attachToTarget":
                reply = {"id": req_id, "result": {"sessionId": "sess-new"}}
            else:
                # Session command returns CDP JSON-RPC error!
                reply = {"id": req_id, "error": {"code": -32000, "message": "Session not found"}}
            self._queue.put_nowait(json.dumps(reply))

        def __aiter__(self):
            return self

        async def __anext__(self):
            return await self._queue.get()

    storage = EventStorage(tmp_path / "events")
    proxy = CdpProxyManager("ws://127.0.0.1:9222/devtools/browser/1", tmp_path / "dl", "p1", "inst1", storage)
    ws = ErrorSessionWs()
    proxy.agent_ws = ws
    proxy._event_listener_task = asyncio.create_task(proxy._listen_events())
    proxy._throttled_sessions["t1"] = "sess-stale"

    try:
        with pytest.raises(RuntimeError, match="acknowledged|error"):
            await proxy._send_session_command("sess-stale", "Emulation.setFocusEmulationEnabled", {"enabled": False})

        res = await proxy.set_consumer_active(False)
        assert res["status"] == "error"
        assert res["targets"] == 0
        # Failed initial session command triggered re-attach attempt on t1!
        assert any(m["method"] == "Target.attachToTarget" for m in ws.sent)
    finally:
        proxy._event_listener_task.cancel()
        await asyncio.gather(proxy._event_listener_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_t113_f027_supervisor_does_not_cache_browser_consumer_state_on_error(tmp_path):
    """t113 AC-008 f027: SupervisorCore does not cache _browser_consumer_active on status=error."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from cbrowser.supervisor.core import ActiveSession, SupervisorCore
    from cbrowser.supervisor.path_validator import PathValidator
    from cbrowser.supervisor.port_allocator import PortAllocator

    class FakeResp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _path, **_kwargs):
            return FakeResp(200, {"status": "error", "targets": 0})

    core = SupervisorCore(
        MagicMock(validator=PathValidator(tmp_path)),
        PortAllocator(30000, 30010),
        None,
        SimpleNamespace(),
    )
    core._sessions["p1"] = ActiveSession(
        "p1", "inst1", 1, 30005, "browser-cid", None, desired_state="running", observed_state="running"
    )
    core.update_consumer_interest("p1", viewer=False, automation=False)
    core._agent_uds_client = lambda _pid: FakeClient()  # type: ignore[method-assign]

    await core.sync_consumer_browser_state("p1")
    assert ("p1", "inst1") not in core._browser_consumer_active
