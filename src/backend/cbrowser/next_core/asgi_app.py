"""Production single-process ASGI 3.0 application entrypoint and lifespan supervisor.

Delegates HTTP IO/cookies/static hosting to ``asgi_http_io``, WebSockets & SSE to
``asgi_ws_streams``, binary media/import uploads/extensions/artifacts to
``asgi_media_routes``, and core control routes to ``SingleCoreControlHub``.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from .artifacts_and_extensions import ManagedExtensionCatalog, ProfileArtifactCatalog
from .asgi_artifact_batch_routes import (
    handle_artifact_batch_download,
    handle_artifact_batch_routes,
)
from .asgi_http_io import (
    build_auth_cookie_headers,
    extract_cookie,
    extract_header,
    is_raw_binary_upload,
    read_http_body,
    resolve_admin_secret,
    send_json,
    serve_static_http,
)
from .asgi_media_routes import (
    handle_binary_media_get,
    handle_extension_artifact_and_automation_routes,
    handle_import_bundle_post,
)
from .asgi_pending_download_routes import (
    emit_pending_download_changed,
    handle_pending_download_get,
    handle_pending_download_routes,
)
from .asgi_ws_streams import (
    handle_cdp_websocket,
    handle_events_sse,
    handle_surface_websocket,
)
from .cdp_automation import DEFAULT_IMPORT_PORT, AutomationController
from .chrome_import_bundle import DEFAULT_MAX_BUNDLE_BYTES, IMPORT_TOKEN_PREFIX
from .control_server import SingleCoreControlHub
from .download_reconciler import is_download_dir_safe
from .download_scheduler import create_download_sync_controller
from .download_sync import is_temporary_download_filename
from .pending_downloads import PendingDownloadManager
from .proxy_url_parser import GeoResolver, TransportFetcher
from .sandbox_zygote import ActiveActivitySignals, SandboxBackend, ZygoteSandboxCoordinator
from .serializers import format_error_response
from .state_store import DEFAULT_HTTPS_PORT, AuthoritativeStateStore
from .storage_cow import CowSnapshotStore, SealedAssetVault
from .surface_stream import ClipboardMode, SurfaceSessionController


async def _acquire_upload_guard(
    method: str,
    parts: list[str],
    coordinator: ZygoteSandboxCoordinator,
) -> tuple[str | None, ActiveActivitySignals | None]:
    if not (
        method == "POST"
        and len(parts) == 5
        and parts[:3] == ["api", "v1", "profiles"]
        and parts[4] == "artifacts"
    ):
        return None, None
    upload_pid = parts[3]
    if upload_pid not in coordinator.active_sandboxes:
        return None, None
    upload_sig = coordinator.activities.get(upload_pid)
    if upload_sig is None:
        return None, None
    upload_sig.active_uploads += 1
    await coordinator.sync_background_rendering(upload_pid)
    return upload_pid, upload_sig


async def _release_upload_guard(
    upload_pid: str | None,
    upload_sig: ActiveActivitySignals | None,
    coordinator: ZygoteSandboxCoordinator,
) -> None:
    if upload_sig is not None:
        upload_sig.active_uploads = max(0, upload_sig.active_uploads - 1)
        if upload_pid is not None:
            await coordinator.sync_background_rendering(upload_pid)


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
    hub_phrase: str | None = None,
    session_ttl_seconds: int | str | None = None,
    session_clock: Callable[[], float] | None = None,
    pending_download_clock: Callable[[], float] | None = None,
    import_injector: Any = None,
    import_port: int | None = None,
) -> Any:
    """Construct the unified single-core ASGI 3.0 application."""
    root = data_root or Path(os.environ.get("CBROWSER_DATA_ROOT", "/data"))
    resolved_phrase = resolve_admin_secret(
        admin_credential if admin_credential is not None else hub_phrase
    )
    if allowed_origin:
        origin = allowed_origin
    elif os.environ.get("CBROWSER_ALLOWED_ORIGIN"):
        origin = os.environ["CBROWSER_ALLOWED_ORIGIN"]
    else:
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
    )
    artifacts = ProfileArtifactCatalog(root / "artifacts")
    pending_downloads = PendingDownloadManager(artifacts, clock=pending_download_clock)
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
    static_etag_cache: dict[tuple[str, int, int], str] = {}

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

    dl_sync = create_download_sync_controller(
        store=store,
        coordinator=coordinator,
        artifacts=artifacts,
        pending=pending_downloads,
        hub=hub,
        supervisor_tick_sec=supervisor_tick_sec,
    )

    def _refresh_temp_downloads(pid: str) -> None:
        if pid not in coordinator.active_sandboxes:
            return
        dl_dir = is_download_dir_safe(artifacts.artifacts_root, pid)
        if dl_dir is None:
            return
        try:
            with os.scandir(dl_dir) as it:
                temp_cnt = sum(
                    1
                    for entry in it
                    if not entry.is_symlink() and is_temporary_download_filename(entry.name)
                )
        except OSError:
            return
        pending_cnt = pending_downloads.pending_count(pid)
        if temp_cnt + pending_cnt > 0:
            sig = coordinator.activities.setdefault(pid, ActiveActivitySignals())
            sig.active_downloads = max(sig.active_downloads, temp_cnt + pending_cnt)

    coordinator._refresh_activity_cb = _refresh_temp_downloads

    def _purge_pending_for_deleted_profile(pid: str) -> None:
        result = pending_downloads.purge_profile(pid)
        if result.changed:
            emit_pending_download_changed(
                hub,
                profile_id=pid,
                change="removed",
                count=0,
            )

    hub.on_profile_deleted = _purge_pending_for_deleted_profile
    coordinator.on_profile_deleted = _purge_pending_for_deleted_profile

    async def _on_download_rearm(pid: str) -> None:
        await dl_sync.sync_profile(pid, 0.0)
        await coordinator.sync_background_rendering(pid)

    async def _sync_pending_activity(pid: str) -> None:
        await dl_sync.sync_profile(pid, 0.0)
        await coordinator.sync_background_rendering(pid)

    automation._rearm_downloads_cb = _on_download_rearm
    coordinator.on_profile_stopped = _on_download_rearm

    async def _supervisor_loop(stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                for pid in list(coordinator.active_sandboxes):
                    coordinator.sync_backend_audio_activity(pid)
                mono = time.monotonic()
                coordinator.observe_host_clocks(monotonic_now=mono, wall_now=time.time())
                await coordinator.evaluate_idle_sleep(mono)
            except Exception:  # noqa: BLE001
                pass
            with suppress(TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=min(1.0, supervisor_tick_sec))

    async def _handle_lifespan(receive: Any, send: Any) -> None:
        stop_event = asyncio.Event()
        bg_tasks: list[asyncio.Task[None]] = []
        while True:
            msg = await receive()
            if msg["type"] == "lifespan.startup":
                await dl_sync.sync_all_startup()
                bg_tasks = [
                    asyncio.create_task(_supervisor_loop(stop_event)),
                    *dl_sync.start_background_tasks(stop_event),
                ]
                await send({"type": "lifespan.startup.complete"})
            elif msg["type"] == "lifespan.shutdown":
                stop_event.set()
                dl_sync.restore_quota_hook()
                for task in bg_tasks:
                    task.cancel()
                for task in bg_tasks:
                    with suppress(asyncio.CancelledError):
                        await task
                for pid in list(coordinator.active_sandboxes):
                    with suppress(Exception):
                        await coordinator.stop_profile(pid, for_idle_sleep=False)
                store.write_checkpoint()
                store.close()
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def _handle_websocket(scope: dict[str, Any], receive: Any, send: Any) -> None:
        path = str(scope["path"])
        headers = list(scope.get("headers") or [])
        ws_origin = extract_header(headers, "origin")
        if path.startswith("/api/v1/automation/profiles/") and path.endswith("/cdp"):
            await handle_cdp_websocket(
                receive,
                send,
                store=store,
                coordinator=coordinator,
                automation=automation,
                headers=headers,
                ws_origin=ws_origin,
                path=path,
            )
            return
        await handle_surface_websocket(
            scope,
            receive,
            send,
            hub=hub,
            store=store,
            coordinator=coordinator,
            allowed_origins=allowed_origins,
            get_surface=_get_surface,
            headers=headers,
            ws_origin=ws_origin,
            path=path,
        )

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        stype = scope["type"]
        if stype == "lifespan":
            await _handle_lifespan(receive, send)
            return
        if stype == "websocket":
            await _handle_websocket(scope, receive, send)
            return
        if stype != "http":
            return

        method = str(scope["method"]).upper()
        path = str(scope["path"])
        raw_qs = scope.get("query_string", b"").decode("utf-8")
        query = {k: vals[0] for k, vals in parse_qs(raw_qs).items() if vals}
        headers = list(scope.get("headers") or [])
        sess = extract_cookie(headers, "cbrowser_session")
        csrf = extract_header(headers, "x-csrf-token")
        req_origin = extract_header(headers, "origin")
        idempotency_key = extract_header(headers, "idempotency-key")
        host_header = extract_header(headers, "host")
        scope_server = scope.get("server")
        local_port: int | None = None
        if isinstance(scope_server, (tuple, list)) and len(scope_server) >= 2:
            try:
                local_port = int(scope_server[1])
            except (TypeError, ValueError):
                local_port = None
        import_token = extract_header(headers, "x-import-token")
        if import_token is None:
            auth_header = extract_header(headers, "authorization") or ""
            if auth_header.startswith("Bearer "):
                candidate = auth_header[len("Bearer ") :].strip()
                if candidate.startswith(IMPORT_TOKEN_PREFIX):
                    import_token = candidate

        if (
            method in {"GET", "HEAD"}
            and resolved_static is not None
            and not path.startswith("/api/")
            and not path.startswith("/stream/")
        ):
            await serve_static_http(resolved_static, static_etag_cache, method, path, headers, send)
            return

        if path == "/api/v1/events" and method == "GET":
            await handle_events_sse(receive, send, hub=hub, headers=headers, query=query, sess=sess)
            return

        parts = path.strip("/").split("/")
        if await handle_pending_download_get(
            send,
            method=method,
            parts=parts,
            query=query,
            headers=headers,
            sess=sess,
            hub=hub,
            pending=pending_downloads,
        ):
            return

        if await handle_binary_media_get(
            send,
            method=method,
            parts=parts,
            sess=sess,
            hub=hub,
            store=store,
            snapshots=snapshots,
            coordinator=coordinator,
            artifacts=artifacts,
            extensions=extensions,
        ):
            return

        if method == "POST" and path == "/api/v1/import-jobs":
            await handle_import_bundle_post(
                receive,
                send,
                path=path,
                query=query,
                headers=headers,
                sess=sess,
                csrf=csrf,
                req_origin=req_origin,
                host_header=host_header,
                scope_server=scope_server,
                local_port=local_port,
                import_token=import_token,
                hub=hub,
                import_upload_dir=import_upload_dir,
                import_max_bytes=import_max_bytes,
            )
            return

        # In-flight artifact uploads count as profile activity from body
        # receipt until the response is sent, so the idle/occlusion gates
        # can observe them across await points (t0391 review f0007).
        upload_pid, upload_sig = await _acquire_upload_guard(method, parts, coordinator)
        try:
            raw_body = await read_http_body(receive)
            req_content_type = (extract_header(headers, "content-type") or "").lower()
            raw_binary = is_raw_binary_upload(method, path, parts, query, req_content_type, raw_body)
            parsed_body: dict[str, Any] = {}
            if raw_body and not raw_binary:
                try:
                    parsed_body = json.loads(raw_body.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    await send_json(send, 400, format_error_response("invalid_json", "请求体不是合法 JSON"))
                    return

            if await handle_artifact_batch_download(
                send=send,
                method=method,
                path=path,
                body=parsed_body,
                sess=sess,
                csrf=csrf,
                req_origin=req_origin,
                hub=hub,
                store=store,
                artifacts=artifacts,
            ):
                return

            pending_res = await handle_pending_download_routes(
                method=method,
                parts=parts,
                headers=headers,
                body=parsed_body,
                sess=sess,
                csrf=csrf,
                req_origin=req_origin,
                hub=hub,
                pending=pending_downloads,
                sync_pending_activity=_sync_pending_activity,
            )
            if pending_res is not None:
                status, payload = pending_res
            else:
                batch_res = handle_artifact_batch_routes(
                    method=method,
                    path=path,
                    body=parsed_body,
                    query=query,
                    sess=sess,
                    csrf=csrf,
                    req_origin=req_origin,
                    idempotency_key=idempotency_key,
                    hub=hub,
                    store=store,
                    artifacts=artifacts,
                )
                if batch_res is not None:
                    status, payload = batch_res
                else:
                    media_res = await handle_extension_artifact_and_automation_routes(
                        method=method,
                        path=path,
                        parts=parts,
                        query=query,
                        headers=headers,
                        req_content_type=req_content_type,
                        raw_body=raw_body,
                        parsed_body=parsed_body,
                        is_raw_binary_upload=raw_binary,
                        sess=sess,
                        csrf=csrf,
                        req_origin=req_origin,
                        hub=hub,
                        store=store,
                        vault=vault,
                        coordinator=coordinator,
                        artifacts=artifacts,
                        extensions=extensions,
                        automation=automation,
                    )
                    if media_res is not None:
                        status, payload = media_res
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

            extra_headers, final_payload = build_auth_cookie_headers(
                path=path,
                status=status,
                payload=payload,
                scope=scope,
                headers=headers,
                req_origin=req_origin,
                allowed_origins=allowed_origins,
                session_ttl_seconds=hub.session_ttl_seconds,
            )
            await send_json(send, status, final_payload, extra_headers=extra_headers)
        finally:
            await _release_upload_guard(upload_pid, upload_sig, coordinator)

    app.hub = hub  # type: ignore[attr-defined]
    app.artifacts = artifacts  # type: ignore[attr-defined]
    app.pending_downloads = pending_downloads  # type: ignore[attr-defined]
    app.extensions = extensions  # type: ignore[attr-defined]
    app.automation = automation  # type: ignore[attr-defined]
    app.surfaces = surfaces  # type: ignore[attr-defined]
    return app
