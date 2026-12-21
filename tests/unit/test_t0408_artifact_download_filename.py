"""t0408 artifact download preserves UTF-8 filenames in Content-Disposition."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

from cbrowser.next_core import create_asgi_app
from cbrowser.next_core.asgi_http_io import attachment_content_disposition

_FILENAME_RE = re.compile(r'(?:^|;)\s*filename="((?:[^"\\]|\\.)*)"')
_FILENAME_STAR_RE = re.compile(r"(?:^|;)\s*filename\*=(?P<charset>[^']*)'(?P<language>[^']*)'(?P<value>[^;]+)")


async def _asgi_http(
    app: Any,
    method: str,
    path: str,
    *,
    cookie: str = "",
    csrf: str = "",
    origin: str = "http://127.0.0.1:56661",
    body: bytes = b"",
) -> tuple[int, list[tuple[bytes, bytes]], bytes]:
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(msg: dict[str, Any]) -> None:
        sent.append(msg)

    headers: list[tuple[bytes, bytes]] = [(b"origin", origin.encode("latin1"))]
    if cookie:
        headers.append((b"cookie", cookie.encode("latin1")))
    if csrf:
        headers.append((b"x-csrf-token", csrf.encode("latin1")))
    if body:
        headers.append((b"content-type", b"application/json"))

    await app(
        {"type": "http", "method": method, "path": path, "query_string": b"", "headers": headers},
        receive,
        send,
    )
    start = next(m for m in sent if m["type"] == "http.response.start")
    raw = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), list(start["headers"]), raw


async def _login_headers(app: Any, password: str) -> tuple[str, str]:
    st, hdrs, raw = await _asgi_http(
        app,
        "POST",
        "/api/v1/auth/login",
        body=json.dumps({"password": password}).encode("utf-8"),
    )
    assert st == 200
    csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
    cookie = "; ".join(v.decode("latin1").split(";", 1)[0] for k, v in hdrs if k == b"set-cookie")
    return cookie, csrf


@pytest.mark.parametrize(
    ("raw_name", "expected_fallback"),
    [
        ('evil"\r\nX.md', "evil___X.md"),
        ("back\\slash.txt", "back_slash.txt"),
        ("  ..  ", "unnamed_artifact"),
    ],
)
def test_attachment_content_disposition_sanitizes_direct_helper_inputs(
    raw_name: str, expected_fallback: str
) -> None:
    header = attachment_content_disposition(raw_name)
    assert header.isascii()
    assert b"\r" not in header and b"\n" not in header
    assert b"?" not in header
    disposition, fallback, charset, decoded = _parse_content_disposition(
        header.decode("ascii")
    )
    assert disposition == "attachment"
    assert charset.lower() == "utf-8"
    assert fallback == expected_fallback
    assert decoded == raw_name


def _parse_content_disposition(value: str) -> tuple[str, str, str, str]:
    disposition = value.split(";", 1)[0].strip().lower()
    match = _FILENAME_RE.search(value)
    assert match is not None, f"missing ASCII filename fallback in {value!r}"
    star = _FILENAME_STAR_RE.search(value)
    assert star is not None, f"missing RFC 5987 filename* in {value!r}"
    return disposition, match.group(1), star.group("charset"), unquote(star.group("value"), encoding="utf-8", errors="strict")


@pytest.mark.parametrize(
    ("uploaded_name", "expected_name"),
    [
        ("WorkBuddy入门与Harness_15阶段.md", "WorkBuddy入门与Harness_15阶段.md"),
        ("Session1.1_大模型.md", "Session1.1_大模型.md"),
        ("中文 空格 报告.docx", "中文 空格 报告.docx"),
        ("plain-file_v1.2.md", "plain-file_v1.2.md"),
    ],
)
async def test_artifact_download_preserves_utf8_filename_in_both_routes(
    tmp_path: Path, uploaded_name: str, expected_name: str
) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
    )
    try:
        prof = app.hub.store.create_profile(name="Download Names")
        cookie, csrf = await _login_headers(app, "admin-secret-999")
        st, _, created_raw = await _asgi_http(
            app,
            "POST",
            f"/api/v1/profiles/{prof.profile_id}/artifacts",
            cookie=cookie,
            csrf=csrf,
            body=json.dumps(
                {
                    "filename": uploaded_name,
                    "direction": "upload",
                    "content_b64": base64.b64encode(b"download-body").decode("ascii"),
                }
            ).encode("utf-8"),
        )
        assert st == 201
        artifact = json.loads(created_raw.decode("utf-8"))
        assert artifact["name"] == expected_name

        for suffix in ("", "/download"):
            st, hdrs, raw = await _asgi_http(
                app,
                "GET",
                f"/api/v1/profiles/{prof.profile_id}/artifacts/{artifact['id']}{suffix}",
                cookie=cookie,
            )
            assert st == 200
            assert raw == b"download-body"
            disposition_bytes = next(v for k, v in hdrs if k == b"content-disposition")
            assert all(byte < 0x80 for byte in disposition_bytes)
            assert b"?" not in disposition_bytes
            assert b"\r" not in disposition_bytes and b"\n" not in disposition_bytes
            disposition, fallback, charset, decoded = _parse_content_disposition(
                disposition_bytes.decode("ascii")
            )
            assert disposition == "attachment"
            assert charset.lower() == "utf-8"
            assert decoded == expected_name
            assert fallback
            assert all(0x20 <= ord(ch) < 0x7F and ch not in '"\\' for ch in fallback)
            assert fallback.endswith(Path(expected_name).suffix)
            if expected_name.isascii():
                assert fallback == expected_name
    finally:
        app.hub.store.close()


async def test_artifact_download_keeps_sanitized_metadata_safe_in_header(tmp_path: Path) -> None:
    app = create_asgi_app(
        data_root=tmp_path / "data",
        admin_credential="admin-secret-999",
        allowed_origin="http://127.0.0.1:56661",
    )
    try:
        prof = app.hub.store.create_profile(name="Unsafe Names")
        cookie, csrf = await _login_headers(app, "admin-secret-999")
        st, _, created_raw = await _asgi_http(
            app,
            "POST",
            f"/api/v1/profiles/{prof.profile_id}/artifacts",
            cookie=cookie,
            csrf=csrf,
            body=json.dumps(
                {
                    "filename": 'evil"\r\nX-Injected: 1.md',
                    "direction": "upload",
                    "content_b64": base64.b64encode(b"x").decode("ascii"),
                }
            ).encode("utf-8"),
        )
        assert st == 201
        artifact = json.loads(created_raw.decode("utf-8"))
        st, hdrs, _ = await _asgi_http(
            app,
            "GET",
            f"/api/v1/profiles/{prof.profile_id}/artifacts/{artifact['id']}",
            cookie=cookie,
        )
        assert st == 200
        assert [k.lower() for k, _ in hdrs].count(b"x-injected") == 0
        disposition_bytes = next(v for k, v in hdrs if k == b"content-disposition")
        assert b"\r" not in disposition_bytes and b"\n" not in disposition_bytes
        assert b"?" not in disposition_bytes
        disposition, fallback, _, decoded = _parse_content_disposition(
            disposition_bytes.decode("ascii")
        )
        assert disposition == "attachment"
        assert fallback == artifact["name"]
        assert decoded == artifact["name"]
    finally:
        app.hub.store.close()
