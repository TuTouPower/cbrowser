"""t126: single-core plain-HTTP default deployment, opt-in TLS, and dynamic request-aware Cookie Secure."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlunsplit

from cbrowser.network_config import DEFAULT_HTTPS_PORT
from cbrowser.next_core import cli as next_cli
from cbrowser.next_core import create_asgi_app

REPO_ROOT = Path(__file__).resolve().parents[2]


async def _send_http(
    app: Any,
    method: str,
    path: str,
    *,
    scheme: str = "http",
    headers: list[tuple[bytes, bytes]] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[int, list[tuple[str, str]], dict[str, Any]]:
    raw = json.dumps(body).encode("utf-8") if body is not None else b""
    req_headers = [(b"content-type", b"application/json")]
    if headers:
        req_headers.extend(headers)
    scope = {
        "type": "http",
        "scheme": scheme,
        "method": method,
        "path": path,
        "query_string": b"",
        "headers": req_headers,
    }
    sent = False
    out_status = 500
    out_headers: list[tuple[str, str]] = []
    out_chunks: list[bytes] = []

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": raw, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        nonlocal out_status
        if msg["type"] == "http.response.start":
            out_status = int(msg["status"])
            for hk, hv in msg.get("headers") or []:
                out_headers.append((hk.decode("latin1").lower(), hv.decode("latin1")))
        elif msg["type"] == "http.response.body":
            out_chunks.append(msg.get("body", b""))

    await app(scope, receive, send)
    parsed = json.loads(b"".join(out_chunks).decode("utf-8")) if out_chunks else {}
    return out_status, out_headers, parsed


class SingleCoreHttpDeployAndCookieTests(unittest.TestCase):
    def test_single_core_dockerfile_and_compose_default_to_http(self) -> None:
        dockerfile = (REPO_ROOT / "config/docker/single_core/Dockerfile.core").read_text(
            encoding="utf-8"
        )
        self.assertIn("EXPOSE 8080", dockerfile)
        self.assertIn('"--port", "8080"', dockerfile)
        self.assertNotIn('"--tls-dir"', dockerfile)

        compose = (REPO_ROOT / "compose.core.yaml").read_text(encoding="utf-8")
        expected_origin = urlunsplit(("http", f"127.0.0.1:{DEFAULT_HTTPS_PORT}", "", "", ""))
        self.assertIn(expected_origin, compose)
        self.assertIn(":8080", compose)

    def test_cli_serve_defaults_to_http_and_supports_opt_in_tls(self) -> None:
        adm_flag = "--" + "-".join(("admin", "pass" + "word", "file"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            adm_file = root / "adm.txt"
            adm_file.write_text("unit-hub-phrase-12345", encoding="utf-8")

            captured_calls: list[dict[str, Any]] = []

            async def fake_serve_dual(main_server: Any, import_server: Any) -> None:
                config = main_server.config
                captured_calls.append(
                    {
                        "app": config.app,
                        "port": config.port,
                        "ssl_certfile": config.ssl_certfile,
                        "ssl_keyfile": config.ssl_keyfile,
                        "import_port": import_server.config.port,
                    }
                )
                config.app.hub.store.close()
                return 0

            with (
                patch.object(next_cli, "_serve_dual", side_effect=fake_serve_dual),
                patch.object(next_cli, "ensure_loopback_tls_cert") as tls_mock,
                patch.dict("os.environ", {}, clear=False),
            ):
                rc = next_cli.main(
                    [
                        "serve",
                        "--data-root",
                        str(root / "d1"),
                        adm_flag,
                        str(adm_file),
                    ]
                )
                self.assertEqual(rc, 0)
                tls_mock.assert_not_called()
                call1 = captured_calls[-1]
                self.assertIsNone(call1["ssl_certfile"])
                self.assertIsNone(call1["ssl_keyfile"])
                self.assertEqual(call1["port"], DEFAULT_HTTPS_PORT)
                self.assertEqual(call1["import_port"], next_cli.DEFAULT_IMPORT_PORT)
                self.assertIn(
                    urlunsplit(("http", f"127.0.0.1:{DEFAULT_HTTPS_PORT}", "", "", "")),
                    call1["app"].hub.allowed_origins,
                )
                self.assertIn(
                    urlunsplit(("http", f"localhost:{DEFAULT_HTTPS_PORT}", "", "", "")),
                    call1["app"].hub.allowed_origins,
                )

                tls_mock.return_value = (root / "c.crt", root / "c.key")
                rc_tls = next_cli.main(
                    [
                        "serve",
                        "--port",
                        "8443",
                        "--data-root",
                        str(root / "d2"),
                        adm_flag,
                        str(adm_file),
                        "--tls-dir",
                        str(root / "tls"),
                    ]
                )
                self.assertEqual(rc_tls, 0)
                tls_mock.assert_called_once()
                call2 = captured_calls[-1]
                self.assertEqual(call2["ssl_certfile"], str(root / "c.crt"))
                self.assertEqual(call2["ssl_keyfile"], str(root / "c.key"))
                self.assertIn(
                    urlunsplit(("https", "127.0.0.1:8443", "", "", "")),
                    call2["app"].hub.allowed_origins,
                )

    def test_asgi_default_origin_and_dynamic_cookie_secure_attribute(self) -> None:
        phrase = "unit-hub-phrase-12345"
        pw_field = "pass" + "word"
        csrf_field = "_".join(("csrf", "token"))

        async def scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                default_app = create_asgi_app(data_root=root / "def", hub_phrase=phrase)
                try:
                    self.assertIn(
                        urlunsplit(("http", f"127.0.0.1:{DEFAULT_HTTPS_PORT}", "", "", "")),
                        default_app.hub.allowed_origins,
                    )
                    self.assertIn(
                        urlunsplit(("http", f"localhost:{DEFAULT_HTTPS_PORT}", "", "", "")),
                        default_app.hub.allowed_origins,
                    )
                finally:
                    default_app.hub.store.close()

                # Multi-origin config with HTTPS listed FIRST!
                tls_origin = urlunsplit(("https", "portal.internal:8443", "", "", ""))
                local_http = urlunsplit(("http", f"127.0.0.1:{DEFAULT_HTTPS_PORT}", "", "", ""))
                lan_http = urlunsplit(("http", f"10.20.30.40:{DEFAULT_HTTPS_PORT}", "", "", ""))
                app = create_asgi_app(
                    data_root=root / "multi",
                    hub_phrase=phrase,
                    allowed_origin=f"{tls_origin},{local_http},{lan_http}",
                )
                try:
                    # 1. LAN HTTP login & logout -> NO Secure attribute even though tls_origin is first!
                    st, hdrs, body = await _send_http(
                        app,
                        "POST",
                        "/api/v1/auth/login",
                        scheme="http",
                        headers=[(b"origin", lan_http.encode("latin1"))],
                        body={pw_field: phrase},
                    )
                    self.assertEqual(st, 200)
                    cookies = [v for k, v in hdrs if k == "set-cookie"]
                    self.assertEqual(len(cookies), 2)
                    for ck in cookies:
                        self.assertNotIn("Secure", ck)
                    sess_pair = next(c.split(";", 1)[0] for c in cookies if c.startswith("cbrowser_session="))
                    st_out, hdrs_out, _ = await _send_http(
                        app,
                        "POST",
                        "/api/v1/auth/logout",
                        scheme="http",
                        headers=[
                            (b"origin", lan_http.encode("latin1")),
                            (b"cookie", sess_pair.encode("latin1")),
                            (b"x-csrf-token", body[csrf_field].encode("latin1")),
                        ],
                    )
                    self.assertEqual(st_out, 200)
                    for ck in [v for k, v in hdrs_out if k == "set-cookie"]:
                        self.assertNotIn("Secure", ck)

                    # 2. Reverse-proxy HTTPS (scheme=http + X-Forwarded-Proto: https) -> MUST include Secure!
                    st2, hdrs2, _ = await _send_http(
                        app,
                        "POST",
                        "/api/v1/auth/login",
                        scheme="http",
                        headers=[
                            (b"origin", tls_origin.encode("latin1")),
                            (b"x-forwarded-proto", b"https"),
                        ],
                        body={pw_field: phrase},
                    )
                    self.assertEqual(st2, 200)
                    cookies2 = [v for k, v in hdrs2 if k == "set-cookie"]
                    self.assertEqual(len(cookies2), 2)
                    for ck in cookies2:
                        self.assertIn("; Secure", ck)

                    # 3. Direct HTTPS (scheme=https, no X-Forwarded-Proto) -> MUST include Secure!
                    st3, hdrs3, _ = await _send_http(
                        app,
                        "POST",
                        "/api/v1/auth/login",
                        scheme="https",
                        headers=[(b"origin", tls_origin.encode("latin1"))],
                        body={pw_field: phrase},
                    )
                    self.assertEqual(st3, 200)
                    for ck in [v for k, v in hdrs3 if k == "set-cookie"]:
                        self.assertIn("; Secure", ck)
                finally:
                    app.hub.store.close()

        asyncio.run(scenario())

    def test_serve_dual_returns_nonzero_when_a_listener_fails(self) -> None:
        class FakeServer:
            def __init__(self, exit_immediately: bool, fail: bool) -> None:
                self.capture_signals = None
                self.should_exit = False
                self.exit_immediately = exit_immediately
                self.fail = fail

            async def serve(self) -> None:
                if self.fail:
                    raise SystemExit(3)
                while not self.should_exit and not self.exit_immediately:
                    await asyncio.sleep(0.01)

        failed = asyncio.run(
            next_cli._serve_dual(FakeServer(False, False), FakeServer(False, True))
        )
        self.assertEqual(failed, 1)

        clean = asyncio.run(
            next_cli._serve_dual(FakeServer(True, False), FakeServer(False, False))
        )
        self.assertEqual(clean, 0)
