"""JSON/SSE payload serializers and canonical error formatting for the control hub."""

from __future__ import annotations

import json
import mimetypes
from dataclasses import asdict
from typing import Any

from .identity_guard import classify_proxy_failure
from .intent_engine import IntentJob
from .proxy_url_parser import ParsedProxyEndpoint
from .state_store import (
    AuthoritativeStateStore,
    GroupRecord,
    ProfileRecord,
    ProxyRecord,
)
from .storage_cow import SealedAssetRecord


def format_error_response(
    error: str,
    message: str,
    *,
    retryable: bool = False,
    details: Any = None,
) -> dict[str, Any]:
    """Canonical single-shape ErrorResponse contract across the unified control plane."""
    resp: dict[str, Any] = {
        "error": error,
        "message": message,
        "retryable": retryable,
    }
    if details is not None:
        resp["details"] = details
    return resp


def format_sse_frame(event_type: str, event_id: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return f"id: {event_id}\nevent: {event_type}\ndata: {payload}\n\n"


def _normalize_observed_state(state: str) -> str:
    if state == "sleeping":
        return "stopped"
    if state in {"stopped", "starting", "running", "stopping", "error"}:
        return state
    return "stopped"


def _normalize_desired_state(state: str) -> str:
    return "running" if state == "running" else "stopped"


def _default_allowed_origin() -> str:
    from .state_store import DEFAULT_HTTPS_PORT

    return f"http://127.0.0.1:{DEFAULT_HTTPS_PORT},http://localhost:{DEFAULT_HTTPS_PORT}"


def _serialize_group(group: GroupRecord) -> dict[str, Any]:
    return {
        "id": group.group_id,
        "group_id": group.group_id,
        "name": group.name,
        "color": group.color,
        "sort_order": group.sort_order,
        "created_at": group.created_at,
        "updated_at": group.updated_at,
    }


def _serialize_proxy(proxy: ProxyRecord, store: AuthoritativeStateStore) -> dict[str, Any]:
    ep = ParsedProxyEndpoint(proxy.scheme, proxy.host, proxy.port, proxy.username, None)
    obs = proxy.observation
    diag = None
    if obs is not None:
        d = classify_proxy_failure(
            obs.error_code if obs.status == "failed" else None,
            http_status=200 if obs.status == "ok" else None,
        )
        diag = {
            "kind": d.kind.value,
            "retryable": d.retryable,
            "summary_zh": d.summary_zh,
            "summary_en": d.summary_en,
        }
    used = store.proxy_used_by(proxy.proxy_id)
    inferred_tz = store.resolve_proxy_inferred_timezone(proxy.proxy_id)
    return {
        "id": proxy.proxy_id,
        "proxy_id": proxy.proxy_id,
        "name": proxy.name,
        "scheme": proxy.scheme,
        "host": proxy.host,
        "port": proxy.port,
        "username": proxy.username,
        "has_password": bool(proxy.password_secret),
        "proxy_url": ep.redacted_url(),
        "country_code": obs.country_code if obs else None,
        "country_name": obs.country_name if obs else None,
        "city": obs.city if obs else None,
        "egress_ip": obs.egress_ip if obs else None,
        "inferred_timezone": inferred_tz,
        "observation_status": obs.status if obs else "unknown",
        "latency_ms": obs.latency_ms if obs else None,
        "observation_error_code": obs.error_code if obs else None,
        "observed_at": obs.observed_at if obs else None,
        "region_label": proxy.region_label,
        "notes": proxy.notes or None,
        "credential_revision": proxy.credential_revision,
        "used_by_count": len(used),
        "created_at": proxy.created_at,
        "updated_at": proxy.updated_at,
        "observation": asdict(obs) if obs is not None else None,
        "diagnostic": diag,
    }


def _serialize_runtime_projection(prof: ProfileRecord) -> dict[str, Any]:
    rt = prof.runtime
    return {
        "desired_state": _normalize_desired_state(rt.desired_state),
        "observed_state": _normalize_observed_state(rt.observed_state),
        "config_version": rt.bound_config_version or prof.current_config_version,
        "config_pending": prof.config_pending,
        "state_revision": rt.state_revision,
        "runtime_instance_id": rt.runtime_instance_id,
        "failure_count": 0,
        "restart_blocked": False,
        "last_started_at": rt.last_started_at,
        "last_stopped_at": rt.last_stopped_at,
        "preview_captured_at": rt.preview_captured_at,
        "last_coordinator_error": rt.last_error,
        "sleep_defer_reason": rt.sleep_defer_reason,
        "updated_at": rt.updated_at or prof.updated_at,
    }


def _serialize_profile_runtime(prof: ProfileRecord) -> dict[str, Any]:
    rt = prof.runtime
    obs_state = _normalize_observed_state(rt.observed_state)
    updated_at = rt.updated_at or prof.updated_at
    running = obs_state == "running"
    return {
        "profile_id": prof.profile_id,
        "display_number": prof.display_number,
        "desired_state": _normalize_desired_state(rt.desired_state),
        "observed_state": obs_state,
        "runtime_instance_id": rt.runtime_instance_id,
        "config_version": rt.bound_config_version or prof.current_config_version,
        "config_pending": prof.config_pending,
        "state_revision": rt.state_revision,
        "failure_count": 0,
        "restart_blocked": False,
        "last_exit_event_id": None,
        "last_started_at": rt.last_started_at,
        "last_stopped_at": rt.last_stopped_at,
        "browser_product": rt.browser_product or ("CloakBrowser/146" if running else None),
        "browser_user_agent": rt.browser_user_agent,
        "font_set_id": prof.font_set_id,
        "missing_fonts": [],
        "last_coordinator_error": rt.last_error,
        "search_defaults": (
            {
                "state": "applied" if prof.set_google_default else "disabled",
                "error_kind": None,
                "runtime_instance_id": rt.runtime_instance_id or "",
                "request_id": None,
                "updated_at": updated_at,
            }
            if running
            else None
        ),
        "transport": {
            "profile_id": prof.profile_id,
            "runtime_instance_id": rt.runtime_instance_id,
            "browser_state": "running" if running else "stopped",
            "stream_state": "running" if running else "stopped",
            "transport_state": "ready" if running else "unknown",
            "protocol_version": "cbsf-v1",
            "selkies_version": None,
            "agent_build_id": "next-core-single",
            "gateway_build_id": "next-core-single",
            "config_version": rt.bound_config_version or prof.current_config_version,
            "gateway_endpoint": f"/stream/{prof.profile_id}/surface",
            "last_attached_at": rt.last_started_at,
            "last_registered_at": rt.last_started_at,
            "last_error": rt.last_error,
            "last_error_at": None,
            "rejection_code": None,
        },
        "control": {
            "profile_id": prof.profile_id,
            "owner": "user",
            "generation": 1,
            "agent_instance_id": None,
            "agent_session_id": None,
            "handoff_reason": None,
            "handoff_detail": None,
            "agent_reclaim_allowed": True,
            "pending_supervisor_close": False,
            "updated_at": updated_at,
        },
        "backoff_started_at": None,
        "next_retry_at": None,
        "preview_captured_at": rt.preview_captured_at,
        "updated_at": updated_at,
    }


def _serialize_profile_detail(
    prof: ProfileRecord,
    store: AuthoritativeStateStore,
) -> dict[str, Any]:
    grp = store.groups.get(prof.group_id) if prof.group_id else None
    prx = store.proxies.get(prof.proxy_id) if prof.proxy_id else None
    eff_tz, tz_src = store.resolve_profile_effective_timezone(prof.profile_id)
    rt_proj = _serialize_runtime_projection(prof)
    return {
        "id": prof.profile_id,
        "profile_id": prof.profile_id,
        "display_number": prof.display_number,
        "name": prof.name,
        "group_id": prof.group_id,
        "group_name": grp.name if grp else None,
        "group_color": grp.color if grp else None,
        "proxy_id": prof.proxy_id,
        "proxy_name": prx.name if prx else None,
        "notes": prof.notes or None,
        "user_data_dir": f"/data/storage/profiles/{prof.profile_id}",
        "sort_order": prof.sort_order,
        "fingerprint_seed": prof.fingerprint_seed,
        "fingerprint_platform": prof.fingerprint_platform,
        "font_set_id": prof.font_set_id,
        "color_scheme": prof.color_scheme,
        "locale": prof.locale,
        "timezone": prof.timezone,
        "effective_timezone": eff_tz,
        "timezone_source": tz_src,
        "screen_width": prof.screen_width,
        "screen_height": prof.screen_height,
        "clipboard_sync": prof.clipboard_mode != "isolated",
        "mute_audio": prof.mute_audio,
        "clipboard_mode": prof.clipboard_mode,
        "capture_preview": prof.capture_preview,
        "disable_idle_sleep": prof.disable_idle_sleep,
        "allow_extensions": prof.allow_extensions,
        "extension_ids": list(prof.extension_ids),
        "restore_session": prof.restore_session,
        "set_google_default": prof.set_google_default,
        "current_config_version": prof.current_config_version,
        "config_pending": prof.config_pending,
        "observed_state": prof.runtime.observed_state,
        "sleep_defer_reason": prof.runtime.sleep_defer_reason,
        "lineage_root_id": prof.lineage_root_id,
        "created_at": prof.created_at,
        "updated_at": prof.updated_at,
        "hardware_profile": asdict(prof.hardware_profile),
        "runtime": rt_proj,
    }


def _serialize_font_set(asset: SealedAssetRecord, store: AuthoritativeStateStore) -> dict[str, Any]:
    platform = asset.platform or "windows"
    used = sum(1 for p in store.profiles.values() if p.font_set_id == asset.asset_id)
    return {
        "platform": platform,
        "set_id": asset.asset_id,
        "asset_id": asset.asset_id,
        "source": "vault",
        "source_version": None,
        "created_at": asset.sealed_at,
        "integrity": {
            "ok": True,
            "problems": [],
            "missing_fonts": [],
            "hash_mismatches": [],
            "unregistered_fonts": [],
            "file_count": asset.file_count,
            "detection": {},
        },
        "file_count": asset.file_count,
        "used_by_count": used,
        "state": "verified",
        "revision": 1,
        "verified_at": asset.sealed_at,
        "audited_at": asset.sealed_at,
    }


def _serialize_probe_job(job: IntentJob) -> dict[str, Any]:
    return {
        "job_id": job.job_id,
        "state": "done" if job.state.value == "done" else "running",
        "total": job.total,
        "completed": job.completed,
        "failed": job.failed,
        "processed": job.processed,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "members": [
            {
                "proxy_id": m.target_id,
                "state": "ok" if m.state.value == "completed" else ("failed" if m.state.value == "failed" else "pending"),
                "error_code": m.error_code,
                "observed_at": m.updated_at,
            }
            for m in job.members
        ],
    }


def _serialize_job(job: IntentJob) -> dict[str, Any]:
    return {
        "job_id": job.job_id,
        "idempotency_key": job.idempotency_key,
        "action": job.action.value,
        "state": job.state.value,
        "total": job.total,
        "processed": job.processed,
        "completed": job.completed,
        "failed": job.failed,
        "superseded": job.superseded,
        "members": [
            {
                "target_id": m.target_id,
                "state": m.state.value,
                "error_code": m.error_code,
                "updated_at": m.updated_at,
            }
            for m in job.members
        ],
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }


def _serialize_import_binding(binding: Any) -> dict[str, Any]:
    return {
        "profile_id": binding.profile_id,
        "browser": binding.browser,
        "profile_identifier": binding.profile_identifier,
        "source_platform": binding.source_platform,
        "chrome_version": binding.chrome_version,
        "last_imported_at": binding.last_imported_at,
        "type_counts": binding.type_counts,
        "created_at": binding.created_at,
        "updated_at": binding.updated_at,
    }


def serialize_extension_v1(
    ext: Any,
    *,
    vault: Any,
    extensions: Any,
    store: AuthoritativeStateStore,
) -> dict[str, Any]:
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


def serialize_artifact_v1(art: Any) -> dict[str, Any]:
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
