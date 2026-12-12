"""Profile lifecycle, deletion, batch job, and preview HTTP routes."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from .identity_guard import CloneMode
from .intent_engine import IntentAction
from .profile_queries import (
    _ALLOWED_PROFILE_WRITE_FIELDS,
    default_font_set_map,
    filter_and_sort_profiles,
    normalize_profile_patch,
    profile_candidates,
)
from .serializers import (
    _normalize_observed_state,
    _serialize_job,
    _serialize_probe_job,
    _serialize_profile_detail,
    _serialize_profile_runtime,
    format_error_response,
)
from .storage_cow import utc_now_iso

if TYPE_CHECKING:
    from .control_server import SingleCoreControlHub


async def execute_profile_deletion(hub: SingleCoreControlHub, op_id: str) -> dict[str, Any]:
    op = hub._deletions[op_id]
    pid = op["profile_id"]
    op["stage"] = "stopping"
    op["updated_at"] = utc_now_iso()
    try:
        if hub.import_engine.is_fenced(pid):
            op["stage"] = "postponed"
            op["error"] = "import_in_progress"
            op["updated_at"] = utc_now_iso()
            return op
        if pid in hub.coordinator.active_sandboxes:
            try:
                await hub.coordinator.stop_profile(pid, for_idle_sleep=False)
            except RuntimeError as exc:
                if "profile_import_locked" in str(exc):
                    op["stage"] = "postponed"
                    op["error"] = "import_in_progress"
                    op["updated_at"] = utc_now_iso()
                    return op
                raise
        op["stage"] = "cleaning"
        op["updated_at"] = utc_now_iso()
        async with hub.coordinator.profile_lifecycle_lock(pid):
            # Re-check under the same lock the import fence uses; a fence may
            # have been registered after the request was accepted (f0016).
            if hub.import_engine.is_fenced(pid):
                op["stage"] = "postponed"
                op["error"] = "import_in_progress"
                op["updated_at"] = utc_now_iso()
                return op
            if pid in hub.store.profiles:
                hub.store.remove_profile_record(pid)
            hub.snapshots.purge_profile_state(pid)
        op["stage"] = "done"
        op["failed_stage"] = None
        op["error"] = None
        op["updated_at"] = utc_now_iso()
    except Exception as exc:  # noqa: BLE001
        op["failed_stage"] = op["stage"]
        op["stage"] = "failed"
        op["error"] = str(exc)
        op["updated_at"] = utc_now_iso()
    return op


async def handle_profile_routes(
    hub: SingleCoreControlHub,
    method: str,
    path: str,
    parts: list[str],
    query: dict[str, Any],
    body: dict[str, Any],
) -> tuple[int, Any] | None:
    if path == "/api/v1/profiles" and method == "GET":
        ordered = sorted(hub.store.profiles.values(), key=lambda p: (p.sort_order, p.display_number))
        return 200, [_serialize_profile_detail(p, hub.store) for p in ordered]

    if path == "/api/v1/profiles/collection" and method == "GET":
        total, page, page_size, page_items = filter_and_sort_profiles(hub.store, query)
        return 200, {
            "total": total,
            "page": page,
            "page_size": page_size,
            "seq": hub.store.seq,
            "items": [_serialize_profile_detail(p, hub.store) for p in page_items],
        }

    if path == "/api/v1/profiles/candidates" and method == "GET":
        return 200, profile_candidates(hub.store, query)

    if path == "/api/v1/profiles/runtime-alerts" and method == "GET":
        entries = [
            {"profile_id": p.profile_id, "last_coordinator_error": p.runtime.last_error}
            for p in hub.store.profiles.values()
            if p.runtime.last_error
        ]
        return 200, {"entries": entries}

    if path == "/api/v1/profiles" and method == "POST":
        unknown = set(body.keys()) - _ALLOWED_PROFILE_WRITE_FIELDS
        if unknown:
            raise ValueError(f"unsupported profile fields: {sorted(unknown)}")
        plat = str(body.get("fingerprint_platform") or "windows")
        clip_mode = body.get("clipboard_mode")
        if clip_mode is None and "clipboard_sync" in body:
            clip_mode = "paste_only" if bool(body["clipboard_sync"]) else "isolated"
        font_id = body.get("font_set_id") or default_font_set_map(hub.vault).get(plat)
        prof = hub.store.create_profile(
            name=str(body["name"]),
            group_id=body.get("group_id"),
            proxy_id=body.get("proxy_id"),
            notes=str(body.get("notes") or ""),
            sort_order=int(body.get("sort_order", 0)),
            fingerprint_platform=plat,
            fingerprint_seed=body.get("fingerprint_seed"),
            locale=str(body.get("locale") or "en-US"),
            timezone=body.get("timezone"),
            color_scheme=str(body.get("color_scheme") or "light"),
            mute_audio=bool(body.get("mute_audio", False)),
            clipboard_mode=str(clip_mode or "paste_only"),
            capture_preview=bool(body.get("capture_preview", True)),
            disable_idle_sleep=bool(body.get("disable_idle_sleep", False)),
            allow_extensions=bool(body.get("allow_extensions", False)),
            extension_ids=list(body.get("extension_ids") or ()),
            restore_session=bool(body.get("restore_session", True)),
            set_google_default=bool(body.get("set_google_default", True)),
            screen_width=int(body.get("screen_width", 1920)),
            screen_height=int(body.get("screen_height", 1080)),
            font_set_id=font_id,
        )
        return 201, _serialize_profile_detail(prof, hub.store)

    if path == "/api/v1/profile-deletions" and method == "POST":
        pids = [str(x) for x in body.get("profile_ids", [])]
        fenced = [pid for pid in pids if hub.import_engine.is_fenced(pid)]
        if fenced:
            return 409, format_error_response(
                "import_in_progress",
                "环境正在导入，暂不能删除",
                retryable=True,
                details={"profile_ids": fenced},
            )
        batch_id = f"delb_{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        op_ids: list[str] = []
        ops: list[dict[str, Any]] = []
        for pid in pids:
            op_id = f"delop_{uuid.uuid4().hex[:12]}"
            prof = hub.store.profiles.get(pid)
            op = {
                "id": op_id,
                "batch_id": batch_id,
                "profile_id": pid,
                "profile_name": prof.name if prof else pid,
                "stage": "accepted",
                "failed_stage": None,
                "error": None,
                "detail": {},
                "created_at": now,
                "updated_at": now,
            }
            hub._deletions[op_id] = op
            op_ids.append(op_id)
            ops.append(await execute_profile_deletion(hub, op_id))
        hub._deletion_batches[batch_id] = op_ids
        return 202, {"batch_id": batch_id, "operations": ops}

    if len(parts) == 5 and parts[:4] == ["api", "v1", "profile-deletions", "batches"] and method == "GET":
        bid = parts[4]
        if bid not in hub._deletion_batches:
            return 404, format_error_response("not_found", f"未找到删除批次 {bid}")
        return 200, {
            "batch_id": bid,
            "operations": [hub._deletions[oid] for oid in hub._deletion_batches[bid]],
        }
    if len(parts) == 4 and parts[:3] == ["api", "v1", "profile-deletions"] and method == "GET":
        oid = parts[3]
        if oid not in hub._deletions:
            return 404, format_error_response("not_found", f"未找到删除任务 {oid}")
        return 200, hub._deletions[oid]
    if len(parts) == 5 and parts[:3] == ["api", "v1", "profile-deletions"] and parts[4] == "retry" and method == "POST":
        oid = parts[3]
        if oid not in hub._deletions:
            return 404, format_error_response("not_found", f"未找到删除任务 {oid}")
        return 200, await execute_profile_deletion(hub, oid)

    if path == "/api/v1/profile-batch-jobs" and method == "POST":
        raw_action = str(body.get("action") or "")
        pids = [str(x) for x in body.get("profile_ids", [])]
        action_map = {
            "start": IntentAction.START,
            "stop": IntentAction.STOP,
            "moveToGroup": IntentAction.MOVE_TO_GROUP,
        }
        if raw_action not in action_map:
            raise ValueError(f"unsupported batch action: {raw_action!r}")
        params = {"group_id": body.get("group_id")} if raw_action == "moveToGroup" else {}
        job = hub.intents.submit(action=action_map[raw_action], target_ids=pids, params=params)
        return 202, _serialize_probe_job(job)
    if len(parts) == 4 and parts[:3] == ["api", "v1", "profile-batch-jobs"] and method == "GET":
        jid = parts[3]
        if jid not in hub.intents._jobs:
            return 404, format_error_response("not_found", f"未找到批量任务 {jid}")
        return 200, _serialize_probe_job(hub.intents.get_job(jid))

    if len(parts) == 4 and parts[:3] == ["api", "v1", "profiles"]:
        pid = parts[3]
        if pid not in hub.store.profiles:
            return 404, format_error_response("not_found", f"未找到环境 {pid}")
        if method == "GET":
            return 200, _serialize_profile_detail(hub.store.profiles[pid], hub.store)
        if method == "PATCH":
            patch_fields = normalize_profile_patch(hub.store, hub.vault, pid, body)
            updated = hub.store.update_profile(pid, **patch_fields) if patch_fields else hub.store.profiles[pid]
            return 200, _serialize_profile_detail(updated, hub.store)
        if method == "DELETE":
            if hub.import_engine.is_fenced(pid):
                return 409, format_error_response(
                    "import_in_progress", "环境正在导入，暂不能删除", retryable=True
                )
            job = hub.intents.submit(action=IntentAction.DELETE_PROFILE, target_ids=[pid])
            return 202, _serialize_job(job)

    if len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"]:
        pid, action_seg = parts[3], parts[4]
        if pid not in hub.store.profiles:
            return 404, format_error_response("not_found", f"未找到环境 {pid}")
        if action_seg == "runtime" and method == "GET":
            return 200, _serialize_profile_runtime(hub.store.profiles[pid])
        if action_seg == "stop" and method == "POST":
            await hub.coordinator.stop_profile(pid, for_idle_sleep=False)
            return 200, _serialize_profile_runtime(hub.store.profiles[pid])
        if action_seg == "restart" and method == "POST":
            await hub.coordinator.apply_config_and_restart(pid)
            return 200, _serialize_profile_runtime(hub.store.profiles[pid])
        if action_seg == "automation" and method == "GET":
            prof = hub.store.profiles[pid]
            return 200, {
                "profile_id": pid,
                "cdp_ws_path": f"/api/v1/automation/profiles/{pid}/cdp",
                "supervisor_configured": True,
                "runtime_observed_state": _normalize_observed_state(prof.runtime.observed_state),
                "runtime_instance_id": prof.runtime.runtime_instance_id,
                "token_header": "Authorization: Bearer <cbat_...>",
            }
        if action_seg == "duplicate" and method == "POST":
            src = hub.store.profiles[pid]
            include_state = bool(body.get("include_browser_state", False))
            mode = CloneMode.STATEFUL_MIGRATION if include_state else CloneMode.TEMPLATE_NEW_IDENTITY
            new_name = str(body.get("name") or f"{src.name} (Copy)")
            cloned = hub.store.clone_profile(pid, mode=mode, new_name=new_name, snapshot_store=hub.snapshots)
            return 201, _serialize_profile_detail(cloned, hub.store)
        if action_seg == "clone" and method == "POST":
            mode = CloneMode(str(body["mode"]))
            cloned = hub.store.clone_profile(
                pid,
                mode=mode,
                new_name=str(body["name"]),
                snapshot_store=hub.snapshots,
            )
            return 201, {
                **_serialize_profile_detail(cloned, hub.store),
                "mode": mode.value,
            }
        if action_seg == "reset" and method == "POST":
            async with hub.coordinator.profile_lifecycle_lock(pid):
                if hub.import_engine.is_fenced(pid):
                    return 409, format_error_response(
                        "import_in_progress", "环境正在导入，暂不能重置", retryable=True
                    )
                updated, safety_id = hub.store.reset_profile(pid, snapshot_store=hub.snapshots)
            return 200, {
                **_serialize_profile_detail(updated, hub.store),
                "safety_snapshot_id": safety_id,
            }
        if action_seg == "preview" and method == "GET":
            prof = hub.store.profiles[pid]
            preview = await hub.coordinator.capture_preview(pid)
            if not preview and prof.capture_preview and prof.runtime.preview_captured_at:
                preview = hub.snapshots.load_preview_png(pid)
            return 200, {
                "profile_id": pid,
                "available": preview is not None,
                "content_type": "image/png" if preview else None,
                "bytes_length": len(preview) if preview else 0,
            }
        if action_seg == "preview" and method == "POST":
            def _preview_guard(target: Any) -> tuple[int, dict[str, Any]] | None:
                if target is None:
                    return 404, format_error_response("not_found", f"未找到环境 {pid}")
                if _normalize_observed_state(target.runtime.observed_state) != "running":
                    return 409, format_error_response(
                        "profile_not_running", "环境未运行，无法采集预览", retryable=False
                    )
                if not target.capture_preview:
                    return 409, format_error_response(
                        "preview_disabled", "该环境已关闭预览采集", retryable=False
                    )
                return None

            guard_err = _preview_guard(hub.store.profiles.get(pid))
            if guard_err is not None:
                return guard_err
            preview = await hub.coordinator.capture_preview(pid)
            # Re-check after awaiting capture in case concurrent delete/stop/disable occurred.
            guard_err = _preview_guard(hub.store.profiles.get(pid))
            if guard_err is not None:
                return guard_err
            if not preview:
                return 404, format_error_response(
                    "preview_not_available", "暂无实时缩略图", retryable=False
                )
            hub.snapshots.save_preview_png(pid, preview)
            updated = hub.store.transition_runtime(pid, preview_captured_at=utc_now_iso())
            payload = _serialize_profile_runtime(updated)
            payload["captured_bytes"] = len(preview)
            return 200, payload

    if len(parts) == 6 and parts[:3] == ["api", "v1", "profiles"]:
        pid, seg4, seg5 = parts[3], parts[4], parts[5]
        if pid not in hub.store.profiles:
            return 404, format_error_response("not_found", f"未找到环境 {pid}")
        if seg4 == "runtime" and seg5 == "desired-state" and method == "PATCH":
            desired = str(body.get("desired_state") or "")
            if desired == "running":
                await hub.coordinator.start_profile(pid)
            elif desired == "stopped":
                await hub.coordinator.stop_profile(pid, for_idle_sleep=False)
            else:
                raise ValueError(f"invalid desired_state: {desired!r}")
            return 200, _serialize_profile_runtime(hub.store.profiles[pid])
        if seg4 == "control" and seg5 == "restore" and method == "POST":
            prof = hub.store.profiles[pid]
            return 200, _serialize_profile_runtime(prof)["control"]

    if (
        len(parts) == 7
        and parts[:3] == ["api", "v1", "profiles"]
        and parts[4:7] == ["runtime", "search-defaults", "retry"]
        and method == "POST"
    ):
        pid = parts[3]
        if pid not in hub.store.profiles:
            return 404, format_error_response("not_found", f"未找到环境 {pid}")
        return 200, _serialize_profile_runtime(hub.store.profiles[pid])

    return None
