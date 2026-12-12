"""t0372 regression tests: core hub decoupling, Zygote image isolation, unified chrome-import CLI, and doc/link integrity."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

from cbrowser.agent_executor import transport as exec_transport
from cbrowser.agent_executor.chrome_import_ops import execute_chrome_import_command
from cbrowser.agent_executor.cli import amain, build_subcommand_parser
from cbrowser.agent_executor.control_client import ControlPlaneClient
from cbrowser.agent_executor.skill_guide import SKILL_GUIDE_TEXT
from cbrowser.next_core import cdp_rpc, decode_surface_packet, encode_audio_packet, encode_surface_packet
from cbrowser.next_core.asgi_app import create_asgi_app
from cbrowser.next_core.control_server import (
    SingleCoreControlHub,
    _serialize_proxy as hub_serialize_proxy,
    format_error_response as hub_format_error,
)
from cbrowser.next_core.serializers import (
    _serialize_proxy as ser_serialize_proxy,
    format_error_response as ser_format_error,
)
from cbrowser.next_core.surface_stream import (
    DirtyRect,
    SurfaceSessionController,
    decode_audio_packet,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _seed_chrome_bookmarks_dir(root: Path) -> Path:
    chrome_dir = root / "ChromeUserData"
    info_cache: dict[str, Any] = {}
    for idx, (prof_dir, disp_name, email) in enumerate(
        (
            ("Default", "Work", "work@example.com"),
            ("Profile 1", "Shop", "shop@example.com"),
        )
    ):
        (chrome_dir / prof_dir).mkdir(parents=True, exist_ok=True)
        info_cache[prof_dir] = {"name": disp_name, "user_name": email, "last_used": idx == 0}
        (chrome_dir / prof_dir / "Bookmarks").write_text(
            json.dumps(
                {
                    "version": 1,
                    "roots": {
                        "bookmark_bar": {"children": [{"type": "url", "name": f"Example-{idx}", "url": f"https://example{idx}.com"}]},
                        "other": {"children": []},
                        "synced": {"children": []},
                    },
                }
            ),
            encoding="utf-8",
        )
    (chrome_dir / "Local State").write_text(
        json.dumps({"profile": {"info_cache": info_cache}}),
        encoding="utf-8",
    )
    (chrome_dir / "Last Version").write_text("158.0.0.0", encoding="utf-8")
    return chrome_dir


def test_guest_daemon_imports_and_cli_isolated_without_core_or_shared(tmp_path: Path) -> None:
    """Mirror Dockerfile.zygote's next_core-only copy and ensure heavy core modules never load."""
    pkg_dir = tmp_path / "cbrowser"
    pkg_dir.mkdir()
    shutil.copy2(REPO_ROOT / "src" / "backend" / "cbrowser" / "__init__.py", pkg_dir / "__init__.py")
    shutil.copytree(
        REPO_ROOT / "src" / "backend" / "cbrowser" / "next_core",
        pkg_dir / "next_core",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    script = (
        "import sys\n"
        "import cbrowser.next_core.guest_daemon as gd\n"
        "from cbrowser.next_core import encode_surface_packet, encode_audio_packet\n"
        "forbidden = [m for m in (\n"
        "    'cbrowser.next_core.control_server',\n"
        "    'cbrowser.next_core.state_store',\n"
        "    'cbrowser.next_core.sandbox_zygote',\n"
        "    'cbrowser.next_core.asgi_app',\n"
        "    'cbrowser.next_core.storage_cow',\n"
        "    'cbrowser.shared',\n"
        ") if m in sys.modules]\n"
        "assert not forbidden, f'unexpected modules imported: {forbidden}'\n"
        "assert hasattr(gd, 'GuestSandboxDaemon')\n"
        "assert callable(encode_surface_packet) and callable(encode_audio_packet)\n"
        "print('OK')\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(tmp_path)
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, check=False)
    assert proc.returncode == 0, f"stderr: {proc.stderr}\nstdout: {proc.stdout}"
    assert proc.stdout.strip() == "OK"

    # Also verify guest_daemon CLI entry actually executes inside the isolated tree.
    font_mount = tmp_path / "font_mount"
    font_mount.mkdir()
    (font_mount / "Test.ttf").write_bytes(b"TTF")
    user_data_dir = tmp_path / "guest_user_data"
    user_data_dir.mkdir()
    fontconfig_out = tmp_path / "fonts.conf"
    cli_env = {**env, "HOME": str(tmp_path / "guest_home")}
    cli_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "cbrowser.next_core.guest_daemon",
            "prepare-profile",
            "--user-data-dir",
            str(user_data_dir),
            "--font-mount",
            str(font_mount),
            "--fontconfig-out",
            str(fontconfig_out),
        ],
        capture_output=True,
        text=True,
        env=cli_env,
        check=False,
    )
    assert cli_proc.returncode == 0, cli_proc.stderr
    assert json.loads(cli_proc.stdout)["prepared"] is True
    assert fontconfig_out.is_file()


def test_surface_stream_codecs_and_reexports_roundtrip() -> None:
    ctrl = SurfaceSessionController(remote_width=64, remote_height=64)
    ctrl.attach_viewer("viewer-1")
    pkt = ctrl.compose_next_frame([DirtyRect(x=0, y=0, width=2, height=2, raw_rgba=b"\x01\x02\x03\xff" * 4)])
    assert pkt is not None
    wire = encode_surface_packet(pkt)
    decoded = decode_surface_packet(wire)
    assert decoded.frame_seq == pkt.frame_seq
    assert decoded.tiles[0][:4] == (0, 0, 2, 2)

    wire_audio, audible = encode_audio_packet(seq=7, pcm_s16le=b"\x10\x27" * 32, sample_rate=24000, channels=1)
    assert audible is True
    audio_pkt = decode_audio_packet(wire_audio)
    assert audio_pkt.seq == 7
    assert audio_pkt.pcm_s16le == b"\x10\x27" * 32

    assert hub_format_error is ser_format_error
    assert hub_serialize_proxy is ser_serialize_proxy


def test_shared_cdp_rpc_and_transport_facade() -> None:
    assert exec_transport.CdpClient is cdp_rpc.CdpClient
    assert exec_transport.CdpError is cdp_rpc.CdpError
    assert exec_transport.CdpTimeoutError is cdp_rpc.CdpTimeoutError
    assert exec_transport.CdpDisconnectedError is cdp_rpc.CdpDisconnectedError
    assert exec_transport.TunnelRejectedError is cdp_rpc.TunnelRejectedError

    assert cdp_rpc.decode_cdp_json_text('{"id": 1, "result": {}}') == {"id": 1, "result": {}}
    assert cdp_rpc.decode_cdp_json_text("not json") is None
    assert cdp_rpc.decode_cdp_json_text("[1, 2]") is None

    class _FakeBridge:
        def __init__(self, responses: list[Any]) -> None:
            self.incoming: asyncio.Queue[Any] = asyncio.Queue()
            for item in responses:
                self.incoming.put_nowait(item)
            self.sent: list[dict[str, Any]] = []

        async def send_text(self, payload: str) -> None:
            self.sent.append(json.loads(payload))

    class _FakeWs:
        def __init__(self, frames: list[str], *, block_after: bool = False) -> None:
            self._frames = iter(frames)
            self._block_after = block_after
            self.sent: list[dict[str, Any]] = []

        async def send(self, payload: str) -> None:
            self.sent.append(json.loads(payload))

        async def recv(self) -> str:
            nxt = next(self._frames, None)
            if nxt is None:
                if self._block_after:
                    await asyncio.sleep(5.0)
                raise RuntimeError("closed")
            return nxt

    async def _exercise() -> None:
        ok_bridge = _FakeBridge([{"event": "cdp_message", "data": json.dumps({"id": 9, "result": {"ok": True}})}])
        res = await cdp_rpc.bridge_cdp_call(ok_bridge, 9, "Target.getTargets", timeout=2.0)
        assert res == {"ok": True}

        err_bridge = _FakeBridge(
            [{"event": "cdp_message", "data": json.dumps({"id": 10, "error": {"code": -32000, "message": "boom"}})}]
        )
        with pytest.raises(cdp_rpc.CdpError, match="boom"):
            await cdp_rpc.bridge_cdp_call(err_bridge, 10, "Runtime.evaluate", timeout=2.0)

        closed_bridge = _FakeBridge([{"event": "cdp_closed"}])
        with pytest.raises(cdp_rpc.CdpDisconnectedError):
            await cdp_rpc.bridge_cdp_call(closed_bridge, 11, "Runtime.evaluate", timeout=2.0)

        timeout_bridge = _FakeBridge([])
        with pytest.raises(cdp_rpc.CdpTimeoutError):
            await cdp_rpc.bridge_cdp_call(timeout_bridge, 12, "Runtime.evaluate", timeout=0.05)

        # Direct ws_cdp_call: ignores unrelated event & wrong id, returns matching id
        ws_ok = _FakeWs(
            [
                json.dumps({"method": "Target.targetCreated", "params": {}}),
                json.dumps({"id": 999, "result": {"ignored": True}}),
                json.dumps({"id": 5, "result": {"targetId": "t-1"}}),
            ]
        )
        ws_res = await cdp_rpc.ws_cdp_call(ws_ok, 5, "Target.createTarget", {"url": "about:blank"}, timeout=2.0)
        assert ws_res == {"id": 5, "result": {"targetId": "t-1"}}

        ws_err = _FakeWs([json.dumps({"id": 6, "error": {"code": -32000, "message": "ws_fail"}})])
        err_resp = await cdp_rpc.ws_cdp_call(ws_err, 6, "Runtime.evaluate", timeout=2.0)
        assert err_resp["error"]["message"] == "ws_fail"

        ws_to = _FakeWs([], block_after=True)
        with pytest.raises(cdp_rpc.CdpTimeoutError):
            await cdp_rpc.ws_cdp_call(ws_to, 7, "Runtime.evaluate", timeout=0.05)

        ws_disc = _FakeWs([])
        with pytest.raises(RuntimeError, match="closed"):
            await cdp_rpc.ws_cdp_call(ws_disc, 8, "Runtime.evaluate", timeout=0.5)

    asyncio.run(_exercise())


@pytest.mark.asyncio
async def test_asgi_and_control_hub_parity_after_module_split(tmp_path: Path) -> None:
    app = create_asgi_app(data_root=tmp_path / "data", admin_credential="secret-pass-123")
    transport = httpx.ASGITransport(app=app)
    origin = "http://127.0.0.1:56661"

    async with httpx.AsyncClient(base_url=origin, transport=transport, trust_env=False) as client:
        unauth = await client.get("/api/v1/profiles")
        assert unauth.status_code == 401
        assert unauth.json()["error"] == "unauthorized"

        login = await client.post("/api/v1/auth/login", json={"password": "secret-pass-123"}, headers={"Origin": origin})
        assert login.status_code == 200
        csrf = login.json()["csrf_token"]
        headers = {"Origin": origin, "X-CSRF-Token": csrf}

        created = await client.post(
            "/api/v1/profiles",
            json={"name": "Split-Test", "fingerprint_platform": "macos"},
            headers=headers,
        )
        assert created.status_code == 201
        pid = created.json()["profile_id"]

        bad_patch = await client.patch(f"/api/v1/profiles/{pid}", json={"unknown_field": True}, headers=headers)
        assert bad_patch.status_code == 422
        assert bad_patch.json()["error"] == "validation_error"

        col = await client.get("/api/v1/profiles/collection", params={"platform": "macos"})
        assert col.status_code == 200
        assert col.json()["total"] == 1
        assert isinstance(app.hub, SingleCoreControlHub)


@pytest.mark.asyncio
async def test_cli_rejects_os_linux_and_accepts_windows_macos() -> None:
    parser = build_subcommand_parser()
    for plat in ("windows", "macos"):
        parsed = parser.parse_args(["profiles", "create", "--name", "P1", "--os", plat])
        assert parsed.fingerprint_platform == plat

    with pytest.raises(SystemExit) as exc_info:
        await amain(["profiles", "create", "--name", "P1", "--os", "linux"])
    assert exc_info.value.code == 2

    with pytest.raises(SystemExit) as exc_imp:
        await amain(["chrome-import", "export", "--profile", "Default", "--platform", "linux"])
    assert exc_imp.value.code == 2


def test_live_asgi_amain_stale_cache_base_url_and_script_thin_forwarding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exercise real cli.amain and scripts/import_chrome_to_container.py against live dual-port ASGI."""
    chrome_dir = _seed_chrome_bookmarks_dir(tmp_path)
    pw_file = tmp_path / "admin_password"
    pw_file.write_text("live-pass-372\n", encoding="utf-8")
    os.chmod(pw_file, 0o600)

    xdg_cache = tmp_path / "xdg_cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(xdg_cache))
    ctrl_port = _free_port()
    imp_port = _free_port()
    origin = f"http://127.0.0.1:{ctrl_port}"
    monkeypatch.setenv("CBROWSER_BASE_URL", origin)

    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="live-pass-372",
        allowed_origin=origin,
        import_port=imp_port,
    )
    app.hub.store.create_profile(name="US-Shop-01", fingerprint_platform="macos")
    live_prof = app.hub.store.create_profile(name="Live-Env", fingerprint_platform="windows")
    app.hub.store.transition_runtime(
        live_prof.profile_id,
        desired_state="running",
        observed_state="running",
        runtime_instance_id="rt-live-1",
    )

    # Pre-seed a STALE cached session token for `origin` in admin_session.json (reproduces t0372_code_f0001).
    sess_file = xdg_cache / "cbrowser" / "admin_session.json"
    sess_file.parent.mkdir(parents=True, exist_ok=True)
    sess_file.write_text(
        json.dumps(
            {
                "version": 1,
                "sessions": {origin: {"session_token": "stale_tok", "csrf_token": "stale_csrf", "updated_at": 1}},
            }
        ),
        encoding="utf-8",
    )

    srv_ctrl = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=ctrl_port, log_level="warning"))
    srv_imp = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=imp_port, log_level="warning"))
    t1 = threading.Thread(target=srv_ctrl.run, daemon=True)
    t2 = threading.Thread(target=srv_imp.run, daemon=True)
    t1.start()
    t2.start()
    while not (srv_ctrl.started and srv_imp.started):
        time.sleep(0.05)

    try:
        # 1) cli.amain with --target new, stale session cache, and CBROWSER_BASE_URL (no --control-url/--base-url)
        rc_new = asyncio.run(
            amain(
                [
                    "chrome-import",
                    "export",
                    "--chrome-user-data-dir",
                    str(chrome_dir),
                    "--profile",
                    "Default",
                    "--target",
                    "new",
                    "--name",
                    "StaleCache-New",
                    "--direct-egress-confirmed",
                    "--no-cookies",
                    "--no-local-storage",
                    "--no-indexed-db",
                    "--no-preferences",
                    "--import-url",
                    f"http://127.0.0.1:{imp_port}/api/v1/import-jobs",
                    "--password-file",
                    str(pw_file),
                    "--wait-timeout",
                    "20",
                ]
            )
        )
        assert rc_new == 0
        out_new = json.loads(capsys.readouterr().out)
        assert out_new["submitted"] is True
        assert out_new["job_final"]["status"] == "complete"
        assert any(p.name == "StaleCache-New" for p in app.hub.store.profiles.values())

        # 2) scripts/import_chrome_to_container.py unpatched thin-forwarding export path (#1 stopped & Live-Env blocked)
        spec = importlib.util.spec_from_file_location(
            "t0372_script_thin_forwarding",
            REPO_ROOT / "scripts" / "import_chrome_to_container.py",
        )
        assert spec is not None and spec.loader is not None
        script_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script_mod)

        rc_scr_ok = script_mod.main(
            [
                "export",
                "--chrome-user-data-dir",
                str(chrome_dir),
                "--profile",
                "Profile 1",
                "--env",
                "#1",
                "--no-cookies",
                "--no-local-storage",
                "--no-indexed-db",
                "--no-preferences",
                "--control-url",
                origin,
                "--import-url",
                f"http://127.0.0.1:{imp_port}/api/v1/import-jobs",
                "--password-file",
                str(pw_file),
                "--wait-timeout",
                "20",
            ]
        )
        assert rc_scr_ok == 0
        out_scr_ok = json.loads(capsys.readouterr().out)
        assert out_scr_ok["submitted"] is True
        assert out_scr_ok["job_final"]["status"] in {"complete", "partial"}

        rc_scr_live = script_mod.main(
            [
                "export",
                "--chrome-user-data-dir",
                str(chrome_dir),
                "--profile",
                "Default",
                "--env",
                "Live-Env",
                "--no-cookies",
                "--control-url",
                origin,
                "--password-file",
                str(pw_file),
            ]
        )
        assert rc_scr_live == 2
        assert json.loads(capsys.readouterr().out)["error"] == "target_not_stopped"
    finally:
        srv_ctrl.should_exit = True
        srv_imp.should_exit = True
        t1.join(timeout=5)
        t2.join(timeout=5)


@pytest.mark.asyncio
async def test_chrome_import_wait_states_no_wait_timeout_and_prechecks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pw_file = tmp_path / "admin_pw"
    pw_file.write_text("secret-pass-123\n", encoding="utf-8")
    sess_cache = tmp_path / "sess_cache.json"

    profiles = [
        {"profile_id": "prf_1", "display_number": 1, "name": "US-Shop-01", "observed_state": "stopped"},
        {"profile_id": "prf_2", "display_number": 2, "name": "Live-Env", "observed_state": "running"},
        {"profile_id": "prf_3", "display_number": 3, "name": "Dup-Name", "observed_state": "stopped"},
        {"profile_id": "prf_4", "display_number": 4, "name": "Dup-Name", "observed_state": "stopped"},
    ]
    poll_seq: list[str] = ["running", "running", "complete"]
    polls_seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(
                200,
                json={"authenticated": True, "csrf_token": "csrf_tok_1"},
                headers={"Set-Cookie": "cbrowser_session=sess_tok_1; Path=/; HttpOnly"},
            )
        if request.url.path == "/api/v1/auth/me":
            return httpx.Response(200, json={"authenticated": True, "csrf_token": "csrf_tok_1"})
        if request.url.path == "/api/v1/profiles":
            return httpx.Response(200, json=profiles)
        if request.url.path.startswith("/api/v1/profiles/"):
            pid = request.url.path.rsplit("/", 1)[-1]
            for row in profiles:
                if row["profile_id"] == pid:
                    return httpx.Response(200, json=row)
            return httpx.Response(404, json={"error": "not_found", "message": "missing", "retryable": False})
        if request.url.path == "/api/v1/import-jobs/imp_to":
            return httpx.Response(200, json={"job_id": "imp_to", "status": "running"})
        if request.url.path.startswith("/api/v1/import-jobs/"):
            status = poll_seq.pop(0) if poll_seq else "complete"
            polls_seen.append(status)
            return httpx.Response(200, json={"job_id": request.url.path.rsplit("/", 1)[-1], "status": status})
        return httpx.Response(404, json={"error": "not_found", "message": "no route", "retryable": False})

    # Make poll_interval tiny so real multi-round "running -> running -> complete" executes instantly.
    orig_wait = ControlPlaneClient.wait_for_import_job

    async def fast_wait(
        self: ControlPlaneClient,
        job_id: str,
        *,
        timeout_seconds: float = 600.0,
        poll_interval: float = 3.0,
    ) -> dict[str, Any]:
        del poll_interval
        return await orig_wait(self, job_id, timeout_seconds=timeout_seconds, poll_interval=0.005)

    monkeypatch.setattr(ControlPlaneClient, "wait_for_import_job", fast_wait)
    transport = httpx.MockTransport(handler)
    parser = build_subcommand_parser()

    # 1) Multi-round polling running -> running -> complete
    captured: list[Any] = []
    args_ok = parser.parse_args(
        ["chrome-import", "export", "--profile", "Default", "--env", "#1", "--confirm-keychain", "--password-file", str(pw_file)]
    )
    rc_ok = await execute_chrome_import_command(
        args_ok,
        run_export_fn=lambda opts: (
            captured.append(opts)
            or {"submitted": True, "http_status": 201, "response": {"job_id": "imp_42", "status": "running"}}
        ),
        transport=transport,
        session_cache_path=sess_cache,
    )
    assert rc_ok == 0
    assert polls_seen == ["running", "running", "complete"]
    assert captured[0].profile_id == "prf_1"
    assert json.loads(capsys.readouterr().out)["job_final"]["status"] == "complete"

    # 2) partial succeeds (rc == 0); cancelled & failed fail (rc == 1); --no-wait skips polling
    for terminal, expected_rc in (("partial", 0), ("failed", 1), ("cancelled", 1)):
        poll_seq.clear()
        poll_seq.append(terminal)
        args_t = parser.parse_args(
            ["chrome-import", "export", "--profile", "Default", "--env", "#1", "--no-cookies", "--password-file", str(pw_file)]
        )
        rc_t = await execute_chrome_import_command(
            args_t,
            run_export_fn=lambda _o: {"submitted": True, "http_status": 201, "response": {"job_id": "imp_t", "status": "running"}},
            transport=transport,
            session_cache_path=sess_cache,
        )
        assert rc_t == expected_rc
        out_t = json.loads(capsys.readouterr().out)
        assert out_t["job_final"]["status"] == terminal
        assert out_t["submitted"] is (expected_rc == 0)

    # --no-wait skips job polling
    polls_before = len(polls_seen)
    args_nw = parser.parse_args(
        ["chrome-import", "export", "--profile", "Default", "--env", "#1", "--no-cookies", "--no-wait", "--password-file", str(pw_file)]
    )
    rc_nw = await execute_chrome_import_command(
        args_nw,
        run_export_fn=lambda _o: {"submitted": True, "http_status": 201, "response": {"job_id": "imp_nw", "status": "running"}},
        transport=transport,
        session_cache_path=sess_cache,
    )
    assert rc_nw == 0
    assert len(polls_seen) == polls_before
    assert "job_final" not in json.loads(capsys.readouterr().out)

    # timeout sets job_wait == "timeout"
    poll_seq[:] = ["running", "running", "running"]
    args_to = parser.parse_args(
        ["chrome-import", "export", "--profile", "Default", "--env", "#1", "--no-cookies", "--wait-timeout", "0.02", "--password-file", str(pw_file)]
    )
    rc_to = await execute_chrome_import_command(
        args_to,
        run_export_fn=lambda _o: {"submitted": True, "http_status": 201, "response": {"job_id": "imp_to", "status": "running"}},
        transport=transport,
        session_cache_path=sess_cache,
    )
    assert rc_to == 0
    assert json.loads(capsys.readouterr().out)["job_wait"] == "timeout"

    # 3) Running / ambiguous / missing / invalid_args fail fast before run_export
    export_calls = 0

    def blocked_run_export(_opts: Any) -> dict[str, Any]:
        nonlocal export_calls
        export_calls += 1
        return {}

    for extra_args, expected_reason in (
        (["--env", "Live-Env", "--no-cookies"], "target_not_stopped"),
        (["--env", "Dup-Name", "--no-cookies"], "ambiguous_target"),
        (["--env", "NoSuchEnv", "--no-cookies"], "target_not_found"),
        (["--env", "#1"], "invalid_args"),
    ):
        args_bad = parser.parse_args(
            ["chrome-import", "export", "--profile", "Default", *extra_args, "--password-file", str(pw_file)]
        )
        rc_bad = await execute_chrome_import_command(
            args_bad,
            run_export_fn=blocked_run_export,
            transport=transport,
            session_cache_path=sess_cache,
        )
        assert rc_bad == 2
        assert export_calls == 0
        assert json.loads(capsys.readouterr().out)["error"] == expected_reason


def test_skill_guide_and_case_sensitive_markdown_links() -> None:
    skill_md = (REPO_ROOT / "assets" / "skills" / "cbrowser-agent" / "SKILL.md").read_text(encoding="utf-8")
    assert "windows/macos/linux" not in skill_md
    assert "cbrowser-agent chrome-import export" in skill_md
    assert "--env" in skill_md
    assert "--confirm-keychain" in skill_md
    assert "cbrowser-agent chrome-import export" in SKILL_GUIDE_TEXT
    assert "--env" in SKILL_GUIDE_TEXT

    md_files: list[Path] = [
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "README.md",
        REPO_ROOT / "README_cn.md",
        REPO_ROOT / "DOCKER_DEPLOYMENT.md",
        REPO_ROOT / "docs" / "handoff.md",
    ]
    for folder in ("docs/blueprint", "docs/specs", "docs/guides", "assets/skills"):
        md_files.extend(sorted((REPO_ROOT / folder).rglob("*.md")))

    link_re = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
    broken: list[str] = []
    for md_path in md_files:
        in_fence = False
        for lineno, line in enumerate(md_path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.lstrip()
            if stripped.startswith("```") or stripped.startswith("~~~"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for match in link_re.finditer(line):
                raw_target = match.group(1).strip().split()[0]
                if not raw_target or raw_target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                path_part = raw_target.split("#", 1)[0]
                if not path_part:
                    continue
                norm = Path(os.path.normpath(str(md_path.parent / path_part)))
                if not norm.exists():
                    broken.append(f"{md_path.relative_to(REPO_ROOT)}:{lineno} -> {raw_target} (missing)")
                    continue
                cur = REPO_ROOT
                try:
                    rel_parts = norm.relative_to(REPO_ROOT).parts
                except ValueError:
                    broken.append(f"{md_path.relative_to(REPO_ROOT)}:{lineno} -> {raw_target} (escapes repo)")
                    continue
                for part in rel_parts:
                    if part not in os.listdir(cur):
                        broken.append(
                            f"{md_path.relative_to(REPO_ROOT)}:{lineno} -> {raw_target} (case mismatch on {part!r})"
                        )
                        break
                    cur = cur / part
    assert not broken, "Broken or case-mismatched markdown links:\n" + "\n".join(broken)
