"""Binary media/preview/icon downloads, streamed import bundles, extensions, artifacts, and automation HTTP routes."""

from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .artifacts_and_extensions import ManagedExtensionCatalog, ProfileArtifactCatalog
from .asgi_http_io import (
    collect_import_metadata,
    extract_header,
    parse_multipart_upload,
    send_json,
    stream_request_to_tempfile,
)
from .cdp_automation import (
    AutomationController,
    is_import_local_port,
    is_loopback_host_header,
    resolve_profile_selector,
)
from .control_server import SingleCoreControlHub
from .sandbox_zygote import ZygoteSandboxCoordinator
from .serializers import (
    format_error_response,
    serialize_artifact_v1,
    serialize_extension_v1,
)
from .state_store import AuthoritativeStateStore
from .storage_cow import CowSnapshotStore, SealedAssetVault


async def handle_binary_media_get(
    send: Any,
    *,
    method: str,
    parts: list[str],
    sess: str | None,
    hub: SingleCoreControlHub,
    store: AuthoritativeStateStore,
    snapshots: CowSnapshotStore,
    coordinator: ZygoteSandboxCoordinator,
    artifacts: ProfileArtifactCatalog,
    extensions: ManagedExtensionCatalog,
) -> bool:
    if method != "GET":
        return False

    if len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "preview":
        if hub.verify_session(sess) is None:
            await send_json(send, 401, format_error_response("unauthorized", "请先登录"))
            return True
        pid = parts[3]
        if pid not in store.profiles:
            await send_json(send, 404, format_error_response("not_found", f"未找到环境 {pid}"))
            return True
        prof = store.profiles[pid]
        preview = await coordinator.capture_preview(pid)
        if not preview and prof.capture_preview and prof.runtime.preview_captured_at:
            preview = snapshots.load_preview_png(pid)
        if not preview:
            await send_json(send, 404, format_error_response("preview_not_available", "暂无实时缩略图"))
            return True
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
        return True

    if (
        ((len(parts) == 7 and parts[6] == "download") or len(parts) == 6)
        and parts[:3] == ["api", "v1", "profiles"]
        and parts[4] == "artifacts"
    ):
        if hub.verify_session(sess) is None:
            await send_json(send, 401, format_error_response("unauthorized", "请先登录"))
            return True
        pid, aid = parts[3], parts[5]
        try:
            meta, raw_bytes = artifacts.read_artifact_bytes(pid, aid)
        except (KeyError, FileNotFoundError):
            await send_json(send, 404, format_error_response("not_found", f"未找到文件 {aid}"))
            return True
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
        return True

    if len(parts) == 5 and parts[:3] == ["api", "v1", "extensions"] and parts[4] == "icon":
        if hub.verify_session(sess) is None:
            await send_json(send, 401, format_error_response("unauthorized", "请先登录"))
            return True
        eid = parts[3]
        if eid not in extensions.extensions:
            await send_json(send, 404, format_error_response("not_found", f"未找到扩展 {eid}"))
            return True
        icon_res = extensions.read_icon(eid)
        if icon_res is None:
            await send_json(send, 404, format_error_response("not_found", "扩展图标不可用"))
            return True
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
        return True

    return False


async def handle_import_bundle_post(
    receive: Any,
    send: Any,
    *,
    path: str,
    query: dict[str, Any],
    headers: list[tuple[bytes, bytes]],
    sess: str | None,
    csrf: str | None,
    req_origin: str | None,
    host_header: str | None,
    scope_server: Any,
    local_port: int | None,
    import_token: str | None,
    hub: SingleCoreControlHub,
    import_upload_dir: Path,
    import_max_bytes: int,
) -> None:
    if (
        host_header is None
        or not is_loopback_host_header(host_header)
        or not is_import_local_port(scope_server, hub.import_port)
    ):
        await send_json(
            send,
            403,
            format_error_response(
                "import_loopback_required", "导入接口仅接受回环来源请求", retryable=False
            ),
        )
        return
    token_ok = bool(import_token) and hub.import_engine.tokens.is_valid(import_token)
    if not token_ok and hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin) is not None:
        await send_json(
            send,
            403,
            format_error_response(
                "import_auth_required", "需要管理员会话或一次性导入令牌", retryable=False
            ),
        )
        return
    try:
        temp_bundle, _size = await stream_request_to_tempfile(receive, import_upload_dir, import_max_bytes)
    except ValueError:
        await send_json(
            send,
            413,
            format_error_response("bundle_too_large", "导入包超过大小上限", retryable=False),
        )
        return
    except ConnectionError:
        await send_json(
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
            body=collect_import_metadata(query, headers),
            import_bundle_path=temp_bundle,
            import_token=import_token,
            host_header=host_header,
            local_port=local_port,
        )
    finally:
        temp_bundle.unlink(missing_ok=True)
    await send_json(send, status, payload)


async def handle_extension_artifact_and_automation_routes(
    *,
    method: str,
    path: str,
    parts: list[str],
    query: dict[str, Any],
    headers: list[tuple[bytes, bytes]],
    req_content_type: str,
    raw_body: bytes,
    parsed_body: dict[str, Any],
    is_raw_binary_upload: bool,
    sess: str | None,
    csrf: str | None,
    req_origin: str | None,
    hub: SingleCoreControlHub,
    store: AuthoritativeStateStore,
    vault: SealedAssetVault,
    coordinator: ZygoteSandboxCoordinator,
    artifacts: ProfileArtifactCatalog,
    extensions: ManagedExtensionCatalog,
    automation: AutomationController,
    sync_profile_downloads: Callable[[str], None],
) -> tuple[int, Any] | None:
    def _ser_ext(ext: Any) -> dict[str, Any]:
        return serialize_extension_v1(ext, vault=vault, extensions=extensions, store=store)

    if path == "/api/v1/extensions" and method == "GET":
        if hub.verify_session(sess) is None:
            return 401, format_error_response("unauthorized", "请先登录")
        return 200, {"items": [_ser_ext(ext) for ext in extensions.extensions.values()]}

    if path == "/api/v1/extensions" and method == "POST":
        auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
        if auth_err is not None:
            return auth_err
        try:
            raw_ct_full = extract_header(headers, "content-type") or ""
            if req_content_type.startswith("multipart/form-data"):
                pkg, up_name = parse_multipart_upload(raw_body, raw_ct_full)
            elif is_raw_binary_upload:
                pkg = raw_body
                up_name = query.get("filename")
            else:
                pkg = base64.b64decode(str(parsed_body.get("package_b64", "")))
                up_name = str(parsed_body["filename"]) if parsed_body.get("filename") else query.get("filename")
            asset = extensions.import_package(pkg, filename=up_name)
            return 201, _ser_ext(asset)
        except ValueError as exc:
            return 422, format_error_response("validation_error", str(exc))

    if len(parts) == 4 and parts[:3] == ["api", "v1", "extensions"] and method == "GET":
        if hub.verify_session(sess) is None:
            return 401, format_error_response("unauthorized", "请先登录")
        eid = parts[3]
        if eid not in extensions.extensions:
            return 404, format_error_response("not_found", f"未找到扩展 {eid}")
        return 200, _ser_ext(extensions.extensions[eid])

    if len(parts) == 5 and parts[:3] == ["api", "v1", "extensions"] and parts[4] == "used-by" and method == "GET":
        if hub.verify_session(sess) is None:
            return 401, format_error_response("unauthorized", "请先登录")
        eid = parts[3]
        if eid not in extensions.extensions:
            return 404, format_error_response("not_found", f"未找到扩展 {eid}")
        pids = extensions.used_by_profiles(eid, store)
        return 200, {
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

    if len(parts) == 4 and parts[:3] == ["api", "v1", "extensions"] and method == "DELETE":
        auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
        if auth_err is not None:
            return auth_err
        eid = parts[3]
        try:
            extensions.delete_extension(eid, store)
            return 200, {"deleted": eid}
        except KeyError as exc:
            return 404, format_error_response("not_found", str(exc))
        except RuntimeError as exc:
            return 409, format_error_response("extension_in_use", str(exc))

    if len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "artifacts" and method == "GET":
        if hub.verify_session(sess) is None:
            return 401, format_error_response("unauthorized", "请先登录")
        pid = parts[3]
        sync_profile_downloads(pid)
        return 200, [serialize_artifact_v1(a) for a in artifacts.list_for_profile(pid)]

    if len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "artifacts" and method == "POST":
        auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
        if auth_err is not None:
            return auth_err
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
            return 201, serialize_artifact_v1(meta)
        except (ValueError, RuntimeError) as exc:
            code = 409 if isinstance(exc, RuntimeError) else 422
            return code, format_error_response("artifact_error", str(exc))

    if len(parts) == 6 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "artifacts" and method == "DELETE":
        auth_err = hub.authorize_mutation(session_token=sess, csrf_token=csrf, origin=req_origin)
        if auth_err is not None:
            return auth_err
        pid, aid = parts[3], parts[5]
        try:
            artifacts.delete_artifact(pid, aid)
            return 200, {"deleted": aid}
        except KeyError as exc:
            return 404, format_error_response("not_found", str(exc))

    if (
        len(parts) == 6
        and parts[:4] == ["api", "v1", "automation", "profiles"]
        and parts[5] == "session"
        and method == "POST"
    ):
        auth_header = extract_header(headers, "authorization")
        host_header = extract_header(headers, "host") or ""
        try:
            automation.authorize_cdp_handshake(
                authorization=auth_header,
                host_header=host_header,
                origin_header=req_origin,
            )
        except PermissionError as exc:
            return 403, format_error_response("automation_forbidden", str(exc), retryable=False)
        try:
            prof_rec = resolve_profile_selector(store, unquote(parts[4]))
        except KeyError as exc:
            return 404, format_error_response("not_found", str(exc), retryable=False)
        except ValueError as exc:
            return 409, format_error_response("ambiguous_profile", str(exc), retryable=False)
        try:
            spec = await coordinator.start_profile(prof_rec.profile_id)
            return 200, {
                "profile_id": prof_rec.profile_id,
                "name": prof_rec.name,
                "display_number": prof_rec.display_number,
                "cdp_ws_path": f"/api/v1/automation/profiles/{prof_rec.profile_id}/cdp",
                "runtime_instance_id": spec.runtime_instance_id,
                "runtime_observed_state": store.profiles[prof_rec.profile_id].runtime.observed_state,
            }
        except (KeyError, RuntimeError, ValueError) as exc:
            return 409, format_error_response("runtime_conflict", str(exc), retryable=False)

    return None
