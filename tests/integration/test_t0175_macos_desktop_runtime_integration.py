"""t0175 integration tests: real subprocess lifecycle, DevToolsActivePort, downloads, preview, proxy routing & redaction."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import platform
import socket
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from cbrowser.next_core import create_asgi_app
from cbrowser.next_core.host_macos_backend import HostMacosSandboxBackend


async def _asgi_get(app: Any, path: str, *, session_token: str) -> tuple[int, dict[str, str], bytes]:
    sent: list[dict[str, Any]] = []

    async def _recv() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def _send(msg: dict[str, Any]) -> None:
        sent.append(msg)

    await app(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "query_string": b"",
            "headers": [(b"cookie", f"cbrowser_session={session_token}".encode("ascii"))],
        },
        _recv,
        _send,
    )
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in start["headers"]}
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), headers, body


def _write_fake_browser_executable(
    bin_path: Path,
    seen_cmdlines: Path,
    target_port: int,
    png_stub_b64: str,
) -> None:
    """Create an executable script simulating CloakBrowser macOS lifecycle, helper child, DevToolsActivePort & proxy fetch."""
    script = f'''#!{sys.executable}
import base64, hashlib, json, os, signal, socket, struct, subprocess, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

with open({str(seen_cmdlines)!r}, "a", encoding="utf-8") as fp:
    fp.write(json.dumps(sys.argv[1:]) + "\\n")

assert "--no-sandbox" not in sys.argv, "FORBIDDEN --no-sandbox detected"
udd = None
proxy = None
for arg in sys.argv[1:]:
    if arg.startswith("--user-data-dir="):
        udd = Path(arg.split("=", 1)[1])
    elif arg.startswith("--proxy-server="):
        proxy = arg.split("=", 1)[1]

stop_event = threading.Event()
child_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
if udd is not None:
    udd.mkdir(parents=True, exist_ok=True)
    (udd / "helper_child_pid.txt").write_text(str(child_proc.pid), encoding="utf-8")

# Serve fake DevTools HTTP + minimal RFC 6455 WS server on 127.0.0.1:0
cdp_port_box = [0]
WS_MAGIC = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

def _ws_recv_text(conn: socket.socket) -> str | None:
    hdr = conn.recv(2)
    if len(hdr) < 2:
        return None
    masked = (hdr[1] & 0x80) != 0
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", conn.recv(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", conn.recv(8))[0]
    mask_key = conn.recv(4) if masked else b""
    payload = bytearray(conn.recv(length))
    if masked:
        for i in range(len(payload)):
            payload[i] ^= mask_key[i % 4]
    return payload.decode("utf-8", "replace")

def _ws_send_text(conn: socket.socket, text: str) -> None:
    data = text.encode("utf-8")
    n = len(data)
    if n < 126:
        conn.sendall(bytes([0x81, n]) + data)
    else:
        conn.sendall(bytes([0x81, 126]) + struct.pack("!H", n) + data)

def _cdp_client(conn: socket.socket) -> None:
    with conn:
        req = conn.recv(4096).decode("latin-1", "replace")
        line0 = req.split("\\r\\n", 1)[0]
        if "Upgrade: websocket" in req or "upgrade: websocket" in req:
            key = ""
            for ln in req.split("\\r\\n"):
                if ln.lower().startswith("sec-websocket-key:"):
                    key = ln.split(":", 1)[1].strip()
            acc = base64.b64encode(hashlib.sha1(key.encode("ascii") + WS_MAGIC).digest()).decode("ascii")
            conn.sendall(
                f"HTTP/1.1 101 Switching Protocols\\r\\nUpgrade: websocket\\r\\nConnection: Upgrade\\r\\nSec-WebSocket-Accept: {{acc}}\\r\\n\\r\\n".encode("ascii")
            )
            while not stop_event.is_set():
                msg_raw = _ws_recv_text(conn)
                if not msg_raw:
                    break
                msg = json.loads(msg_raw)
                method = msg.get("method")
                mid = msg.get("id", 1)
                if method == "Page.captureScreenshot":
                    _ws_send_text(conn, json.dumps({{"id": mid, "result": {{"data": {png_stub_b64!r}}}}}))
                elif method == "Browser.close":
                    _ws_send_text(conn, json.dumps({{"id": mid, "result": {{}}}}))
                    stop_event.set()
                    break
                else:
                    _ws_send_text(conn, json.dumps({{"id": mid, "result": {{"ok": True}}}}))
            return
        if " /json/version" in line0:
            body = json.dumps({{"Browser": "Chrome/145.0.7632.109", "webSocketDebuggerUrl": f"ws://127.0.0.1:{{cdp_port_box[0]}}/devtools/browser/fake"}}).encode("utf-8")
        else:
            body = json.dumps([{{"type": "page", "webSocketDebuggerUrl": f"ws://127.0.0.1:{{cdp_port_box[0]}}/devtools/page/1"}}]).encode("utf-8")
        conn.sendall(
            f"HTTP/1.1 200 OK\\r\\nContent-Type: application/json\\r\\nContent-Length: {{len(body)}}\\r\\nConnection: close\\r\\n\\r\\n".encode("ascii") + body
        )

cdp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
cdp_sock.bind(("127.0.0.1", 0))
cdp_sock.listen(8)
cdp_port_box[0] = cdp_sock.getsockname()[1]

def _cdp_accept() -> None:
    cdp_sock.settimeout(0.2)
    while not stop_event.is_set():
        try:
            c, _ = cdp_sock.accept()
            threading.Thread(target=_cdp_client, args=(c,), daemon=True).start()
        except TimeoutError:
            continue
        except OSError:
            break

threading.Thread(target=_cdp_accept, daemon=True).start()

if udd is not None:
    (udd / "DevToolsActivePort").write_text(f"{{cdp_port_box[0]}}\\n/devtools/browser/fake\\n", encoding="utf-8")
    marker = udd / "site_persistence.json"
    runs = json.loads(marker.read_text())["runs"] + 1 if marker.exists() else 1
    marker.write_text(json.dumps({{"runs": runs}}))
    prefs = json.loads((udd / "Default" / "Preferences").read_text())
    dl_dir = Path(prefs["download"]["default_directory"])
    dl_dir.mkdir(parents=True, exist_ok=True)
    if proxy:
        parsed_proxy = proxy.removeprefix("http://").rsplit(":", 1)
        p_host, p_port = parsed_proxy[0], int(parsed_proxy[1])
        with socket.create_connection((p_host, p_port), timeout=5) as psock:
            psock.sendall(
                f"GET http://127.0.0.1:{target_port}/egress_run_{{runs}} HTTP/1.1\\r\\n"
                f"Host: 127.0.0.1:{target_port}\\r\\nConnection: close\\r\\n\\r\\n".encode("ascii")
            )
            chunks = []
            while chunk := psock.recv(4096):
                chunks.append(chunk)
        raw_resp = b"".join(chunks)
        body_bytes = raw_resp.split(b"\\r\\n\\r\\n", 1)[1]
        (udd / f"proxy_fetch_{{runs}}.txt").write_bytes(body_bytes)
    (dl_dir / f"report_run_{{runs}}.txt").write_text(f"download-from-run-{{runs}}")

def _stop(_sig, _frm):
    stop_event.set()

signal.signal(signal.SIGTERM, _stop)
while not stop_event.is_set():
    time.sleep(0.05)

child_proc.terminate()
try:
    child_proc.wait(timeout=2)
except Exception:
    child_proc.kill()
cdp_sock.close()
'''
    bin_path.write_text(script, encoding="utf-8")
    bin_path.chmod(0o755)


async def test_host_macos_backend_full_control_hub_lifecycle_persistence_downloads_and_redaction(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    data_root = tmp_path / "desktop_data"
    seen_log = tmp_path / "seen_argv.jsonl"
    fake_bin = tmp_path / "FakeChromium"
    png_stub_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="

    class OriginEcho(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = json.dumps({"egress": True, "path": self.path}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    echo_srv = ThreadingHTTPServer(("127.0.0.1", 0), OriginEcho)
    echo_port = echo_srv.server_address[1]
    threading.Thread(target=echo_srv.serve_forever, daemon=True).start()
    _write_fake_browser_executable(fake_bin, seen_log, echo_port, png_stub_b64)

    activated_pids: list[int] = []
    backend = HostMacosSandboxBackend(
        engine_cache_dir=tmp_path / "engine-cache",
        artifacts_root=data_root / "artifacts",
        binary_override=fake_bin,
        prevent_idle_sleep=True,
        activate_window_fn=lambda pid: activated_pids.append(pid) or True,
        capture_window_fn=None,  # Exercises real CDP Page.captureScreenshot fallback when no native capture override
    )

    secret_pw = "SuperSecretProxyPass987!"
    expected_hdr = "Basic " + base64.b64encode(f"proxy_usr:{secret_pw}".encode("utf-8")).decode("ascii")
    upstream_hits: list[str] = []

    class UpstreamProxy(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802
            if self.headers.get("Proxy-Authorization") != expected_hdr:
                self.send_response(407)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            upstream_hits.append(f"{self.headers.get('Proxy-Authorization')}|{self.path}")
            parsed = urllib.parse.urlsplit(self.path)
            with socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 80), timeout=3) as up:
                up.sendall(f"GET {parsed.path or '/'} HTTP/1.1\r\nHost: {parsed.netloc}\r\nConnection: close\r\n\r\n".encode("ascii"))
                chunks = []
                while data := up.recv(4096):
                    chunks.append(data)
            self.connection.sendall(b"".join(chunks))

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    up_srv = ThreadingHTTPServer(("127.0.0.1", 0), UpstreamProxy)
    up_port = up_srv.server_address[1]
    threading.Thread(target=up_srv.serve_forever, daemon=True).start()

    app = create_asgi_app(
        data_root=data_root,
        admin_credential="desktop_admin_secret",
        sandbox_backend=backend,
    )
    try:
        hub = app.hub
        store = hub.store
        _, login_res = hub.login("desktop_admin_secret")
        tok = login_res["session_token"]
        csrf = login_res["csrf_token"]
        origin = "http://127.0.0.1:56661"

        prx = store.upsert_proxy(
            name="DesktopAuthProxy",
            scheme="http",
            host="127.0.0.1",
            port=up_port,
            username="proxy_usr",
            password=secret_pw,
        )
        prof = store.create_profile(
            name="DesktopMacEnv",
            fingerprint_platform="macos",
            proxy_id=prx.proxy_id,
        )

        # 1. Start profile via control hub
        st, rt = await hub.handle_request(
            "PATCH",
            f"/api/v1/profiles/{prof.profile_id}/runtime/desired-state",
            session_token=tok,
            csrf_token=csrf,
            origin=origin,
            body={"desired_state": "running"},
        )
        assert st == 200
        assert rt["observed_state"] == "running"
        handle = hub.coordinator.active_handles[prof.profile_id]
        assert handle.proxy_bridge is not None
        assert secret_pw not in repr(handle.proxy_bridge)

        # Wait for DevToolsActivePort, proxy egress fetch, and download artifact
        udd = hub.snapshots.profile_dir(prof.profile_id)
        dl_dir = app.artifacts.exchange_downloads_dir(prof.profile_id)
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline and not (dl_dir / "report_run_1.txt").exists():
            await asyncio.sleep(0.05)
        assert json.loads((udd / "site_persistence.json").read_text())["runs"] == 1
        assert json.loads((udd / "proxy_fetch_1.txt").read_text())["path"] == "/egress_run_1"
        assert any(expected_hdr in h and "/egress_run_1" in h for h in upstream_hits)
        assert handle.cdp_port or (udd / "DevToolsActivePort").is_file()
        child_pid = int((udd / "helper_child_pid.txt").read_text())

        # Verify open_cdp_tunnel talks to DevToolsActivePort cleanly
        async with hub.coordinator.open_cdp_tunnel(prof.profile_id) as bridge:
            await bridge.send_text(json.dumps({"id": 99, "method": "Runtime.noop", "params": {}}))
            msg = await asyncio.wait_for(bridge.incoming.get(), timeout=3.0)
            assert msg and msg["event"] == "cdp_message"
            assert json.loads(msg["data"])["id"] == 99

        # 2. Reconcile downloads via ASGI HTTP GET /artifacts
        art_st, _, art_body = await _asgi_get(
            app,
            f"/api/v1/profiles/{prof.profile_id}/artifacts",
            session_token=tok,
        )
        assert art_st == 200
        art_items = json.loads(art_body)
        assert [a["filename"] for a in art_items] == ["report_run_1.txt"]

        # 3. Activate native window & capture PNG preview over BOTH JSON metadata and ASGI binary HTTP image/png
        act_st, act_res = await hub.handle_request(
            "POST",
            f"/api/v1/profiles/{prof.profile_id}/activate",
            session_token=tok,
            csrf_token=csrf,
            origin=origin,
        )
        assert act_st == 200
        assert act_res["activated"] is True
        assert activated_pids == [handle.pid]

        prev_st, prev_meta = await hub.handle_request(
            "GET",
            f"/api/v1/profiles/{prof.profile_id}/preview",
            session_token=tok,
        )
        assert prev_st == 200
        assert prev_meta["available"] is True
        assert prev_meta["content_type"] == "image/png"
        assert prev_meta["bytes_length"] > 0

        raw_st, raw_hdrs, raw_png = await _asgi_get(
            app,
            f"/api/v1/profiles/{prof.profile_id}/preview",
            session_token=tok,
        )
        assert raw_st == 200
        assert raw_hdrs["content-type"] == "image/png"
        assert raw_png.startswith(b"\x89PNG\r\n\x1a\n")

        # 4. Stop -> Browser.close + main & helper subprocesses + caffeinate exited + proxy bridge closed
        bridge_port = handle.proxy_bridge.port
        st2, rt2 = await hub.handle_request(
            "POST",
            f"/api/v1/profiles/{prof.profile_id}/stop",
            session_token=tok,
            csrf_token=csrf,
            origin=origin,
        )
        assert st2 == 200
        assert rt2["observed_state"] == "stopped"
        assert handle.process.poll() is not None
        if platform.system() == "Darwin":
            assert handle.caffeinate_proc is not None
            assert handle.caffeinate_proc.poll() is not None
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as chk:
            assert chk.connect_ex(("127.0.0.1", bridge_port)) != 0

        # Stopped preview via ASGI HTTP returns 404 preview_not_available
        stopped_st, _, stopped_body = await _asgi_get(
            app,
            f"/api/v1/profiles/{prof.profile_id}/preview",
            session_token=tok,
        )
        assert stopped_st == 404
        assert json.loads(stopped_body)["error"] == "preview_not_available"

        # Restart and assert runs == 2 & second authenticated proxy egress
        st3, _ = await hub.handle_request(
            "PATCH",
            f"/api/v1/profiles/{prof.profile_id}/runtime/desired-state",
            session_token=tok,
            csrf_token=csrf,
            origin=origin,
            body={"desired_state": "running"},
        )
        assert st3 == 200
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline and not (dl_dir / "report_run_2.txt").exists():
            await asyncio.sleep(0.05)
        assert json.loads((udd / "site_persistence.json").read_text())["runs"] == 2
        assert json.loads((udd / "proxy_fetch_2.txt").read_text())["path"] == "/egress_run_2"
        assert any(expected_hdr in h and "/egress_run_2" in h for h in upstream_hits)

        await hub.coordinator.stop_profile(prof.profile_id, for_idle_sleep=False)

        # 5. Security & redaction invariants (unconditional, zero skipped assertions)
        argv_lines = [json.loads(ln) for ln in seen_log.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(argv_lines) == 2
        for argv in argv_lines:
            assert "--no-sandbox" not in argv
            assert "--disable-quic" in argv
            assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in argv
            assert "--proxy-bypass-list=<-loopback>" in argv
            assert any(a.startswith("--proxy-server=http://127.0.0.1:") for a in argv)
        argv_text = seen_log.read_text(encoding="utf-8")
        assert secret_pw not in argv_text
        assert "proxy_usr" not in argv_text
        assert secret_pw not in caplog.text

        for ep in (
            "/api/v1/proxies",
            f"/api/v1/profiles/{prof.profile_id}",
            f"/api/v1/profiles/{prof.profile_id}/runtime",
            "/api/v1/system/resources",
        ):
            code, payload = await hub.handle_request("GET", ep, session_token=tok)
            assert code == 200
            assert secret_pw not in json.dumps(payload)
    finally:
        up_srv.shutdown()
        up_srv.server_close()
        echo_srv.shutdown()
        echo_srv.server_close()
        app.hub.store.close()
