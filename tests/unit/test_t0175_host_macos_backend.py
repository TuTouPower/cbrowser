"""t0175 AC-0002/0003/0004/0005 unit tests: HostMacosSandboxBackend, auth proxy bridge, and capabilities."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import signal
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    SealedAssetVault,
    SingleCoreControlHub,
    UnsupportedPlatformError,
    ZygoteSandboxCoordinator,
    create_asgi_app,
)
from cbrowser.next_core.host_macos_backend import (
    HostMacosSandboxBackend,
    HostMacosSandboxHandle,
    build_macos_cloakbrowser_launch_argv,
)
from cbrowser.next_core.local_proxy_bridge import LocalAuthProxyBridge
from cbrowser.next_core.sandbox_zygote import EgressRuleSet, SandboxRuntimeSpec


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_macos_launch_argv_never_uses_no_sandbox_and_sets_anti_leak_flags(tmp_path: Path) -> None:
    store = AuthoritativeStateStore(tmp_path / "state")
    try:
        prof = store.create_profile(
            name="mac-profile",
            fingerprint_platform="macos",
            color_scheme="dark",
            locale="zh-CN",
            mute_audio=True,
        )
        spec = SandboxRuntimeSpec(
            runtime_instance_id="inst_abc123",
            profile_id=prof.profile_id,
            zygote_generation="zyg_test",
            network_bridge="host",
            egress_rules=EgressRuleSet(
                proxy_enforced=True,
                allowed_endpoints=(("127.0.0.1", 8080),),
                allow_loopback_dns=False,
            ),
            hardware=prof.hardware_profile,
            readonly_font_mount=Path("/System/Library/Fonts"),
            readonly_extension_mounts=(),
            user_data_dir=tmp_path / "udd",
            effective_timezone="Asia/Shanghai",
            timezone_source="proxy_geo",
        )
        argv = build_macos_cloakbrowser_launch_argv(
            prof,
            spec,
            chrome_binary=Path("/tmp/Chromium.app/Contents/MacOS/Chromium"),
            proxy_url="http://127.0.0.1:54321",
        )
        assert "--no-sandbox" not in argv
        assert "--disable-gtk-ime" not in argv
        assert "--fingerprint-platform=macos" in argv
        assert f"--fingerprint={prof.fingerprint_seed}" in argv
        assert "--fingerprint-noise=false" in argv
        assert "--close-window-with-last-tab=never" in argv
        assert "--proxy-server=http://127.0.0.1:54321" in argv
        assert "--proxy-bypass-list=<-loopback>" in argv
        assert "--disable-quic" in argv
        assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in argv
        assert "--force-dark-mode" in argv
        assert "--mute-audio" in argv
        assert "--timezone=Asia/Shanghai" in argv
    finally:
        store.close()


async def test_local_auth_proxy_bridge_http_connect_and_socks5_ignoring_no_proxy(tmp_path: Path) -> None:
    # 1. Start upstream origin HTTP echo server
    class EchoHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = json.dumps({"ok": True, "path": self.path, "hdr": self.headers.get("X-Probe", "")}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    echo_srv = ThreadingHTTPServer(("127.0.0.1", 0), EchoHandler)
    echo_port = echo_srv.server_address[1]
    threading.Thread(target=echo_srv.serve_forever, daemon=True).start()

    # 2. Upstream HTTP & HTTPS Basic-auth proxy factory
    def _make_auth_proxy(expected_creds: str, hits: list[str]) -> type[BaseHTTPRequestHandler]:
        expected_hdr = "Basic " + base64.b64encode(expected_creds.encode("utf-8")).decode("ascii")

        class _AuthProxy(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                if self.headers.get("Proxy-Authorization") != expected_hdr:
                    self.send_response(407)
                    self.send_header("Proxy-Authenticate", 'Basic realm="t0175"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                hits.append(f"GET:{self.headers.get('Proxy-Authorization')}")
                parsed = urllib.parse.urlsplit(self.path)
                with socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 80), timeout=3) as up:
                    up.sendall(f"GET {parsed.path or '/'} HTTP/1.1\r\nHost: {parsed.netloc}\r\nConnection: close\r\n\r\n".encode("ascii"))
                    chunks = []
                    while data := up.recv(4096):
                        chunks.append(data)
                self.connection.sendall(b"".join(chunks))

            def do_CONNECT(self) -> None:  # noqa: N802
                if self.headers.get("Proxy-Authorization") != expected_hdr:
                    self.send_response(407)
                    self.send_header("Proxy-Authenticate", 'Basic realm="t0175"')
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                hits.append(f"CONNECT:{self.headers.get('Proxy-Authorization')}")
                h, _, p = self.path.rpartition(":")
                with socket.create_connection((h, int(p)), timeout=3) as up:
                    self.send_response(200, "Connection Established")
                    self.end_headers()
                    self.connection.setblocking(False)
                    up.setblocking(False)
                    deadline = time.monotonic() + 3.0
                    while time.monotonic() < deadline:
                        for src, dst in ((self.connection, up), (up, self.connection)):
                            try:
                                d = src.recv(4096)
                                if not d:
                                    return
                                dst.sendall(d)
                            except (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError):
                                pass
                        time.sleep(0.01)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        return _AuthProxy

    http_auth_hits: list[str] = []
    upstream_http = ThreadingHTTPServer(("127.0.0.1", 0), _make_auth_proxy("u_http:p_secret_99", http_auth_hits))
    upstream_http_port = upstream_http.server_address[1]
    threading.Thread(target=upstream_http.serve_forever, daemon=True).start()

    # 3. Minimal RFC 1929 user/pass SOCKS5 upstream server
    socks_auth_hits: list[tuple[str, str, int]] = []
    socks_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    socks_sock.bind(("127.0.0.1", 0))
    socks_sock.listen(8)
    socks_port = socks_sock.getsockname()[1]
    socks_stop = threading.Event()

    def _socks5_worker(conn: socket.socket) -> None:
        with conn:
            ver, nmethods = conn.recv(2)
            methods = conn.recv(nmethods)
            assert ver == 5 and 2 in methods
            conn.sendall(b"\x05\x02")
            aver, ulen = conn.recv(2)
            user = conn.recv(ulen).decode("utf-8")
            plen = conn.recv(1)[0]
            passwd = conn.recv(plen).decode("utf-8")
            if user != "u_socks" or passwd != "s_secret_77":
                conn.sendall(b"\x01\x01")
                return
            conn.sendall(b"\x01\x00")
            _, cmd, _, atyp = conn.recv(4)
            assert cmd == 1
            if atyp == 1:
                host = socket.inet_ntoa(conn.recv(4))
            elif atyp == 3:
                dlen = conn.recv(1)[0]
                host = conn.recv(dlen).decode("utf-8")
            else:
                host = socket.inet_ntop(socket.AF_INET6, conn.recv(16))
            port = struct.unpack("!H", conn.recv(2))[0]
            socks_auth_hits.append((user, host, port))
            with socket.create_connection((host, port), timeout=3) as up:
                conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01" + struct.pack("!H", port))
                conn.setblocking(False)
                up.setblocking(False)
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    for src, dst in ((conn, up), (up, conn)):
                        try:
                            d = src.recv(4096)
                            if not d:
                                return
                            dst.sendall(d)
                        except BlockingIOError:
                            pass
                    time.sleep(0.01)

    def _socks5_accept() -> None:
        socks_sock.settimeout(0.2)
        while not socks_stop.is_set():
            try:
                c, _ = socks_sock.accept()
                threading.Thread(target=_socks5_worker, args=(c,), daemon=True).start()
            except TimeoutError:
                continue
            except OSError:
                break

    threading.Thread(target=_socks5_accept, daemon=True).start()

    try:
        with mock.patch.dict(os.environ, {"NO_PROXY": "127.0.0.1,localhost", "HTTP_PROXY": "http://127.0.0.1:9"}):
            # HTTP upstream bridge: test GET & CONNECT
            bridge_http = LocalAuthProxyBridge(f"http://u_http:p_secret_99@127.0.0.1:{upstream_http_port}")
            await bridge_http.start()
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", bridge_http.port)
                writer.write(
                    f"GET http://127.0.0.1:{echo_port}/via-bridge HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\nX-Probe: h1\r\nConnection: close\r\n\r\n".encode("ascii")
                )
                await writer.drain()
                raw = await reader.read()
                writer.close()
                assert b"\"ok\": true" in raw
                assert b"/via-bridge" in raw

                r2, w2 = await asyncio.open_connection("127.0.0.1", bridge_http.port)
                w2.write(f"CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\n\r\n".encode("ascii"))
                await w2.drain()
                head = await r2.readuntil(b"\r\n\r\n")
                assert b"200 Connection Established" in head
                w2.write(f"GET /via-connect HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\nConnection: close\r\n\r\n".encode("ascii"))
                await w2.drain()
                tunnel_raw = await r2.read()
                w2.close()
                assert b"/via-connect" in tunnel_raw
            finally:
                await bridge_http.stop()

            assert any(h.startswith("GET:") for h in http_auth_hits)
            assert any(h.startswith("CONNECT:") for h in http_auth_hits)

            # SOCKS5 upstream bridge: test GET & CONNECT
            bridge_socks = LocalAuthProxyBridge(f"socks5://u_socks:s_secret_77@127.0.0.1:{socks_port}")
            await bridge_socks.start()
            try:
                r3, w3 = await asyncio.open_connection("127.0.0.1", bridge_socks.port)
                w3.write(
                    f"GET http://127.0.0.1:{echo_port}/via-socks HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\nConnection: close\r\n\r\n".encode("ascii")
                )
                await w3.drain()
                w3.write_eof()  # Half-close (SHUT_WR) must NOT truncate upstream response
                s_raw = await r3.read()
                w3.close()
                assert b"connection: close" in s_raw.lower()
                assert b"/via-socks" in s_raw

                r3c, w3c = await asyncio.open_connection("127.0.0.1", bridge_socks.port)
                w3c.write(f"CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\n\r\n".encode("ascii"))
                await w3c.drain()
                h3c = await r3c.readuntil(b"\r\n\r\n")
                assert b"200 Connection Established" in h3c
                w3c.write(f"GET /via-socks-connect HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\nConnection: close\r\n\r\n".encode("ascii"))
                await w3c.drain()
                s_connect_raw = await r3c.read()
                w3c.close()
                assert b"/via-socks-connect" in s_connect_raw
            finally:
                await bridge_socks.stop()
            assert socks_auth_hits == [
                ("u_socks", "127.0.0.1", echo_port),
                ("u_socks", "127.0.0.1", echo_port),
            ]

            # HTTPS upstream bridge: wrap TLS proxy server and verify GET + CONNECT + Proxy-Authorization
            from cbrowser.next_core.cli import ensure_loopback_tls_cert

            cert_path, key_path = ensure_loopback_tls_cert(tmp_path / "proxy_tls")
            srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            srv_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
            https_auth_hits: list[str] = []
            tls_proxy = ThreadingHTTPServer(("127.0.0.1", 0), _make_auth_proxy("u_https:p_tls_secret", https_auth_hits))
            tls_proxy.socket = srv_ctx.wrap_socket(tls_proxy.socket, server_side=True)
            tls_proxy_port = tls_proxy.server_address[1]
            threading.Thread(target=tls_proxy.serve_forever, daemon=True).start()
            try:
                client_ctx = ssl.create_default_context(cafile=str(cert_path))
                bridge_https = LocalAuthProxyBridge(
                    f"https://u_https:p_tls_secret@127.0.0.1:{tls_proxy_port}",
                    ssl_context=client_ctx,
                )
                await bridge_https.start()
                try:
                    r4, w4 = await asyncio.open_connection("127.0.0.1", bridge_https.port)
                    w4.write(
                        f"GET http://127.0.0.1:{echo_port}/via-https-proxy HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\nConnection: close\r\n\r\n".encode("ascii")
                    )
                    await w4.drain()
                    h_raw = await r4.read()
                    w4.close()
                    assert b"/via-https-proxy" in h_raw

                    r5, w5 = await asyncio.open_connection("127.0.0.1", bridge_https.port)
                    w5.write(f"CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\n\r\n".encode("ascii"))
                    await w5.drain()
                    h5 = await r5.readuntil(b"\r\n\r\n")
                    assert b"200 Connection Established" in h5
                    w5.write(f"GET /via-https-connect HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\nConnection: close\r\n\r\n".encode("ascii"))
                    await w5.drain()
                    h5_raw = await r5.read()
                    w5.close()
                    assert b"/via-https-connect" in h5_raw
                finally:
                    await bridge_https.stop()
                expected_hdr = "Basic " + base64.b64encode(b"u_https:p_tls_secret").decode("ascii")
                assert f"GET:{expected_hdr}" in https_auth_hits
                assert f"CONNECT:{expected_hdr}" in https_auth_hits
            finally:
                tls_proxy.shutdown()
                tls_proxy.server_close()
    finally:
        socks_stop.set()
        socks_sock.close()
        echo_srv.shutdown()
        echo_srv.server_close()
        upstream_http.shutdown()
        upstream_http.server_close()


async def test_proxy_bridge_connect_framing_keepalive_and_half_close_isolation() -> None:
    # Upstream TCP server that (a) coalesces 200 Connection Established + banner bytes in one write,
    # (b) keeps HTTP/1.1 connection open after Content-Length response to prove keep-alive cannot bypass auth.
    upstream_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    upstream_sock.bind(("127.0.0.1", 0))
    upstream_sock.listen(8)
    up_port = upstream_sock.getsockname()[1]
    stop_evt = threading.Event()
    auth_seen: list[str] = []
    unframed_bytes_seen: list[bool] = []

    def _serve_up(conn: socket.socket) -> None:
        try:
            data = conn.recv(4096)
            if not data:
                return
            first_line = data.split(b"\r\n", 1)[0]
            has_auth = b"Proxy-Authorization: Basic dV9rOnBfcw==" in data
            auth_seen.append(f"{first_line.decode('ascii', 'replace')}|auth={has_auth}")
            if first_line.startswith(b"CONNECT "):
                if not has_auth:
                    conn.sendall(b"HTTP/1.1 407 Proxy Auth Required\r\nContent-Length: 0\r\n\r\n")
                    return
                conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\nEARLY_TUNNEL_BANNER")
                return
            if b"UNFRAMED_BYTES" in data.partition(b"\r\n\r\n")[2]:
                unframed_bytes_seen.append(True)
            body = b'{"keepalive_test":true}'
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nConnection: keep-alive\r\nContent-Length: "
                + str(len(body)).encode("ascii")
                + b"\r\n\r\n"
                + body
            )
            # Hold upstream socket open briefly to confirm bridge finishes on Content-Length & sends Connection: close
            stop_evt.wait(timeout=1.5)
        finally:
            conn.close()

    def _accept() -> None:
        upstream_sock.settimeout(0.2)
        while not stop_evt.is_set():
            try:
                c, _ = upstream_sock.accept()
                threading.Thread(target=_serve_up, args=(c,), daemon=True).start()
            except TimeoutError:
                continue
            except OSError:
                break

    threading.Thread(target=_accept, daemon=True).start()
    try:
        bridge = LocalAuthProxyBridge(f"http://u_k:p_s@127.0.0.1:{up_port}")
        await bridge.start()
        try:
            # Coalesced CONNECT banner must arrive AFTER 200 Connection Established\r\n\r\n
            rc, wc = await asyncio.open_connection("127.0.0.1", bridge.port)
            wc.write(b"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n")
            await wc.drain()
            head = await rc.readuntil(b"\r\n\r\n")
            assert head == b"HTTP/1.1 200 Connection Established\r\n\r\n"
            banner = await rc.readexactly(len(b"EARLY_TUNNEL_BANNER"))
            assert banner == b"EARLY_TUNNEL_BANNER"
            wc.close()

            # Finish at the response boundary and discard bytes outside the request body.
            rh, wh = await asyncio.open_connection("127.0.0.1", bridge.port)
            wh.write(
                b"GET http://example.com/1 HTTP/1.1\r\nHost: example.com\r\nContent-Length: 0\r\n\r\n"
                b"UNFRAMED_BYTES"
            )
            await wh.drain()
            resp = await asyncio.wait_for(rh.read(), timeout=2.0)
            wh.close()
            assert b"Connection: close\r\n" in resp
            assert resp.endswith(b'{"keepalive_test":true}')
        finally:
            await bridge.stop()
        assert all("auth=True" in entry for entry in auth_seen), f"Unauthed leaked to upstream: {auth_seen}"
        assert len([entry for entry in auth_seen if "GET http://example.com" in entry]) == 1
        assert not unframed_bytes_seen

        # Rejected upstream CONNECT closes cleanly and returns 502
        wrong_bridge = LocalAuthProxyBridge(f"http://wrong:creds@127.0.0.1:{up_port}")
        await wrong_bridge.start()
        try:
            r_bad, w_bad = await asyncio.open_connection("127.0.0.1", wrong_bridge.port)
            w_bad.write(b"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n")
            await w_bad.drain()
            bad_resp = await r_bad.read()
            w_bad.close()
            assert bad_resp.startswith(b"HTTP/1.1 502 Bad Gateway")
        finally:
            await wrong_bridge.stop()
    finally:
        stop_evt.set()
        upstream_sock.close()


async def test_proxy_bridge_closes_upstream_when_client_disconnects_during_connect(monkeypatch) -> None:
    bridge = LocalAuthProxyBridge("http://127.0.0.1:1")
    upstream = mock.Mock(spec=asyncio.StreamWriter)
    open_upstream = mock.AsyncMock(return_value=(asyncio.StreamReader(), upstream, b""))
    monkeypatch.setattr(bridge, "_open_connect_upstream", open_upstream)
    client = mock.Mock(spec=asyncio.StreamWriter)
    client.drain.side_effect = ConnectionResetError

    with pytest.raises(ConnectionResetError):
        await bridge._forward_connect(asyncio.StreamReader(), client, "example.invalid:443", b"")
    upstream.close.assert_called_once()


async def test_proxy_bridge_times_out_incomplete_socks_reply() -> None:
    peer_closed = asyncio.Event()

    async def socks_peer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.readexactly(3)
            writer.write(b"\x05\x00")
            await writer.drain()
            await reader.readexactly(10)
            writer.write(b"\x05\x00\x00\x01")
            await writer.drain()
            assert await reader.read() == b""
            peer_closed.set()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(socks_peer, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        bridge = LocalAuthProxyBridge(f"socks5://127.0.0.1:{port}", connect_timeout_sec=0.1)
        async with asyncio.timeout(2):
            with pytest.raises(TimeoutError):
                await bridge._socks5_connect("127.0.0.1", 443)
            await peer_closed.wait()


async def test_proxy_bridge_forwards_only_the_framed_request_body() -> None:
    bridge = LocalAuthProxyBridge("http://127.0.0.1:1")
    reader = asyncio.StreamReader()
    writer = mock.Mock(spec=asyncio.StreamWriter)
    body = b"1\r\na\r\n0\r\nX-Probe: ok\r\n\r\n"

    await bridge._send_http_request_body(reader, writer, [], b"outside-body")
    writer.write.assert_not_called()

    await bridge._send_http_request_body(
        reader, writer, ["Transfer-Encoding: chunked"], body + b"outside-body"
    )
    assert b"".join(call.args[0] for call in writer.write.call_args_list) == body


@pytest.mark.parametrize("segmented_response", [False, True])
async def test_proxy_bridge_preserves_final_response_after_early_hints(segmented_response: bool) -> None:
    hints = b"HTTP/1.1 103 Early Hints\r\nLink: </style.css>; rel=preload\r\n\r\n"
    final = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK"
    allow_final = asyncio.Event()

    async def upstream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.readuntil(b"\r\n\r\n")
            if segmented_response:
                writer.write(hints)
                await writer.drain()
                await allow_final.wait()
                writer.write(final)
            else:
                writer.write(hints + final)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(upstream, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        bridge = LocalAuthProxyBridge(f"http://127.0.0.1:{port}")
        await bridge.start()
        reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
        try:
            writer.write(b"GET http://example.invalid/ HTTP/1.1\r\nHost: example.invalid\r\n\r\n")
            await writer.drain()
            assert await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 2) == hints
            allow_final.set()
            response = await asyncio.wait_for(reader.read(), 2)
            assert response.startswith(b"HTTP/1.1 200 OK\r\n")
            assert response.endswith(b"\r\n\r\nOK")
        finally:
            allow_final.set()
            writer.close()
            await writer.wait_closed()
            await bridge.stop()


async def test_proxy_bridge_stop_closes_idle_clients() -> None:
    bridge = LocalAuthProxyBridge("http://127.0.0.1:1")
    await bridge.start()
    reader, writer = await asyncio.open_connection("127.0.0.1", bridge.port)
    try:
        await asyncio.wait_for(bridge.stop(), timeout=2)
        assert await asyncio.wait_for(reader.read(), timeout=2) == b""
    finally:
        writer.close()
        await writer.wait_closed()
        await bridge.stop()


def _write_sleep_stub(bin_path: Path) -> None:
    bin_path.write_text("#!/bin/sh\ntrap 'exit 0' TERM INT\nwhile true; do sleep 0.1; done\n", encoding="utf-8")
    bin_path.chmod(0o755)


@pytest.mark.parametrize("transient_permission_error", [False, True])
async def test_stop_terminates_browser_helpers_after_leader_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transient_permission_error: bool
) -> None:
    backend = HostMacosSandboxBackend(engine_cache_dir=tmp_path / "cache")
    helper_done = tmp_path / "helper_done"
    child_script = (
        "import pathlib, signal, sys; "
        "signal.signal(signal.SIGTERM, lambda *_: "
        "(pathlib.Path(sys.argv[1]).touch(), sys.exit(0))); "
        "print('ready', flush=True); signal.pause()"
    )
    leader_script = (
        "import subprocess, sys; "
        "child = subprocess.Popen(sys.argv[1:], stdout=subprocess.PIPE); "
        "assert child.stdout.readline() == b'ready\\n'"
    )
    leader = subprocess.Popen(
        [sys.executable, "-c", leader_script, sys.executable, "-c", child_script, str(helper_done)],
        start_new_session=True,
    )
    handle = HostMacosSandboxHandle(
        profile_id="test-group",
        pid=leader.pid,
        process=leader,
        user_data_dir=tmp_path,
        downloads_dir=tmp_path,
    )
    signal_group = os.killpg
    seen_permission_error = False

    def signal_with_exit_race(pid: int, signum: int) -> None:
        nonlocal seen_permission_error
        if pid == handle.pid and signum == 0 and transient_permission_error and not seen_permission_error:
            seen_permission_error = True
            raise PermissionError("temporary permission error while helper exits")
        signal_group(pid, signum)

    monkeypatch.setattr(os, "killpg", signal_with_exit_race)
    try:
        assert await asyncio.to_thread(leader.wait, 3) == 0
        await backend.stop(handle.profile_id, handle, max_wait_sec=1.0)
        assert helper_done.is_file()
        assert seen_permission_error == transient_permission_error
    finally:
        try:
            signal_group(leader.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


async def test_cancelled_browser_start_reaps_process_and_closes_bridge(tmp_path: Path, monkeypatch) -> None:
    binary = tmp_path / "browser"
    _write_sleep_stub(binary)
    backend = HostMacosSandboxBackend(
        engine_cache_dir=tmp_path / "cache",
        binary_override=binary,
    )
    started: asyncio.Future[subprocess.Popen] = asyncio.get_running_loop().create_future()
    proxy_ports: list[int] = []
    start_bridge = LocalAuthProxyBridge.start

    async def track_bridge(bridge: LocalAuthProxyBridge) -> int:
        port = await start_bridge(bridge)
        proxy_ports.append(port)
        return port

    async def wait_for_port(proc, user_data_dir):
        started.set_result(proc)
        await asyncio.Event().wait()

    monkeypatch.setattr(LocalAuthProxyBridge, "start", track_bridge)
    monkeypatch.setattr(backend, "_wait_for_devtools_port", wait_for_port)
    store = AuthoritativeStateStore(tmp_path / "state")
    try:
        prof = store.create_profile(name="cancelled", fingerprint_platform="macos")
        spec = SandboxRuntimeSpec(
            runtime_instance_id="cancelled_instance",
            profile_id=prof.profile_id,
            zygote_generation="generation",
            network_bridge="host",
            egress_rules=EgressRuleSet(
                proxy_enforced=True,
                allowed_endpoints=(("127.0.0.1", 1),),
                allow_loopback_dns=False,
            ),
            hardware=prof.hardware_profile,
            readonly_font_mount=Path("/System/Library/Fonts"),
            readonly_extension_mounts=(),
            user_data_dir=tmp_path / "profile",
        )
        spawn = asyncio.create_task(backend.spawn(prof, spec, proxy_url="http://127.0.0.1:1"))
        proc = await asyncio.wait_for(asyncio.shield(started), timeout=2)
        try:
            spawn.cancel()
            with pytest.raises(asyncio.CancelledError):
                await spawn
            assert proc.poll() is not None
            with pytest.raises(ConnectionRefusedError):
                await asyncio.open_connection("127.0.0.1", proxy_ports[0])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
    finally:
        store.close()


async def test_desktop_mode_rejects_windows_profile_reports_capabilities_and_keeps_active_window_awake(tmp_path: Path) -> None:
    stub_bin = tmp_path / "stub_browser.sh"
    _write_sleep_stub(stub_bin)
    backend = HostMacosSandboxBackend(
        engine_cache_dir=tmp_path / "engine-cache",
        artifacts_root=tmp_path / "artifacts",
        prevent_idle_sleep=False,
        binary_override=stub_bin,
    )
    app = create_asgi_app(
        data_root=tmp_path / "app_data",
        admin_credential="secret_pass_123",
        sandbox_backend=backend,
    )
    try:
        hub = app.hub
        store = hub.store
        _, login_res = hub.login("secret_pass_123")
        tok = login_res["session_token"]
        csrf = login_res["csrf_token"]

        code, caps = await hub.handle_request("GET", "/api/v1/system/capabilities", session_token=tok)
        assert code == 200
        assert caps["runtime_mode"] == "desktop"
        assert caps["container_mode"] is False
        assert caps["remote_display_supported"] is False
        assert caps["window_activation_supported"] is True
        assert caps["runnable_platforms"] == ["macos"]
        assert caps["ip_protection_level"] == "browser_args_only"

        win_prof = store.create_profile(
            name="WindowsProfile",
            fingerprint_platform="windows",
            fingerprint_seed=654321,
        )
        st, err = await hub.handle_request(
            "PATCH",
            f"/api/v1/profiles/{win_prof.profile_id}/runtime/desired-state",
            session_token=tok,
            csrf_token=csrf,
            origin="http://127.0.0.1:56661",
            body={"desired_state": "running"},
        )
        assert st == 422
        assert err["error"] == "unsupported_platform"
        assert err["details"]["supported_platforms"] == ["macos"]
        assert store.profiles[win_prof.profile_id].runtime.observed_state == "stopped"
        # Neither seed nor platform mutated
        assert store.profiles[win_prof.profile_id].fingerprint_platform == "windows"
        assert store.profiles[win_prof.profile_id].fingerprint_seed == 654321

        # Remote display WebSocket must fail closed with 4409 when remote_display_supported=False
        mac_prof = store.create_profile(name="MacActive", fingerprint_platform="macos")
        ws_events: list[dict[str, Any]] = []

        async def _ws_recv() -> dict[str, Any]:
            return {"type": "websocket.disconnect"}

        async def _ws_send(msg: dict[str, Any]) -> None:
            ws_events.append(msg)

        await app(
            {
                "type": "websocket",
                "path": f"/stream/{mac_prof.profile_id}/surface",
                "headers": [
                    (b"origin", b"http://127.0.0.1:56661"),
                    (b"cookie", f"cbrowser_session={tok}".encode("ascii")),
                ],
            },
            _ws_recv,
            _ws_send,
        )
        assert ws_events and ws_events[0]["type"] == "websocket.close"
        assert ws_events[0]["code"] == 4409

        # Spawn real HostMacosSandboxHandle via backend.spawn (no mock) and verify idle-sleep + stop/exit boundaries
        store.update_settings(idle_sleep_enabled=True, idle_sleep_minutes=1)
        coord = hub.coordinator
        await coord.start_profile(mac_prof.profile_id)
        handle = coord.active_handles[mac_prof.profile_id]
        assert backend.is_interactive_window_alive(mac_prof.profile_id, handle) is True
        coord.activities[mac_prof.profile_id].viewer_count = 0
        await coord.evaluate_idle_sleep(10.0)
        assert await coord.evaluate_idle_sleep(500.0) == []
        assert store.profiles[mac_prof.profile_id].runtime.observed_state == "running"

        # Negative boundary 1: manually_stopped=True stops treating window as alive and idle sleep reaps it
        handle.manually_stopped = True
        assert backend.is_interactive_window_alive(mac_prof.profile_id, handle) is False
        await coord.evaluate_idle_sleep(600.0)
        slept = await coord.evaluate_idle_sleep(670.0)
        assert slept == [mac_prof.profile_id]
        assert store.profiles[mac_prof.profile_id].runtime.observed_state == "sleeping"

        # Negative boundary 2: external child process termination is detected and reconciled to stopped
        await coord.start_profile(mac_prof.profile_id)
        handle2 = coord.active_handles[mac_prof.profile_id]
        handle2.process.terminate()
        handle2.process.wait(timeout=3)
        assert backend.is_interactive_window_alive(mac_prof.profile_id, handle2) is False
        reconciled = await coord.reconcile_exited_sandboxes()
        assert reconciled == [mac_prof.profile_id]
        assert store.profiles[mac_prof.profile_id].runtime.observed_state == "stopped"
    finally:
        app.hub.store.close()


async def test_resolve_engine_cdp_screenshot_fallback_caffeinate_timeout_and_cli(tmp_path: Path) -> None:
    import argparse
    import hashlib

    import websockets

    from cbrowser import engine_artifacts as ea
    from cbrowser.next_core.cli import _build_serve_backend
    from cbrowser.next_core.host_macos_backend import _cdp_capture_screenshot, _stop_caffeinate_proc

    # 1. HostMacosSandboxBackend.resolve_and_verify_engine() without binary_override
    cache_dir = tmp_path / "engine-cache"
    build_dir = cache_dir / "chromium-145.0.7632.109.2"
    main_rel = "Chromium.app/Contents/MacOS/Chromium"
    main_bin = build_dir / main_rel
    main_bin.parent.mkdir(parents=True, exist_ok=True)
    main_bin.write_bytes(b"\xcf\xfa\xed\xfe" + (0x0100000C).to_bytes(4, "little") + b"\x00" * 24 + b"arm64")
    main_bin.chmod(0o755)
    hashes = {main_rel: hashlib.sha256(main_bin.read_bytes()).hexdigest()}
    custom_reg = {
        ("darwin-arm64", "145.0.7632.109.2"): ea.ApprovedEngineArtifact(
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            chromium_version="145.0.7632.109",
            binary_relpath=main_rel,
            binary_format="macho",
            macho_cputype=0x0100000C,
            archive_name="cloakbrowser-darwin-arm64.tar.gz",
            archive_sha256="0" * 64,
            binary_sha256=hashes[main_rel],
            file_sha256s=hashes,
            integrity_mechanism=ea.INTEGRITY_MECHANISM_PINNED,
            trust_source=ea.TRUST_SOURCE_PINNED,
            signing_pubkeys=ea.UPSTREAM_SIGNING_PUBKEYS,
        )
    }
    real_backend = HostMacosSandboxBackend(
        engine_cache_dir=cache_dir,
        platform_tag="darwin-arm64",
        run_version_probe=False,
    )
    with mock.patch.dict(ea.APPROVED_ENGINE_ARTIFACTS, custom_reg, clear=True):
        with mock.patch.dict(os.environ, {"CLOAKBROWSER_VERSION": "148.0.0.0"}):
            with pytest.raises(ea.EngineArtifactError) as ver_exc:
                real_backend.resolve_and_verify_engine()
            assert ver_exc.value.code == "auto_update_bypass_env"
        resolved_bin = real_backend.resolve_and_verify_engine()
        assert resolved_bin.name == "Chromium"
        assert real_backend._verified_engine is not None

    # 2. _cdp_capture_screenshot handles >1 MiB frame size and ignores HTTP_PROXY via proxy=None
    large_png = b"\x89PNG\r\n\x1a\n" + (b"A" * (1_200_000))

    async def _ws_handler(ws: Any) -> None:
        raw = await ws.recv()
        req = json.loads(raw)
        assert req["method"] == "Page.captureScreenshot"
        await ws.send(json.dumps({"id": req["id"], "result": {"data": base64.b64encode(large_png).decode("ascii")}}))

    ws_srv = await websockets.serve(_ws_handler, "127.0.0.1", 0, max_size=32 * 1024 * 1024)
    ws_port = ws_srv.sockets[0].getsockname()[1]

    class _CdpJsonHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = json.dumps([{"type": "page", "webSocketDebuggerUrl": f"ws://127.0.0.1:{ws_port}/devtools/page/1"}]).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    cdp_http = ThreadingHTTPServer(("127.0.0.1", 0), _CdpJsonHandler)
    cdp_port = cdp_http.server_address[1]
    threading.Thread(target=cdp_http.serve_forever, daemon=True).start()
    try:
        with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:9", "ALL_PROXY": "http://127.0.0.1:9"}):
            shot = await _cdp_capture_screenshot(cdp_port)
        assert shot == large_png
        assert len(shot) > 1_048_576

        # Even if macOS screencapture times out, _default_macos_capture_window returns None cleanly so capture_preview falls back to CDP
        from cbrowser.next_core.host_macos_backend import _default_macos_capture_window

        with mock.patch(
            "cbrowser.next_core.host_macos_backend.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["screencapture"], 5),
        ):
            assert _default_macos_capture_window(os.getpid(), cdp_port) is None
    finally:
        ws_srv.close()
        await ws_srv.wait_closed()
        cdp_http.shutdown()
        cdp_http.server_close()

    # 3. _stop_caffeinate_proc handles subprocess.TimeoutExpired via .kill() without raising
    stub_caf = mock.MagicMock()
    stub_caf.wait.side_effect = [subprocess.TimeoutExpired(["caffeinate"], 2), 0]
    _stop_caffeinate_proc(stub_caf)
    stub_caf.terminate.assert_called_once()
    stub_caf.kill.assert_called_once()

    # 4. CLI _build_serve_backend supports --macos-backend / --engine-cache-dir and rejects --docker-backend + --macos-backend
    ns_mac = argparse.Namespace(
        docker_backend=False,
        macos_backend=True,
        zygote_image=None,
        runtime_sock_root=tmp_path,
        storage_volume=None,
        vault_volume=None,
        runtime_volume=None,
        artifacts_volume=None,
        engine_cache_volume=None,
        engine_cache_dir=tmp_path / "custom_cache",
        data_root=tmp_path / "data_root",
    )
    built_backend, use_mac = _build_serve_backend(ns_mac)
    assert use_mac is True
    assert isinstance(built_backend, HostMacosSandboxBackend)
    assert built_backend.engine_cache_dir == tmp_path / "custom_cache"

    ns_conflict = argparse.Namespace(**{**vars(ns_mac), "docker_backend": True})
    with pytest.raises(SystemExit):
        _build_serve_backend(ns_conflict)
