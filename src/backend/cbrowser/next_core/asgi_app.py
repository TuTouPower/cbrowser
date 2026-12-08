"""Production single-process ASGI 3.0 application uniting HTTP API, live SSE view stream,
binary CBSF surface WebSocket, fenced CDP automation WebSocket, and static frontend hosting.

Replaces Caddy + cbrowser-api + cbrowser-gateway + cbrowser-supervisor RPC hops
for local single-host operation, failing closed if admin secret file is unset.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import tempfile
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote

from .artifacts_and_extensions import ManagedExtensionCatalog, ProfileArtifactCatalog
from .cdp_automation import (
    DEFAULT_IMPORT_PORT,
    AutomationController,
    CdpTunnelFilter,
    is_import_local_port,
    is_loopback_host_header,
    resolve_profile_selector,
)
from .chrome_import_bundle import DEFAULT_MAX_BUNDLE_BYTES, IMPORT_TOKEN_PREFIX
from .control_server import (
    SingleCoreControlHub,
    encode_audio_packet,
    encode_surface_packet,
    format_error_response,
    format_sse_frame,
)
from .proxy_url_parser import GeoResolver, TransportFetcher
from .sandbox_zygote import SandboxBackend, ZygoteSandboxCoordinator
from .state_store import AuthoritativeStateStore
from .storage_cow import CowSnapshotStore, SealedAssetVault
from .surface_stream import (
    ClipboardMode,
    DirtyRect,
    InputEventFrame,
    InputKind,
    SurfaceSessionController,
)


def _extract_cookie(headers: list[tuple[bytes, bytes]], target_name: str) -> str | None:
    for k, v in headers:
        if k.lower() == b"cookie":
            for part in v.decode("latin1").split(";"):
                if "=" in part:
                    ck, cv = part.strip().split("=", 1)
                    if ck == target_name:
                        return cv
    return None


def _extract_header(headers: list[tuple[bytes, bytes]], name: str) -> str | None:
    needle = name.lower().encode("latin1")
    for k, v in headers:
        if k.lower() == needle:
            return v.decode("latin1")
    return None


def _is_tls_request(
    scope: dict[str, object],
    headers: list[tuple[bytes, bytes]],
    req_origin: str | None,
    allowed_origins: frozenset[str],
) -> bool:
    forwarded = _extract_header(headers, "x-forwarded-proto")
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


def _resolve_admin_secret(explicit: str | None) -> str:
    if explicit is not None:
        return explicit
    secret_file = os.environ.get("CBROWSER_ADMIN_PASSWORD_FILE")
    if not secret_file or not Path(secret_file).is_file():
        raise RuntimeError("CBROWSER_ADMIN_PASSWORD_FILE is required and must exist")
    return Path(secret_file).read_text(encoding="utf-8").strip()


def _parse_multipart_upload(raw_body: bytes, content_type: str) -> tuple[bytes, str | None]:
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


async def _stream_request_to_tempfile(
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


def _collect_import_metadata(
    query: dict[str, Any], headers: list[tuple[bytes, bytes]]
) -> dict[str, Any]:
    def _hdr(name: str) -> str | None:
        return _extract_header(headers, name)

    def _bool(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in {"1", "true", "yes", "on"}

    meta: dict[str, Any] = {}
    mapping = {
        "target": ("x-import-target", None),
        "profile_id": ("x-import-profile-id", None),
        "name": ("x-import-name", None),
        "group_id": ("x-import-group-id", None),
        "proxy_id": ("x-import-proxy-id", None),
        "platform": ("x-import-platform", None),
        "font_set_id": ("x-import-font-set-id", None),
        "binding_policy": ("x-import-binding-policy", None),
        "idempotency_key": ("idempotency-key", None),
    }
    for key, (header, _) in mapping.items():
        value = query.get(key)
        if value is None:
            value = _hdr(header)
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
            value = _hdr(header)
        if value is not None:
            meta[key] = _bool(value)
    return meta


def _if_none_match_satisfied(header_val: str | None, etag: str) -> bool:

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


def _resolve_static_file(static_dir: Path, request_path: str) -> Path | None:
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


async def _serve_static_http(
    static_dir: Path,
    etag_cache: dict[tuple[str, int, int], str],
    method: str,
    request_path: str,
    headers: list[tuple[bytes, bytes]],
    send: Any,
) -> None:
    target_file = _resolve_static_file(static_dir, request_path)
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
    if _if_none_match_satisfied(_extract_header(headers, "if-none-match"), etag):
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


def create_asgi_app(
    *,
    data_root: Path | None = None,
    admin_credential: str | None = None,
    allowed_origin: str | None = None,
    geoip_db_path: Path | None = None,
    static_dir: Path | None = None,
    sandbox_backend: SandboxBackend | None = None,
    transport_fetch: TransportFetcher | None = None,
    geo_resolve: GeoResolver | None = None,
    supervisor_tick_sec: float = 5.0,
    container_mode: bool | None = None,
    desktop_mode: bool | None = None,
    hub_phrase: str | None = None,
    session_ttl_seconds: int | str | None = None,
    session_clock: Callable[[], float] | None = None,
    import_injector: Any = None,
    import_port: int | None = None,
) -> Any:
    """Construct the unified single-core ASGI 3.0 application."""
    root = data_root or Path(os.environ.get("CBROWSER_DATA_ROOT", "/data"))
    resolved_phrase = _resolve_admin_secret(
        admin_credential if admin_credential is not None else hub_phrase
    )
    if allowed_origin:
        origin = allowed_origin
    elif os.environ.get("CBROWSER_ALLOWED_ORIGIN"):
        origin = os.environ["CBROWSER_ALLOWED_ORIGIN"]
    else:
        from ..network_config import DEFAULT_HTTPS_PORT

        origin = f"http://127.0.0.1:{DEFAULT_HTTPS_PORT},http://localhost:{DEFAULT_HTTPS_PORT}"
    allowed_origins = frozenset(o.strip() for o in origin.split(",") if o.strip())
    env_geoip = os.environ.get("CBROWSER_GEOIP_DB")
    resolved_geoip = geoip_db_path or (Path(env_geoip) if env_geoip else None)
    env_static = os.environ.get("CBROWSER_STATIC_DIR")
    resolved_static = static_dir or (Path(env_static) if env_static else None)
    if resolved_static is None:
        default_static = Path("/app/static")
        if default_static.is_dir():
            resolved_static = default_static
    resolved_import_port = import_port
    if resolved_import_port is None:
        try:
            resolved_import_port = int(os.environ.get("CBROWSER_IMPORT_PORT") or DEFAULT_IMPORT_PORT)
        except ValueError:
            resolved_import_port = DEFAULT_IMPORT_PORT

    store = AuthoritativeStateStore(root / "state")
    snapshots = CowSnapshotStore(root / "storage")
    vault = SealedAssetVault(root / "vault")
    coordinator = ZygoteSandboxCoordinator(
        store,
        snapshots,
        vault,
        backend=sandbox_backend,
        container_mode=container_mode,
        desktop_mode=desktop_mode,
    )
    artifacts = ProfileArtifactCatalog(root / "artifacts")
    extensions = ManagedExtensionCatalog(root / "vault" / "extensions", vault)
    automation = AutomationController(coordinator, store=store, allowed_origins=allowed_origins)
    surfaces: dict[str, SurfaceSessionController] = {}

    hub = SingleCoreControlHub(
        store=store,
        snapshots=snapshots,
        vault=vault,
        coordinator=coordinator,
        admin_password=resolved_phrase,
        allowed_origin=origin,
        geoip_db_path=resolved_geoip,
        transport_fetch=transport_fetch,
        geo_resolve=geo_resolve,
        automation=automation,
        session_store_path=root / "auth" / "admin_sessions.json",
        session_ttl_seconds=session_ttl_seconds,
        session_clock=session_clock,
        import_port=resolved_import_port,
    )
    if import_injector is not None:
        hub.import_engine.injector = import_injector
    try:
        import_max_bytes = int(os.environ.get("CBROWSER_IMPORT_MAX_BUNDLE_BYTES") or DEFAULT_MAX_BUNDLE_BYTES)
    except ValueError:
        import_max_bytes = DEFAULT_MAX_BUNDLE_BYTES
    import_upload_dir = root / "imports" / "uploads"

    def _get_surface(profile_id: str) -> SurfaceSessionController:
        prof = store.profiles[profile_id]
        if profile_id not in surfaces:
            surfaces[profile_id] = SurfaceSessionController(
                remote_width=prof.screen_width,
                remote_height=prof.screen_height,
                clipboard_mode=ClipboardMode(prof.clipboard_mode),
            )
        else:
            surf = surfaces[profile_id]
            surf.remote_width = prof.screen_width
            surf.remote_height = prof.screen_height
            surf.clipboard_mode = ClipboardMode(prof.clipboard_mode)
        return surfaces[profile_id]

    static_etag_cache: dict[tuple[str, int, int], str] = {}

    def _sync_profile_downloads(pid: str) -> None:
        newly_added, active_dl = artifacts.reconcile_profile_downloads(pid)
        if pid in coordinator.activities or pid in coordinator.active_sandboxes:
            coordinator.activities.setdefault(pid, coordinator.activities.get(pid) or __import__("cbrowser.next_core.sandbox_zygote", fromlist=["ActiveActivitySignals"]).ActiveActivitySignals()).active_downloads = active_dl
        if newly_added:
            hub._emit_sse(
                format_sse_frame(
                    "artifacts_changed",
                    f"{hub.epoch}:art:{pid}:{int(time.time() * 1000)}",
                    {"event": "artifacts_changed", "profile_id": pid, "count": len(newly_added)},
                )
            )

    async def _rearm_downloads_after_automation(pid: str) -> None:
        _sync_profile_downloads(pid)

    automation._rearm_downloads_cb = _rearm_downloads_after_automation

    async def _supervisor_loop(stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                for pid in list(coordinator.active_sandboxes):
                    _sync_profile_downloads(pid)
                    coordinator.sync_backend_audio_activity(pid)
                await coordinator.reconcile_exited_sandboxes()
                mono = time.monotonic()
                coordinator.observe_host_clocks(monotonic_now=mono, wall_now=time.time())
                await coordinator.evaluate_idle_sleep(mono)
            except Exception:  # noqa: BLE001
                pass
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=min(1.0, supervisor_tick_sec))
            except TimeoutError:
                continue

    async def _send_json(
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

    def _serialize_extension_v1(ext: Any) -> dict[str, Any]:
        sealed = vault._records.get(("extension", ext.asset_id))
        used = extensions.used_by_profiles(ext.asset_id, store)
        has_icon = extensions.resolve_icon_file(ext.asset_id) is not None
        problems: list[str] = []
        try:
            sdir = vault.resolve_mount_path("extension", ext.asset_id)
            if sdir.is_symlink() or not sdir.is_dir() or not (sdir / "manifest.json").is_file():
                problems.append("extension directory missing or invalid")
        except KeyError:
            problems.append("unsealed extension asset")
        f_count = ext.file_count or (sealed.file_count if sealed else 0)
        t_bytes = ext.total_bytes or (sealed.total_bytes if sealed else 0)
        return {
            "id": ext.asset_id,
            "asset_id": ext.asset_id,
            "chromium_id": ext.chromium_extension_id,
            "chromium_extension_id": ext.chromium_extension_id,
            "name": ext.name,
            "version": ext.version,
            "manifest_version": ext.manifest_version,
            "description": ext.description,
            "package_format": ext.package_format or "zip",
            "identity_source": ext.identity_source or "manifest_key",
            "manifest_key_sha256": ext.manifest_key_sha256 or ext.content_sha256,
            "archive_sha256": ext.archive_sha256 or ext.content_sha256,
            "has_icon": has_icon,
            "icon_url": f"/api/v1/extensions/{ext.asset_id}/icon" if has_icon else None,
            "file_count": f_count,
            "total_bytes": t_bytes,
            "integrity": {"ok": len(problems) == 0, "problems": problems},
            "state": "verified" if len(problems) == 0 else "corrupted",
            "used_by_count": len(used),
            "created_at": ext.created_at,
            "updated_at": ext.created_at,
        }

    def _serialize_artifact_v1(art: Any) -> dict[str, Any]:
        ctype, _ = mimetypes.guess_type(art.filename)
        subdir = "uploads" if art.direction == "upload" else "downloads"
        return {
            "id": art.artifact_id,
            "artifact_id": art.artifact_id,
            "profile_id": art.profile_id,
            "name": art.filename,
            "filename": art.filename,
            "size": art.size_bytes,
            "size_bytes": art.size_bytes,
            "kind": art.direction,
            "direction": art.direction,
            "state": "ready",
            "content_type": ctype or "application/octet-stream",
            "sha256": art.sha256,
            "container_path": f"/exchange/{subdir}/{art.filename}",
            "created_at": art.created_at,
        }

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        stype = scope["type"]

        # --- Lifespan ---
        if stype == "lifespan":
            stop_event = asyncio.Event()
            bg_task: asyncio.Task[None] | None = None
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    bg_task = asyncio.create_task(_supervisor_loop(stop_event))
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    stop_event.set()
                    if bg_task is not None:
                        bg_task.cancel()
                        with suppress(asyncio.CancelledError):
                            await bg_task
                    for pid in list(coordinator.active_sandboxes):
                        with suppress(Exception):
                            await coordinator.stop_profile(pid, for_idle_sleep=False)
                    store.write_checkpoint()
                    store.close()
                    await send({"type": "lifespan.shutdown.complete"})
                    return

        # --- WebSocket (Surface Stream & Fenced CDP Automation) ---
        if stype == "websocket":
            path = str(scope["path"])
            headers = list(scope.get("headers") or [])
            ws_origin = _extract_header(headers, "origin")

            # Fenced CDP automation WebSocket
            if path.startswith("/api/v1/automation/profiles/") and path.endswith("/cdp"):
                parts = path.strip("/").split("/")
                if len(parts) != 6:
                    await send({"type": "websocket.close", "code": 4404})
                    return
                try:
                    prof_rec = resolve_profile_selector(store, unquote(parts[4]))
                except (KeyError, ValueError):
                    await send({"type": "websocket.close", "code": 4404})
                    return
                profile_id = prof_rec.profile_id
                auth_header = _extract_header(headers, "authorization")
                host_header = _extract_header(headers, "host") or ""
                try:
                    async with automation.open_cdp_session(
                        profile_id,
                        authorization=auth_header,
                        host_header=host_header,
                        origin_header=ws_origin,
                    ):
                        tunnel_filter = CdpTunnelFilter()
                        if coordinator.has_cdp_tunnel(profile_id):
                            try:
                                tunnel_cm = coordinator.open_cdp_tunnel(profile_id)
                                bridge = await tunnel_cm.__aenter__()
                            except Exception:  # noqa: BLE001
                                await send({"type": "websocket.close", "code": 1011})
                                return
                            try:
                                await send({"type": "websocket.accept"})

                                async def _client_to_browser() -> None:
                                    while True:
                                        ws_msg = await receive()
                                        if ws_msg["type"] == "websocket.disconnect":
                                            break
                                        if ws_msg["type"] != "websocket.receive":
                                            continue
                                        raw_text = ws_msg.get("text")
                                        if raw_text is None and ws_msg.get("bytes") is not None:
                                            raw_text = bytes(ws_msg["bytes"]).decode("utf-8", errors="replace")
                                        if not raw_text:
                                            continue
                                        try:
                                            parsed = json.loads(raw_text)
                                        except json.JSONDecodeError:
                                            continue
                                        if isinstance(parsed, dict):
                                            decision, err_resp = tunnel_filter.filter_outgoing(parsed)
                                            if decision == "reject":
                                                if err_resp is not None:
                                                    await send(
                                                        {
                                                            "type": "websocket.send",
                                                            "text": json.dumps(err_resp),
                                                        }
                                                    )
                                                continue
                                        await bridge.send_text(raw_text)

                                async def _browser_to_client() -> None:
                                    while True:
                                        ev = await bridge.incoming.get()
                                        if ev is None or ev.get("event") == "cdp_closed":
                                            with suppress(Exception):
                                                await send({"type": "websocket.close", "code": 1001})
                                            break
                                        if ev.get("event") == "cdp_message":
                                            data_text = str(ev.get("data") or "")
                                            try:
                                                parsed_in = json.loads(data_text)
                                                if isinstance(parsed_in, dict):
                                                    tunnel_filter.observe_incoming(parsed_in)
                                            except json.JSONDecodeError:
                                                pass
                                            await send({"type": "websocket.send", "text": data_text})

                                c2b = asyncio.create_task(_client_to_browser())
                                b2c = asyncio.create_task(_browser_to_client())
                                try:
                                    done, pending = await asyncio.wait(
                                        {c2b, b2c},
                                        return_when=asyncio.FIRST_COMPLETED,
                                    )
                                    for p_task in pending:
                                        p_task.cancel()
                                        with suppress(asyncio.CancelledError, Exception):
                                            await p_task
                                    for d_task in done:
                                        with suppress(asyncio.CancelledError, Exception):
                                            await d_task
                                finally:
                                    for cleanup_cmd in tunnel_filter.disconnect_cleanup_commands():
                                        with suppress(Exception):
                                            await bridge.send_text(json.dumps(cleanup_cmd))
                            finally:
                                await tunnel_cm.__aexit__(None, None, None)
                        else:
                            await send({"type": "websocket.accept"})
                            while True:
                                ws_msg = await receive()
                                if ws_msg["type"] == "websocket.disconnect":
                                    break
                                if ws_msg["type"] == "websocket.receive" and ws_msg.get("text"):
                                    try:
                                        req = json.loads(ws_msg["text"])
                                    except json.JSONDecodeError:
                                        continue
                                    if not isinstance(req, dict):
                                        continue
                                    decision, err_resp = tunnel_filter.filter_outgoing(req)
                                    if decision == "reject":
                                        if err_resp is not None:
                                            await send({"type": "websocket.send", "text": json.dumps(err_resp)})
                                        continue
                                    if req.get("method") == "Browser.getVersion":
                                        await send(
                                            {
                                                "type": "websocket.send",
                                                "text": json.dumps(
                                                    {
                                                        "id": req.get("id"),
                                                        "result": {
                                                            "protocolVersion": "1.3",
                                                            "product": "CloakBrowser/next-core",
                                                        },
                                                    }
                                                ),
                                            }
                                        )
                                    elif "id" in req:
                                        await send(
                                            {
                                                "type": "websocket.send",
                                                "text": json.dumps(
                                                    {
                                                        "id": req["id"],
                                                        "error": {
                                                            "code": -32000,
                                                            "message": "cbrowser: sandbox browser CDP backend is not attached",
                                                        },
                                                    }
                                                ),
                                            }
                                        )
                except PermissionError:
                    await send({"type": "websocket.close", "code": 4403})
                return

            # Binary CBSF surface stream WebSocket
            sess = _extract_cookie(headers, "cbrowser_session")
            if hub.verify_session(sess) is None or not ws_origin or ws_origin not in allowed_origins or not path.startswith("/stream/"):
                await send({"type": "websocket.close", "code": 4401})
                return
            parts = path.strip("/").split("/")
            if len(parts) != 3 or parts[2] != "surface":
                await send({"type": "websocket.close", "code": 4404})
                return
            profile_id = parts[1]
            if profile_id not in store.profiles:
                await send({"type": "websocket.close", "code": 4404})
                return

            if not coordinator.remote_display_supported:
                await send({"type": "websocket.close", "code": 4409})
                return

            await coordinator.start_profile(profile_id)
            viewer_id = f"vw_{id(scope):x}"
            surf = _get_surface(profile_id)
            surf.attach_viewer(viewer_id)
            coordinator.activities[profile_id].viewer_count = len(surf.active_viewers)
            frame_q = coordinator.subscribe_surface_frames(profile_id)
            audio_q = coordinator.subscribe_audio_frames(profile_id)
            audio_enabled = True
            audio_seq_local = 0
            await send({"type": "websocket.accept"})
            await send(
                {
                    "type": "websocket.send",
                    "text": json.dumps(
                        {
                            "type": "surface_info",
                            "width": surf.remote_width,
                            "height": surf.remote_height,
                        }
                    ),
                }
            )
            if (
                coordinator.backend is not None
                and hasattr(coordinator.backend, "request_keyframe")
                and profile_id in coordinator.active_handles
            ):
                with suppress(Exception):
                    await coordinator.backend.request_keyframe(profile_id, coordinator.active_handles[profile_id])

            async def _pump_frames() -> None:
                while True:
                    packet_bytes = await frame_q.get()
                    await send({"type": "websocket.send", "bytes": packet_bytes})

            async def _pump_audio() -> None:
                while True:
                    audio_bytes = await audio_q.get()
                    prof_rec = store.profiles.get(profile_id)
                    if audio_enabled and (prof_rec is None or not prof_rec.mute_audio):
                        await send({"type": "websocket.send", "bytes": audio_bytes})

            pump_task = asyncio.create_task(_pump_frames())
            audio_task = asyncio.create_task(_pump_audio())
            try:
                while True:
                    ws_msg = await receive()
                    if ws_msg["type"] == "websocket.disconnect":
                        break
                    if ws_msg["type"] == "websocket.receive" and ws_msg.get("text"):
                        cmd = json.loads(ws_msg["text"])
                        action = cmd.get("action")
                        if action == "focus":
                            released = surf.focus_viewer(viewer_id)
                            for ev in released:
                                await coordinator.forward_input(profile_id, ev)
                        elif action == "blur":
                            released = surf.blur_viewer(viewer_id)
                            for ev in released:
                                await coordinator.forward_input(profile_id, ev)
                        elif action == "clipboard_mode":
                            surf.clipboard_mode = ClipboardMode(str(cmd["mode"]))
                        elif action == "audio_control":
                            audio_enabled = bool(cmd.get("enabled", True))
                        elif action == "input":
                            ev = InputEventFrame(
                                viewer_id=viewer_id,
                                kind=InputKind(str(cmd["kind"])),
                                code=str(cmd.get("code", "")),
                                key=str(cmd.get("key", "")),
                                text=str(cmd.get("text", "")),
                                x=int(cmd.get("x", 0)),
                                y=int(cmd.get("y", 0)),
                                delta_x=float(cmd.get("delta_x", 0.0)),
                                delta_y=float(cmd.get("delta_y", 0.0)),
                            )
                            if surf.handle_input(ev):
                                await coordinator.forward_input(profile_id, ev)
                        elif action == "paste":
                            text = str(cmd.get("text", ""))
                            if surf.explicit_paste_from_host(viewer_id, text):
                                await coordinator.forward_input(
                                    profile_id,
                                    InputEventFrame(viewer_id=viewer_id, kind=InputKind.TEXT_COMMIT, text=text),
                                )
                        elif action == "push_damage":
                            rects = [
                                DirtyRect(
                                    x=int(r["x"]),
                                    y=int(r["y"]),
                                    width=int(r["width"]),
                                    height=int(r["height"]),
                                    raw_rgba=base64.b64decode(r["rgba_b64"]),
                                )
                                for r in cmd.get("rects", [])
                            ]
                            pkt = surf.compose_next_frame(
                                rects,
                                scroll_dx=int(cmd.get("scroll_dx", 0)),
                                scroll_dy=int(cmd.get("scroll_dy", 0)),
                            )
                            if pkt is not None:
                                await send({"type": "websocket.send", "bytes": encode_surface_packet(pkt)})
                        elif action == "push_audio":
                            audio_seq_local += 1
                            raw_pcm = base64.b64decode(str(cmd.get("pcm_b64", "")))
                            wire_cbau, _ = encode_audio_packet(
                                seq=int(cmd.get("seq", audio_seq_local)),
                                pcm_s16le=raw_pcm,
                                sample_rate=int(cmd.get("sample_rate", 24000)),
                                channels=int(cmd.get("channels", 1)),
                            )
                            coordinator.publish_audio_frame(profile_id, wire_cbau)
            finally:
                pump_task.cancel()
                audio_task.cancel()
                with suppress(asyncio.CancelledError):
                    await pump_task
                with suppress(asyncio.CancelledError):
                    await audio_task
                coordinator.unsubscribe_surface_frames(profile_id, frame_q)
                coordinator.unsubscribe_audio_frames(profile_id, audio_q)
                released = surf.detach_viewer(viewer_id)
                for ev in released:
                    with suppress(Exception):
                        await coordinator.forward_input(profile_id, ev)
                if profile_id in coordinator.activities:
                    coordinator.activities[profile_id].viewer_count = len(surf.active_viewers)
            return

        if stype != "http":
            return

        method = str(scope["method"]).upper()
        path = str(scope["path"])
        raw_qs = scope.get("query_string", b"").decode("utf-8")
        query = {k: vals[0] for k, vals in parse_qs(raw_qs).items() if vals}
        headers = list(scope.get("headers") or [])
        sess = _extract_cookie(headers, "cbrowser_session")
        csrf = _extract_header(headers, "x-csrf-token")
        req_origin = _extract_header(headers, "origin")
        host_header = _extract_header(headers, "host")
        scope_server = scope.get("server")
        local_port: int | None = None
        if isinstance(scope_server, (tuple, list)) and len(scope_server) >= 2:
            try:
                local_port = int(scope_server[1])
            except (TypeError, ValueError):
                local_port = None
        import_token = _extract_header(headers, "x-import-token")
        if import_token is None:
            auth_header = _extract_header(headers, "authorization") or ""
            if auth_header.startswith("Bearer "):
                candidate = auth_header[len("Bearer ") :].strip()
                if candidate.startswith(IMPORT_TOKEN_PREFIX):
                    import_token = candidate

        # --- Static Frontend Hosting (when configured & not API/stream) ---
        if (
            method in {"GET", "HEAD"}
            and resolved_static is not None
            and not path.startswith("/api/")
            and not path.startswith("/stream/")
        ):
            await _serve_static_http(
                resolved_static,
                static_etag_cache,
                method,
                path,
                headers,
                send,
            )
            return

        # --- Live Streaming SSE (/api/v1/events) ---
        if path == "/api/v1/events" and method == "GET":
            if hub.verify_session(sess) is None:
                await _send_json(send, 401, format_error_response("unauthorized", "请先登录"))
                return

            last_id = _extract_header(headers, "last-event-id")
            oneshot = query.get("oneshot") == "1"
            replay, sub_q = hub.subscribe_sse(last_event_id=last_id)
            try:
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [
                            (b"content-type", b"text/event-stream; charset=utf-8"),
                            (b"cache-control", b"no-cache"),
                            (b"x-accel-buffering", b"no"),
                        ],
                    }
                )
                if replay:
                    await send(
                        {
                            "type": "http.response.body",
                            "body": "".join(replay).encode("utf-8"),
                            "more_body": not oneshot,
                        }
                    )
                if oneshot:
                    if not replay:
                        await send({"type": "http.response.body", "body": b"", "more_body": False})
                    return

                disconnect_task = asyncio.create_task(receive())
                try:
                    while True:
                        get_task = asyncio.create_task(sub_q.get())
                        done, _pending = await asyncio.wait(
                            {disconnect_task, get_task},
                            timeout=15.0,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if disconnect_task in done:
                            get_task.cancel()
                            with suppress(asyncio.CancelledError):
                                await get_task
                            ev = disconnect_task.result()
                            if ev.get("type") == "http.disconnect":
                                break
                            disconnect_task = asyncio.create_task(receive())
                            continue
                        if get_task in done:
                            frame = get_task.result()
                            await send(
                                {
                                    "type": "http.response.body",
                                    "body": frame.encode("utf-8"),
                                    "more_body": True,
                                }
                            )
                        else:
                            get_task.cancel()
                            with suppress(asyncio.CancelledError):
                                await get_task
                            await send(
                                {
                                    "type": "http.response.body",
                                    "body": b": keepalive\n\n",
                                    "more_body": True,
                                }
                            )
                finally:
                    if not disconnect_task.done():
                        disconnect_task.cancel()
                        with suppress(asyncio.CancelledError):
                            await disconnect_task
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            finally:
                hub.unsubscribe_sse(sub_q)
            return

        # --- Binary Profile Preview PNG ---
        parts = path.strip("/").split("/")
        if (
            len(parts) == 5
            and parts[:3] == ["api", "v1", "profiles"]
            and parts[4] == "preview"
            and method == "GET"
        ):
            if hub.verify_session(sess) is None:
                await _send_json(send, 401, format_error_response("unauthorized", "请先登录"))
                return
            pid = parts[3]
            if pid not in store.profiles:
                await _send_json(send, 404, format_error_response("not_found", f"未找到环境 {pid}"))
                return
            prof = store.profiles[pid]
            preview = await coordinator.capture_preview(pid)
            if not preview and prof.capture_preview and prof.runtime.preview_captured_at:
                preview = snapshots.load_preview_png(pid)
            if not preview:
                await _send_json(send, 404, format_error_response("preview_not_available", "暂无实时缩略图"))
                return
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", b"image/png"),
                        (b"cache-control", b"no-store"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": preview, "more_body": False})
            return

        # --- Artifact binary download (/artifacts/{aid} and /artifacts/{aid}/download) ---
        if (
            (
                (len(parts) == 7 and parts[6] == "download")
                or len(parts) == 6
            )
            and parts[:3] == ["api", "v1", "profiles"]
            and parts[4] == "artifacts"
            and method == "GET"
        ):
            if hub.verify_session(sess) is None:
                await _send_json(send, 401, format_error_response("unauthorized", "请先登录"))
                return
            pid, aid = parts[3], parts[5]
            try:
                meta, raw_bytes = artifacts.read_artifact_bytes(pid, aid)
            except (KeyError, FileNotFoundError):
                await _send_json(send, 404, format_error_response("not_found", f"未找到文件 {aid}"))
                return
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", b"application/octet-stream"),
                        (b"content-disposition", f'attachment; filename="{meta.filename}"'.encode("latin1", "replace")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": raw_bytes, "more_body": False})
            return

        # --- Authenticated Managed Extension Icon Binary Endpoint ---
        if len(parts) == 5 and parts[:3] == ["api", "v1", "extensions"] and parts[4] == "icon" and method == "GET":
            if hub.verify_session(sess) is None:
                await _send_json(send, 401, format_error_response("unauthorized", "请先登录"))
                return
            eid = parts[3]
            if eid not in extensions.extensions:
                await _send_json(send, 404, format_error_response("not_found", f"未找到扩展 {eid}"))
                return
            icon_res = extensions.read_icon(eid)
            if icon_res is None:
                await _send_json(send, 404, format_error_response("not_found", "扩展图标不可用"))
                return
            icon_bytes, icon_mime = icon_res
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", icon_mime.encode("latin1")),
                        (b"x-content-type-options", b"nosniff"),
                        (b"content-security-policy", b"default-src 'none'; sandbox"),
                        (b"cache-control", b"private, max-age=86400, immutable"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": icon_bytes, "more_body": False})
            return

        # --- Streamed Chrome ImportBundle submission (never buffered in memory) ---
        if method == "POST" and path == "/api/v1/import-jobs":
            if (
                host_header is None
                or not is_loopback_host_header(host_header)
                or not is_import_local_port(scope_server, hub.import_port)
            ):
                await _send_json(
                    send,
                    403,
                    format_error_response(
                        "import_loopback_required", "导入接口仅接受回环来源请求", retryable=False
                    ),
                )
                return
            token_ok = bool(import_token) and hub.import_engine.tokens.is_valid(import_token)
            if not token_ok and hub.authorize_mutation(
                session_token=sess, csrf_token=csrf, origin=req_origin
            ) is not None:
                await _send_json(
                    send,
                    403,
                    format_error_response(
                        "import_auth_required", "需要管理员会话或一次性导入令牌", retryable=False
                    ),
                )
                return
            try:
                temp_bundle, _size = await _stream_request_to_tempfile(
                    receive, import_upload_dir, import_max_bytes
                )
            except ValueError:
                await _send_json(
                    send,
                    413,
                    format_error_response("bundle_too_large", "导入包超过大小上限", retryable=False),
                )
                return
            except ConnectionError:
                await _send_json(
                    send,
                    400,
                    format_error_response("upload_interrupted", "导入包上传中断", retryable=False),
                )
                return
            try:
                status, payload = await hub.handle_request(
                    "POST",
                    path,
                    session_token=sess,
                    csrf_token=csrf,
                    origin=req_origin,
                    query=query,
                    body=_collect_import_metadata(query, headers),
                    import_bundle_path=temp_bundle,
                    import_token=import_token,
                    host_header=host_header,
                    local_port=local_port,
                )
            finally:
                temp_bundle.unlink(missing_ok=True)
            await _send_json(send, status, payload)
            return

        # --- Read Request Body (allow raw binary uploads for extensions & artifacts) ---
        chunks: list[bytes] = []
        while True:
            ev = await receive()
            if ev["type"] == "http.request":
                chunks.append(ev.get("body", b""))
                if not ev.get("more_body", False):
                    break
            elif ev["type"] == "http.disconnect":
                break
        raw_body = b"".join(chunks)
        req_content_type = (_extract_header(headers, "content-type") or "").lower()
        is_raw_binary_upload = (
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
        parsed_body: dict[str, Any] = {}
        if raw_body and not is_raw_binary_upload:
            try:
                parsed_body = json.loads(raw_body.decode("utf-8"))
            except json.JSONDecodeError:
                await _send_json(send, 400, format_error_response("invalid_json", "请求体不是合法 JSON"))
                return

        # --- Extensions & Artifacts Routes backed by local catalogs ---
        if path == "/api/v1/extensions" and method == "GET":
            if hub.verify_session(sess) is None:
                status, payload = 401, format_error_response("unauthorized", "请先登录")
            else:
                status, payload = 200, {
                    "items": [_serialize_extension_v1(ext) for ext in extensions.extensions.values()]
                }
        elif path == "/api/v1/extensions" and method == "POST":
            auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
            if auth_err is not None:
                status, payload = auth_err
            else:
                try:
                    raw_ct_full = _extract_header(headers, "content-type") or ""
                    if req_content_type.startswith("multipart/form-data"):
                        pkg, up_name = _parse_multipart_upload(raw_body, raw_ct_full)
                    elif is_raw_binary_upload:
                        pkg = raw_body
                        up_name = query.get("filename")
                    else:
                        pkg = base64.b64decode(str(parsed_body.get("package_b64", "")))
                        up_name = str(parsed_body["filename"]) if parsed_body.get("filename") else query.get("filename")
                    asset = extensions.import_package(pkg, filename=up_name)
                    status, payload = 201, _serialize_extension_v1(asset)
                except ValueError as exc:
                    status, payload = 422, format_error_response("validation_error", str(exc))
        elif len(parts) == 4 and parts[:3] == ["api", "v1", "extensions"] and method == "GET":
            if hub.verify_session(sess) is None:
                status, payload = 401, format_error_response("unauthorized", "请先登录")
            else:
                eid = parts[3]
                if eid not in extensions.extensions:
                    status, payload = 404, format_error_response("not_found", f"未找到扩展 {eid}")
                else:
                    status, payload = 200, _serialize_extension_v1(extensions.extensions[eid])
        elif len(parts) == 5 and parts[:3] == ["api", "v1", "extensions"] and parts[4] == "used-by" and method == "GET":
            if hub.verify_session(sess) is None:
                status, payload = 401, format_error_response("unauthorized", "请先登录")
            else:
                eid = parts[3]
                if eid not in extensions.extensions:
                    status, payload = 404, format_error_response("not_found", f"未找到扩展 {eid}")
                else:
                    pids = extensions.used_by_profiles(eid, store)
                    status, payload = 200, {
                        "asset_id": eid,
                        "entries": [
                            {
                                "profile_id": pid,
                                "profile_name": store.profiles[pid].name,
                                "display_number": store.profiles[pid].display_number,
                                "kind": "current",
                                "observed_state": store.profiles[pid].runtime.observed_state,
                            }
                            for pid in pids
                            if pid in store.profiles
                        ],
                    }
        elif len(parts) == 4 and parts[:3] == ["api", "v1", "extensions"] and method == "DELETE":
            auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
            if auth_err is not None:
                status, payload = auth_err
            else:
                eid = parts[3]
                try:
                    extensions.delete_extension(eid, store)
                    status, payload = 200, {"deleted": eid}
                except KeyError as exc:
                    status, payload = 404, format_error_response("not_found", str(exc))
                except RuntimeError as exc:
                    status, payload = 409, format_error_response("extension_in_use", str(exc))
        elif len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "artifacts" and method == "GET":
            if hub.verify_session(sess) is None:
                status, payload = 401, format_error_response("unauthorized", "请先登录")
            else:
                pid = parts[3]
                _sync_profile_downloads(pid)
                status, payload = 200, [_serialize_artifact_v1(a) for a in artifacts.list_for_profile(pid)]
        elif len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "artifacts" and method == "POST":
            auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
            if auth_err is not None:
                status, payload = auth_err
            else:
                pid = parts[3]
                try:
                    if is_raw_binary_upload:
                        content = raw_body
                        fname = str(query.get("filename") or "upload.bin")
                        direction = "upload"
                    else:
                        content = base64.b64decode(str(parsed_body.get("content_b64", "")))
                        fname = str(parsed_body.get("filename") or query.get("filename") or "upload.bin")
                        direction = str(parsed_body.get("direction", "upload"))
                    meta = artifacts.store_artifact(
                        profile_id=pid,
                        direction=direction,
                        filename=fname,
                        content=content,
                    )
                    status, payload = 201, _serialize_artifact_v1(meta)
                except (ValueError, RuntimeError) as exc:
                    code = 409 if isinstance(exc, RuntimeError) else 422
                    status, payload = code, format_error_response("artifact_error", str(exc))
        elif len(parts) == 6 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "artifacts" and method == "DELETE":
            auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
            if auth_err is not None:
                status, payload = auth_err
            else:
                pid, aid = parts[3], parts[5]
                try:
                    artifacts.delete_artifact(pid, aid)
                    status, payload = 200, {"deleted": aid}
                except KeyError as exc:
                    status, payload = 404, format_error_response("not_found", str(exc))
        elif (
            len(parts) == 6
            and parts[:4] == ["api", "v1", "automation", "profiles"]
            and parts[5] == "session"
            and method == "POST"
        ):
            auth_header = _extract_header(headers, "authorization")
            host_header = _extract_header(headers, "host") or ""
            try:
                automation.authorize_cdp_handshake(
                    authorization=auth_header,
                    host_header=host_header,
                    origin_header=req_origin,
                )
            except PermissionError as exc:
                status, payload = 403, format_error_response("automation_forbidden", str(exc), retryable=False)
            else:
                try:
                    prof_rec = resolve_profile_selector(store, unquote(parts[4]))
                except KeyError as exc:
                    status, payload = 404, format_error_response("not_found", str(exc), retryable=False)
                except ValueError as exc:
                    status, payload = 409, format_error_response("ambiguous_profile", str(exc), retryable=False)
                else:
                    try:
                        spec = await coordinator.start_profile(prof_rec.profile_id)
                        status, payload = 200, {
                            "profile_id": prof_rec.profile_id,
                            "name": prof_rec.name,
                            "display_number": prof_rec.display_number,
                            "cdp_ws_path": f"/api/v1/automation/profiles/{prof_rec.profile_id}/cdp",
                            "runtime_instance_id": spec.runtime_instance_id,
                            "runtime_observed_state": store.profiles[prof_rec.profile_id].runtime.observed_state,
                        }
                    except (KeyError, RuntimeError, ValueError) as exc:
                        status, payload = 409, format_error_response("runtime_conflict", str(exc), retryable=False)
        else:
            status, payload = await hub.handle_request(
                method,
                path,
                session_token=sess,
                csrf_token=csrf,
                origin=req_origin,
                query=query,
                body=parsed_body,
                import_token=import_token,
                host_header=host_header,
                local_port=local_port,
            )

        extra_headers: list[tuple[bytes, bytes]] = []
        secure_attr = "; Secure" if _is_tls_request(scope, headers, req_origin, allowed_origins) else ""
        if path == "/api/v1/auth/login" and status == 200:
            s_tok = payload["session_token"]
            c_tok = payload["csrf_token"]
            ttl_s = hub.session_ttl_seconds
            extra_headers.append(
                (
                    b"set-cookie",
                    f"cbrowser_session={s_tok}; Path=/; Max-Age={ttl_s}; HttpOnly{secure_attr}; SameSite=Strict".encode("latin1"),
                )
            )
            extra_headers.append(
                (
                    b"set-cookie",
                    f"cbrowser_csrf={c_tok}; Path=/; Max-Age={ttl_s}{secure_attr}; SameSite=Strict".encode("latin1"),
                )
            )
            payload = {"authenticated": True, "csrf_token": c_tok}
        elif path == "/api/v1/auth/logout" and status == 200:
            extra_headers.append((b"set-cookie", f"cbrowser_session=; Path=/; Max-Age=0; HttpOnly{secure_attr}; SameSite=Strict".encode("latin1")))
            extra_headers.append((b"set-cookie", f"cbrowser_csrf=; Path=/; Max-Age=0{secure_attr}; SameSite=Strict".encode("latin1")))

        await _send_json(send, status, payload, extra_headers=extra_headers)

    app.hub = hub  # type: ignore[attr-defined]
    app.artifacts = artifacts  # type: ignore[attr-defined]
    app.extensions = extensions  # type: ignore[attr-defined]
    app.automation = automation  # type: ignore[attr-defined]
    app.surfaces = surfaces  # type: ignore[attr-defined]
    return app
