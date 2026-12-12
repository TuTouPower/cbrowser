"""Collection query, filter, sort, and patch normalization helpers."""

from __future__ import annotations

from typing import Any

from .serializers import _normalize_observed_state
from .state_store import (
    INSTANT_FIELDS,
    METADATA_FIELDS,
    RUNTIME_CONFIG_FIELDS,
    AuthoritativeStateStore,
    ProfileRecord,
)
from .storage_cow import SealedAssetVault

_ALLOWED_PROFILE_WRITE_FIELDS = (
    METADATA_FIELDS | INSTANT_FIELDS | RUNTIME_CONFIG_FIELDS | frozenset({"clipboard_sync"})
)


def default_font_set_map(vault: SealedAssetVault) -> dict[str, str | None]:
    defaults: dict[str, str | None] = {"windows": None, "macos": None}
    for asset in vault.list_sealed_assets("font_set"):
        plat = (asset.platform or "").lower()
        if plat in defaults and defaults[plat] is None:
            defaults[plat] = asset.asset_id
    return defaults


def normalize_profile_patch(
    store: AuthoritativeStateStore,
    vault: SealedAssetVault,
    pid: str,
    raw: dict[str, Any],
) -> dict[str, Any]:
    unknown = set(raw.keys()) - _ALLOWED_PROFILE_WRITE_FIELDS
    if unknown:
        raise ValueError(f"unsupported profile fields: {sorted(unknown)}")
    changes: dict[str, Any] = {}
    prof = store.profiles[pid]
    for k, v in raw.items():
        if k == "clipboard_sync":
            changes["clipboard_mode"] = "paste_only" if bool(v) else "isolated"
        elif k == "notes":
            changes["notes"] = "" if v is None else str(v)
        elif k == "locale":
            if v is not None:
                changes["locale"] = str(v)
        elif k == "font_set_id":
            if v is None:
                plat = str(raw.get("fingerprint_platform") or prof.fingerprint_platform)
                changes["font_set_id"] = default_font_set_map(vault).get(plat) or f"default_{plat}"
            else:
                changes["font_set_id"] = str(v)
        else:
            changes[k] = v
    return changes


def _active_filter_val(raw: Any) -> str | None:
    if not raw:
        return None
    text = str(raw).strip()
    return None if not text or text.lower() == "all" else text


def _proxy_matches(item: dict[str, Any], filters: dict[str, Any]) -> bool:
    checks = (
        ("country_code", (item["country_code"] or "").upper(), str.upper),
        ("city", (item["city"] or "").lower(), str.lower),
        ("scheme", str(item["scheme"]).lower(), str.lower),
        ("status", (item["observation_status"] or "unknown").lower(), str.lower),
    )
    for key, actual, norm in checks:
        wanted = _active_filter_val(filters.get(key))
        if wanted is not None and actual != norm(wanted):
            return False
    search = str(filters.get("search") or "").strip().lower()
    if search:
        hay = (
            f"{item['name']} {item['host']} {item['port']} {item['notes'] or ''} "
            f"{item['city'] or ''} {item['country_name'] or ''} {item['region_label'] or ''}"
        ).lower()
        return search in hay
    return True


def filter_serialized_proxies(
    items: list[dict[str, Any]],
    filters: dict[str, Any],
) -> list[dict[str, Any]]:
    return [item for item in items if _proxy_matches(item, filters)]


def sort_serialized_proxies(items: list[dict[str, Any]], sort_by: str) -> list[dict[str, Any]]:
    proxy_status_rank = {"ok": 0, "pending": 1, "unknown": 2, "failed": 3}
    if sort_by == "name":
        items.sort(key=lambda i: i["name"].lower())
    elif sort_by == "name_desc":
        items.sort(key=lambda i: i["name"].lower(), reverse=True)
    elif sort_by == "latency":
        items.sort(
            key=lambda i: (
                0 if i["observation_status"] == "ok" and i["latency_ms"] is not None else 1,
                i["latency_ms"]
                if i["observation_status"] == "ok" and i["latency_ms"] is not None
                else 10**9,
                proxy_status_rank.get(i["observation_status"], 2),
                i["name"].lower(),
            )
        )
    elif sort_by == "used_by":
        items.sort(key=lambda i: (-int(i["used_by_count"]), i["name"].lower()))
    elif sort_by == "status":
        items.sort(
            key=lambda i: (
                proxy_status_rank.get(i["observation_status"], 2),
                i["latency_ms"]
                if i["observation_status"] == "ok" and i["latency_ms"] is not None
                else 10**9,
                i["name"].lower(),
            )
        )
    else:
        items.sort(key=lambda i: i["name"].lower())
        items.sort(key=lambda i: i["created_at"], reverse=True)
    return items


_STATUS_FILTER_GROUPS = {
    "running_exact": frozenset({"running"}),
    "running": frozenset({"running", "starting"}),
    "stopped": frozenset({"stopped", "stopping"}),
}


def _profile_status_matches(obs: str, status: str | None) -> bool:
    if not status or status == "all":
        return True
    allowed = _STATUS_FILTER_GROUPS.get(status)
    return (obs in allowed) if allowed is not None else (obs == status)


def _profile_matches(store: AuthoritativeStateStore, prof: ProfileRecord, query: dict[str, Any]) -> bool:
    status = query.get("status") or query.get("state")
    if not _profile_status_matches(_normalize_observed_state(prof.runtime.observed_state), status):
        return False
    group_id = query.get("group_id")
    if group_id == "ungrouped" and prof.group_id is not None:
        return False
    if group_id and group_id != "ungrouped" and prof.group_id != group_id:
        return False
    platform = query.get("platform")
    if platform and prof.fingerprint_platform != platform:
        return False
    proxy_id = query.get("proxy_id")
    if proxy_id == "direct" and prof.proxy_id is not None:
        return False
    if proxy_id and proxy_id != "direct" and prof.proxy_id != proxy_id:
        return False
    search = str(query.get("search") or query.get("q") or "").strip().lower()
    if search:
        prx_name = store.proxies[prof.proxy_id].name if prof.proxy_id and prof.proxy_id in store.proxies else ""
        hay = f"{prof.name} {prof.notes} {prx_name} #{prof.display_number}".lower()
        return search in hay
    return True


def _sort_profiles(matched: list[ProfileRecord], sort_by: str) -> None:
    if sort_by == "name":
        matched.sort(key=lambda p: (p.name.lower(), p.display_number))
    elif sort_by == "name_desc":
        matched.sort(key=lambda p: p.display_number)
        matched.sort(key=lambda p: p.name.lower(), reverse=True)
    elif sort_by == "status":
        env_status_rank = {"running": 0, "starting": 1, "stopping": 2, "error": 3, "stopped": 4}
        matched.sort(
            key=lambda p: (
                env_status_rank.get(_normalize_observed_state(p.runtime.observed_state), 5),
                p.sort_order,
                p.display_number,
            )
        )
    elif sort_by == "recent":
        matched.sort(key=lambda p: (p.sort_order, p.display_number))
        matched.sort(
            key=lambda p: max(p.runtime.last_started_at or "", p.runtime.last_stopped_at or ""),
            reverse=True,
        )
        matched.sort(
            key=lambda p: 0
            if max(p.runtime.last_started_at or "", p.runtime.last_stopped_at or "")
            else 1
        )
    elif sort_by == "created":
        matched.sort(key=lambda p: (p.created_at, p.display_number), reverse=True)
    else:
        matched.sort(key=lambda p: (p.sort_order, p.display_number))


def filter_and_sort_profiles(
    store: AuthoritativeStateStore,
    query: dict[str, Any],
) -> tuple[int, int, int, list[ProfileRecord]]:
    sort_by = str(query.get("sort") or "default")
    page = max(1, int(query.get("page", 1)))
    page_size = max(1, min(200, int(query.get("page_size", 50))))
    matched = [prof for prof in store.profiles.values() if _profile_matches(store, prof, query)]
    _sort_profiles(matched, sort_by)
    total = len(matched)
    start = (page - 1) * page_size
    return total, page, page_size, matched[start : start + page_size]


def profile_candidates(store: AuthoritativeStateStore, query: dict[str, Any]) -> list[dict[str, Any]]:
    q = str(query.get("search") or "").strip().lower()
    limit = max(1, min(100, int(query.get("limit", 20))))
    return [
        {"id": p.profile_id, "name": p.name}
        for p in sorted(store.profiles.values(), key=lambda x: (x.sort_order, x.display_number))
        if not q or q in p.name.lower()
    ][:limit]


def proxy_candidates(store: AuthoritativeStateStore, query: dict[str, Any]) -> list[dict[str, Any]]:
    q = str(query.get("search") or "").strip().lower()
    limit = max(1, min(100, int(query.get("limit", 20))))
    out: list[dict[str, Any]] = []
    for p in sorted(store.proxies.values(), key=lambda x: x.name.lower()):
        if q and q not in f"{p.name} {p.host}".lower():
            continue
        obs = p.observation
        out.append(
            {
                "id": p.proxy_id,
                "name": p.name,
                "country_code": obs.country_code if obs else None,
                "country_name": obs.country_name if obs else None,
                "city": obs.city if obs else None,
            }
        )
        if len(out) >= limit:
            break
    return out


def proxy_countries(store: AuthoritativeStateStore) -> list[dict[str, Any]]:
    by_cc: dict[str, tuple[str | None, set[str]]] = {}
    for p in store.proxies.values():
        obs = p.observation
        if not obs or not obs.country_code:
            continue
        cc = obs.country_code.upper()
        cname, cities = by_cc.get(cc, (obs.country_name, set()))
        if obs.city:
            cities.add(obs.city)
        by_cc[cc] = (cname or obs.country_name, cities)
    return [
        {"country_code": cc, "country_name": cname, "cities": sorted(cities)}
        for cc, (cname, cities) in sorted(by_cc.items())
    ]
