#!/usr/bin/env python3
"""Spike s0031 probe: macOS CloakBrowser 145 binary, sandbox, persistence, and HTTP auth proxy bridge."""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import http.client
import json
import os
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


class _EchoHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/set-cookie":
            body = json.dumps({"set": True}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie", "cb_test=hello145; Path=/; Max-Age=3600")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        body = json.dumps(
            {
                "path": self.path,
                "cookie": self.headers.get("Cookie", ""),
                "ua": self.headers.get("User-Agent", ""),
            }
        ).encode("utf-8")
        html = (
            "<!doctype html><html><head><title>s0031-probe</title></head>"
            "<body><script>"
            "window.__PROBE = {"
            "ua: navigator.userAgent,"
            "platform: navigator.platform,"
            "hc: navigator.hardwareConcurrency,"
            "dm: navigator.deviceMemory,"
            f"cookieHdr: {json.dumps(self.headers.get('Cookie', ''))},"
            "docCookie: document.cookie,"
            "sw: screen.width, sh: screen.height"
            "};"
            "</script>OK</body></html>"
        ).encode("utf-8")
        if self.path.startswith("/json"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def _relay_sockets(client_sock: socket.socket, upstream_sock: socket.socket) -> None:
    sockets = [client_sock, upstream_sock]
    while True:
        readable, _, errored = select.select(sockets, [], sockets, 10.0)
        if errored or not readable:
            break
        for sock in readable:
            data = sock.recv(65536)
            if not data:
                return
            peer = upstream_sock if sock is client_sock else client_sock
            peer.sendall(data)


def _make_auth_proxy_server(expected_user: str, expected_pass: str) -> tuple[ThreadingHTTPServer, list[str]]:
    expected_token = base64.b64encode(f"{expected_user}:{expected_pass}".encode("utf-8")).decode("ascii")
    observed: list[str] = []

    class AuthProxyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802
            auth = self.headers.get("Proxy-Authorization", "")
            ok = auth == f"Basic {expected_token}"
            observed.append(f"GET:{self.path}:auth={'ok' if ok else 'bad'}")
            if not ok:
                self.send_response(407)
                self.send_header("Proxy-Authenticate", 'Basic realm="s0031"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            parsed = urllib.parse.urlsplit(self.path)
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or 80
            target_path = parsed.path or "/"
            if parsed.query:
                target_path = f"{target_path}?{parsed.query}"
            conn = http.client.HTTPConnection(host, port, timeout=5)
            try:
                fwd_headers = {
                    k: v
                    for k, v in self.headers.items()
                    if k.lower() not in {"proxy-authorization", "proxy-connection", "connection", "host"}
                }
                fwd_headers["Host"] = parsed.netloc
                conn.request("GET", target_path, headers=fwd_headers)
                resp = conn.getresponse()
                data = resp.read()
                self.send_response(resp.status)
                for k, v in resp.getheaders():
                    if k.lower() not in {"transfer-encoding", "connection"}:
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            finally:
                conn.close()

        def do_CONNECT(self) -> None:  # noqa: N802
            auth = self.headers.get("Proxy-Authorization", "")
            ok = auth == f"Basic {expected_token}"
            observed.append(f"CONNECT:{self.path}:auth={'ok' if ok else 'bad'}")
            if not ok:
                self.send_response(407)
                self.send_header("Proxy-Authenticate", 'Basic realm="s0031"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            host, _, port_str = self.path.rpartition(":")
            upstream = socket.create_connection((host, int(port_str)), timeout=5)
            try:
                self.send_response(200, "Connection Established")
                self.end_headers()
                _relay_sockets(self.connection, upstream)
            finally:
                upstream.close()

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), AuthProxyHandler)
    return srv, observed


def _make_bridge_proxy_server(upstream_port: int, upstream_user: str, upstream_pass: str) -> ThreadingHTTPServer:
    token = base64.b64encode(f"{upstream_user}:{upstream_pass}".encode("utf-8")).decode("ascii")

    class BridgeHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802
            conn = http.client.HTTPConnection("127.0.0.1", upstream_port, timeout=5)
            try:
                fwd_headers = {
                    k: v
                    for k, v in self.headers.items()
                    if k.lower() not in {"proxy-authorization", "proxy-connection", "connection"}
                }
                fwd_headers["Proxy-Authorization"] = f"Basic {token}"
                conn.request("GET", self.path, headers=fwd_headers)
                resp = conn.getresponse()
                data = resp.read()
                self.send_response(resp.status)
                for k, v in resp.getheaders():
                    if k.lower() not in {"transfer-encoding", "connection"}:
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            finally:
                conn.close()

        def do_CONNECT(self) -> None:  # noqa: N802
            upstream = socket.create_connection(("127.0.0.1", upstream_port), timeout=5)
            try:
                req = (
                    f"CONNECT {self.path} HTTP/1.1\r\n"
                    f"Host: {self.path}\r\n"
                    f"Proxy-Authorization: Basic {token}\r\n\r\n"
                ).encode("ascii")
                upstream.sendall(req)
                buf = b""
                while b"\r\n\r\n" not in buf:
                    chunk = upstream.recv(4096)
                    if not chunk:
                        raise ConnectionError("upstream proxy closed during CONNECT")
                    buf += chunk
                status_line = buf.split(b"\r\n", 1)[0]
                if b" 200 " not in status_line:
                    self.send_error(502, status_line.decode("latin-1", "replace"))
                    return
                self.send_response(200, "Connection Established")
                self.end_headers()
                _relay_sockets(self.connection, upstream)
            finally:
                upstream.close()

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    return ThreadingHTTPServer(("127.0.0.1", 0), BridgeHandler)


async def _cdp_eval(cdp_port: int, target_url: str, js: str) -> Any:
    import websockets

    deadline = time.monotonic() + 10.0
    ws_url = None
    while time.monotonic() < deadline:
        try:
            raw = urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=1.0).read()
            pages = json.loads(raw.decode("utf-8"))
            page = next((p for p in pages if p.get("type") == "page" and p.get("webSocketDebuggerUrl")), None)
            if page:
                ws_url = page["webSocketDebuggerUrl"]
                break
        except Exception:
            await asyncio.sleep(0.1)
    if not ws_url:
        raise RuntimeError("no CDP page target")

    async with websockets.connect(ws_url) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Page.enable"}))
        await ws.send(json.dumps({"id": 2, "method": "Page.navigate", "params": {"url": target_url}}))
        nav_done = False
        eval_sent = False
        t_end = time.monotonic() + 10.0
        while time.monotonic() < t_end:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
            if msg.get("method") == "Page.loadEventFired":
                nav_done = True
            if nav_done and not eval_sent:
                eval_sent = True
                await ws.send(json.dumps({"id": 3, "method": "Runtime.evaluate", "params": {"expression": js, "returnByValue": True}}))
            if msg.get("id") == 3:
                return msg.get("result", {}).get("result", {}).get("value")
    raise TimeoutError("CDP eval timed out")


def _launch_and_eval(
    binary: Path,
    user_data_dir: Path,
    target_url: str,
    *,
    extra_args: list[str],
    js: str,
    headless: bool = True,
) -> dict[str, Any]:
    cdp_port = _free_port()
    argv = [
        str(binary),
        f"--user-data-dir={user_data_dir}",
        "--fingerprint=123456",
        "--fingerprint-platform=macos",
        "--fingerprint-noise=false",
        "--no-first-run",
        "--no-default-browser-check",
        "--remote-debugging-address=127.0.0.1",
        f"--remote-debugging-port={cdp_port}",
        *extra_args,
        "about:blank",
    ]
    if headless:
        argv.insert(1, "--headless=new")

    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        val = asyncio.run(_cdp_eval(cdp_port, target_url, js))
        return {"ok": True, "value": val, "pid": proc.pid}
    except Exception as exc:
        err_snip = ""
        if proc.poll() is not None and proc.stderr:
            err_snip = proc.stderr.read().decode("utf-8", errors="replace")[-500:]
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "rc": proc.poll(), "stderr": err_snip}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()

    build_dir = args.cache_dir / "chromium-145.0.7632.109.2"
    binary = build_dir / "Chromium.app" / "Contents" / "MacOS" / "Chromium"
    ver = subprocess.run([str(binary), "--version"], capture_output=True, text=True, check=True).stdout.strip()
    arch = subprocess.run(["file", str(binary)], capture_output=True, text=True, check=True).stdout.strip()
    codesign = subprocess.run(["codesign", "-dvv", str(build_dir / "Chromium.app")], capture_output=True, text=True)

    work = args.work_dir
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    echo_srv = ThreadingHTTPServer(("127.0.0.1", 0), _EchoHandler)
    echo_port = echo_srv.server_address[1]
    auth_srv, auth_obs = _make_auth_proxy_server("testuser", "testpass")
    auth_port = auth_srv.server_address[1]
    bridge_srv = _make_bridge_proxy_server(auth_port, "testuser", "testpass")
    bridge_port = bridge_srv.server_address[1]

    for srv in (echo_srv, auth_srv, bridge_srv):
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        # 1. Sandbox enabled (NO --no-sandbox), headless & cookie persistence
        udd = work / "udd_sandbox"
        res_set = _launch_and_eval(
            binary,
            udd,
            f"http://127.0.0.1:{echo_port}/set-cookie",
            extra_args=[],
            js="document.cookie",
            headless=True,
        )
        res_persist = _launch_and_eval(
            binary,
            udd,
            f"http://127.0.0.1:{echo_port}/probe",
            extra_args=[],
            js="window.__PROBE",
            headless=True,
        )

        # 2. Inline HTTP proxy auth directly passed (expected failure on 145)
        res_inline_proxy = _launch_and_eval(
            binary,
            work / "udd_inline_proxy",
            f"http://127.0.0.1:{echo_port}/json",
            extra_args=[
                f"--proxy-server=http://testuser:testpass@127.0.0.1:{auth_port}",
                "--proxy-bypass-list=<-loopback>",
                "--disable-quic",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ],
            js="document.body.innerText",
            headless=True,
        )

        # 3. Local no-auth bridge proxy forwarding to auth proxy
        res_bridge_proxy = _launch_and_eval(
            binary,
            work / "udd_bridge_proxy",
            f"http://127.0.0.1:{echo_port}/json",
            extra_args=[
                f"--proxy-server=http://127.0.0.1:{bridge_port}",
                "--proxy-bypass-list=<-loopback>",
                "--disable-quic",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ],
            js="document.body.innerText",
            headless=True,
        )

        # 4. Headed (windowed) launch without --no-sandbox
        res_headed = _launch_and_eval(
            binary,
            work / "udd_headed",
            f"http://127.0.0.1:{echo_port}/probe",
            extra_args=[],
            js="window.__PROBE",
            headless=False,
        )

        out = {
            "version": ver,
            "file_arch": arch.replace(str(args.cache_dir), "<cache_dir>"),
            "binary_sha256": _sha256_file(binary),
            "codesign_rc": codesign.returncode,
            "codesign_stderr": codesign.stderr.replace(str(args.cache_dir), "<cache_dir>").splitlines()[:10],
            "sandbox_enabled_set_cookie": res_set,
            "sandbox_enabled_persist_probe": res_persist,
            "inline_http_proxy_auth": res_inline_proxy,
            "bridge_http_proxy_auth": res_bridge_proxy,
            "auth_proxy_observed": auth_obs,
            "headed_sandbox_enabled": res_headed,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    finally:
        for srv in (echo_srv, auth_srv, bridge_srv):
            srv.shutdown()
            srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
