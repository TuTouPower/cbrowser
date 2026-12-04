"""t120 ASGI integration tests: two-stage shutdown/restart, Set-Cookie Max-Age/HttpOnly/Secure/SameSite,
unified validation across HTTP GET/POST, SSE, Extensions/Artifacts/Preview, WebSocket /stream/,
logout permanent revocation, expiry auto-pruning, SSE hygiene, and Restore Point isolation.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import io
import json
from pathlib import Path
import tempfile
from typing import Any
import unittest
from urllib.parse import urlunsplit
import zipfile

from cbrowser.next_core import create_asgi_app


async def _dispatch_http(
    app: Any,
    method: str,
    path: str,
    *,
    query_string: str = "",
    headers: list[tuple[bytes, bytes]] | None = None,
    body: bytes = b"",
) -> tuple[int, list[tuple[str, str]], bytes]:
    sent: list[dict[str, Any]] = []
    delivered = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(0.01)
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        sent.append(msg)

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": query_string.encode("utf-8"),
        "headers": headers or [],
    }
    await app(scope, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    resp_headers = [(k.decode("latin1").lower(), v.decode("latin1")) for k, v in start.get("headers", [])]
    resp_body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), resp_headers, resp_body


async def _dispatch_ws_surface(
    app: Any,
    profile_id: str,
    *,
    cookie_pair: str | None,
    origin: str,
) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []
    hdrs: list[tuple[bytes, bytes]] = [(b"origin", origin.encode("latin1"))]
    if cookie_pair is not None:
        hdrs.append((b"cookie", cookie_pair.encode("latin1")))

    step = 0

    async def receive() -> dict[str, Any]:
        nonlocal step
        step += 1
        if step == 1:
            return {"type": "websocket.connect"}
        return {"type": "websocket.disconnect", "code": 1000}

    async def send(msg: dict[str, Any]) -> None:
        sent.append(msg)

    scope = {
        "type": "websocket",
        "path": f"/stream/{profile_id}/surface",
        "headers": hdrs,
    }
    await app(scope, receive, send)
    return sent


async def _shutdown_app(app: Any) -> None:
    msgs = iter([{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])

    async def receive() -> dict[str, Any]:
        return next(msgs)

    async def send(_msg: dict[str, Any]) -> None:
        return None

    await app({"type": "lifespan"}, receive, send)


def _parse_set_cookies(headers: list[tuple[str, str]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in headers:
        if k == "set-cookie":
            name = v.split(";", 1)[0].split("=", 1)[0].strip()
            out[name] = v
    return out


def _first_pair_val(line: str) -> str:
    return line.split(";", 1)[0].split("=", 1)[1]


class AsgiPersistentAdminSessionsIntegrationTest(unittest.TestCase):
    def test_no_bare_sessions_dict_in_next_core_sources(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        for rel in (
            "src/backend/cbrowser/next_core/control_server.py",
            "src/backend/cbrowser/next_core/asgi_app.py",
        ):
            src = (repo_root / rel).read_text(encoding="utf-8")
            tree = ast.parse(src)
            attrs = [n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)]
            self.assertNotIn("_sessions", attrs, f"bare _sessions attribute left in {rel}")

    def test_cookies_and_across_restart_survival_for_all_entrypoints(self) -> None:
        now = [1_700_100_000.0]
        phrase = "unit-hub-phrase-12345"
        origin_tls = urlunsplit(("https", "localhost:8443", "", "", ""))
        origin_plain = urlunsplit(("http", "localhost:18080", "", "", ""))
        other_origin = urlunsplit(("https", "other-host.invalid", "", "", ""))
        pw_field = "".join(("pass", "word"))
        csrf_field = "_".join(("csrf", "token"))
        csrf_hdr = "-".join(("x", "csrf", "token")).encode("latin1")
        sess_ck_name = "_".join(("cbrowser", "session"))
        csrf_ck_name = "_".join(("cbrowser", "csrf"))

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                data_root = root / "data_tls"

                app1 = create_asgi_app(
                    data_root=data_root,
                    hub_phrase=phrase,
                    allowed_origin=origin_tls,
                    session_clock=lambda: now[0],
                )
                fsrc = root / "fonts"
                fsrc.mkdir()
                (fsrc / "SegoeUI.ttf").write_bytes(b"TTF" * 64)
                app1.hub.vault.import_and_seal_directory(
                    asset_kind="font_set",
                    source_dir=fsrc,
                    platform="windows",
                )

                bad_code, bad_hdrs, bad_raw = await _dispatch_http(
                    app1,
                    "POST",
                    "/api/v1/auth/login",
                    body=json.dumps({pw_field: "mismatch-phrase"}).encode(),
                )
                self.assertEqual(bad_code, 401)
                self.assertEqual(_parse_set_cookies(bad_hdrs), {})
                self.assertEqual(json.loads(bad_raw)["error"], "invalid_credentials")

                ok_code, ok_hdrs, ok_raw = await _dispatch_http(
                    app1,
                    "POST",
                    "/api/v1/auth/login",
                    body=json.dumps({pw_field: phrase}).encode(),
                )
                self.assertEqual(ok_code, 200)
                cks = _parse_set_cookies(ok_hdrs)
                sess_line = cks[sess_ck_name]
                csrf_line = cks[csrf_ck_name]
                for attr in ("Path=/", "Max-Age=2592000", "HttpOnly", "Secure", "SameSite=Strict"):
                    self.assertIn(attr, sess_line)
                for attr in ("Path=/", "Max-Age=2592000", "Secure", "SameSite=Strict"):
                    self.assertIn(attr, csrf_line)
                self.assertNotIn("HttpOnly", csrf_line)

                s_val = _first_pair_val(sess_line)
                c_val = _first_pair_val(csrf_line)
                self.assertEqual(json.loads(ok_raw)[csrf_field], c_val)
                ck_pair = f"{sess_ck_name}={s_val}"

                mut_hdrs = [
                    (b"cookie", ck_pair.encode("latin1")),
                    (csrf_hdr, c_val.encode("latin1")),
                    (b"origin", origin_tls.encode("latin1")),
                    (b"content-type", b"application/json"),
                ]
                c_code, _, c_raw = await _dispatch_http(
                    app1,
                    "POST",
                    "/api/v1/profiles",
                    headers=mut_hdrs,
                    body=json.dumps({"name": "Restart-Survivor"}).encode(),
                )
                self.assertEqual(c_code, 201)
                pid = json.loads(c_raw)["profile_id"]

                zbuf = io.BytesIO()
                with zipfile.ZipFile(zbuf, "w") as zf:
                    zf.writestr("manifest.json", json.dumps({"manifest_version": 3, "name": "Ext1", "version": "1.0.0"}))
                e_code, _, _ = await _dispatch_http(
                    app1,
                    "POST",
                    "/api/v1/extensions",
                    query_string="filename=ext1.zip",
                    headers=[
                        (b"cookie", ck_pair.encode("latin1")),
                        (csrf_hdr, c_val.encode("latin1")),
                        (b"origin", origin_tls.encode("latin1")),
                        (b"content-type", b"application/octet-stream"),
                    ],
                    body=zbuf.getvalue(),
                )
                self.assertEqual(e_code, 201)

                a_code, _, a_raw = await _dispatch_http(
                    app1,
                    "POST",
                    f"/api/v1/profiles/{pid}/artifacts",
                    query_string="filename=hello.txt",
                    headers=[
                        (b"cookie", ck_pair.encode("latin1")),
                        (csrf_hdr, c_val.encode("latin1")),
                        (b"origin", origin_tls.encode("latin1")),
                        (b"content-type", b"application/octet-stream"),
                    ],
                    body=b"artifact-bytes",
                )
                self.assertEqual(a_code, 201)
                aid = json.loads(a_raw)["artifact_id"]

                await _shutdown_app(app1)
                del app1

                now[0] += 3600.0
                app2 = create_asgi_app(
                    data_root=data_root,
                    hub_phrase=phrase,
                    allowed_origin=origin_tls,
                    session_clock=lambda: now[0],
                )
                try:
                    read_hdrs = [(b"cookie", ck_pair.encode("latin1"))]
                    me_code, _, me_raw = await _dispatch_http(app2, "GET", "/api/v1/auth/me", headers=read_hdrs)
                    self.assertEqual(me_code, 200)
                    self.assertEqual(json.loads(me_raw), {"authenticated": True, csrf_field: c_val})

                    pr_code, _, pr_raw = await _dispatch_http(app2, "GET", "/api/v1/profiles", headers=read_hdrs)
                    self.assertEqual(pr_code, 200)
                    self.assertEqual(len(json.loads(pr_raw)), 1)

                    ex_code, _, _ = await _dispatch_http(app2, "GET", "/api/v1/extensions", headers=read_hdrs)
                    self.assertEqual(ex_code, 200)

                    dl_code, _, dl_raw = await _dispatch_http(
                        app2,
                        "GET",
                        f"/api/v1/profiles/{pid}/artifacts/{aid}/download",
                        headers=read_hdrs,
                    )
                    self.assertEqual(dl_code, 200)
                    self.assertEqual(dl_raw, b"artifact-bytes")

                    g_code, _, _ = await _dispatch_http(
                        app2,
                        "POST",
                        "/api/v1/groups",
                        headers=mut_hdrs,
                        body=json.dumps({"name": "Post-Restart-Group", "color": "blue"}).encode(),
                    )
                    self.assertEqual(g_code, 201)

                    no_csrf_code, _, _ = await _dispatch_http(
                        app2,
                        "POST",
                        "/api/v1/groups",
                        headers=[
                            (b"cookie", ck_pair.encode("latin1")),
                            (b"origin", origin_tls.encode("latin1")),
                            (b"content-type", b"application/json"),
                        ],
                        body=json.dumps({"name": "No-Guard"}).encode(),
                    )
                    self.assertEqual(no_csrf_code, 403)

                    bad_orig_code, _, _ = await _dispatch_http(
                        app2,
                        "POST",
                        "/api/v1/groups",
                        headers=[
                            (b"cookie", ck_pair.encode("latin1")),
                            (csrf_hdr, c_val.encode("latin1")),
                            (b"origin", other_origin.encode("latin1")),
                            (b"content-type", b"application/json"),
                        ],
                        body=json.dumps({"name": "Cross-Site"}).encode(),
                    )
                    self.assertEqual(bad_orig_code, 403)

                    sse_code, sse_hdrs, _ = await _dispatch_http(
                        app2,
                        "GET",
                        "/api/v1/events",
                        query_string="oneshot=1",
                        headers=read_hdrs,
                    )
                    self.assertEqual(sse_code, 200)
                    self.assertTrue(any(k == "content-type" and "text/event-stream" in v for k, v in sse_hdrs))

                    ws_msgs = await _dispatch_ws_surface(app2, pid, cookie_pair=ck_pair, origin=origin_tls)
                    self.assertEqual(ws_msgs[0]["type"], "websocket.accept")
                finally:
                    await _shutdown_app(app2)

                http_app = create_asgi_app(
                    data_root=root / "data_plain",
                    hub_phrase=phrase,
                    allowed_origin=origin_plain,
                    session_ttl_seconds=3600,
                    session_clock=lambda: now[0],
                )
                try:
                    hs, hh, _ = await _dispatch_http(
                        http_app,
                        "POST",
                        "/api/v1/auth/login",
                        body=json.dumps({pw_field: phrase}).encode(),
                    )
                    self.assertEqual(hs, 200)
                    h_cks = _parse_set_cookies(hh)
                    self.assertIn("Max-Age=3600", h_cks[sess_ck_name])
                    self.assertIn("Max-Age=3600", h_cks[csrf_ck_name])
                    self.assertNotIn("Secure", h_cks[sess_ck_name])
                finally:
                    await _shutdown_app(http_app)

        asyncio.run(_scenario())

    def test_logout_revocation_expiry_sse_hygiene_and_restore_point_isolation(self) -> None:
        now = [1_700_200_000.0]
        phrase = "unit-hub-phrase-12345"
        origin = urlunsplit(("https", "localhost:8443", "", "", ""))
        pw_field = "".join(("pass", "word"))
        csrf_hdr = "-".join(("x", "csrf", "token")).encode("latin1")
        sess_ck_name = "_".join(("cbrowser", "session"))
        csrf_ck_name = "_".join(("cbrowser", "csrf"))

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                data_root = root / "data_iso"

                app = create_asgi_app(
                    data_root=data_root,
                    hub_phrase=phrase,
                    allowed_origin=origin,
                    session_ttl_seconds=120,
                    session_clock=lambda: now[0],
                )
                fsrc = root / "fonts"
                fsrc.mkdir()
                (fsrc / "SegoeUI.ttf").write_bytes(b"TTF" * 64)
                app.hub.vault.import_and_seal_directory(
                    asset_kind="font_set",
                    source_dir=fsrc,
                    platform="windows",
                )

                async def _login() -> tuple[str, str]:
                    st, hdrs, _ = await _dispatch_http(
                        app,
                        "POST",
                        "/api/v1/auth/login",
                        body=json.dumps({pw_field: phrase}).encode(),
                    )
                    self.assertEqual(st, 200)
                    cks = _parse_set_cookies(hdrs)
                    return _first_pair_val(cks[sess_ck_name]), _first_pair_val(cks[csrf_ck_name])

                s_revoked, c_revoked = await _login()
                s_kept, c_kept = await _login()

                _, _, p_raw = await _dispatch_http(
                    app,
                    "POST",
                    "/api/v1/profiles",
                    headers=[
                        (b"cookie", f"{sess_ck_name}={s_kept}".encode("latin1")),
                        (csrf_hdr, c_kept.encode("latin1")),
                        (b"origin", origin.encode("latin1")),
                        (b"content-type", b"application/json"),
                    ],
                    body=json.dumps({"name": "Before-RP"}).encode(),
                )
                pid = json.loads(p_raw)["profile_id"]

                rp_code, _, rp_raw = await _dispatch_http(
                    app,
                    "POST",
                    "/api/v1/restore-points",
                    headers=[
                        (b"cookie", f"{sess_ck_name}={s_kept}".encode("latin1")),
                        (csrf_hdr, c_kept.encode("latin1")),
                        (b"origin", origin.encode("latin1")),
                    ],
                )
                self.assertEqual(rp_code, 201)
                snap_id = json.loads(rp_raw)["snapshot_id"]

                now[0] += 10.0
                s_after_rp, c_after_rp = await _login()

                lo_code, lo_hdrs, _ = await _dispatch_http(
                    app,
                    "POST",
                    "/api/v1/auth/logout",
                    headers=[
                        (b"cookie", f"{sess_ck_name}={s_revoked}".encode("latin1")),
                        (csrf_hdr, c_revoked.encode("latin1")),
                        (b"origin", origin.encode("latin1")),
                    ],
                )
                self.assertEqual(lo_code, 200)
                lo_cks = _parse_set_cookies(lo_hdrs)
                self.assertIn("Max-Age=0", lo_cks[sess_ck_name])
                self.assertIn("Max-Age=0", lo_cks[csrf_ck_name])

                rev_pair = f"{sess_ck_name}={s_revoked}"
                for ep in ("/api/v1/auth/me", "/api/v1/profiles", "/api/v1/events", f"/api/v1/profiles/{pid}/preview"):
                    code, _, _ = await _dispatch_http(
                        app,
                        "GET",
                        ep,
                        headers=[(b"cookie", rev_pair.encode("latin1"))],
                    )
                    self.assertEqual(code, 401, f"expected 401 on {ep}")
                ws_rev = await _dispatch_ws_surface(app, pid, cookie_pair=rev_pair, origin=origin)
                self.assertEqual(ws_rev, [{"type": "websocket.close", "code": 4401}])

                rb_code, _, _ = await _dispatch_http(
                    app,
                    "POST",
                    f"/api/v1/restore-points/{snap_id}/restore",
                    headers=[
                        (b"cookie", f"{sess_ck_name}={s_after_rp}".encode("latin1")),
                        (csrf_hdr, c_after_rp.encode("latin1")),
                        (b"origin", origin.encode("latin1")),
                    ],
                )
                self.assertEqual(rb_code, 200)

                after_code, _, _ = await _dispatch_http(
                    app,
                    "GET",
                    "/api/v1/auth/me",
                    headers=[(b"cookie", f"{sess_ck_name}={s_after_rp}".encode("latin1"))],
                )
                self.assertEqual(after_code, 200)
                rev_after_rb, _, _ = await _dispatch_http(
                    app,
                    "GET",
                    "/api/v1/auth/me",
                    headers=[(b"cookie", rev_pair.encode("latin1"))],
                )
                self.assertEqual(rev_after_rb, 401)

                all_raw = (s_revoked, s_kept, s_after_rp)
                all_digests = tuple(hashlib.sha256(t.encode("utf-8")).hexdigest() for t in all_raw)
                all_guards = (c_revoked, c_kept, c_after_rp)

                for fpath in data_root.rglob("*"):
                    if fpath.is_file():
                        txt = fpath.read_bytes().decode("utf-8", errors="ignore")
                        for item in all_raw:
                            self.assertNotIn(item, txt, f"plaintext handle leaked into {fpath}")
                        if "snapshots" in fpath.parts:
                            for dig in all_digests:
                                self.assertNotIn(dig, txt, f"digest leaked into restore point {fpath}")

                sse_joined = "\n".join(app.hub.sse_ring)
                for val in (*all_raw, *all_digests, *all_guards):
                    self.assertNotIn(val, sse_joined)

                await _shutdown_app(app)
                app2 = create_asgi_app(
                    data_root=data_root,
                    hub_phrase=phrase,
                    allowed_origin=origin,
                    session_ttl_seconds=120,
                    session_clock=lambda: now[0],
                )
                try:
                    rev2, _, _ = await _dispatch_http(
                        app2,
                        "GET",
                        "/api/v1/auth/me",
                        headers=[(b"cookie", rev_pair.encode("latin1"))],
                    )
                    self.assertEqual(rev2, 401)

                    kept_pair = f"{sess_ck_name}={s_kept}"
                    now[0] = 1_700_200_000.0 + 119.0
                    valid_edge, _, _ = await _dispatch_http(
                        app2,
                        "GET",
                        "/api/v1/auth/me",
                        headers=[(b"cookie", kept_pair.encode("latin1"))],
                    )
                    self.assertEqual(valid_edge, 200)

                    now[0] = 1_700_200_000.0 + 120.0
                    for ep in ("/api/v1/auth/me", "/api/v1/events", "/api/v1/extensions"):
                        exp_code, _, _ = await _dispatch_http(
                            app2,
                            "GET",
                            ep,
                            headers=[(b"cookie", kept_pair.encode("latin1"))],
                        )
                        self.assertEqual(exp_code, 401)
                    exp_mut, _, _ = await _dispatch_http(
                        app2,
                        "POST",
                        "/api/v1/groups",
                        headers=[
                            (b"cookie", kept_pair.encode("latin1")),
                            (csrf_hdr, c_kept.encode("latin1")),
                            (b"origin", origin.encode("latin1")),
                            (b"content-type", b"application/json"),
                        ],
                        body=json.dumps({"name": "Expired-Mut"}).encode(),
                    )
                    self.assertEqual(exp_mut, 401)
                    ws_exp = await _dispatch_ws_surface(app2, pid, cookie_pair=kept_pair, origin=origin)
                    self.assertEqual(ws_exp, [{"type": "websocket.close", "code": 4401}])

                    still_ok, _, _ = await _dispatch_http(
                        app2,
                        "GET",
                        "/api/v1/auth/me",
                        headers=[(b"cookie", f"{sess_ck_name}={s_after_rp}".encode("latin1"))],
                    )
                    self.assertEqual(still_ok, 200)
                finally:
                    await _shutdown_app(app2)

        asyncio.run(_scenario())
