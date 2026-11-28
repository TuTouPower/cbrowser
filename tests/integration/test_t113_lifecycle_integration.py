"""t113 AC-002/003/005/008: FastAPI + Supervisor integration contracts."""

from __future__ import annotations

import asyncio
import secrets
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import websockets
from fastapi.testclient import TestClient

from api_auth import create_auth_context
from cbrowser.api.app import create_app
from cbrowser.preview import PreviewMeta, PreviewPolicy, commit_preview, preview_dir, write_policy
from cbrowser.runtime_agent.protocol import HealthResponse
from cbrowser.runtime_agent.socket_root import agent_socket_path, prepare_socket_dir
from cbrowser.supervisor.control_server import create_control_app
from cbrowser.supervisor.core import ActiveSession, SupervisorCore
from cbrowser.supervisor.path_validator import PathValidator
from cbrowser.supervisor.port_allocator import PortAllocator


def _setup_api_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth_ctx = create_auth_context(tmp_path)
    for k, v in auth_ctx.env.items():
        monkeypatch.setenv(k, v)
    gw_token = secrets.token_urlsafe(32)
    gw_file = tmp_path / "gw.token"
    gw_file.write_text(gw_token, encoding="utf-8")
    gw_file.chmod(0o600)
    data_root = tmp_path / "data"
    data_root.mkdir(parents=True, exist_ok=True)
    app = create_app(
        db_path=tmp_path / "t113_int.db",
        admin_password_file=auth_ctx.admin_password_file,
        supervisor_token_file=auth_ctx.supervisor_token_file,
        gateway_token_file=gw_file,
        data_root=data_root,
        include_internal_schema=True,
    )
    return app, auth_ctx, gw_token, data_root


@pytest.mark.asyncio
async def test_t113_f011_preview_watermark_survives_supervisor_restart_without_duplicate_post(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """t113 AC-002 / f011: persist preview_captured_at through real FastAPI API,
    restart a fresh SupervisorCore reading /api/v1/internal/supervisor/state/snapshot,
    and verify observing the same frame produces zero duplicate POST /preview."""
    app, auth_ctx, _gw_token, data_root = _setup_api_app(tmp_path, monkeypatch)
    sup_headers = {"Authorization": f"Bearer {auth_ctx.supervisor_token}"}

    with TestClient(app, base_url=auth_ctx.allowed_origin) as client:
        login_headers = auth_ctx.login_sync(auth_ctx.allowed_origin, client)
        created = client.post(
            "/api/v1/profiles",
            headers=login_headers,
            json={"name": "wm_profile", "capture_preview": True},
        )
        assert created.status_code == 201
        pid = created.json()["id"]

        client.patch(
            f"/api/v1/profiles/{pid}/runtime/desired-state",
            headers=login_headers,
            json={"desired_state": "running"},
        )
        assert (
            client.post(
                "/api/v1/internal/supervisor/runtimes/bind",
                params={"profile_id": pid},
                headers=sup_headers,
                json={"runtime_instance_id": "inst_1", "config_version": 1},
            ).status_code
            == 200
        )

        policy_epoch = 0
        t_restore = "2026-11-28T10:00:00Z"
        t_new = "2026-11-28T10:00:05Z"
        first_post = client.post(
            f"/api/v1/internal/supervisor/profiles/{pid}/preview",
            headers=sup_headers,
            json={
                "captured_at": t_restore,
                "runtime_instance_id": "inst_1",
                "policy_epoch": policy_epoch,
            },
        )
        assert first_post.status_code == 200
        snap0 = client.get(
            "/api/v1/internal/supervisor/state/snapshot", headers=sup_headers
        ).json()
        entry0 = next(item for item in snap0["profiles"] if item["profile_id"] == pid)
        assert entry0["preview_captured_at"] == t_restore

        # Prepare local immutable preview file corresponding to t_restore.
        pdir = preview_dir(data_root, pid)
        policy = PreviewPolicy(enabled=True, epoch=policy_epoch, runtime_instance_id="inst_1")
        write_policy(pdir, policy)
        assert commit_preview(
            pdir,
            b"frame-restore",
            PreviewMeta(
                captured_at=t_restore,
                runtime_instance_id="inst_1",
                policy_epoch=policy_epoch,
            ),
            policy,
        )

        # Fresh SupervisorCore simulating a restart connected to the real FastAPI app.
        posted_urls: list[str] = []
        asgi_transport = httpx.ASGITransport(app=app)

        class RecordingTransport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
                if request.method == "POST" and request.url.path.endswith("/preview"):
                    posted_urls.append(str(request.url.path))
                return await asgi_transport.handle_async_request(request)

        async with httpx.AsyncClient(
            transport=RecordingTransport(), base_url=auth_ctx.allowed_origin
        ) as api_client:
            core = SupervisorCore(
                SimpleNamespace(validator=PathValidator(data_root)),
                PortAllocator(30000, 30010),
                None,
                api_client,
                token_file=auth_ctx.supervisor_token_file,
            )
            core._sessions[pid] = ActiveSession(
                pid, "inst_1", 1, 30005, "browser_c", None,
                desired_state="running", observed_state="running",
            )
            await core.load_preview_watermarks()
            assert core._preview_captured_at.get(pid) == t_restore

            # Observing the same restored timestamp must emit ZERO POST /preview requests.
            health_same = HealthResponse(
                status="ok",
                ready=True,
                display_ready=True,
                browser_ready=True,
                audio_ready=True,
                cdp_ready=True,
                profile_id=pid,
                runtime_instance_id="inst_1",
                config_version=1,
                details={"preview_captured_at": t_restore},
            )
            await core._observe_preview_capture(pid, health_same)
            assert posted_urls == []

            # Observing a new chronological frame posts once and updates DB snapshot.
            assert commit_preview(
                pdir,
                b"frame-new",
                PreviewMeta(
                    captured_at=t_new,
                    runtime_instance_id="inst_1",
                    policy_epoch=policy_epoch,
                ),
                policy,
            )
            health_new = health_same.model_copy(
                update={"details": {"preview_captured_at": t_new}}
            )
            await core._observe_preview_capture(pid, health_new)
            assert len(posted_urls) == 1

        snap = client.get(
            "/api/v1/internal/supervisor/state/snapshot", headers=sup_headers
        ).json()
        entry = next(item for item in snap["profiles"] if item["profile_id"] == pid)
        assert entry["preview_captured_at"] == t_new


def test_t113_f013_desired_state_sources_generation_fence_and_gateway_viewer_demand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """t113 AC-005: manual desired-state writes always win, idle_sleep writes use
    non-destructive stale-generation fencing, and Gateway viewer-demand wakes idle_sleep
    but refuses manually_stopped."""
    app, auth_ctx, gw_token, _data_root = _setup_api_app(tmp_path, monkeypatch)
    sup_headers = {"Authorization": f"Bearer {auth_ctx.supervisor_token}"}
    gw_headers = {"Authorization": f"Bearer {gw_token}"}

    with TestClient(app, base_url=auth_ctx.allowed_origin) as client:
        # Wire an enabled mock coordinator on app.state so Gateway viewer-demand runs wake path.
        demand_calls = []

        class StubCoordinator:
            def is_enabled(self) -> bool:
                return True

            def publish_profile_change_later(self, _pid: str) -> None:
                return None

            def trigger_reconcile(self, _pid: str) -> None:
                return None

            async def request_consumer_demand(self, pid: str, **kwargs):
                demand_calls.append((pid, kwargs))
                return {"stream_requested": True, "status": "waking", "waking": True}

            def get_last_error(self, *_a, **_kw):
                return None

            def get_search_defaults(self, *_a, **_kw):
                return None

            def get_transport(self, *_a, **_kw):
                return None

            async def get_font_runtime(self, *_a, **_kw):
                return None, []

        app.state.coordinator = StubCoordinator()
        login_headers = auth_ctx.login_sync(auth_ctx.allowed_origin, client)
        pid = client.post(
            "/api/v1/profiles", headers=login_headers, json={"name": "src_fence"}
        ).json()["id"]

        # Public desired-state forces source='manual' even if header tries idle_sleep.
        start_resp = client.patch(
            f"/api/v1/profiles/{pid}/runtime/desired-state",
            headers={**login_headers, "X-Cbrowser-Intent-Source": "idle_sleep"},
            json={"desired_state": "running"},
        )
        assert start_resp.status_code == 202
        gen1 = int(start_resp.headers["X-Cbrowser-Intent-Generation"])

        # Stale generation fence on idle_sleep is a non-destructive no-op that
        # preserves the current manual start intent and generation.
        stale = client.patch(
            f"/api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state",
            headers={
                **sup_headers,
                "X-Cbrowser-Intent-Source": "idle_sleep",
                "X-Cbrowser-Expected-Intent-Generation": str(gen1 - 1),
            },
            json={"desired_state": "stopped"},
        )
        assert stale.status_code == 200
        assert stale.json()["desired_state"] == "running"
        snap_stale = next(
            p
            for p in client.get(
                "/api/v1/internal/supervisor/state/snapshot", headers=sup_headers
            ).json()["profiles"]
            if p["profile_id"] == pid
        )
        assert snap_stale["desired_state"] == "running"
        assert snap_stale["desired_state_source"] == "manual"
        assert snap_stale["intent_generation"] == gen1

        # Matching generation transitions to stopped + desired_state_source='idle_sleep'.
        ok_sleep = client.patch(
            f"/api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state",
            headers={
                **sup_headers,
                "X-Cbrowser-Intent-Source": "idle_sleep",
                "X-Cbrowser-Expected-Intent-Generation": str(gen1),
            },
            json={"desired_state": "stopped"},
        )
        assert ok_sleep.status_code == 200
        snap1 = next(
            p
            for p in client.get(
                "/api/v1/internal/supervisor/state/snapshot", headers=sup_headers
            ).json()["profiles"]
            if p["profile_id"] == pid
        )
        assert snap1["desired_state"] == "stopped"
        assert snap1["desired_state_source"] == "idle_sleep"

        # Gateway viewer-demand wakes idle_sleep stopped profile with source='wake'.
        wake = client.post(
            f"/api/v1/internal/gateway/profiles/{pid}/viewer-demand",
            headers=gw_headers,
            json={"active": True},
        )
        assert wake.status_code == 200
        assert wake.json()["waking"] is True
        snap2 = next(
            p
            for p in client.get(
                "/api/v1/internal/supervisor/state/snapshot", headers=sup_headers
            ).json()["profiles"]
            if p["profile_id"] == pid
        )
        assert snap2["desired_state"] == "running"
        assert snap2["desired_state_source"] == "wake"

        # Manual stop blocks auto-wake cleanly.
        manual_stop = client.patch(
            f"/api/v1/profiles/{pid}/runtime/desired-state",
            headers=login_headers,
            json={"desired_state": "stopped"},
        )
        assert manual_stop.status_code == 202
        refused = client.post(
            f"/api/v1/internal/gateway/profiles/{pid}/viewer-demand",
            headers=gw_headers,
            json={"active": True},
        )
        assert refused.status_code == 200
        assert refused.json()["status"] == "manually_stopped"
        assert refused.json()["waking"] is False


def test_t113_f015_preview_interest_api_respects_disabled_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """t113 AC-003: POST/DELETE /preview/interest forwards active state to
    coordinator, while capture_preview=False keeps effective_active False."""
    app, auth_ctx, gw_token, _data_root = _setup_api_app(tmp_path, monkeypatch)

    with TestClient(app, base_url=auth_ctx.allowed_origin) as client:
        interest_calls = []

        class PreviewCoord:
            async def set_preview_interest(self, pid: str, *, active: bool, ttl_seconds: float | None = None):
                interest_calls.append((pid, active, ttl_seconds))

            def get_last_error(self, *_a, **_kw):
                return None

            def get_search_defaults(self, *_a, **_kw):
                return None

            def get_transport(self, *_a, **_kw):
                return None

            async def get_font_runtime(self, *_a, **_kw):
                return None, []

        app.state.coordinator = PreviewCoord()
        headers = auth_ctx.login_sync(auth_ctx.allowed_origin, client)
        p_enabled = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "prev_on", "capture_preview": True},
        ).json()["id"]
        p_disabled = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "prev_off", "capture_preview": False},
        ).json()["id"]

        r_on = client.post(
            f"/api/v1/profiles/{p_enabled}/preview/interest",
            headers=headers,
            json={"active": True, "ttl_seconds": 15.0},
        )
        assert r_on.status_code == 200
        assert r_on.json()["active"] is True
        assert interest_calls[-1] == (p_enabled, True, 15.0)

        r_off = client.delete(
            f"/api/v1/profiles/{p_enabled}/preview/interest",
            headers=headers,
        )
        assert r_off.status_code == 200
        assert r_off.json()["active"] is False
        assert interest_calls[-1][:2] == (p_enabled, False)

        # Disabled preview must NEVER become effective_active=True even on POST.
        r_denied = client.post(
            f"/api/v1/profiles/{p_disabled}/preview/interest",
            headers=headers,
            json={"active": True},
        )
        assert r_denied.status_code == 200
        assert r_denied.json()["active"] is False
        assert r_denied.json()["capture_preview_enabled"] is False
        assert interest_calls[-1] == (p_disabled, False, None)


@pytest.mark.asyncio
async def test_t113_f014_control_server_cdp_tunnel_toggles_automation_interest(
    tmp_path: Path,
) -> None:
    """t113 AC-008 / f014: real SupervisorControlServer CDP WebSocket tunnel
    sets core.set_automation_interest(True) on connect and clears it on close."""
    import socket as _sock
    import tempfile
    import uvicorn

    token = secrets.token_urlsafe(32)
    token_file = tmp_path / "sup.token"
    token_file.write_text(token, encoding="utf-8")
    token_file.chmod(0o600)

    short_base = Path("/private/tmp") if Path("/private/tmp").is_dir() else tmp_path
    with tempfile.TemporaryDirectory(prefix="cb_s_", dir=short_base) as short_dir:
        socket_root = Path(short_dir) / "s"
        socket_root.mkdir()
        prepare_socket_dir(socket_root, "p1", "inst_1")
        uds_path = agent_socket_path(socket_root, "p1", "inst_1")

        received_upstream = []

        async def echo_cdp(ws):
            async for msg in ws:
                received_upstream.append(msg)
                await ws.send(msg)

        validator = PathValidator(tmp_path / "data")
        core = SupervisorCore(
            SimpleNamespace(validator=validator),
            PortAllocator(30000, 30010),
            None,
            AsyncMock(),
            token_file=token_file,
        )
        core.socket_root = socket_root
        core.sync_consumer_browser_state = AsyncMock()  # type: ignore[method-assign]
        core._sessions["p1"] = ActiveSession(
            "p1", "inst_1", 1, 30005, "browser_c", None,
            desired_state="running", observed_state="running",
        )

        control_app = create_control_app(core, token_file)
        assert not core.get_consumer_interest("p1").automation

        with _sock.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        server = uvicorn.Server(
            uvicorn.Config(control_app, host="127.0.0.1", port=port, log_level="error")
        )
        srv_task = asyncio.create_task(server.serve())
        try:
            async with websockets.unix_serve(echo_cdp, path=str(uds_path)):
                for _ in range(50):
                    if server.started:
                        break
                    await asyncio.sleep(0.02)
                async with websockets.connect(
                    f"ws://127.0.0.1:{port}/supervisor/v1/profiles/p1/cdp",
                    additional_headers={"Authorization": f"Bearer {token}"},
                ) as ws:
                    assert core.get_consumer_interest("p1").automation is True
                    assert core.get_consumer_interest("p1").has_consumer is True
                    await ws.send('{"id":1,"method":"Browser.getVersion"}')
                    assert await ws.recv() == '{"id":1,"method":"Browser.getVersion"}'
                for _ in range(30):
                    if core.get_consumer_interest("p1").automation is False:
                        break
                    await asyncio.sleep(0.01)
                assert core.get_consumer_interest("p1").automation is False
        finally:
            server.should_exit = True
            await srv_task
    assert received_upstream == ['{"id":1,"method":"Browser.getVersion"}']
    core.sync_consumer_browser_state.assert_awaited()


# NOTE (t113 Round 4 f025): retired test_t113_automation_cdp_manually_stopped_returns_4404_over_real_ws
# because its assertion `demand_mock.assert_awaited_once()` tested pre-auth/pre-claim
# demand invocation and omitted active=False release on wake timeout / pre-handoff failure.
# Replaced with explicit precheck, rollback, and wake-fence tests below.
@pytest.mark.asyncio
async def test_t113_f025_automation_cdp_prechecks_never_wake_and_timeout_releases_demand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """t113 AC-005/008 f025: invalid token, control conflict, and manual stop must
    reject BEFORE waking or setting automation=True; wake timeout must release automation=False."""
    import socket as _sock
    import uvicorn
    from pydantic import SecretStr

    app, auth_ctx, gw_token, _data_root = _setup_api_app(tmp_path, monkeypatch)

    with _sock.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    srv_task = asyncio.create_task(server.serve())
    try:
        for _ in range(50):
            if server.started:
                break
            await asyncio.sleep(0.05)

        demand_calls: list[dict[str, object]] = []

        async def _record_demand(
            profile_id: str,
            *,
            viewer_handshake: bool = False,
            automation: bool = False,
            active: bool = True,
        ):
            demand_calls.append(
                {
                    "profile_id": profile_id,
                    "viewer_handshake": viewer_handshake,
                    "automation": automation,
                    "active": active,
                }
            )
            return {"status": "waking", "waking": True}

        app.state.supervisor_token = SecretStr(auth_ctx.supervisor_token)
        app.state.coordinator = SimpleNamespace(
            is_enabled=lambda: True,
            supervisor_url="http://127.0.0.1:9",
            publish_profile_change_later=lambda _pid: None,
            trigger_reconcile=lambda _pid: None,
            request_consumer_demand=_record_demand,
            get_last_error=lambda *_a, **_kw: None,
            get_search_defaults=lambda *_a, **_kw: None,
            get_transport=lambda *_a, **_kw: None,
            get_font_runtime=AsyncMock(return_value=(None, [])),
        )

        sup_headers = {"Authorization": f"Bearer {auth_ctx.supervisor_token}"}
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            headers = await auth_ctx.login_async(f"http://127.0.0.1:{port}", client)
            pid = (
                await client.post(
                    "/api/v1/profiles", headers=headers, json={"name": "f025_guard"}
                )
            ).json()["id"]
            tok_data = (
                await client.post(
                    "/api/v1/automation/tokens",
                    headers=headers,
                    json={"name": "bot", "profile_ids": [pid]},
                )
            ).json()
            token = tok_data["token"]
            token_id = tok_data["id"]
            assert (
                await client.patch(
                    f"/api/v1/profiles/{pid}/runtime/desired-state",
                    headers=headers,
                    json={"desired_state": "running"},
                )
            ).status_code == 202
            assert (
                await client.patch(
                    f"/api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state",
                    headers={**sup_headers, "X-Cbrowser-Intent-Source": "idle_sleep"},
                    json={"desired_state": "stopped"},
                )
            ).status_code == 200

        # 1) Invalid automation token on idle_sleep profile -> HTTP 403/4401, no wake, no demand.
        with pytest.raises((websockets.exceptions.ConnectionClosed, websockets.exceptions.InvalidStatus)) as exc_auth:
            async with websockets.connect(
                f"ws://127.0.0.1:{port}/api/v1/automation/profiles/{pid}/cdp",
                additional_headers={"Authorization": "Bearer invalid-token"},
            ) as ws:
                await asyncio.wait_for(ws.recv(), timeout=5.0)
        if isinstance(exc_auth.value, websockets.exceptions.ConnectionClosed):
            assert exc_auth.value.rcvd is not None and exc_auth.value.rcvd.code == 4401
        else:
            assert exc_auth.value.response.status_code == 403
        assert demand_calls == []

        # 2) Control reclaim-blocked takeover conflict on idle_sleep -> rejected before wake/demand.
        gw_headers = {"Authorization": f"Bearer {gw_token}"}
        await app.state.control_service.claim(pid, token_id, None)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            assert (
                await client.post(
                    f"/api/v1/internal/gateway/profiles/{pid}/control/takeover",
                    headers=gw_headers,
                    json={"source": "gateway", "conn_id": "conn-f025", "input_kind": "key"},
                )
            ).status_code == 200
        with pytest.raises((websockets.exceptions.ConnectionClosed, websockets.exceptions.InvalidStatus)) as exc_conflict:
            async with websockets.connect(
                f"ws://127.0.0.1:{port}/api/v1/automation/profiles/{pid}/cdp",
                additional_headers={"Authorization": f"Bearer {token}"},
            ) as ws:
                await asyncio.wait_for(ws.recv(), timeout=5.0)
        if isinstance(exc_conflict.value, websockets.exceptions.ConnectionClosed):
            assert exc_conflict.value.rcvd is not None and exc_conflict.value.rcvd.code == 4403
        else:
            assert exc_conflict.value.response.status_code == 403
        assert demand_calls == []
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            snap0 = (
                await client.get(
                    "/api/v1/internal/supervisor/state/snapshot", headers=sup_headers
                )
            ).json()
            entry0 = next(item for item in snap0["profiles"] if item["profile_id"] == pid)
            assert entry0["desired_state"] == "stopped"
            assert entry0["desired_state_source"] == "idle_sleep"
            # Manually stop profile & restore control reclaim -> 4404 without calling request_consumer_demand or claim.
            assert (
                await client.post(
                    f"/api/v1/profiles/{pid}/control/restore", headers=headers
                )
            ).status_code == 200
            assert (
                await client.patch(
                    f"/api/v1/profiles/{pid}/runtime/desired-state",
                    headers=headers,
                    json={"desired_state": "stopped"},
                )
            ).status_code == 202
        with pytest.raises(websockets.exceptions.ConnectionClosed) as exc_manual:
            async with websockets.connect(
                f"ws://127.0.0.1:{port}/api/v1/automation/profiles/{pid}/cdp",
                additional_headers={"Authorization": f"Bearer {token}"},
            ) as ws:
                await asyncio.wait_for(ws.recv(), timeout=5.0)
        assert exc_manual.value.rcvd is not None and exc_manual.value.rcvd.code == 4404
        assert demand_calls == []

        # 3) Valid idle_sleep wake timeout (4503) acquires automation=True then releases active=False.
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            assert (
                await client.patch(
                    f"/api/v1/profiles/{pid}/runtime/desired-state",
                    headers=headers,
                    json={"desired_state": "running"},
                )
            ).status_code == 202
            assert (
                await client.patch(
                    f"/api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state",
                    headers={**sup_headers, "X-Cbrowser-Intent-Source": "idle_sleep"},
                    json={"desired_state": "stopped"},
                )
            ).status_code == 200
        monkeypatch.setenv("CBROWSER_WAKE_TIMEOUT_SEC", "0.2")
        with pytest.raises(websockets.exceptions.ConnectionClosed) as exc_timeout:
            async with websockets.connect(
                f"ws://127.0.0.1:{port}/api/v1/automation/profiles/{pid}/cdp",
                additional_headers={"Authorization": f"Bearer {token}"},
            ) as ws:
                await asyncio.wait_for(ws.recv(), timeout=5.0)
        assert exc_timeout.value.rcvd is not None and exc_timeout.value.rcvd.code == 4503
        for _ in range(30):
            if len(demand_calls) >= 2:
                break
            await asyncio.sleep(0.02)
        assert [(c["automation"], c["active"]) for c in demand_calls] == [
            (True, True),
            (True, False),
        ]

        # 4) Running profile whose upstream Supervisor dial fails also releases automation=False.
        demand_calls.clear()
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            assert (
                await client.post(
                    "/api/v1/internal/supervisor/runtimes/bind",
                    params={"profile_id": pid},
                    headers=sup_headers,
                    json={"runtime_instance_id": "inst_f025", "config_version": 1},
                )
            ).status_code == 200
            assert (
                await client.post(
                    "/api/v1/internal/supervisor/runtimes/observed",
                    params={"profile_id": pid},
                    headers=sup_headers,
                    json={
                        "runtime_instance_id": "inst_f025",
                        "observed_state": "running",
                        "config_version": 1,
                    },
                )
            ).status_code == 200

        orig_connect = websockets.connect

        def _broken_upstream(uri, *args, **kwargs):
            if "127.0.0.1:9/" in str(uri):
                raise OSError("supervisor unreachable")
            return orig_connect(uri, *args, **kwargs)

        monkeypatch.setattr("cbrowser.api.v1.automation_router.websockets.connect", _broken_upstream)
        with pytest.raises(websockets.exceptions.ConnectionClosed):
            async with websockets.connect(
                f"ws://127.0.0.1:{port}/api/v1/automation/profiles/{pid}/cdp",
                additional_headers={"Authorization": f"Bearer {token}"},
            ) as ws:
                await asyncio.wait_for(ws.recv(), timeout=5.0)
        for _ in range(30):
            if len(demand_calls) >= 2:
                break
            await asyncio.sleep(0.02)
        assert [(c["automation"], c["active"]) for c in demand_calls] == [
            (True, True),
            (True, False),
        ]

        # 5) Wake after idle_sleep refreshes control_generation when Supervisor emits
        # profile_restart during container startup, so Supervisor never rejects stale gen.
        captured_headers: list[dict[str, str]] = []

        class _FakeUpstreamWs:
            close_code = 1000

            async def send(self, _data):
                return None

            async def close(self):
                return None

            def __aiter__(self):
                return self

            async def __anext__(self):
                raise StopAsyncIteration

        def _capture_upstream(uri, *args, **kwargs):
            if "127.0.0.1:9/" in str(uri):
                captured_headers.append(dict(kwargs.get("additional_headers") or {}))

                async def _conn():
                    return _FakeUpstreamWs()

                return _conn()
            return orig_connect(uri, *args, **kwargs)

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            assert (
                await client.post(
                    "/api/v1/internal/supervisor/runtimes/observed",
                    params={"profile_id": pid},
                    headers=sup_headers,
                    json={
                        "runtime_instance_id": "inst_f025",
                        "observed_state": "stopped",
                        "config_version": 1,
                    },
                )
            ).status_code == 200
            assert (
                await client.patch(
                    f"/api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state",
                    headers={**sup_headers, "X-Cbrowser-Intent-Source": "idle_sleep"},
                    json={"desired_state": "stopped"},
                )
            ).status_code == 200

        async def _simulate_boot_with_restart() -> None:
            for _ in range(50):
                rt_chk = await app.state.profile_service.get_runtime(pid)
                if rt_chk.desired_state == "running":
                    break
                await asyncio.sleep(0.02)
            # Supervisor recovery start bumps generation via profile_restart before reporting running.
            state_restart, _ = await app.state.control_service.handoff(
                pid, "profile_restart"
            )
            assert state_restart.agent_reclaim_allowed is True
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as c2:
                await c2.post(
                    "/api/v1/internal/supervisor/runtimes/bind",
                    params={"profile_id": pid},
                    headers=sup_headers,
                    json={"runtime_instance_id": "inst_f025_wake", "config_version": 1},
                )
                await c2.post(
                    "/api/v1/internal/supervisor/runtimes/observed",
                    params={"profile_id": pid},
                    headers=sup_headers,
                    json={
                        "runtime_instance_id": "inst_f025_wake",
                        "observed_state": "running",
                        "config_version": 1,
                    },
                )

        monkeypatch.setattr("cbrowser.api.v1.automation_router.websockets.connect", _capture_upstream)
        monkeypatch.setenv("CBROWSER_WAKE_TIMEOUT_SEC", "5.0")
        boot_task = asyncio.create_task(_simulate_boot_with_restart())
        try:
            async with websockets.connect(
                f"ws://127.0.0.1:{port}/api/v1/automation/profiles/{pid}/cdp",
                additional_headers={"Authorization": f"Bearer {token}"},
            ) as ws:
                try:
                    await asyncio.wait_for(ws.recv(), timeout=2.0)
                except websockets.exceptions.ConnectionClosed:
                    pass
        finally:
            await boot_task
        assert captured_headers
        latest_ctl = await app.state.control_service.get_state(pid)
        assert captured_headers[0]["X-cbrowser-Control-Generation"] == str(latest_ctl.generation)
    finally:
        server.should_exit = True
        await srv_task


def test_t113_f026_wake_cannot_override_manual_stop_or_stale_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """t113 AC-005 f026: source=wake never overrides manual stop or stale intent_generation."""
    app, auth_ctx, gw_token, _data_root = _setup_api_app(tmp_path, monkeypatch)
    sup_headers = {"Authorization": f"Bearer {auth_ctx.supervisor_token}"}

    with TestClient(app, base_url=auth_ctx.allowed_origin) as client:
        headers = auth_ctx.login_sync(auth_ctx.allowed_origin, client)
        pid = client.post("/api/v1/profiles", headers=headers, json={"name": "wake_fence"}).json()["id"]

        assert (
            client.patch(
                f"/api/v1/profiles/{pid}/runtime/desired-state",
                headers=headers,
                json={"desired_state": "stopped"},
            ).status_code
            == 202
        )
        # Wake against manual stop MUST be ignored.
        client.patch(
            f"/api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state",
            headers={**sup_headers, "X-Cbrowser-Intent-Source": "wake"},
            json={"desired_state": "running"},
        )
        snap = client.get("/api/v1/internal/supervisor/state/snapshot", headers=sup_headers).json()
        entry = next(item for item in snap["profiles"] if item["profile_id"] == pid)
        assert entry["desired_state"] == "stopped"
        assert entry["desired_state_source"] == "manual"

        # Transition running -> idle_sleep, then verify generation fence on wake.
        client.patch(
            f"/api/v1/profiles/{pid}/runtime/desired-state",
            headers=headers,
            json={"desired_state": "running"},
        )
        client.patch(
            f"/api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state",
            headers={**sup_headers, "X-Cbrowser-Intent-Source": "idle_sleep"},
            json={"desired_state": "stopped"},
        )
        snap_sleep = client.get(
            "/api/v1/internal/supervisor/state/snapshot", headers=sup_headers
        ).json()
        entry_sleep = next(item for item in snap_sleep["profiles"] if item["profile_id"] == pid)
        gen_sleep = entry_sleep["intent_generation"]

        client.patch(
            f"/api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state",
            headers={
                **sup_headers,
                "X-Cbrowser-Intent-Source": "wake",
                "X-Cbrowser-Expected-Intent-Generation": str(gen_sleep - 1),
            },
            json={"desired_state": "running"},
        )
        snap_stale = client.get(
            "/api/v1/internal/supervisor/state/snapshot", headers=sup_headers
        ).json()
        entry_stale = next(item for item in snap_stale["profiles"] if item["profile_id"] == pid)
        assert entry_stale["desired_state"] == "stopped"
        assert entry_stale["desired_state_source"] == "idle_sleep"

        client.patch(
            f"/api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state",
            headers={
                **sup_headers,
                "X-Cbrowser-Intent-Source": "wake",
                "X-Cbrowser-Expected-Intent-Generation": str(gen_sleep),
            },
            json={"desired_state": "running"},
        )
        snap_ok = client.get(
            "/api/v1/internal/supervisor/state/snapshot", headers=sup_headers
        ).json()
        entry_ok = next(item for item in snap_ok["profiles"] if item["profile_id"] == pid)
        assert entry_ok["desired_state"] == "running"
        assert entry_ok["desired_state_source"] == "wake"


@pytest.mark.asyncio
async def test_t113_f030_gateway_handshake_failure_and_concurrent_waiters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """t113 AC-004 f030: ws.prepare failure during handshake must release viewer demand,
    and one concurrent waiter timing out must not send active=False while a sibling handshakes."""
    import aiohttp
    from aiohttp import web
    from cbrowser.stream_agent.protocol import (
        AgentRegisterEnvelope,
        AgentRegisterPayload,
        GatewayRegisterResponse,
    )
    from test_gateway_fixtures import GatewayHarness

    demand_calls: list[bool] = []
    harness = GatewayHarness(tmp_path)

    async def handle_demand(request: web.Request) -> web.Response:
        body = await request.json()
        active = bool(body.get("active"))
        demand_calls.append(active)
        return web.json_response(
            {
                "profile_id": request.match_info["profile_id"],
                "stream_requested": active,
                "status": "waking" if active else "idle",
                "waking": False,
            }
        )

    harness.api_service.app.router.add_post(
        "/api/v1/internal/gateway/profiles/{profile_id}/viewer-demand",
        handle_demand,
    )
    await harness.start()
    try:
        pid = "prof-f030"
        inst = "inst-f030"
        harness.api_service.set_profile_runtime(pid, inst, "running")
        monkeypatch.setenv("CBROWSER_STREAM_DEMAND_TIMEOUT_SEC", "0.5")

        async with aiohttp.ClientSession() as session:
            # 1) Concurrent handshaking waiters: waiter 1 times out while waiter 2 is still waiting.
            async def dial_expect_503():
                with pytest.raises(aiohttp.WSServerHandshakeError) as exc:
                    await session.ws_connect(
                        f"{harness.ws_url}/stream/{pid}/signal",
                        headers=harness.viewer_headers(pid),
                    )
                assert exc.value.status == 503

            t1 = asyncio.create_task(dial_expect_503())
            for _ in range(30):
                if len(demand_calls) >= 1:
                    break
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.2)
            t2 = asyncio.create_task(dial_expect_503())

            # Wait for t1 alone to time out while t2 is still handshaking.
            try:
                await t1
                assert demand_calls == [True, True]
            finally:
                await t2
            assert demand_calls == [True, True, False]

            # 2) ws.prepare failure after agent ready releases demand via active=False.
            demand_calls.clear()
            ws_agent = await session.ws_connect(
                f"{harness.ws_url}/stream/agent/register?profile_id={pid}&runtime_instance_id={inst}",
                headers={"Authorization": "Bearer " + harness.agent_credentials.token_for(pid, inst)},
            )
            await ws_agent.send_str(
                AgentRegisterEnvelope(
                    profile_id=pid,
                    runtime_instance_id=inst,
                    payload=AgentRegisterPayload(
                        hostname="host-1",
                        profile_id=pid,
                        runtime_instance_id=inst,
                        udp_port=30006,
                        selkies_version="2.2.1",
                        runtime_state="ready",
                        config_version=1,
                    ),
                ).model_dump_json()
            )
            assert GatewayRegisterResponse.model_validate_json((await ws_agent.receive()).data).status == "ok"

            async def failing_prepare(self, request):  # noqa: ARG001
                raise ConnectionResetError("aborted upgrade")

            monkeypatch.setattr(web.WebSocketResponse, "prepare", failing_prepare)
            with pytest.raises(aiohttp.ClientError):
                await session.ws_connect(
                    f"{harness.ws_url}/stream/{pid}/signal",
                    headers=harness.viewer_headers(pid),
                )
            for _ in range(30):
                if demand_calls == [True, False]:
                    break
                await asyncio.sleep(0.02)
            assert demand_calls == [True, False]
            await ws_agent.close()
    finally:
        await harness.stop()


@pytest.mark.asyncio
async def test_t113_control_server_cdp_waits_for_late_agent_uds_socket() -> None:
    """t113 AC-005/008: pure-browser startup marks running before Agent UDS bind
    finishes; Supervisor /cdp waits briefly for agent.sock instead of failing 1011."""
    import shutil
    import socket as _sock
    import tempfile
    import threading
    import uvicorn
    from cbrowser.runtime_agent.socket_root import agent_socket_path, prepare_socket_dir
    from cbrowser.supervisor.control_server import create_control_app
    from cbrowser.supervisor.core import ActiveSession
    from cbrowser.supervisor.path_validator import PathValidator

    short = Path(tempfile.mkdtemp(prefix="cbrowser-t113-uds-", dir="/tmp"))
    try:
        tok = "sup-tok-uds-wait-" + "a" * 32
        tok_file = short / "sup.tok"
        tok_file.write_text(tok, encoding="utf-8")
        tok_file.chmod(0o600)
        socket_root = short / "socks"
        socket_root.mkdir(parents=True)

        core = SimpleNamespace(
            _sessions={
                "p1": ActiveSession(
                    "p1", "inst1", 1, 30005, "bcid", None, desired_state="running", observed_state="running"
                )
            },
            _cdp_tunnel_counts={},
            socket_root=socket_root,
            docker=SimpleNamespace(validator=PathValidator(short)),
        )
        with _sock.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        srv = uvicorn.Server(uvicorn.Config(create_control_app(core, tok_file), host="127.0.0.1", port=port, log_level="error"))
        srv_task = asyncio.create_task(srv.serve())
        stop_evt = threading.Event()
        uds_thread: threading.Thread | None = None
        try:
            for _ in range(50):
                if srv.started:
                    break
                await asyncio.sleep(0.05)

            async def _delayed_bind() -> None:
                nonlocal uds_thread
                await asyncio.sleep(0.25)
                prepare_socket_dir(socket_root, "p1", "inst1")
                sock_path = agent_socket_path(socket_root, "p1", "inst1")
                sock_path.parent.mkdir(parents=True, exist_ok=True)
                ready = threading.Event()

                async def _serve_echo():
                    async def _handler(ws):
                        async for msg in ws:
                            await ws.send(msg)

                    async with websockets.unix_serve(_handler, str(sock_path)):
                        ready.set()
                        await asyncio.to_thread(stop_evt.wait)

                uds_thread = threading.Thread(target=lambda: asyncio.run(_serve_echo()), daemon=True)
                uds_thread.start()
                assert await asyncio.to_thread(ready.wait, 5.0)

            binder = asyncio.create_task(_delayed_bind())
            try:
                async with websockets.connect(
                    f"ws://127.0.0.1:{port}/supervisor/v1/profiles/p1/cdp",
                    additional_headers={"Authorization": f"Bearer {tok}"},
                ) as ws:
                    await ws.send("ping-uds")
                    assert await asyncio.wait_for(ws.recv(), timeout=5.0) == "ping-uds"
            finally:
                await binder
        finally:
            stop_evt.set()
            if uds_thread is not None:
                uds_thread.join(timeout=5.0)
            srv.should_exit = True
            await srv_task
    finally:
        shutil.rmtree(short, ignore_errors=True)


@pytest.mark.asyncio
async def test_t113_gateway_notifies_viewer_demand_when_agent_already_connected(
    tmp_path: Path,
) -> None:
    """Connecting viewer must wake/unfreeze Browser even when Stream Agent is already running."""
    import asyncio
    import json
    import aiohttp
    from aiohttp import web
    from cbrowser.stream_agent.protocol import (
        AgentRegisterEnvelope,
        AgentRegisterPayload,
        GatewayRegisterResponse,
    )
    from test_gateway_fixtures import GatewayHarness

    demand_calls: list[bool] = []
    harness = GatewayHarness(tmp_path)

    async def handle_demand(request: web.Request) -> web.Response:
        body = await request.json()
        demand_calls.append(bool(body.get("active")))
        return web.json_response(
            {
                "profile_id": request.match_info["profile_id"],
                "stream_requested": False,
                "status": "ready",
                "waking": False,
            }
        )

    harness.api_service.app.router.add_post(
        "/api/v1/internal/gateway/profiles/{profile_id}/viewer-demand",
        handle_demand,
    )
    await harness.start()
    try:
        pid = "prof-viewer-wake"
        inst = "inst-viewer-wake"
        harness.api_service.set_profile_runtime(pid, inst, "running")
        async with aiohttp.ClientSession() as session:
            ws_agent = await session.ws_connect(
                f"{harness.ws_url}/stream/agent/register?profile_id={pid}&runtime_instance_id={inst}",
                headers={
                    "Authorization": "Bearer "
                    + harness.agent_credentials.token_for(pid, inst)
                },
            )
            await ws_agent.send_str(
                AgentRegisterEnvelope(
                    profile_id=pid,
                    runtime_instance_id=inst,
                    payload=AgentRegisterPayload(
                        hostname="host-1",
                        profile_id=pid,
                        runtime_instance_id=inst,
                        udp_port=30005,
                        selkies_version="2.2.1",
                        runtime_state="ready",
                        config_version=1,
                    ),
                ).model_dump_json()
            )
            ack = GatewayRegisterResponse.model_validate_json((await ws_agent.receive()).data)
            assert ack.status == "ok"

            ws_viewer = await session.ws_connect(
                f"{harness.ws_url}/stream/{pid}/signal",
                headers=harness.viewer_headers(pid),
            )
            open_msg = json.loads((await ws_agent.receive()).data)
            assert open_msg["type"] == "open"
            assert demand_calls == [True]
            await ws_viewer.close()
            close_msg = json.loads((await ws_agent.receive()).data)
            assert close_msg["type"] == "close"
            for _ in range(50):
                if demand_calls == [True, False]:
                    break
                await asyncio.sleep(0.02)
            assert demand_calls == [True, False]
            await ws_agent.close()
    finally:
        await harness.stop()


@pytest.mark.asyncio
async def test_t113_control_server_cdp_waits_for_late_agent_uds_socket() -> None:
    """t113 AC-005/008: pure-browser startup marks running before Agent UDS bind
    finishes; Supervisor /cdp waits briefly for agent.sock instead of failing 1011."""
    import shutil
    import socket as _sock
    import tempfile
    import threading
    import uvicorn
    from cbrowser.runtime_agent.socket_root import agent_socket_path, prepare_socket_dir
    from cbrowser.supervisor.control_server import create_control_app
    from cbrowser.supervisor.core import ActiveSession
    from cbrowser.supervisor.path_validator import PathValidator

    short = Path(tempfile.mkdtemp(prefix="cbrowser-t113-uds-", dir="/tmp"))
    try:
        tok = "sup-tok-uds-wait-" + "a" * 32
        tok_file = short / "sup.tok"
        tok_file.write_text(tok, encoding="utf-8")
        tok_file.chmod(0o600)
        socket_root = short / "socks"
        socket_root.mkdir(parents=True)

        core = SimpleNamespace(
            _sessions={
                "p1": ActiveSession(
                    "p1", "inst1", 1, 30005, "bcid", None, desired_state="running", observed_state="running"
                )
            },
            _cdp_tunnel_counts={},
            socket_root=socket_root,
            docker=SimpleNamespace(validator=PathValidator(short)),
        )
        with _sock.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        srv = uvicorn.Server(uvicorn.Config(create_control_app(core, tok_file), host="127.0.0.1", port=port, log_level="error"))
        srv_task = asyncio.create_task(srv.serve())
        stop_evt = threading.Event()
        uds_thread: threading.Thread | None = None
        try:
            for _ in range(50):
                if srv.started:
                    break
                await asyncio.sleep(0.05)

            async def _delayed_bind() -> None:
                nonlocal uds_thread
                await asyncio.sleep(0.25)
                prepare_socket_dir(socket_root, "p1", "inst1")
                sock_path = agent_socket_path(socket_root, "p1", "inst1")
                sock_path.parent.mkdir(parents=True, exist_ok=True)
                ready = threading.Event()

                async def _serve_echo():
                    async def _handler(ws):
                        async for msg in ws:
                            await ws.send(msg)

                    async with websockets.unix_serve(_handler, str(sock_path)):
                        ready.set()
                        await asyncio.to_thread(stop_evt.wait)

                uds_thread = threading.Thread(target=lambda: asyncio.run(_serve_echo()), daemon=True)
                uds_thread.start()
                assert await asyncio.to_thread(ready.wait, 5.0)

            binder = asyncio.create_task(_delayed_bind())
            try:
                async with websockets.connect(
                    f"ws://127.0.0.1:{port}/supervisor/v1/profiles/p1/cdp",
                    additional_headers={"Authorization": f"Bearer {tok}"},
                ) as ws:
                    await ws.send("ping-uds")
                    assert await asyncio.wait_for(ws.recv(), timeout=5.0) == "ping-uds"
            finally:
                await binder
        finally:
            stop_evt.set()
            if uds_thread is not None:
                uds_thread.join(timeout=5.0)
            srv.should_exit = True
            await srv_task
    finally:
        shutil.rmtree(short, ignore_errors=True)
