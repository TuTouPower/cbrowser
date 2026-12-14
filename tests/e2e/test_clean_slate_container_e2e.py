"""Container-level E2E suite for the clean-slate 2-image architecture.

Runs ONLY when ``CBROWSER_RUN_E2E=1`` is explicitly set on a Linux / OrbStack Docker host.
Uses strictly isolated container names, ports, and a dedicated test bridge
(`cbrowser-e2e-core-br0`) with deterministic cleanup so live instances are never touched.

Verifies:
1. Per-profile fontconfig `<rejectfont>` hiding Linux base & CJK fonts (`fc-list` == "")
2. Real X11 `guest_daemon capture-once` producing a valid binary `CBSF` frame decoded by
   `decode_surface_packet`, a valid PNG thumbnail, and strictly 0 frames when static
3. Real atomic dual-stack `nftables` `policy drop;` load inside an isolated container netns
   physically blocking non-proxy TCP egress while preserving loopback
4. Real `cbrowser-core:2.0.0` container serving `/api/v1/health`, embedded SPA `index.html`,
   `/api/v1/auth/login` (`/data/auth` isolated persistence), profile CRUD & SSE over both
   default HTTP and explicit `--tls-dir` HTTPS (`Secure` cookies)
5. Real `DockerSandboxBackend` spawning isolated Zygote sandboxes on one shared bridge,
   streaming live binary `CBSF` frames over UDS, forwarding structured CJK input, and stopping cleanly
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import socket
import ssl
import subprocess
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.serial,
    pytest.mark.e2e_images("CBROWSER_CORE_IMAGE", "CBROWSER_ZYGOTE_IMAGE"),
]

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    DockerSandboxBackend,
    EgressRuleSet,
    InputEventFrame,
    InputKind,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
    decode_surface_packet,
    render_nftables_atomic_ruleset,
    render_profile_fontconfig_xml,
)


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@unittest.skipUnless(
    os.environ.get("CBROWSER_RUN_E2E") == "1",
    "set CBROWSER_RUN_E2E=1 on a Docker host to run live container E2E verification",
)
class CleanSlateContainerE2ETest(unittest.TestCase):
    def test_zygote_fontconfig_and_live_x11_cbsf_capture_in_container(self) -> None:
        zygote_image = os.environ.get("CBROWSER_ZYGOTE_IMAGE")
        if not zygote_image:
            self.skipTest("CBROWSER_ZYGOTE_IMAGE not set")

        fc_xml = render_profile_fontconfig_xml(Path("/opt/empty-fonts"), include_cjk_fonts=False)
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            out_dir = tpath / "out"
            out_dir.mkdir()
            (tpath / "fonts.conf").write_text(fc_xml, encoding="utf-8")

            # 1. Fontconfig hides all Linux base & CJK fonts when empty mount is bound
            t0 = time.monotonic()
            proc = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--read-only",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges:true",
                    "-v",
                    f"{tpath}:/mnt/spec:ro",
                    "-e",
                    "FONTCONFIG_FILE=/mnt/spec/fonts.conf",
                    zygote_image,
                    "fc-list",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            )
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            self.assertEqual(proc.stdout.strip(), "")
            self.assertLess(elapsed_ms, 5000.0)

            # 2. Live Xvfb + libX11 capture emits decodable CBSF binary frame + PNG + 0-frame static invariant
            cap = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--read-only",
                    "--tmpfs",
                    "/tmp:rw,size=128m",
                    "--shm-size=256m",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges:true",
                    "-v",
                    f"{out_dir}:/mnt/out:rw",
                    zygote_image,
                    "python3",
                    "-m",
                    "cbrowser.next_core.guest_daemon",
                    "capture-once",
                    "--display",
                    ":99",
                    "--width",
                    "320",
                    "--height",
                    "240",
                    "--out-cbsf",
                    "/mnt/out/frame.cbsf",
                    "--out-png",
                    "/mnt/out/preview.png",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=20,
            )
            summary = json.loads(cap.stdout.strip().splitlines()[-1])
            self.assertGreater(summary["first_frame_bytes"], 15)
            self.assertFalse(summary["static_second_frame_emitted"])

            pkt = decode_surface_packet((out_dir / "frame.cbsf").read_bytes())
            self.assertEqual(pkt.frame_seq, 1)
            self.assertGreater(len(pkt.tiles), 0)
            png_bytes = (out_dir / "preview.png").read_bytes()
            self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_nftables_atomic_drop_blocks_direct_egress_in_container(self) -> None:
        zygote_image = os.environ.get("CBROWSER_ZYGOTE_IMAGE")
        if not zygote_image:
            self.skipTest("CBROWSER_ZYGOTE_IMAGE not set")

        direct_rules = EgressRuleSet(
            proxy_enforced=False,
            allowed_endpoints=(),
            allow_loopback_dns=True,
            default_policy="ACCEPT",
        )
        rules = EgressRuleSet(
            proxy_enforced=True,
            allowed_endpoints=(("198.51.100.10", 1080),),
            allow_loopback_dns=False,
            default_policy="DROP",
        )
        direct_script = render_nftables_atomic_ruleset(direct_rules)
        nft_script = render_nftables_atomic_ruleset(rules)
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            (tpath / "direct.nft").write_text(direct_script, encoding="utf-8")
            (tpath / "egress.nft").write_text(nft_script, encoding="utf-8")
            (tpath / "seed_docker_nat.nft").write_text(
                "table ip nat {\n  chain DOCKER_OUTPUT {\n  }\n}\n",
                encoding="utf-8",
            )
            probe_py = (
                "import json, socket, subprocess; "
                "subprocess.run(['nft', '-f', '/mnt/spec/seed_docker_nat.nft'], check=True); "
                "subprocess.run(['nft', '-f', '/mnt/spec/direct.nft'], check=True); "
                "subprocess.run(['nft', '-f', '/mnt/spec/direct.nft'], check=True); "
                "direct_lst = subprocess.run(['nft', 'list', 'ruleset'], capture_output=True, text=True, check=True).stdout; "
                "subprocess.run(['nft', '-f', '/mnt/spec/egress.nft'], check=True); "
                "lst = subprocess.run(['nft', 'list', 'ruleset'], capture_output=True, text=True, check=True).stdout; "
                "blocked = False; "
                "s = socket.socket(); s.settimeout(1.0); "
                "\ntry:\n s.connect(('1.1.1.1', 443))\nexcept OSError:\n blocked = True\nfinally:\n s.close()\n"
                "print(json.dumps({"
                "'docker_nat_preserved': 'chain DOCKER_OUTPUT' in direct_lst and 'chain DOCKER_OUTPUT' in lst, "
                "'direct_dns_rule': '127.0.0.11' in direct_lst, "
                "'policy_drop': 'policy drop;' in lst, "
                "'endpoint_present': '198.51.100.10 . 1080' in lst, "
                "'direct_blocked': blocked}))"
            )
            proc = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--read-only",
                    "--tmpfs",
                    "/tmp:rw,size=64m",
                    "--cap-drop=ALL",
                    "--cap-add=NET_ADMIN",
                    "-v",
                    f"{tpath}:/mnt/spec:ro",
                    zygote_image,
                    "python3",
                    "-c",
                    probe_py,
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=20,
            )
            res = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertTrue(res["docker_nat_preserved"])
            self.assertTrue(res["direct_dns_rule"])
            self.assertTrue(res["policy_drop"])
            self.assertTrue(res["endpoint_present"])
            self.assertTrue(res["direct_blocked"])

    # t134 (p208): removed superseded `test_single_core_https_container_serves_api_spa_and_sse`
    # in full because it predated t120 `/data/auth` mount isolation and t126 default HTTP 8080
    # deployment; replaced below by dedicated default-HTTP and explicit `--tls-dir` HTTPS cases.
    def test_single_core_default_http_container_serves_api_spa_and_sse(self) -> None:
        core_image = os.environ.get("CBROWSER_CORE_IMAGE")
        if not core_image:
            self.skipTest("CBROWSER_CORE_IMAGE not set")

        port = _free_tcp_port()
        origin = f"http://127.0.0.1:{port}"
        cname = f"cbrowser-e2e-core-{secrets.token_hex(4)}"
        admin_pw = f"e2e_adm_{secrets.token_urlsafe(12)}"

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            data_dir = tpath / "data"
            for sub in ("state", "auth", "storage", "vault", "artifacts"):
                (data_dir / sub).mkdir(parents=True)
                os.chmod(data_dir / sub, 0o777)
            pw_file = tpath / "admin_password"
            pw_file.write_text(admin_pw, encoding="utf-8")
            os.chmod(pw_file, 0o644)

            try:
                subprocess.run(
                    [
                        "docker",
                        "run",
                        "-d",
                        "--rm",
                        "--name",
                        cname,
                        "--read-only",
                        "--tmpfs",
                        "/tmp:rw,size=128m",
                        "-p",
                        f"127.0.0.1:{port}:8080",
                        "-e",
                        f"CBROWSER_ALLOWED_ORIGIN={origin}",
                        "-v",
                        f"{data_dir}/state:/data/state:rw",
                        "-v",
                        f"{data_dir}/auth:/data/auth:rw",
                        "-v",
                        f"{data_dir}/storage:/data/storage:rw",
                        "-v",
                        f"{data_dir}/vault:/data/vault:rw",
                        "-v",
                        f"{data_dir}/artifacts:/data/artifacts:rw",
                        "-v",
                        f"{pw_file}:/run/secrets/admin_password:ro",
                        core_image,
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                deadline = time.monotonic() + 15.0
                health_ok = False
                while time.monotonic() < deadline:
                    try:
                        with urllib.request.urlopen(f"{origin}/api/v1/health", timeout=2.0) as resp:
                            if resp.status == 200:
                                body = json.loads(resp.read().decode("utf-8"))
                                if body.get("status") == "ok":
                                    health_ok = True
                                    break
                    except OSError:
                        time.sleep(0.25)
                self.assertTrue(health_ok, "core HTTP container did not become healthy in time")

                with urllib.request.urlopen(f"{origin}/", timeout=5.0) as resp:
                    self.assertEqual(resp.status, 200)
                    html = resp.read().decode("utf-8")
                    self.assertIn("<div id=\"root\"></div>", html)

                login_req = urllib.request.Request(
                    f"{origin}/api/v1/auth/login",
                    data=json.dumps({"password": admin_pw}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(login_req, timeout=5.0) as resp:
                    self.assertEqual(resp.status, 200)
                    cookies = [c.split(";", 1)[0] for c in resp.headers.get_all("Set-Cookie") or []]
                    login_data = json.loads(resp.read().decode("utf-8"))
                    csrf = login_data["csrf_token"]
                cookie_header = "; ".join(cookies)

                create_req = urllib.request.Request(
                    f"{origin}/api/v1/profiles",
                    data=json.dumps({"name": "Container-E2E-Profile"}).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Cookie": cookie_header,
                        "X-CSRF-Token": csrf,
                        "Origin": origin,
                    },
                    method="POST",
                )
                with urllib.request.urlopen(create_req, timeout=5.0) as resp:
                    self.assertEqual(resp.status, 201)
                    created = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(created["name"], "Container-E2E-Profile")

                sse_req = urllib.request.Request(
                    f"{origin}/api/v1/events?oneshot=1",
                    headers={"Cookie": cookie_header},
                    method="GET",
                )
                with urllib.request.urlopen(sse_req, timeout=5.0) as resp:
                    self.assertEqual(resp.status, 200)
                    sse_text = resp.read().decode("utf-8")
                    self.assertIn("event: view_delta", sse_text)
            finally:
                subprocess.run(["docker", "rm", "-f", cname], capture_output=True, check=False)

    def test_single_core_tls_dir_container_serves_https_and_secure_cookies(self) -> None:
        core_image = os.environ.get("CBROWSER_CORE_IMAGE")
        if not core_image:
            self.skipTest("CBROWSER_CORE_IMAGE not set")

        port = _free_tcp_port()
        origin = f"https://127.0.0.1:{port}"
        cname = f"cbrowser-e2e-tls-{secrets.token_hex(4)}"
        admin_pw = f"e2e_tls_{secrets.token_urlsafe(12)}"

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            data_dir = tpath / "data"
            for sub in ("state", "auth", "storage", "vault", "artifacts", "tls"):
                (data_dir / sub).mkdir(parents=True)
                os.chmod(data_dir / sub, 0o777)
            pw_file = tpath / "admin_password"
            pw_file.write_text(admin_pw, encoding="utf-8")
            os.chmod(pw_file, 0o644)

            try:
                subprocess.run(
                    [
                        "docker",
                        "run",
                        "-d",
                        "--rm",
                        "--name",
                        cname,
                        "--read-only",
                        "--tmpfs",
                        "/tmp:rw,size=128m",
                        "-p",
                        f"127.0.0.1:{port}:8080",
                        "-e",
                        f"CBROWSER_ALLOWED_ORIGIN={origin}",
                        "-v",
                        f"{data_dir}/state:/data/state:rw",
                        "-v",
                        f"{data_dir}/auth:/data/auth:rw",
                        "-v",
                        f"{data_dir}/storage:/data/storage:rw",
                        "-v",
                        f"{data_dir}/vault:/data/vault:rw",
                        "-v",
                        f"{data_dir}/artifacts:/data/artifacts:rw",
                        "-v",
                        f"{data_dir}/tls:/data/tls:rw",
                        "-v",
                        f"{pw_file}:/run/secrets/admin_password:ro",
                        core_image,
                        "--tls-dir",
                        "/data/tls",
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                ssl_ctx = ssl.create_default_context()
                ssl_ctx.check_hostname = False
                ssl_ctx.verify_mode = ssl.CERT_NONE

                deadline = time.monotonic() + 15.0
                health_ok = False
                while time.monotonic() < deadline:
                    try:
                        with urllib.request.urlopen(
                            f"{origin}/api/v1/health", timeout=2.0, context=ssl_ctx
                        ) as resp:
                            if resp.status == 200 and json.loads(resp.read().decode("utf-8")).get("status") == "ok":
                                health_ok = True
                                break
                    except OSError:
                        time.sleep(0.25)
                self.assertTrue(health_ok, "core --tls-dir HTTPS container did not become healthy in time")

                login_req = urllib.request.Request(
                    f"{origin}/api/v1/auth/login",
                    data=json.dumps({"password": admin_pw}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(login_req, timeout=5.0, context=ssl_ctx) as resp:
                    self.assertEqual(resp.status, 200)
                    raw_cookies = resp.headers.get_all("Set-Cookie") or []
                    self.assertTrue(any("Secure" in c and "cbrowser_session=" in c for c in raw_cookies))
            finally:
                subprocess.run(["docker", "rm", "-f", cname], capture_output=True, check=False)

    def test_docker_sandbox_backend_live_uds_cbsf_and_single_bridge_invariant(self) -> None:
        zygote_image = os.environ.get("CBROWSER_ZYGOTE_IMAGE")
        if not zygote_image:
            self.skipTest("CBROWSER_ZYGOTE_IMAGE not set")

        bridge = f"cbrowser-e2e-br-{secrets.token_hex(3)}"
        prefix = f"cbrowser-e2e-{secrets.token_hex(3)}"

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                store = AuthoritativeStateStore(root / "state")
                snaps = CowSnapshotStore(root / "storage")
                vault = SealedAssetVault(root / "vault")
                fdir = root / "fonts"
                fdir.mkdir()
                (fdir / "Arial.ttf").write_bytes(b"TTF" * 32)
                font_rec = vault.import_and_seal_directory(asset_kind="font_set", source_dir=fdir, platform="windows")

                backend = DockerSandboxBackend(
                    zygote_image=zygote_image,
                    bridge_name=bridge,
                    container_prefix=prefix,
                    runtime_sock_root=root / "socks",
                    apply_nftables=True,
                )
                coord = ZygoteSandboxCoordinator(store, snaps, vault, backend=backend)
                prof = store.create_profile(name="LiveUdsSandbox", font_set_id=font_rec.asset_id)
                frame_q = coord.subscribe_surface_frames(prof.profile_id)
                try:
                    await coord.start_profile(prof.profile_id)
                    self.assertEqual(coord.active_bridge_count(), 1)
                    # t0389+: capture stays off until watching demand;
                    # explicitly request the keyframe before first frame.
                    await backend.request_keyframe(prof.profile_id, coord.active_handles[prof.profile_id])
                    # Receive live binary CBSF frame from real Zygote container over UDS
                    pkt_bytes = await asyncio.wait_for(frame_q.get(), timeout=10.0)
                    pkt = decode_surface_packet(pkt_bytes)
                    self.assertGreater(len(pkt.tiles), 0)

                    # Forward structured CJK input, then keyframe over UDS
                    await coord.forward_input(
                        prof.profile_id,
                        InputEventFrame(viewer_id="e2e", kind=InputKind.TEXT_COMMIT, text="容器实测🚀"),
                    )
                    self.assertTrue(
                        await coord.backend.request_keyframe(prof.profile_id, coord.active_handles[prof.profile_id])
                    )
                    pkt2_bytes = await asyncio.wait_for(frame_q.get(), timeout=10.0)
                    pkt2 = decode_surface_packet(pkt2_bytes)
                    self.assertGreater(len(pkt2.tiles), 0)
                finally:
                    coord.unsubscribe_surface_frames(prof.profile_id, frame_q)
                    await coord.stop_profile(prof.profile_id)
                    store.close()
                    subprocess.run(["docker", "network", "rm", bridge], capture_output=True, check=False)

        asyncio.run(_run())

    # t134 (p208): removed superseded `test_single_core_container_loopback_proxy_probe_reaches_host_gateway`
    # that targeted `https://` against default-HTTP `Dockerfile.core` and omitted `/data/auth`;
    # replaced below with the aligned default-HTTP + `/data/auth` container probe test.
    def test_single_core_container_loopback_proxy_probe_reaches_host_gateway_over_default_http(self) -> None:
        import socketserver
        import threading
        from urllib.parse import urlunsplit
        from api_auth import create_auth_context
        from cbrowser.next_core import HOST_GATEWAY_HOSTNAME

        core_image = os.environ.get("CBROWSER_CORE_IMAGE")
        if not core_image:
            self.skipTest("CBROWSER_CORE_IMAGE not set")

        loopback_ip = "127.0.0.1"
        port = _free_tcp_port()
        origin = urlunsplit(("http", f"{loopback_ip}:{port}", "", "", ""))
        cname = f"cbrowser-e2e-loopprobe-{os.getpid()}"
        stub_hits: list[str] = []

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            data_dir = tpath / "data"
            for sub in ("state", "auth", "storage", "vault", "artifacts"):
                (data_dir / sub).mkdir(parents=True)
                os.chmod(data_dir / sub, 0o777)

            e2e_mount = tpath / "e2e_mount"
            e2e_mount.mkdir()
            echo_crt = e2e_mount / "echo.crt"
            echo_key = e2e_mount / "echo.key"
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:2048",
                    "-sha256",
                    "-days",
                    "2",
                    "-nodes",
                    "-keyout",
                    str(echo_key),
                    "-out",
                    str(echo_crt),
                    "-subj",
                    "/CN=api.ipify.org",
                    "-addext",
                    "subjectAltName=DNS:api.ipify.org",
                ],
                check=True,
                capture_output=True,
            )
            os.chmod(echo_crt, 0o644)

            srv_ssl = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            srv_ssl.load_cert_chain(certfile=str(echo_crt), keyfile=str(echo_key))

            class _ConnectEchoHandler(socketserver.BaseRequestHandler):
                def handle(self) -> None:
                    raw = b""
                    while b"\r\n\r\n" not in raw:
                        chunk = self.request.recv(4096)
                        if not chunk:
                            return
                        raw += chunk
                    first_line = raw.split(b"\r\n", 1)[0].decode("latin1", errors="replace")
                    stub_hits.append(first_line)
                    if first_line.upper().startswith("CONNECT "):
                        self.request.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                        with srv_ssl.wrap_socket(self.request, server_side=True) as tls_conn:
                            req_b = b""
                            while b"\r\n\r\n" not in req_b:
                                part = tls_conn.recv(4096)
                                if not part:
                                    break
                                req_b += part
                            body = b"93.184.216.34"
                            tls_conn.sendall(
                                b"HTTP/1.1 200 OK\r\n"
                                b"Content-Type: text/plain\r\n"
                                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                                + body
                            )

            class _ThreadedTcpServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
                daemon_threads = True
                allow_reuse_address = True

            proxy_srv = _ThreadedTcpServer(("0.0.0.0", 0), _ConnectEchoHandler)
            stub_port = int(proxy_srv.server_address[1])
            srv_thread = threading.Thread(target=proxy_srv.serve_forever, daemon=True)
            srv_thread.start()

            auth_ctx = create_auth_context(tpath, origin=origin)
            os.chmod(auth_ctx.admin_password_file, 0o644)

            has_data_vol = (
                subprocess.run(
                    ["docker", "volume", "inspect", "cbrowser-data"],
                    capture_output=True,
                    check=False,
                ).returncode
                == 0
            )
            extra_vol_args: list[str] = []
            py_env_path = "/app/src/backend"
            if has_data_vol:
                extra_vol_args.extend(
                    [
                        "--mount",
                        "type=volume,source=cbrowser-data,target=/data/engine-cache,readonly,volume-subpath=engine-cache",
                        "-e",
                        "CBROWSER_GEOIP_DB=/data/engine-cache/geoip/GeoLite2-City.mmdb",
                    ]
                )
            else:
                fake_mmdb = e2e_mount / "GeoLite2-City.mmdb"
                fake_mmdb.write_bytes(b"MMDB_E2E_STUB")
                os.chmod(fake_mmdb, 0o644)
                shim_pkg = e2e_mount / "pyshim" / "geoip2"
                shim_pkg.mkdir(parents=True)
                (shim_pkg / "__init__.py").write_text("", encoding="utf-8")
                (shim_pkg / "database.py").write_text(
                    "class _Obj:\n"
                    "    def __init__(self, **kw):\n"
                    "        self.__dict__.update(kw)\n"
                    "class Reader:\n"
                    "    def __init__(self, _p): pass\n"
                    "    def __enter__(self): return self\n"
                    "    def __exit__(self, *a): return False\n"
                    "    def city(self, _ip):\n"
                    "        return _Obj(country=_Obj(iso_code='US', name='United States'), city=_Obj(name='Los Angeles'))\n",
                    encoding="utf-8",
                )
                for p in (e2e_mount / "pyshim").rglob("*"):
                    os.chmod(p, 0o755 if p.is_dir() else 0o644)
                os.chmod(e2e_mount / "pyshim", 0o755)
                py_env_path = "/mnt/e2e/pyshim:/app/src/backend"
                extra_vol_args.extend(["-e", "CBROWSER_GEOIP_DB=/mnt/e2e/GeoLite2-City.mmdb"])

            os.chmod(e2e_mount, 0o755)
            try:
                subprocess.run(
                    [
                        "docker",
                        "run",
                        "-d",
                        "--rm",
                        "--name",
                        cname,
                        "--read-only",
                        "--tmpfs",
                        "/tmp:rw,size=128m",
                        f"--add-host={HOST_GATEWAY_HOSTNAME}:host-gateway",
                        "-p",
                        f"{loopback_ip}:{port}:8080",
                        "-e",
                        f"CBROWSER_ALLOWED_ORIGIN={origin}",
                        "-e",
                        "SSL_CERT_FILE=/mnt/e2e/echo.crt",
                        "-e",
                        f"PYTHONPATH={py_env_path}",
                        *extra_vol_args,
                        "-v",
                        f"{e2e_mount}:/mnt/e2e:ro",
                        "-v",
                        f"{echo_crt}:/usr/local/lib/python3.15/site-packages/certifi/cacert.pem:ro",
                        "-v",
                        f"{data_dir}/state:/data/state:rw",
                        "-v",
                        f"{data_dir}/auth:/data/auth:rw",
                        "-v",
                        f"{data_dir}/storage:/data/storage:rw",
                        "-v",
                        f"{data_dir}/vault:/data/vault:rw",
                        "-v",
                        f"{data_dir}/artifacts:/data/artifacts:rw",
                        "-v",
                        f"{auth_ctx.admin_password_file}:/run/secrets/admin_password:ro",
                        core_image,
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )

                deadline = time.monotonic() + 15.0
                ready = False
                while time.monotonic() < deadline:
                    try:
                        with urllib.request.urlopen(f"{origin}/api/v1/health", timeout=2.0) as resp:
                            if resp.status == 200:
                                ready = True
                                break
                    except OSError:
                        time.sleep(0.25)
                self.assertTrue(ready, "core container did not become healthy")

                import httpx

                with httpx.Client(base_url=origin, trust_env=False, timeout=10.0) as client:
                    headers = auth_ctx.login_sync(origin, client)
                    create_resp = client.post(
                        "/api/v1/proxies",
                        headers=headers,
                        json={"proxy_url": f"{loopback_ip}:{stub_port}"},
                    )
                    self.assertEqual(create_resp.status_code, 201)
                    created_prx = create_resp.json()
                    prx_id = created_prx["id"]
                    self.assertEqual(created_prx["host"], loopback_ip)

                    job_resp = client.post(
                        "/api/v1/proxies/probe-jobs",
                        headers=headers,
                        json={"proxy_ids": [prx_id]},
                    )
                    self.assertEqual(job_resp.status_code, 202)
                    job_id = job_resp.json()["job_id"]

                    probe_deadline = time.monotonic() + 15.0
                    job_state = "running"
                    while time.monotonic() < probe_deadline:
                        jr = client.get(f"/api/v1/proxies/probe-jobs/{job_id}", headers=headers)
                        self.assertEqual(jr.status_code, 200)
                        if jr.json()["state"] == "done":
                            job_state = "done"
                            break
                        time.sleep(0.2)
                    self.assertEqual(job_state, "done")

                    prx_after = client.get(f"/api/v1/proxies/{prx_id}", headers=headers).json()
                    self.assertGreaterEqual(len(stub_hits), 1)
                    self.assertEqual(prx_after["host"], loopback_ip)
                    self.assertEqual(prx_after["observation_status"], "ok")
                    self.assertEqual(prx_after["egress_ip"], "93.184.216.34")
                    self.assertIsNone(prx_after["observation_error_code"])
            finally:
                subprocess.run(["docker", "rm", "-f", cname], capture_output=True, check=False)
                proxy_srv.shutdown()
                proxy_srv.server_close()

    # t134 (p208): removed superseded `test_single_core_container_rebuild_preserves_admin_session_and_logout_revokes`
    # (which referenced undefined `_find_free_tcp_port` / `uuid` and used `https://` against
    # default HTTP `serve`); replaced below with the aligned default-HTTP rebuild persistence test.
    def test_single_core_container_rebuild_preserves_admin_session_and_logout_revokes_http(self) -> None:
        """[deploy] t120 AC-005 / t126: rebuilding cbrowser-core on the same data volume keeps login active; logout revokes permanently."""
        import httpx

        core_img = os.environ.get("CBROWSER_CORE_IMAGE", "cbrowser-core:2.0.0")
        inspect_core = subprocess.run(["docker", "image", "inspect", core_img], capture_output=True)
        if inspect_core.returncode != 0:
            self.skipTest(f"{core_img} image not built locally")

        host_port = _free_tcp_port()
        origin = f"http://127.0.0.1:{host_port}"
        phrase = "e2e-persist-phrase-98765"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            data_dir.mkdir(mode=0o777)
            os.chmod(data_dir, 0o777)
            for sub in ("state", "auth", "storage", "vault", "artifacts"):
                (data_dir / sub).mkdir(parents=True, exist_ok=True)
                os.chmod(data_dir / sub, 0o777)
            adm_file = root / "adm_phrase.txt"
            adm_file.write_text(phrase + "\n", encoding="utf-8")
            os.chmod(adm_file, 0o644)

            def _boot_core(cname: str) -> None:
                subprocess.run(
                    [
                        "docker",
                        "run",
                        "-d",
                        "--name",
                        cname,
                        "-p",
                        f"127.0.0.1:{host_port}:8080",
                        "-v",
                        f"{data_dir}:/data",
                        "-v",
                        f"{adm_file}:/run/secrets/admin_password:ro",
                        "-e",
                        f"CBROWSER_ALLOWED_ORIGIN={origin}",
                        core_img,
                    ],
                    check=True,
                    capture_output=True,
                )
                deadline = time.monotonic() + 20.0
                with httpx.Client(base_url=origin, trust_env=False, timeout=5.0) as hc:
                    while time.monotonic() < deadline:
                        try:
                            if hc.get("/api/v1/health").status_code == 200:
                                return
                        except httpx.HTTPError:
                            pass
                        time.sleep(0.25)
                raise AssertionError(f"{cname} failed health readiness")

            c1 = f"cbrowser-e2e-sess1-{secrets.token_hex(4)}"
            c2 = f"cbrowser-e2e-sess2-{secrets.token_hex(4)}"
            c3 = f"cbrowser-e2e-sess3-{secrets.token_hex(4)}"
            try:
                _boot_core(c1)
                with httpx.Client(base_url=origin, trust_env=False, timeout=10.0) as client:
                    login_resp = client.post("/api/v1/auth/login", json={"password": phrase})
                    self.assertEqual(login_resp.status_code, 200)
                    raw_set_cookies = login_resp.headers.get_list("set-cookie")
                    self.assertTrue(any("Max-Age=2592000" in sc and "cbrowser_session=" in sc for sc in raw_set_cookies))
                    self.assertTrue(any("Max-Age=2592000" in sc and "cbrowser_csrf=" in sc for sc in raw_set_cookies))
                    guard_val = login_resp.json()["csrf_token"]
                    mut_headers = {"Origin": origin, "X-CSRF-Token": guard_val}

                    # Destroy c1 completely and start fresh c2 on the same data_dir
                    subprocess.run(["docker", "rm", "-f", c1], check=True, capture_output=True)
                    _boot_core(c2)

                    me_after = client.get("/api/v1/auth/me")
                    self.assertEqual(me_after.status_code, 200)
                    self.assertTrue(me_after.json()["authenticated"])

                    grp_after = client.post(
                        "/api/v1/groups",
                        headers=mut_headers,
                        json={"name": "AcrossRebuild", "color": "green"},
                    )
                    self.assertEqual(grp_after.status_code, 201)

                    saved_cookies = dict(client.cookies)
                    lo_resp = client.post("/api/v1/auth/logout", headers=mut_headers)
                    self.assertEqual(lo_resp.status_code, 200)

                    # Destroy c2 and start c3; replay pre-logout cookies -> must remain 401
                    subprocess.run(["docker", "rm", "-f", c2], check=True, capture_output=True)
                    _boot_core(c3)

                    with httpx.Client(base_url=origin, trust_env=False, cookies=saved_cookies, timeout=10.0) as stale_client:
                        stale_me = stale_client.get("/api/v1/auth/me")
                        self.assertEqual(stale_me.status_code, 401)
            finally:
                for cname in (c1, c2, c3):
                    subprocess.run(["docker", "rm", "-f", cname], capture_output=True, check=False)
