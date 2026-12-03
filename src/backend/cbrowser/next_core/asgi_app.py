"""Production single-process ASGI 3.0 application uniting HTTP API, SSE view stream,
and binary CBSF surface WebSocket into a single unified process.

Replaces Caddy + cbrowser-api + cbrowser-gateway + cbrowser-supervisor RPC hops
for local single-host operation, failing closed if admin secret file is unset.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from .artifacts_and_extensions import ManagedExtensionCatalog, ProfileArtifactCatalog
from .cdp_automation import AutomationController
from .control_server import SingleCoreControlHub, encode_surface_packet, format_error_response
from .proxy_url_parser import parse_proxy_url
from .sandbox_zygote import ZygoteSandboxCoordinator
from .state_store import AuthoritativeStateStore
from .storage_cow import CowSnapshotStore, SealedAssetVault
from .surface_stream import ClipboardMode, DirtyRect, InputEventFrame, InputKind, SurfaceSessionController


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


def _resolve_admin_secret(explicit: str | None) -> str:
    if explicit is not None:
        return explicit
    secret_file = os.environ.get("CBROWSER_ADMIN_PASSWORD_FILE")
    if not secret_file or not Path(secret_file).is_file():
        raise RuntimeError("CBROWSER_ADMIN_PASSWORD_FILE is required and must exist")
    return Path(secret_file).read_text(encoding="utf-8").strip()


def create_asgi_app(
    *,
    data_root: Path | None = None,
    admin_credential: str | None = None,
    allowed_origin: str | None = None,
) -> Any:
    """Construct the unified single-core ASGI 3.0 application."""
    root = data_root or Path(os.environ.get("CBROWSER_DATA_ROOT", "/data"))
    secret = _resolve_admin_secret(admin_credential)
    origin = allowed_origin or os.environ.get("CBROWSER_ALLOWED_ORIGIN", "https://127.0.0.1:56661")

    store = AuthoritativeStateStore(root / "state")
    snapshots = CowSnapshotStore(root / "storage")
    vault = SealedAssetVault(root / "vault")
    coordinator = ZygoteSandboxCoordinator(store, snapshots, vault)
    artifacts = ProfileArtifactCatalog(root / "artifacts")
    extensions = ManagedExtensionCatalog(root / "extensions", vault)
    automation = AutomationController(coordinator, allowed_origins=frozenset({origin}))
    surfaces: dict[str, SurfaceSessionController] = {}

    hub = SingleCoreControlHub(
        store=store,
        snapshots=snapshots,
        vault=vault,
        coordinator=coordinator,
        admin_password=secret,
        allowed_origin=origin,
    )

    def _get_surface(profile_id: str) -> SurfaceSessionController:
        if profile_id not in surfaces:
            prof = store.profiles[profile_id]
            hw = prof.hardware_profile
            surfaces[profile_id] = SurfaceSessionController(
                remote_width=hw.screen_width,
                remote_height=hw.screen_height,
                clipboard_mode=ClipboardMode(prof.clipboard_mode),
            )
        return surfaces[profile_id]

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        stype = scope["type"]
        if stype == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    store.write_checkpoint()
                    store.close()
                    await send({"type": "lifespan.shutdown.complete"})
                    return

        if stype == "websocket":
            path = str(scope["path"])
            headers = list(scope.get("headers") or [])
            sess = _extract_cookie(headers, "cbrowser_session")
            ws_origin = _extract_header(headers, "origin")
            if not sess or sess not in hub._sessions or ws_origin != origin or not path.startswith("/stream/"):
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

            await coordinator.start_profile(profile_id)
            viewer_id = f"vw_{id(scope):x}"
            surf = _get_surface(profile_id)
            surf.attach_viewer(viewer_id)
            coordinator.activities[profile_id].viewer_count = len(surf.active_viewers)
            await send({"type": "websocket.accept"})
            try:
                while True:
                    ws_msg = await receive()
                    if ws_msg["type"] == "websocket.disconnect":
                        break
                    if ws_msg["type"] == "websocket.receive" and ws_msg.get("text"):
                        cmd = json.loads(ws_msg["text"])
                        action = cmd.get("action")
                        if action == "focus":
                            surf.focus_viewer(viewer_id)
                        elif action == "blur":
                            surf.blur_viewer(viewer_id)
                        elif action == "input":
                            surf.handle_input(
                                InputEventFrame(
                                    viewer_id=viewer_id,
                                    kind=InputKind(str(cmd["kind"])),
                                    code=str(cmd.get("code", "")),
                                    text=str(cmd.get("text", "")),
                                    x=int(cmd.get("x", 0)),
                                    y=int(cmd.get("y", 0)),
                                    delta_x=float(cmd.get("delta_x", 0.0)),
                                    delta_y=float(cmd.get("delta_y", 0.0)),
                                )
                            )
                        elif action == "paste":
                            surf.explicit_paste_from_host(viewer_id, str(cmd.get("text", "")))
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
            finally:
                surf.detach_viewer(viewer_id)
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

        if path == "/api/v1/events" and method == "GET":
            if not sess or sess not in hub._sessions:
                err_b = json.dumps(format_error_response("unauthorized", "请先登录")).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
                await send({"type": "http.response.body", "body": err_b})
                return

            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", b"text/event-stream; charset=utf-8"),
                        (b"cache-control", b"no-cache"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": "".join(hub.sse_ring).encode("utf-8"), "more_body": False})
            return

        chunks: list[bytes] = []
        while True:
            ev = await receive()
            if ev["type"] == "http.request":
                chunks.append(ev.get("body", b""))
                if not ev.get("more_body", False):
                    break
        raw_body = b"".join(chunks)
        parsed_body: dict[str, Any] = {}
        if raw_body:
            try:
                parsed_body = json.loads(raw_body.decode("utf-8"))
            except json.JSONDecodeError:
                err_b = json.dumps(format_error_response("invalid_json", "请求体不是合法 JSON")).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 400,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
                await send({"type": "http.response.body", "body": err_b})
                return

        if path == "/api/v1/proxies" and method == "POST":
            auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
            if auth_err is not None:
                status, payload = auth_err
            else:
                try:
                    ep = parse_proxy_url(str(parsed_body.get("proxy_url", "")))
                    rec = store.upsert_proxy(
                        name=parsed_body.get("name"),
                        scheme=ep.scheme,
                        host=ep.host,
                        port=ep.port,
                        username=ep.username,
                        password=ep.password,
                        notes=str(parsed_body.get("notes") or ""),
                    )
                    status, payload = 201, {
                        "proxy_id": rec.proxy_id,
                        "name": rec.name,
                        "proxy_url": ep.redacted_url(),
                        "scheme": rec.scheme,
                        "host": rec.host,
                        "port": rec.port,
                    }
                except ValueError as exc:
                    status, payload = 422, format_error_response("validation_error", str(exc))
        elif path == "/api/v1/extensions" and method == "POST":
            auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
            if auth_err is not None:
                status, payload = auth_err
            else:
                try:
                    pkg = base64.b64decode(str(parsed_body.get("package_b64", "")))
                    asset = extensions.import_package(pkg)
                    status, payload = 201, asdict(asset)
                except ValueError as exc:
                    status, payload = 422, format_error_response("validation_error", str(exc))
        elif path.startswith("/api/v1/profiles/") and path.endswith("/artifacts") and method == "POST":
            auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
            if auth_err is not None:
                status, payload = auth_err
            else:
                pid = path.split("/")[4]
                content = base64.b64decode(str(parsed_body.get("content_b64", "")))
                meta = artifacts.store_artifact(
                    profile_id=pid,
                    direction=str(parsed_body.get("direction", "upload")),
                    filename=str(parsed_body.get("filename", "upload.bin")),
                    content=content,
                )
                status, payload = 201, asdict(meta)
        else:
            status, payload = await hub.handle_request(
                method,
                path,
                session_token=sess,
                csrf_token=csrf,
                origin=req_origin,
                query=query,
                body=parsed_body,
            )

        resp_headers = [(b"content-type", b"application/json; charset=utf-8")]
        if path == "/api/v1/auth/login" and status == 200:
            s_tok = payload["session_token"]
            c_tok = payload["csrf_token"]
            resp_headers.append(
                (
                    b"set-cookie",
                    f"cbrowser_session={s_tok}; Path=/; HttpOnly; Secure; SameSite=Strict".encode("latin1"),
                )
            )
            resp_headers.append(
                (
                    b"set-cookie",
                    f"cbrowser_csrf={c_tok}; Path=/; Secure; SameSite=Strict".encode("latin1"),
                )
            )
            payload = {"authenticated": True, "csrf_token": c_tok}

        await send({"type": "http.response.start", "status": status, "headers": resp_headers})
        await send({"type": "http.response.body", "body": json.dumps(payload, ensure_ascii=False).encode("utf-8")})

    app.hub = hub  # type: ignore[attr-defined]
    app.artifacts = artifacts  # type: ignore[attr-defined]
    app.extensions = extensions  # type: ignore[attr-defined]
    app.automation = automation  # type: ignore[attr-defined]
    app.surfaces = surfaces  # type: ignore[attr-defined]
    return app
