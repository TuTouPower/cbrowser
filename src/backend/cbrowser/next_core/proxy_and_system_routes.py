"""Group, proxy, intent, settings, system, font-set, restore-point, and automation routes."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .identity_guard import classify_proxy_failure
from .intent_engine import IntentAction
from .profile_queries import (
    default_font_set_map,
    filter_serialized_proxies,
    proxy_candidates,
    proxy_countries,
    sort_serialized_proxies,
)
from .proxy_url_parser import parse_proxy_url
from .serializers import (
    _normalize_observed_state,
    _serialize_font_set,
    _serialize_group,
    _serialize_job,
    _serialize_probe_job,
    _serialize_proxy,
    format_error_response,
)

if TYPE_CHECKING:
    from .control_server import SingleCoreControlHub


def handle_group_routes(
    hub: SingleCoreControlHub,
    method: str,
    path: str,
    parts: list[str],
    query: dict[str, Any],
    body: dict[str, Any],
) -> tuple[int, Any] | None:
    if path == "/api/v1/groups" and method == "GET":
        return 200, [_serialize_group(g) for g in hub.store.list_groups()]
    if path == "/api/v1/groups/collection" and method == "GET":
        q = str(query.get("search") or "").strip().lower()
        page = max(1, int(query.get("page", 1)))
        page_size = max(1, min(200, int(query.get("page_size", 50))))
        matched_g = [g for g in hub.store.list_groups() if not q or q in g.name.lower()]
        start = (page - 1) * page_size
        return 200, {
            "items": [_serialize_group(g) for g in matched_g[start : start + page_size]],
            "total": len(matched_g),
            "page": page,
            "page_size": page_size,
        }
    if path == "/api/v1/groups/candidates" and method == "GET":
        q = str(query.get("search") or "").strip().lower()
        limit = max(1, min(100, int(query.get("limit", 20))))
        return 200, [
            {"id": g.group_id, "name": g.name}
            for g in hub.store.list_groups()
            if not q or q in g.name.lower()
        ][:limit]
    if path == "/api/v1/groups" and method == "POST":
        grp = hub.store.create_group(name=str(body["name"]), color=str(body.get("color", "blue")))
        return 201, _serialize_group(grp)
    if path == "/api/v1/groups/reorder" and method == "POST":
        ids = body.get("ordered_ids") if "ordered_ids" in body else body.get("group_ids", [])
        ordered = hub.store.reorder_groups([str(x) for x in ids])
        return 200, [_serialize_group(g) for g in ordered]
    if len(parts) == 4 and parts[:3] == ["api", "v1", "groups"]:
        gid = parts[3]
        if gid not in hub.store.groups:
            return 404, format_error_response("not_found", f"未找到分组 {gid}")
        if method == "GET":
            return 200, _serialize_group(hub.store.groups[gid])
        if method == "PATCH":
            updated_g = hub.store.update_group(
                gid,
                name=body.get("name"),
                color=body.get("color"),
                sort_order=body.get("sort_order"),
            )
            return 200, _serialize_group(updated_g)
        if method == "DELETE":
            hub.store.delete_group(gid)
            return 200, {"deleted": gid}
    return None


def handle_proxy_routes(
    hub: SingleCoreControlHub,
    method: str,
    path: str,
    parts: list[str],
    query: dict[str, Any],
    body: dict[str, Any],
) -> tuple[int, Any] | None:
    if path == "/api/v1/proxies" and method == "GET":
        items = [_serialize_proxy(p, hub.store) for p in hub.store.proxies.values()]
        country_filter = query.get("country_code")
        scheme_filter = query.get("scheme")
        if country_filter:
            cc_u = str(country_filter).upper()
            items = [i for i in items if i["country_code"] == cc_u]
        if scheme_filter:
            sc_l = str(scheme_filter).lower()
            items = [i for i in items if i["scheme"] == sc_l]
        return 200, items
    if path == "/api/v1/proxies/collection" and method == "GET":
        sort_by = str(query.get("sort") or "default")
        page = max(1, int(query.get("page", 1)))
        page_size = max(1, min(200, int(query.get("page_size", 50))))
        items = [_serialize_proxy(p, hub.store) for p in hub.store.proxies.values()]
        items = sort_serialized_proxies(filter_serialized_proxies(items, query), sort_by)
        total = len(items)
        start = (page - 1) * page_size
        return 200, {
            "items": items[start : start + page_size],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    if path == "/api/v1/proxies/candidates" and method == "GET":
        return 200, proxy_candidates(hub.store, query)
    if path == "/api/v1/proxies/countries" and method == "GET":
        return 200, proxy_countries(hub.store)
    if path == "/api/v1/proxies/probe-jobs" and method == "POST":
        req_ids = body.get("proxy_ids")
        if req_ids:
            targets = [str(x) for x in req_ids if str(x) in hub.store.proxies]
        else:
            filters = body.get("filters") or {}
            serialized = [_serialize_proxy(p, hub.store) for p in hub.store.proxies.values()]
            targets = [str(i["id"]) for i in filter_serialized_proxies(serialized, filters)]
        job = hub.intents.submit(action=IntentAction.PROXY_PROBE, target_ids=targets)
        return 202, _serialize_probe_job(job)
    if len(parts) == 5 and parts[:4] == ["api", "v1", "proxies", "probe-jobs"] and method == "GET":
        jid = parts[4]
        if jid not in hub.intents._jobs:
            return 404, format_error_response("not_found", f"未找到探测任务 {jid}")
        return 200, _serialize_probe_job(hub.intents.get_job(jid))
    if path == "/api/v1/proxies" and method == "POST":
        ep = parse_proxy_url(str(body.get("proxy_url", "")))
        rec = hub.store.upsert_proxy(
            name=body.get("name"),
            scheme=ep.scheme,
            host=ep.host,
            port=ep.port,
            username=ep.username,
            password=ep.password,
            notes=str(body.get("notes") or ""),
            region_label=body.get("region_label"),
        )
        return 201, _serialize_proxy(rec, hub.store)
    if path == "/api/v1/proxies/diagnose" and method == "POST":
        diag = classify_proxy_failure(body.get("error_code"), http_status=body.get("http_status"))
        return 200, {
            "kind": diag.kind.value,
            "retryable": diag.retryable,
            "summary_zh": diag.summary_zh,
            "summary_en": diag.summary_en,
        }
    if len(parts) == 4 and parts[:3] == ["api", "v1", "proxies"]:
        prx_id = parts[3]
        if prx_id not in hub.store.proxies:
            return 404, format_error_response("not_found", f"未找到代理 {prx_id}")
        if method == "GET":
            return 200, _serialize_proxy(hub.store.proxies[prx_id], hub.store)
        if method == "PATCH":
            existing = hub.store.proxies[prx_id]
            if "proxy_url" in body and body["proxy_url"]:
                ep = parse_proxy_url(str(body["proxy_url"]))
                scheme, host, port = ep.scheme, ep.host, ep.port
                username = ep.username
                password = ep.password if ep.password is not None else existing.password_secret
            else:
                scheme = str(body.get("scheme", existing.scheme))
                host = str(body.get("host", existing.host))
                port = int(body.get("port", existing.port))
                username = body.get("username", existing.username)
                password = body.get("password", existing.password_secret)
            updated_p = hub.store.upsert_proxy(
                proxy_id=prx_id,
                name=body.get("name", existing.name),
                scheme=scheme,
                host=host,
                port=port,
                username=username,
                password=password,
                notes=str(body.get("notes") if body.get("notes") is not None else existing.notes),
                region_label=body.get("region_label", existing.region_label),
            )
            return 200, _serialize_proxy(updated_p, hub.store)
        if method == "DELETE":
            used = hub.store.proxy_used_by(prx_id)
            if used:
                return 409, format_error_response(
                    "proxy_in_use",
                    f"代理正被 {len(used)} 个环境使用，无法删除",
                    retryable=False,
                    details={"used_by_count": len(used), "profiles": [{"profile_id": p, "scope": s} for p, s in used]},
                )
            hub.store.delete_proxy(prx_id)
            return 200, {"deleted": prx_id}
    if len(parts) == 5 and parts[:3] == ["api", "v1", "proxies"] and parts[4] == "used-by" and method == "GET":
        prx_id = parts[3]
        if prx_id not in hub.store.proxies:
            return 404, format_error_response("not_found", f"未找到代理 {prx_id}")
        used = hub.store.proxy_used_by(prx_id)
        entries = [
            {
                "profile_id": pid,
                "name": hub.store.profiles[pid].name,
                "kind": scope,
                "scope": scope,
                "observed_state": _normalize_observed_state(hub.store.profiles[pid].runtime.observed_state),
            }
            for pid, scope in used
            if pid in hub.store.profiles
        ]
        return 200, {
            "proxy_id": prx_id,
            "used_by_count": len(entries),
            "entries": entries,
            "items": entries,
        }
    return None


def handle_system_routes(
    hub: SingleCoreControlHub,
    method: str,
    path: str,
    parts: list[str],
    body: dict[str, Any],
) -> tuple[int, Any] | None:
    if path == "/api/v1/intents" and method == "GET":
        return 200, {"items": [_serialize_job(j) for j in hub.intents._jobs.values()]}
    if path == "/api/v1/intents" and method == "POST":
        act = IntentAction(str(body["action"]))
        job = hub.intents.submit(
            action=act,
            target_ids=[str(x) for x in body.get("target_ids", [])],
            idempotency_key=body.get("idempotency_key"),
            params=dict(body.get("params") or {}),
        )
        return 202, _serialize_job(job)
    if len(parts) == 4 and parts[:3] == ["api", "v1", "intents"] and method == "GET":
        jid = parts[3]
        if jid not in hub.intents._jobs:
            return 404, format_error_response("not_found", f"未找到作业 {jid}")
        return 200, _serialize_job(hub.intents.get_job(jid))

    if path == "/api/v1/settings" and method == "GET":
        return 200, asdict(hub.store.settings)
    if path == "/api/v1/settings" and method == "PATCH":
        allowed = {k: v for k, v in body.items() if k in {"theme", "locale", "idle_sleep_enabled", "idle_sleep_minutes"}}
        updated_s = hub.store.update_settings(**allowed)
        return 200, asdict(updated_s)
    if path == "/api/v1/system/resources" and method == "GET":
        return 200, hub.system_resources_snapshot()
    if path == "/api/v1/font-sets" and method == "GET":
        assets = hub.vault.list_sealed_assets("font_set")
        return 200, {
            "items": [_serialize_font_set(a, hub.store) for a in assets],
            "default_font_set_id": default_font_set_map(hub.vault),
        }
    if path == "/api/v1/font-sets/import" and method == "POST":
        src_dir = Path(str(body["source_dir"]))
        platform = str(body["platform"])
        if platform not in {"windows", "macos"}:
            raise ValueError(f"unsupported platform: {platform!r}")
        sealed = hub.vault.import_and_seal_directory(asset_kind="font_set", source_dir=src_dir, platform=platform)
        return 201, _serialize_font_set(sealed, hub.store)
    if path == "/api/v1/restore-points" and method == "GET":
        return 200, {"items": [asdict(rp) for rp in hub.snapshots.list_restore_points()]}
    if path == "/api/v1/restore-points" and method == "POST":
        rp = hub.snapshots.create_restore_point(
            state_checkpoint_bytes=hub.store.export_checkpoint_bytes(),
            checkpoint_seq=hub.store.seq,
            profile_count=len(hub.store.profiles),
        )
        return 201, asdict(rp)
    if path.startswith("/api/v1/restore-points/") and path.endswith("/restore") and method == "POST":
        snap_id = path.split("/")[4]
        ckpt_bytes, manifest = hub.snapshots.restore_from_point(snap_id)
        hub.store.load_checkpoint_bytes(ckpt_bytes)
        return 200, {"restored": manifest.snapshot_id, "seq": hub.store.seq}

    if path == "/api/v1/automation/tokens" and method == "GET":
        return 200, {
            "items": [
                {
                    "token_id": t.token_id,
                    "name": t.name,
                    "token_prefix_hint": t.token_prefix_hint,
                    "created_at": t.created_at,
                }
                for t in hub.automation.list_tokens()
            ]
        }
    if path == "/api/v1/automation/tokens" and method == "POST":
        plain, rec = hub.automation.issue_token(name=str(body.get("name") or "default"))
        return 201, {
            "token_id": rec.token_id,
            "name": rec.name,
            "token_prefix_hint": rec.token_prefix_hint,
            "bearer_token": plain,
            "created_at": rec.created_at,
        }
    if len(parts) == 5 and parts[:4] == ["api", "v1", "automation", "tokens"] and method == "DELETE":
        tid = parts[4]
        if tid not in hub.store.automation_tokens:
            return 404, format_error_response("not_found", f"未找到自动化令牌 {tid}")
        hub.automation.revoke_token(tid)
        return 200, {"revoked": tid}

    return None
