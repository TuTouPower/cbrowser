"""HTTP header, cookie, static file, JSON response, and streamed upload IO helpers."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

_RFC5987_ATTR_CHARS = "!#$&+-.^_`|~"


def attachment_content_disposition(filename: str) -> bytes:
    """Build an ASCII-only attachment header with an RFC 5987 UTF-8 filename."""
    fallback = "".join(
        ch if 0x20 <= ord(ch) < 0x7F and ch not in {'"', "\\"} else "_"
        for ch in filename
    )
    if not fallback.strip(" ."):
        fallback = "unnamed_artifact"
    encoded = quote(filename, safe=_RFC5987_ATTR_CHARS, encoding="utf-8", errors="strict")
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{encoded}'.encode("ascii")


def extract_cookie(headers: list[tuple[bytes, bytes]], target_name: str) -> str | None:
    for k, v in headers:
        if k.lower() == b"cookie":
            for part in v.decode("latin1").split(";"):
                if "=" in part:
                    ck, cv = part.strip().split("=", 1)
                    if ck == target_name:
                        return cv
    return None


def extract_header(headers: list[tuple[bytes, bytes]], name: str) -> str | None:
    needle = name.lower().encode("latin1")
    for k, v in headers:
        if k.lower() == needle:
            return v.decode("latin1")
    return None


def is_tls_request(
    scope: dict[str, object],
    headers: list[tuple[bytes, bytes]],
    req_origin: str | None,
    allowed_origins: frozenset[str],
) -> bool:
    forwarded = extract_header(headers, "x-forwarded-proto")
    if forwarded:
        first_hop = forwarded.split(",", 1)[0].strip().lower()
        if first_hop in ("https", "http"):
            return first_hop == "https"
    if req_origin:
        low = req_origin.strip().lower()
        if low.startswith("https:"):
            return True
        if low.startswith("http:"):
            return False
    scheme_val = str(scope.get("scheme") or "").lower()
    if scheme_val == "https":
        return True
    return bool(allowed_origins) and all(o.lower().startswith("https:") for o in allowed_origins)


def resolve_admin_secret(explicit: str | None) -> str:
    if explicit is not None:
        return explicit
    secret_file = os.environ.get("CBROWSER_ADMIN_PASSWORD_FILE")
    if not secret_file or not Path(secret_file).is_file():
        raise RuntimeError("CBROWSER_ADMIN_PASSWORD_FILE is required and must exist")
    return Path(secret_file).read_text(encoding="utf-8").strip()


def parse_multipart_upload(raw_body: bytes, content_type: str) -> tuple[bytes, str | None]:
    """Extract the first uploaded file payload and filename from a multipart/form-data body."""
    from email.parser import BytesParser
    from email.policy import HTTP

    mime_hdr = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin1", "replace")
    msg = BytesParser(policy=HTTP).parsebytes(mime_hdr + raw_body)
    if not msg.is_multipart():
        raise ValueError("invalid multipart/form-data payload")
    for part in msg.iter_parts():
        if part.get_content_disposition() == "form-data":
            fname = part.get_filename()
            payload = part.get_payload(decode=True)
            if payload is not None and (fname is not None or part.get_param("name", header="content-disposition") == "file"):
                return bytes(payload), fname
    raise ValueError("multipart/form-data missing file field")


async def stream_request_to_tempfile(
    receive: Any,
    directory: Path,
    max_bytes: int,
) -> tuple[Path, int]:
    """Consume an HTTP body straight to a private temp file without buffering it all."""
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    fd, name = tempfile.mkstemp(prefix="bundle_", suffix=".ndjson", dir=str(directory))
    os.chmod(name, 0o600)
    path = Path(name)
    total = 0
    try:
        with os.fdopen(fd, "wb") as fp:
            while True:
                ev = await receive()
                if ev["type"] == "http.disconnect":
                    raise ConnectionError("client disconnected during import upload")
                if ev["type"] != "http.request":
                    continue
                chunk = ev.get("body", b"")
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("import bundle exceeds size limit")
                fp.write(chunk)
                if not ev.get("more_body", False):
                    break
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path, total


def collect_import_metadata(
    query: dict[str, Any],
    headers: list[tuple[bytes, bytes]],
) -> dict[str, Any]:
    def _bool(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in {"1", "true", "yes", "on"}

    meta: dict[str, Any] = {}
    mapping = {
        "target": "x-import-target",
        "profile_id": "x-import-profile-id",
        "name": "x-import-name",
        "group_id": "x-import-group-id",
        "proxy_id": "x-import-proxy-id",
        "platform": "x-import-platform",
        "font_set_id": "x-import-font-set-id",
        "binding_policy": "x-import-binding-policy",
        "idempotency_key": "idempotency-key",
    }
    for key, header in mapping.items():
        value = query.get(key)
        if value is None:
            value = extract_header(headers, header)
        if value is not None:
            meta[key] = str(value)
    for key, header in (
        ("direct_egress_confirmed", "x-import-direct-egress"),
        ("include_history", "x-import-include-history"),
        ("include_passwords", "x-import-include-passwords"),
        ("include_preferences", "x-import-include-preferences"),
    ):
        value = query.get(key)
        if value is None:
            value = extract_header(headers, header)
        if value is not None:
            meta[key] = _bool(value)
    return meta


def if_none_match_satisfied(header_val: str | None, etag: str) -> bool:
    if not header_val:
        return False
    stripped = header_val.strip()
    if stripped == "*":
        return True
    for raw_tag in stripped.split(","):
        candidate = raw_tag.strip()
        if candidate.startswith("W/"):
            candidate = candidate[2:].strip()
        if candidate == etag:
            return True
    return False


def resolve_static_file(static_dir: Path, request_path: str) -> Path | None:
    root = static_dir.resolve()
    rel = request_path.lstrip("/") or "index.html"
    candidate = (root / rel).resolve()
    if not candidate.is_relative_to(root):
        return None
    if candidate.is_file():
        return candidate
    if "." not in Path(rel).name:
        index = root / "index.html"
        if index.is_file():
            return index
    return None


async def serve_static_http(
    static_dir: Path,
    etag_cache: dict[tuple[str, int, int], str],
    method: str,
    request_path: str,
    headers: list[tuple[bytes, bytes]],
    send: Any,
) -> None:
    target_file = resolve_static_file(static_dir, request_path)
    if target_file is None:
        not_found_body = b"" if method == "HEAD" else b"Not Found"
        await send(
            {
                "type": "http.response.start",
                "status": 404,
                "headers": [
                    (b"content-type", b"text/plain; charset=utf-8"),
                    (b"content-length", b"9"),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": not_found_body, "more_body": False})
        return

    static_root = static_dir.resolve()
    cache_control = (
        b"public, max-age=31536000, immutable"
        if target_file.is_relative_to(static_root / "assets")
        else b"no-cache, must-revalidate"
    )
    st = target_file.stat()
    cache_key = (str(target_file), st.st_mtime_ns, st.st_size)
    etag = etag_cache.get(cache_key)
    file_bytes: bytes | None = None
    if etag is None:
        file_bytes = target_file.read_bytes()
        etag = f'"{hashlib.sha256(file_bytes).hexdigest()[:32]}"'
        if len(etag_cache) > 512:
            etag_cache.clear()
        etag_cache[cache_key] = etag
    etag_bytes = etag.encode("latin1")
    if if_none_match_satisfied(extract_header(headers, "if-none-match"), etag):
        await send(
            {
                "type": "http.response.start",
                "status": 304,
                "headers": [(b"cache-control", cache_control), (b"etag", etag_bytes)],
            }
        )
        await send({"type": "http.response.body", "body": b"", "more_body": False})
        return

    ctype, _ = mimetypes.guess_type(str(target_file))
    content_type = (ctype or "application/octet-stream").encode("latin1")
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", content_type),
                (b"content-length", str(st.st_size).encode("latin1")),
                (b"cache-control", cache_control),
                (b"etag", etag_bytes),
            ],
        }
    )
    body_out = (
        b""
        if method == "HEAD"
        else (file_bytes if file_bytes is not None else target_file.read_bytes())
    )
    await send({"type": "http.response.body", "body": body_out, "more_body": False})


async def send_json(
    send: Any,
    status: int,
    payload: Any,
    extra_headers: list[tuple[bytes, bytes]] | None = None,
) -> None:
    headers = [(b"content-type", b"application/json; charset=utf-8")]
    if extra_headers:
        headers.extend(extra_headers)
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": json.dumps(payload, ensure_ascii=False).encode("utf-8")})


async def read_http_body(receive: Any) -> bytes:
    chunks: list[bytes] = []
    while True:
        ev = await receive()
        if ev["type"] == "http.request":
            chunks.append(ev.get("body", b""))
            if not ev.get("more_body", False):
                break
        elif ev["type"] == "http.disconnect":
            break
    return b"".join(chunks)


def is_raw_binary_upload(
    method: str,
    path: str,
    parts: list[str],
    query: dict[str, Any],
    req_content_type: str,
    raw_body: bytes,
) -> bool:
    return (
        method == "POST"
        and (
            path == "/api/v1/extensions"
            or (len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "artifacts")
        )
        and (
            "filename" in query
            or ("application/json" not in req_content_type and not raw_body.lstrip().startswith(b"{"))
        )
    )


def build_auth_cookie_headers(
    *,
    path: str,
    status: int,
    payload: Any,
    scope: dict[str, object],
    headers: list[tuple[bytes, bytes]],
    req_origin: str | None,
    allowed_origins: frozenset[str],
    session_ttl_seconds: int,
) -> tuple[list[tuple[bytes, bytes]], Any]:
    extra_headers: list[tuple[bytes, bytes]] = []
    secure_attr = "; Secure" if is_tls_request(scope, headers, req_origin, allowed_origins) else ""
    if path == "/api/v1/auth/login" and status == 200:
        s_tok = payload["session_token"]
        c_tok = payload["csrf_token"]
        extra_headers.append(
            (
                b"set-cookie",
                f"cbrowser_session={s_tok}; Path=/; Max-Age={session_ttl_seconds}; HttpOnly{secure_attr}; SameSite=Strict".encode("latin1"),
            )
        )
        extra_headers.append(
            (
                b"set-cookie",
                f"cbrowser_csrf={c_tok}; Path=/; Max-Age={session_ttl_seconds}{secure_attr}; SameSite=Strict".encode("latin1"),
            )
        )
        return extra_headers, {"authenticated": True, "csrf_token": c_tok}
    if path == "/api/v1/auth/logout" and status == 200:
        extra_headers.append((b"set-cookie", f"cbrowser_session=; Path=/; Max-Age=0; HttpOnly{secure_attr}; SameSite=Strict".encode("latin1")))
        extra_headers.append((b"set-cookie", f"cbrowser_csrf=; Path=/; Max-Age=0{secure_attr}; SameSite=Strict".encode("latin1")))
    return extra_headers, payload
