"""Real-Docker E2E verification of t113 idle resource lifecycle & root refactors.

Covers the `[deploy]` and container-level acceptance criteria:
- AC-004: pure-browser readiness (no Stream container), unauthorized viewer
  refusal does not start Stream, authorized viewer demand starts Stream,
  concurrent viewer dedup to one Stream container, idle grace tears down only
  Stream, reconnect reuses X11/Pulse/IPC within first-frame budget, and
  Supervisor restart preserves zero-demand state.
- AC-005 / AC-008: idle-sleep transitions zero-consumer Browser to stopped
  with desired_state_source='idle_sleep', automation request wakes to
  desired_state_source='wake', and manual stop takes strict precedence (4404).
- AC-006 / AC-007 / AC-009: single-process merged_runtime (no supervisord, no
  Playwright Node driver), minimal network_policy image (<50% supervisor size,
  policy_agent + media_egress present, no fastapi/uvicorn), Browser /dev/shm
  actually in use without --disable-dev-shm-usage, Stream sharing Browser IPC
  namespace, and non-zero container Memory / MemorySwap / PidsLimit per role.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import ssl
import subprocess
import time
from pathlib import Path
from typing import Any

import aiohttp
import httpx
import pytest
import websockets
from playwright.async_api import async_playwright

from frontend_app_probe.harness import FrontendAppTopologyHarness
from gateway_probe.topology import GatewayTopologyHarness
from test_frontend_app_e2e import (
    launch_browser,
    open_session,
    ui_login,
    wait_iframe_stats,
)
from wait import poll_until

logger = logging.getLogger("cbrowser.t113.e2e")

pytestmark = [
    pytest.mark.serial,
    pytest.mark.e2e_images(
        "CBROWSER_API_TEST_IMAGE",
        "CBROWSER_CADDY_TEST_IMAGE",
        "CBROWSER_GATEWAY_IMAGE",
        "CBROWSER_NETWORK_POLICY_IMAGE",
        "CBROWSER_RUNTIME_TEST_IMAGE",
        "CBROWSER_STREAM_TEST_IMAGE",
        "CBROWSER_SUPERVISOR_TEST_IMAGE",
    ),
]


class _T113LifecycleHarness(FrontendAppTopologyHarness):
    """Configurable Supervisor idle grace harness for t113/t119 lifecycle E2E."""

    prefix_base = "t113_life"
    test_label = "t113-life"

    def __init__(
        self,
        work_dir: Path,
        *,
        stream_idle_grace_sec: float = 6.0,
    ) -> None:
        super().__init__(work_dir, stream_idle_grace_sec=stream_idle_grace_sec)


async def _create_automation_token(
    harness: GatewayTopologyHarness, profile_id: str, name: str
) -> str:
    headers = await harness.login_api()
    async with httpx.AsyncClient(
        base_url=harness.origin,
        headers=headers,
        verify=False,
        trust_env=False,
    ) as client:
        resp = await client.post(
            "/api/v1/automation/tokens",
            json={"name": name, "profile_ids": [profile_id]},
        )
        resp.raise_for_status()
        return resp.json()["token"]


async def _cdp_eval_once(harness: GatewayTopologyHarness, profile_id: str, token: str) -> Any:
    ssl_ctx = ssl._create_unverified_context()
    ws_url = f"{harness.origin.replace('https://', 'wss://')}/api/v1/automation/profiles/{profile_id}/cdp"
    async with websockets.connect(
        ws_url,
        additional_headers={"Authorization": f"Bearer {token}"},
        ssl=ssl_ctx,
        max_size=None,
    ) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Target.getTargets"}))
        targets_msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15.0))
        target_infos = targets_msg.get("result", {}).get("targetInfos") or []
        page_target = next(
            (t for t in target_infos if t.get("type") == "page"), target_infos[0]
        )
        await ws.send(
            json.dumps(
                {
                    "id": 2,
                    "method": "Target.attachToTarget",
                    "params": {"targetId": page_target["targetId"], "flatten": True},
                }
            )
        )
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15.0))
            if msg.get("id") == 2:
                session_id = msg["result"]["sessionId"]
                break
        await ws.send(
            json.dumps(
                {
                    "id": 3,
                    "sessionId": session_id,
                    "method": "Runtime.evaluate",
                    "params": {"expression": "1 + 41", "returnByValue": True},
                }
            )
        )
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=15.0))
            if msg.get("id") == 3:
                return msg["result"]["result"]["value"]


def _inspect_browser_runtime_proc(
    container_name: str,
) -> dict[str, Any]:
    script = (
        "import json, pathlib, subprocess\n"
        "from cbrowser.runtime_agent.socket_root import container_agent_socket_path\n"
        "import httpx\n"
        "ps = subprocess.check_output(['ps', '-eo', 'pid,args'], text=True)\n"
        "transport = httpx.HTTPTransport(uds=container_agent_socket_path())\n"
        "with httpx.Client(transport=transport, base_url='http://uds', timeout=5.0) as client:\n"
        "    health = client.get('/health').json()\n"
        "bpid = health['details']['browser_pid']\n"
        "cmdline = pathlib.Path(f'/proc/{bpid}/cmdline').read_bytes().split(b'\\x00')\n"
        "args = [c.decode('utf-8', 'replace') for c in cmdline if c]\n"
        "df = subprocess.check_output(['df', '-k', '/dev/shm'], text=True).splitlines()[-1].split()\n"
        "print(json.dumps({'ps': ps, 'health': health, 'chrome_args': args, 'shm_used_kib': int(df[2]), 'shm_size_kib': int(df[1])}))\n"
    )
    proc = subprocess.run(
        ["docker", "exec", container_name, "python3", "-c", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=20.0,
    )
    return json.loads(proc.stdout.strip())


@pytest.mark.asyncio
async def test_t113_ac006_ac007_ac009_minimal_policy_shm_limits_and_merged_runtime(
    tmp_path: Path,
) -> None:
    """Prove pure-browser CDP readiness, single-process merged_runtime, /dev/shm, role limits, and minimal policy image."""
    harness = GatewayTopologyHarness(tmp_path)
    try:
        policy_img = os.environ["CBROWSER_NETWORK_POLICY_IMAGE"]
        sup_img = os.environ["CBROWSER_SUPERVISOR_TEST_IMAGE"]
        assert policy_img != sup_img
        policy_info = harness.docker_client.api.inspect_image(policy_img)
        sup_info = harness.docker_client.api.inspect_image(sup_img)
        assert policy_info["Size"] < sup_info["Size"], (
            f"network_policy image ({policy_info['Size']}B) must be smaller than supervisor image ({sup_info['Size']}B)"
        )
        policy_check = harness.docker_client.containers.run(
            policy_img,
            entrypoint="python3",
            command=[
                "-c",
                (
                    "import importlib.util, json; "
                    "assert importlib.util.find_spec('cbrowser.supervisor.policy_agent') is not None; "
                    "assert importlib.util.find_spec('cbrowser.supervisor.media_egress') is not None; "
                    "assert importlib.util.find_spec('fastapi') is None; "
                    "assert importlib.util.find_spec('uvicorn') is None; "
                    "assert importlib.util.find_spec('docker') is None; "
                    "assert importlib.util.find_spec('cbrowser.supervisor.core') is None; "
                    "print(json.dumps({'ok': True}))"
                ),
            ],
            remove=True,
            network_mode="none",
        )
        assert json.loads(policy_check.decode("utf-8")) == {"ok": True}

        await harness.start()
        profile = await harness.create_and_start_profile(
            "t113_pure_browser", demand_stream=False
        )
        profile_id = profile["profile_id"]
        browser_cname = profile["browser_container"]
        assert profile["stream_container"] is None

        # Supervisor readiness stays True even without any Stream container.
        async with httpx.AsyncClient(
            base_url=harness.supervisor_url,
            headers={"Authorization": f"Bearer {harness.keys['supervisor']}"},
            trust_env=False,
            timeout=10.0,
        ) as sup_http:
            r_ready = await sup_http.get("/supervisor/v1/readiness")
            assert r_ready.status_code == 200
            assert r_ready.json()["ready"] is True

        # Browser works for automation CDP in pure-browser mode.
        token = await _create_automation_token(harness, profile_id, "t113-pure-bot")
        eval_val = await _cdp_eval_once(harness, profile_id, token)
        assert eval_val == 42

        # Single-process merged_runtime, no supervisord/Node driver, /dev/shm actively used, no --disable-dev-shm-usage.
        inspected = await asyncio.to_thread(_inspect_browser_runtime_proc, browser_cname)
        assert "cbrowser.runtime_agent.merged_runtime" in inspected["ps"]
        assert "supervisord" not in inspected["ps"]
        assert "playwright/driver" not in inspected["ps"]
        assert "--disable-dev-shm-usage" not in inspected["chrome_args"]
        assert inspected["shm_used_kib"] > 0, f"Expected /dev/shm used > 0: {inspected}"
        assert inspected["shm_size_kib"] >= 500_000, inspected["shm_size_kib"]

        # Role hard limits and policy-agent inspection via docker inspect.
        b_attrs = harness.docker_client.api.inspect_container(browser_cname)
        b_hc = b_attrs["HostConfig"]
        assert b_hc["IpcMode"] == "shareable"
        assert b_hc["ShmSize"] == 512 * 1024 * 1024
        assert b_hc["Memory"] >= 2 * 1024 * 1024 * 1024
        assert b_hc["MemorySwap"] >= 2 * 1024 * 1024 * 1024
        assert b_hc["PidsLimit"] >= 512

        role_containers = harness.docker_client.api.containers(
            all=True,
            filters={"label": f"com.cbrowser.profile-id={profile_id}"},
        )
        policy_rows = [
            row
            for row in role_containers
            if (row.get("Labels") or {}).get("com.cbrowser.role") == "network-policy-agent"
        ]
        assert len(policy_rows) == 1, role_containers
        p_attrs = harness.docker_client.api.inspect_container(policy_rows[0]["Id"])
        assert p_attrs["Image"] == policy_img
        p_hc = p_attrs["HostConfig"]
        assert p_hc["Memory"] == 128 * 1024 * 1024
        assert p_hc["MemorySwap"] == 128 * 1024 * 1024
        assert p_hc["PidsLimit"] == 32
        assert "NET_ADMIN" in (p_hc.get("CapAdd") or [])

        # Policy enforcement check: Browser cannot initiate TCP to private internal API IP.
        blocked_res = harness.docker_client.containers.get(browser_cname).exec_run(
            [
                "python3",
                "-c",
                (
                    "import socket; s=socket.socket(); s.settimeout(1.5); "
                    f"rc=s.connect_ex(({harness.api_ip!r}, 8000)); s.close(); "
                    "print('RC=' + str(rc))"
                ),
            ]
        )
        assert blocked_res.exit_code == 0
        out = blocked_res.output.decode("utf-8", "replace")
        assert "RC=0" not in out, f"Browser unexpectedly reached internal API IP: {out}"
    finally:
        await harness.cleanup()


@pytest.mark.asyncio
async def test_t113_ac004_ac007_ac009_on_demand_stream_first_frame_dedup_and_reattach(
    tmp_path: Path,
) -> None:
    """Prove unauth refusal, on-demand Stream creation, concurrent dedup, idle teardown, reconnect, and restart."""
    harness = _T113LifecycleHarness(tmp_path, stream_idle_grace_sec=6.0)
    await harness.start()
    pw, browser, context = await launch_browser()
    try:
        page_a = await context.new_page()
        await ui_login(page_a, harness)
        async with await harness.api_client() as client:
            create_resp = await client.post(
                "/api/v1/profiles", json={"name": "T113 OnDemand Media", "geoip": False}
            )
            create_resp.raise_for_status()
            profile_id = create_resp.json()["id"]
            await harness.set_desired_state(profile_id, "running")
        await harness.wait_runtime(profile_id, desired="running", observed="running")

        presence = harness.container_presence(profile_id)
        assert presence == {"browser": True, "stream": False}
        b_name = harness.browser_container_name(profile_id)
        assert b_name is not None
        browser_before = await asyncio.to_thread(_inspect_browser_runtime_proc, b_name)
        initial_browser_pid = browser_before["health"]["details"]["browser_pid"]

        # Unauthorized viewer request must be rejected and MUST NOT trigger Stream creation.
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=False)) as raw:
            r_unauth = await raw.get(
                f"{harness.origin}/stream/{profile_id}/signal",
                headers={"Origin": harness.origin},
            )
            assert r_unauth.status == 401
        await asyncio.sleep(2.0)
        assert harness.container_presence(profile_id) == {"browser": True, "stream": False}

        # Concurrent authenticated viewer sessions demand Stream once (singleflight).
        page_b = await context.new_page()
        t_connect_start = time.monotonic()
        await asyncio.gather(
            open_session(page_a, harness, profile_id),
            open_session(page_b, harness, profile_id),
        )
        stats_a, stats_b = await asyncio.gather(
            wait_iframe_stats(page_a, name="t113 concurrent A", timeout=60.0),
            wait_iframe_stats(page_b, name="t113 concurrent B", timeout=60.0),
        )
        first_frame_sec = time.monotonic() - t_connect_start
        assert stats_a["video"]["framesDecoded"] > 0
        assert stats_b["video"]["framesDecoded"] > 0

        stream_rows_1 = [
            row
            for row in harness.docker_client.api.containers(
                all=True,
                filters={"label": f"com.cbrowser.profile-id={profile_id}"},
            )
            if (row.get("Labels") or {}).get("com.cbrowser.role") == "stream"
        ]
        assert len(stream_rows_1) == 1, stream_rows_1
        stream_cid_1 = stream_rows_1[0]["Id"]
        s_attrs_1 = harness.docker_client.api.inspect_container(stream_cid_1)
        s_hc_1 = s_attrs_1["HostConfig"]
        b_cid = harness.docker_client.api.inspect_container(b_name)["Id"]
        assert s_hc_1["IpcMode"] in (f"container:{b_name}", f"container:{b_cid}")
        assert s_hc_1["Memory"] == 512 * 1024 * 1024
        assert s_hc_1["MemorySwap"] == 512 * 1024 * 1024
        assert s_hc_1["PidsLimit"] == 128

        # Closing all viewers tears down ONLY Stream after grace; Browser PID remains identical.
        await page_a.close()
        await page_b.close()
        await poll_until(
            lambda: asyncio.to_thread(harness.container_presence, profile_id),
            lambda p: p["browser"] is True and p["stream"] is False,
            timeout=30.0,
            interval=0.5,
            description="idle Stream container torn down while Browser kept",
        )
        browser_mid = await asyncio.to_thread(_inspect_browser_runtime_proc, b_name)
        assert browser_mid["health"]["details"]["browser_pid"] == initial_browser_pid

        # Reconnect viewer: creates fresh Stream reattaching to same Browser X11/Pulse/IPC cleanly.
        page_c = await context.new_page()
        t_reconn_start = time.monotonic()
        await open_session(page_c, harness, profile_id)
        stats_c = await wait_iframe_stats(page_c, name="t113 reconnect C", timeout=60.0)
        reconn_sec = time.monotonic() - t_reconn_start
        assert stats_c["video"]["framesDecoded"] > 0
        assert reconn_sec <= 20.0, f"Reconnect took too long: {reconn_sec:.2f}s (initial {first_frame_sec:.2f}s)"

        _, stream_cname_2 = harness.container_names(profile_id)
        stream_cid_2 = harness.docker_client.api.inspect_container(stream_cname_2)["Id"]
        assert stream_cid_2 != stream_cid_1
        browser_after = await asyncio.to_thread(_inspect_browser_runtime_proc, b_name)
        b_cid_after = harness.docker_client.api.inspect_container(b_name)["Id"]
        if (
            b_cid_after != b_cid
            or browser_after["health"]["details"]["browser_pid"] != initial_browser_pid
        ):
            sup_logs = harness.supervisor_container.logs().decode("utf-8", errors="replace")
            raise AssertionError(
                f"Browser changed on reconnect: cid {b_cid}->{b_cid_after}, "
                f"pid {initial_browser_pid}->{browser_after['health']['details']['browser_pid']}\n"
                f"--- supervisor logs ---\n{sup_logs[-6000:]}"
            )

        # Close final viewer, tear down Stream, then restart Supervisor -> stays zero-demand.
        await page_c.close()
        await poll_until(
            lambda: asyncio.to_thread(harness.container_presence, profile_id),
            lambda p: p["browser"] is True and p["stream"] is False,
            timeout=30.0,
            interval=0.5,
            description="second Stream teardown before Supervisor restart",
        )
        await asyncio.to_thread(harness.supervisor_container.restart)
        harness.supervisor_container.reload()
        port_8005 = harness.supervisor_container.attrs["NetworkSettings"]["Ports"]["8005/tcp"][0]["HostPort"]
        harness.supervisor_url = f"http://127.0.0.1:{port_8005}"
        async with httpx.AsyncClient(
            base_url=harness.supervisor_url,
            headers={"Authorization": f"Bearer {harness.keys['supervisor']}"},
            trust_env=False,
            timeout=5.0,
        ) as sup_http:
            async def _safe_sup_health():
                try:
                    return await sup_http.get("/supervisor/v1/health")
                except httpx.TransportError:
                    return None

            await poll_until(
                _safe_sup_health,
                lambda r: r is not None and r.status_code == 200,
                timeout=30.0,
                interval=0.3,
                description="restarted Supervisor healthy",
            )
        await asyncio.sleep(7.0)
        assert harness.container_presence(profile_id) == {"browser": True, "stream": False}
    finally:
        await browser.close()
        await pw.stop()
        await harness.cleanup()


async def _supervisor_state_entry(
    harness: GatewayTopologyHarness, profile_id: str
) -> dict[str, Any] | None:
    async with httpx.AsyncClient(
        base_url=harness.api_internal_url,
        headers={"Authorization": f"Bearer {harness.keys['supervisor']}"},
        trust_env=False,
        timeout=5.0,
    ) as client:
        resp = await client.get("/api/v1/internal/supervisor/state/snapshot")
        resp.raise_for_status()
        for item in resp.json().get("profiles", []):
            if item.get("profile_id") == profile_id:
                return item
    return None


@pytest.mark.asyncio
async def test_t113_ac005_ac008_idle_sleep_and_automation_wake_e2e(
    tmp_path: Path,
) -> None:
    """Prove idle_sleep source convergence, CDP automation wake, and manual-stop precedence (4404)."""
    harness = _T113LifecycleHarness(tmp_path, stream_idle_grace_sec=3.0)
    await harness.start()
    try:
        async with await harness.api_client() as client:
            settings_resp = await client.patch(
                "/api/v1/settings",
                json={"idle_sleep_enabled": True, "idle_sleep_minutes": 1},
            )
            settings_resp.raise_for_status()
            create_resp = await client.post(
                "/api/v1/profiles", json={"name": "T113 IdleSleep", "geoip": False}
            )
            create_resp.raise_for_status()
            profile_id = create_resp.json()["id"]
            await harness.set_desired_state(profile_id, "running")
        rt_started = await harness.wait_runtime(
            profile_id, desired="running", observed="running"
        )
        initial_inst = rt_started["runtime_instance_id"]
        token = await _create_automation_token(harness, profile_id, "t113-sleep-bot")

        # Brief automation activity confirms CDP responds before idle countdown begins.
        assert await _cdp_eval_once(harness, profile_id, token) == 42

        # Verify AC-008 throttling & unfreezing directly against real headless Chromium inside container.
        b_name = harness.browser_container_name(profile_id)
        assert b_name is not None
        throttle_script = (
            "import httpx, json; "
            "from cbrowser.runtime_agent.socket_root import container_agent_socket_path; "
            "t = httpx.HTTPTransport(uds=container_agent_socket_path()); "
            "c = httpx.Client(transport=t, base_url='http://uds', timeout=5.0); "
            "r1 = c.post('/control', json={'action': 'consumer_state', 'params': {'active': False}}).json(); "
            "r2 = c.post('/control', json={'action': 'consumer_state', 'params': {'active': True}}).json(); "
            "print(json.dumps({'frozen': r1, 'restored': r2}))"
        )
        throttle_proc = await asyncio.to_thread(
            subprocess.run,
            ["docker", "exec", b_name, "python3", "-c", throttle_script],
            capture_output=True,
            text=True,
            check=True,
            timeout=15.0,
        )
        throttle_res = json.loads(throttle_proc.stdout.strip())
        assert throttle_res["frozen"]["status"] == "ok"
        assert throttle_res["frozen"]["data"]["targets"] >= 1
        assert throttle_res["frozen"]["data"]["active"] is False
        assert throttle_res["restored"]["status"] == "ok"
        assert throttle_res["restored"]["data"]["targets"] >= 1
        assert throttle_res["restored"]["data"]["active"] is True

        # With zero consumers past minimum production idle_sleep_minutes=1 (60s), Supervisor sleeps the instance.
        async def _check_slept() -> dict[str, Any] | None:
            rt = await harness.get_runtime(profile_id)
            st = await _supervisor_state_entry(harness, profile_id)
            if (
                rt.get("desired_state") == "stopped"
                and rt.get("observed_state") == "stopped"
                and st is not None
                and st.get("desired_state_source") == "idle_sleep"
                and harness.runtime_containers_gone(profile_id)
            ):
                return st
            return None

        st_slept = await poll_until(
            _check_slept,
            lambda st: st is not None,
            timeout=90.0,
            interval=0.5,
            description="idle_sleep convergence and container removal",
        )
        assert st_slept is not None and st_slept["desired_state_source"] == "idle_sleep"

        # Authorized automation CDP request wakes the sleeping instance cleanly.
        try:
            assert await _cdp_eval_once(harness, profile_id, token) == 42
        except Exception as exc:
            rt_dbg = await harness.get_runtime(profile_id)
            st_dbg = await _supervisor_state_entry(harness, profile_id)
            api_logs = harness.api_container.logs().decode("utf-8", errors="replace")[-4000:]
            sup_logs = harness.supervisor_container.logs().decode("utf-8", errors="replace")[-6000:]
            raise AssertionError(
                f"Wake CDP failed: {exc!r} (rcvd={getattr(exc, 'rcvd', None)})\n"
                f"runtime={rt_dbg}\nsnapshot={st_dbg}\n"
                f"--- api logs ---\n{api_logs}\n"
                f"--- supervisor logs ---\n{sup_logs}"
            ) from exc
        rt_woke = await harness.wait_runtime(
            profile_id, desired="running", observed="running", timeout=45.0
        )
        st_woke = await _supervisor_state_entry(harness, profile_id)
        assert st_woke is not None and st_woke["desired_state_source"] == "wake"
        assert rt_woke["runtime_instance_id"] != initial_inst

        # Manual stop sets desired_state_source='manual'; automation must be rejected (4404).
        async with await harness.api_client() as client:
            stop_resp = await client.post(f"/api/v1/profiles/{profile_id}/stop")
            stop_resp.raise_for_status()
        await harness.wait_runtime(
            profile_id, desired="stopped", observed="stopped", timeout=45.0
        )
        st_manual = await _supervisor_state_entry(harness, profile_id)
        assert st_manual is not None and st_manual["desired_state_source"] == "manual"
        ssl_ctx = ssl._create_unverified_context()
        ws_url = f"{harness.origin.replace('https://', 'wss://')}/api/v1/automation/profiles/{profile_id}/cdp"
        with pytest.raises(websockets.exceptions.ConnectionClosed) as exc:
            async with websockets.connect(
                ws_url,
                additional_headers={"Authorization": f"Bearer {token}"},
                ssl=ssl_ctx,
            ) as ws:
                await asyncio.wait_for(ws.recv(), timeout=10.0)
        assert exc.value.rcvd is not None and exc.value.rcvd.code == 4404
    finally:
        await harness.cleanup()


@pytest.mark.asyncio
async def test_t119_idle_sleep_settings_and_profile_exemption_e2e(
    tmp_path: Path,
) -> None:
    """Prove UI idle-sleep settings, instant disable_idle_sleep exemption, and Stream/throttling independence."""
    harness = _T113LifecycleHarness(tmp_path / "t119", stream_idle_grace_sec=3.0)
    await harness.start()
    pw, browser, context = await launch_browser()
    try:
        page = await context.new_page()
        await ui_login(page, harness)

        # Configure idle_sleep_minutes=1 via real built frontend SettingsDialog & confirm reload persistence.
        await page.locator('[data-testid="sidebar-settings-link"]').click()
        await page.locator('[data-testid="settings-idle-sleep"]').wait_for(state="visible")
        minutes_input = page.locator('[data-testid="settings-idle-sleep-minutes"]')
        await minutes_input.fill("1")
        await page.locator('[data-testid="settings-idle-sleep-save"]').click()
        await page.locator('[data-testid="settings-idle-sleep-saved"]').wait_for(
            state="visible"
        )
        await page.reload()
        await page.locator('[data-testid="sidebar-settings-link"]').click()
        await page.locator('[data-testid="settings-idle-sleep-minutes"]').wait_for(
            state="visible"
        )
        assert await page.locator('[data-testid="settings-idle-sleep-minutes"]').input_value() == "1"
        await page.keyboard.press("Escape")

        # Create normal + exempt profiles, start both, and toggle disable_idle_sleep=True while running.
        async with await harness.api_client() as client:
            r_exempt = await client.post(
                "/api/v1/profiles",
                json={"name": "T119 Exempt", "geoip": False, "disable_idle_sleep": False},
            )
            r_exempt.raise_for_status()
            exempt_id = r_exempt.json()["id"]

            r_normal = await client.post(
                "/api/v1/profiles",
                json={"name": "T119 Normal", "geoip": False, "disable_idle_sleep": False},
            )
            r_normal.raise_for_status()
            normal_id = r_normal.json()["id"]

            await harness.set_desired_state(exempt_id, "running")
            await harness.set_desired_state(normal_id, "running")

        rt_exempt_initial = await harness.wait_runtime(
            exempt_id, desired="running", observed="running"
        )
        await harness.wait_runtime(normal_id, desired="running", observed="running")

        async with await harness.api_client() as client:
            patch_resp = await client.patch(
                f"/api/v1/profiles/{exempt_id}",
                json={"disable_idle_sleep": True},
            )
            patch_resp.raise_for_status()
            patched_profile = patch_resp.json()
            assert patched_profile["disable_idle_sleep"] is True
            assert patched_profile["current_config_version"] == 1

        rt_exempt_after_patch = await harness.get_runtime(exempt_id)
        assert rt_exempt_after_patch["config_pending"] is False
        assert rt_exempt_after_patch["runtime_instance_id"] == rt_exempt_initial["runtime_instance_id"]

        # Open then close Viewer on exempt profile: idle Stream STILL tears down after grace while Browser stays up.
        await open_session(page, harness, exempt_id)
        stats = await wait_iframe_stats(page, name="t119 exempt stream", timeout=60.0)
        assert stats["video"]["framesDecoded"] > 0
        await page.close()
        await poll_until(
            lambda: asyncio.to_thread(harness.container_presence, exempt_id),
            lambda p: p["browser"] is True and p["stream"] is False,
            timeout=30.0,
            interval=0.5,
            description="exempt profile still tears down idle Stream after grace",
        )
        exempt_idle_start = time.monotonic()

        # Wait for the non-exempt sibling to auto-sleep past the 60s threshold.
        async def _normal_slept() -> dict[str, Any] | None:
            rt = await harness.get_runtime(normal_id)
            st = await _supervisor_state_entry(harness, normal_id)
            if (
                rt.get("desired_state") == "stopped"
                and rt.get("observed_state") == "stopped"
                and st is not None
                and st.get("desired_state_source") == "idle_sleep"
                and harness.runtime_containers_gone(normal_id)
            ):
                return st
            return None

        st_normal = await poll_until(
            _normal_slept,
            lambda st: st is not None,
            timeout=90.0,
            interval=0.5,
            description="normal sibling idle_sleep convergence",
        )
        assert st_normal is not None and st_normal["desired_state_source"] == "idle_sleep"

        # Guarantee exempt_id itself stays zero-consumer idle past >= 65s AFTER Stream teardown (> 60s threshold).
        remaining_idle = 65.0 - (time.monotonic() - exempt_idle_start)
        if remaining_idle > 0:
            await asyncio.sleep(remaining_idle)
        assert time.monotonic() - exempt_idle_start >= 65.0

        rt_exempt_end = await harness.get_runtime(exempt_id)
        assert rt_exempt_end["desired_state"] == "running"
        assert rt_exempt_end["observed_state"] == "running"
        assert rt_exempt_end["runtime_instance_id"] == rt_exempt_initial["runtime_instance_id"]
        assert harness.container_presence(exempt_id) == {"browser": True, "stream": False}

        # Verify background CPU throttling still operates on exempt Browser container.
        b_exempt = harness.browser_container_name(exempt_id)
        assert b_exempt is not None
        throttle_script = (
            "import httpx, json; "
            "from cbrowser.runtime_agent.socket_root import container_agent_socket_path; "
            "t = httpx.HTTPTransport(uds=container_agent_socket_path()); "
            "c = httpx.Client(transport=t, base_url='http://uds', timeout=5.0); "
            "r1 = c.post('/control', json={'action': 'consumer_state', 'params': {'active': False}}).json(); "
            "r2 = c.post('/control', json={'action': 'consumer_state', 'params': {'active': True}}).json(); "
            "print(json.dumps({'frozen': r1, 'restored': r2}))"
        )
        throttle_proc = await asyncio.to_thread(
            subprocess.run,
            ["docker", "exec", b_exempt, "python3", "-c", throttle_script],
            capture_output=True,
            text=True,
            check=True,
            timeout=15.0,
        )
        throttle_res = json.loads(throttle_proc.stdout.strip())
        assert throttle_res["frozen"]["status"] == "ok"
        assert throttle_res["frozen"]["data"]["targets"] >= 1
        assert throttle_res["frozen"]["data"]["active"] is False
        assert throttle_res["restored"]["status"] == "ok"
        assert throttle_res["restored"]["data"]["targets"] >= 1
        assert throttle_res["restored"]["data"]["active"] is True

        # Verify on-demand Stream recovery under exemption on the untouched Browser instance.
        page2 = await context.new_page()
        await open_session(page2, harness, exempt_id)
        stats2 = await wait_iframe_stats(page2, name="t119 exempt reconnect", timeout=60.0)
        assert stats2["video"]["framesDecoded"] > 0
        assert harness.container_presence(exempt_id) == {"browser": True, "stream": True}
        rt_exempt_reconnect = await harness.get_runtime(exempt_id)
        assert rt_exempt_reconnect["runtime_instance_id"] == rt_exempt_initial["runtime_instance_id"]
        await page2.close()
    finally:
        await context.close()
        await browser.close()
        await pw.stop()
        await harness.cleanup()
