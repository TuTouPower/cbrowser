"""Unified single-core control dispatcher & compact binary surface wire codec.

Consolidates HTTP control API, live view-delta SSE fanout, unified ErrorResponse
formatting, constant-time session/CSRF verification, real proxy probing, and
binary dirty-rect packet framing into one zero-RPC in-memory hub.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import resource
import secrets
import struct
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .cdp_automation import AutomationController
from .identity_guard import CloneMode, align_identity_to_egress, classify_proxy_failure
from .intent_engine import IntentAction, IntentEngine, IntentJob
from .proxy_url_parser import (
    GeoResolver,
    ParsedProxyEndpoint,
    TransportFetcher,
    execute_proxy_probe,
    httpx_proxy_transport_fetch,
    make_geoip2_resolver,
    parse_proxy_url,
)
from .sandbox_zygote import ZygoteSandboxCoordinator
from .state_store import AuthoritativeStateStore, ProfileRecord, ProxyObservation, ProxyRecord, ViewDeltaEvent
from .storage_cow import CowSnapshotStore, InsufficientDiskHeadroomError, SealedAssetVault, utc_now_iso
from .surface_stream import StreamMode, SurfaceFramePacket

SURFACE_MAGIC = b"CBSF"
_HEADER_STRUCT = struct.Struct("!4sIBhhH")
_TILE_STRUCT = struct.Struct("!HHHHI")
_MODE_TO_BYTE = {
    StreamMode.STATIC_ZERO_FRAME: 0,
    StreamMode.LOSSLESS_DIRTY_TILES: 1,
    StreamMode.REGIONAL_MOTION: 2,
}
_BYTE_TO_MODE = {v: k for k, v in _MODE_TO_BYTE.items()}


def encode_surface_packet(pkt: SurfaceFramePacket) -> bytes:
    """Pack a dirty-rect surface frame into a zero-Base64 binary wire buffer."""
    parts = [
        _HEADER_STRUCT.pack(
            SURFACE_MAGIC,
            pkt.frame_seq,
            _MODE_TO_BYTE[pkt.mode],
            pkt.scroll_dx,
            pkt.scroll_dy,
            len(pkt.tiles),
        )
    ]
    for x, y, w, h, compressed in pkt.tiles:
        parts.append(_TILE_STRUCT.pack(x, y, w, h, len(compressed)))
        parts.append(compressed)
    return b"".join(parts)


def decode_surface_packet(buf: bytes) -> SurfaceFramePacket:
    """Unpack a binary wire buffer back into a SurfaceFramePacket."""
    if len(buf) < _HEADER_STRUCT.size:
        raise ValueError("truncated surface packet header")
    magic, seq, mode_b, dx, dy, tile_count = _HEADER_STRUCT.unpack_from(buf, 0)
    if magic != SURFACE_MAGIC:
        raise ValueError(f"invalid surface packet magic: {magic!r}")
    if mode_b not in _BYTE_TO_MODE:
        raise ValueError(f"unknown stream mode byte: {mode_b}")

    offset = _HEADER_STRUCT.size
    tiles: list[tuple[int, int, int, int, bytes]] = []
    transmitted = 0
    for _ in range(tile_count):
        if offset + _TILE_STRUCT.size > len(buf):
            raise ValueError("truncated tile header")
        x, y, w, h, length = _TILE_STRUCT.unpack_from(buf, offset)
        offset += _TILE_STRUCT.size
        if offset + length > len(buf):
            raise ValueError("truncated tile payload")
        payload = buf[offset : offset + length]
        offset += length
        tiles.append((x, y, w, h, payload))
        transmitted += length

    return SurfaceFramePacket(
        frame_seq=seq,
        mode=_BYTE_TO_MODE[mode_b],
        scroll_dx=dx,
        scroll_dy=dy,
        tiles=tuple(tiles),
        transmitted_bytes=transmitted,
    )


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


def _serialize_proxy(proxy: ProxyRecord, store: AuthoritativeStateStore) -> dict[str, Any]:
    ep = ParsedProxyEndpoint(proxy.scheme, proxy.host, proxy.port, proxy.username, None)
    obs = proxy.observation
    diag = None
    if obs is not None:
        d = classify_proxy_failure(obs.error_code if obs.status == "failed" else None, http_status=200 if obs.status == "ok" else None)
        diag = {
            "kind": d.kind.value,
            "retryable": d.retryable,
            "summary_zh": d.summary_zh,
            "summary_en": d.summary_en,
        }
    used = store.proxy_used_by(proxy.proxy_id)
    return {
        "proxy_id": proxy.proxy_id,
        "name": proxy.name,
        "scheme": proxy.scheme,
        "host": proxy.host,
        "port": proxy.port,
        "username": proxy.username,
        "has_password": bool(proxy.password_secret),
        "proxy_url": ep.redacted_url(),
        "notes": proxy.notes,
        "credential_revision": proxy.credential_revision,
        "used_by_count": len(used),
        "observation": asdict(obs) if obs is not None else None,
        "diagnostic": diag,
    }


def _serialize_profile_detail(prof: ProfileRecord, store: AuthoritativeStateStore) -> dict[str, Any]:
    guard = store.check_profile_identity_guard(prof.profile_id)
    grp = store.groups.get(prof.group_id) if prof.group_id else None
    prx = store.proxies.get(prof.proxy_id) if prof.proxy_id else None
    return {
        "profile_id": prof.profile_id,
        "display_number": prof.display_number,
        "name": prof.name,
        "group_id": prof.group_id,
        "group_name": grp.name if grp else None,
        "group_color": grp.color if grp else None,
        "proxy_id": prof.proxy_id,
        "proxy_name": prx.name if prx else None,
        "notes": prof.notes,
        "sort_order": prof.sort_order,
        "fingerprint_seed": prof.fingerprint_seed,
        "fingerprint_platform": prof.fingerprint_platform,
        "font_set_id": prof.font_set_id,
        "include_cjk_fonts": prof.include_cjk_fonts,
        "color_scheme": prof.color_scheme,
        "locale": prof.locale,
        "timezone": prof.timezone,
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
        "lineage_root_id": prof.lineage_root_id,
        "hardware_profile": asdict(prof.hardware_profile),
        "runtime": asdict(prof.runtime),
        "identity_guard": {
            "consistent": guard.consistent,
            "issues": [asdict(i) for i in guard.issues],
            "suggested_locale": guard.suggested_locale,
            "suggested_timezone": guard.suggested_timezone,
            "suggested_include_cjk_fonts": guard.suggested_include_cjk_fonts,
        },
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


class SingleCoreControlHub:
    """In-memory single-core application facade uniting auth, state, intents, and snapshots."""

    def __init__(
        self,
        *,
        store: AuthoritativeStateStore,
        snapshots: CowSnapshotStore,
        vault: SealedAssetVault,
        coordinator: ZygoteSandboxCoordinator,
        admin_password: str,
        allowed_origin: str = "https://127.0.0.1:56661",
        geoip_db_path: Path | None = None,
        transport_fetch: TransportFetcher | None = None,
        geo_resolve: GeoResolver | None = None,
        automation: AutomationController | None = None,
    ) -> None:
        if len(admin_password) < 8:
            raise ValueError("admin_password must be at least 8 characters")
        self.store = store
        self.snapshots = snapshots
        self.vault = vault
        self.coordinator = coordinator
        self.allowed_origin = allowed_origin
        self.allowed_origins: frozenset[str] = frozenset(
            o.strip() for o in allowed_origin.split(",") if o.strip()
        )
        self.epoch = secrets.token_hex(8)
        self._transport_fetch: TransportFetcher = transport_fetch or httpx_proxy_transport_fetch
        self._geo_resolve: GeoResolver = geo_resolve or make_geoip2_resolver(geoip_db_path)
        self.automation = automation or AutomationController(
            coordinator,
            store=store,
            allowed_origins=self.allowed_origins,
        )

        self._password_salt = secrets.token_bytes(16)
        self._password_hash = hashlib.pbkdf2_hmac(
            "sha256",
            admin_password.encode("utf-8"),
            self._password_salt,
            100_000,
        )
        self._sessions: dict[str, str] = {}
        self.sse_ring: list[str] = []
        self._sse_subscribers: set[asyncio.Queue[str]] = set()

        self.intents = IntentEngine(
            coordinator.make_intent_executor(self._probe_proxy),
            concurrency=8,
            on_progress=self._on_job_progress,
        )
        self.store.subscribe_view(self._on_view_delta)

    def _emit_sse(self, frame: str) -> None:
        self.sse_ring.append(frame)
        if len(self.sse_ring) > 512:
            del self.sse_ring[: len(self.sse_ring) - 512]
        for q in list(self._sse_subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(frame)
            except asyncio.QueueFull:
                pass

    def subscribe_sse(self, *, last_event_id: str | None = None) -> tuple[list[str], asyncio.Queue[str]]:
        """Register a live SSE subscriber and return missed frames to replay."""
        replay = list(self.sse_ring)
        if last_event_id:
            marker = f"id: {last_event_id}\n"
            for idx, frame in enumerate(replay):
                if frame.startswith(marker):
                    replay = replay[idx + 1 :]
                    break
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=256)
        self._sse_subscribers.add(q)
        return replay, q

    def unsubscribe_sse(self, q: asyncio.Queue[str]) -> None:
        self._sse_subscribers.discard(q)

    def _on_view_delta(self, delta: ViewDeltaEvent) -> None:
        payload = delta.payload
        if delta.entity_kind == "proxy" and isinstance(payload, dict) and "password_secret" in payload:
            payload = {k: v for k, v in payload.items() if k != "password_secret"}
        frame = format_sse_frame(
            "view_delta",
            f"{self.epoch}:{delta.seq}",
            {
                "seq": delta.seq,
                "entity_kind": delta.entity_kind,
                "entity_id": delta.entity_id,
                "change_type": delta.change_type,
                "payload": payload,
            },
        )
        self._emit_sse(frame)

    def _on_job_progress(self, job: IntentJob) -> None:
        frame = format_sse_frame(
            "intent_progress",
            f"{self.epoch}:job:{job.job_id}:{job.processed}",
            {
                "job_id": job.job_id,
                "action": job.action.value,
                "state": job.state.value,
                "total": job.total,
                "processed": job.processed,
                "completed": job.completed,
                "failed": job.failed,
                "superseded": job.superseded,
            },
        )
        self._emit_sse(frame)

    async def _probe_proxy(self, proxy_id: str) -> None:
        proxy = self.store.proxies[proxy_id]
        self.store.record_proxy_observation(
            proxy_id,
            ProxyObservation(
                status="pending",
                endpoint_fingerprint=proxy.endpoint_fingerprint,
                credential_revision=proxy.credential_revision,
                observed_at=utc_now_iso(),
            ),
        )
        endpoint = ParsedProxyEndpoint(
            scheme=proxy.scheme,
            host=proxy.host,
            port=proxy.port,
            username=proxy.username,
            password=proxy.password_secret,
        )
        outcome = await execute_proxy_probe(
            endpoint,
            transport_fetch=self._transport_fetch,
            geo_resolve=self._geo_resolve,
        )
        obs = ProxyObservation(
            status="ok" if outcome.ok else "failed",
            endpoint_fingerprint=proxy.endpoint_fingerprint,
            credential_revision=proxy.credential_revision,
            egress_ip=outcome.egress_ip,
            country_code=outcome.country_code,
            country_name=outcome.country_name,
            city=outcome.city,
            latency_ms=outcome.latency_ms,
            error_code=None if outcome.ok else (outcome.diagnostic.error_code or outcome.diagnostic.kind.value),
            observed_at=utc_now_iso(),
        )
        self.store.record_proxy_observation(proxy_id, obs)

    def login(self, password: str) -> tuple[int, dict[str, Any]]:
        candidate = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            self._password_salt,
            100_000,
        )
        if not hmac.compare_digest(candidate, self._password_hash):
            return 401, format_error_response("invalid_credentials", "管理员密码错误", retryable=False)
        session_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        self._sessions[session_token] = csrf_token
        return 200, {"session_token": session_token, "csrf_token": csrf_token}

    def logout(self, session_token: str | None) -> tuple[int, dict[str, Any]]:
        if session_token:
            self._sessions.pop(session_token, None)
        return 200, {"authenticated": False}

    def authorize_mutation(
        self,
        *,
        session_token: str | None,
        csrf_token: str | None,
        origin: str | None,
    ) -> tuple[int, dict[str, Any]] | None:
        if not session_token or session_token not in self._sessions:
            return 401, format_error_response("unauthorized", "登录会话无效或已过期", retryable=False)
        if not origin or origin not in self.allowed_origins:
            return 403, format_error_response("origin_forbidden", "跨源写请求已被拦截", retryable=False)
        expected_csrf = self._sessions[session_token]
        if not csrf_token or not hmac.compare_digest(csrf_token, expected_csrf):
            return 403, format_error_response("csrf_invalid", "缺少或无效的防跨站令牌", retryable=False)
        return None

    def system_resources_snapshot(self) -> dict[str, Any]:
        ru = resource.getrusage(resource.RUSAGE_SELF)
        # macOS reports ru_maxrss in bytes, Linux in KiB.
        rss_bytes = ru.ru_maxrss if os.uname().sysname == "Darwin" else ru.ru_maxrss * 1024
        disk = self.snapshots.disk_usage_summary()
        return {
            "process_rss_bytes": rss_bytes,
            "active_sandboxes": len(self.coordinator.active_sandboxes),
            "managed_bridges": self.coordinator.active_bridge_count(),
            "profile_count": len(self.store.profiles),
            "proxy_count": len(self.store.proxies),
            "group_count": len(self.store.groups),
            "restore_point_count": len(self.snapshots.list_restore_points()),
            **disk,
        }

    async def handle_request(
        self,
        method: str,
        path: str,
        *,
        session_token: str | None = None,
        csrf_token: str | None = None,
        origin: str | None = None,
        query: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        query = query or {}
        body = body or {}

        if path == "/api/v1/health" and method == "GET":
            return 200, {
                "status": "ok",
                "seq": self.store.seq,
                "active_sandboxes": len(self.coordinator.active_sandboxes),
                "managed_bridges": self.coordinator.active_bridge_count(),
            }

        if path == "/api/v1/auth/login" and method == "POST":
            return self.login(str(body.get("password", "")))

        if path == "/api/v1/auth/me" and method == "GET":
            if not session_token or session_token not in self._sessions:
                return 401, format_error_response("unauthorized", "请先登录", retryable=False)
            return 200, {"authenticated": True, "csrf_token": self._sessions[session_token]}

        if method == "GET":
            if not session_token or session_token not in self._sessions:
                return 401, format_error_response("unauthorized", "请先登录", retryable=False)
        else:
            err = self.authorize_mutation(session_token=session_token, csrf_token=csrf_token, origin=origin)
            if err is not None:
                return err

        if path == "/api/v1/auth/logout" and method == "POST":
            return self.logout(session_token)

        try:
            # --- Profiles ---
            if path == "/api/v1/profiles/collection" and method == "GET":
                total, items = self.store.query_profiles(
                    search=str(query.get("q", "")),
                    state=query.get("state"),
                    group_id=query.get("group_id"),
                    platform=query.get("platform"),
                    proxy_id=query.get("proxy_id"),
                    page=int(query.get("page", 1)),
                    page_size=int(query.get("page_size", 50)),
                )
                return 200, {"total": total, "seq": self.store.seq, "items": items}

            if path == "/api/v1/profiles" and method == "POST":
                prof = self.store.create_profile(
                    name=str(body["name"]),
                    group_id=body.get("group_id"),
                    proxy_id=body.get("proxy_id"),
                    notes=str(body.get("notes") or ""),
                    sort_order=int(body.get("sort_order", 0)),
                    fingerprint_platform=str(body.get("fingerprint_platform", "windows")),
                    fingerprint_seed=body.get("fingerprint_seed"),
                    locale=str(body.get("locale", "en-US")),
                    timezone=body.get("timezone"),
                    include_cjk_fonts=body.get("include_cjk_fonts"),
                    color_scheme=str(body.get("color_scheme", "light")),
                    mute_audio=bool(body.get("mute_audio", False)),
                    clipboard_mode=str(body.get("clipboard_mode", "paste_only")),
                    capture_preview=bool(body.get("capture_preview", True)),
                    disable_idle_sleep=bool(body.get("disable_idle_sleep", False)),
                    allow_extensions=bool(body.get("allow_extensions", False)),
                    extension_ids=list(body.get("extension_ids") or ()),
                    restore_session=bool(body.get("restore_session", True)),
                    set_google_default=bool(body.get("set_google_default", True)),
                    font_set_id=body.get("font_set_id"),
                )
                return 201, _serialize_profile_detail(prof, self.store)

            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[:3] == ["api", "v1", "profiles"]:
                pid = parts[3]
                if method == "GET":
                    if pid not in self.store.profiles:
                        return 404, format_error_response("not_found", f"未找到环境 {pid}")
                    return 200, _serialize_profile_detail(self.store.profiles[pid], self.store)
                if method == "PATCH":
                    if pid not in self.store.profiles:
                        return 404, format_error_response("not_found", f"未找到环境 {pid}")
                    updated = self.store.update_profile(pid, **body)
                    return 200, _serialize_profile_detail(updated, self.store)
                if method == "DELETE":
                    if pid not in self.store.profiles:
                        return 404, format_error_response("not_found", f"未找到环境 {pid}")
                    job = self.intents.submit(action=IntentAction.DELETE_PROFILE, target_ids=[pid])
                    return 202, _serialize_job(job)

            if len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"]:
                pid, action_seg = parts[3], parts[4]
                if pid not in self.store.profiles:
                    return 404, format_error_response("not_found", f"未找到环境 {pid}")
                if action_seg == "align-identity" and method == "POST":
                    prof = self.store.profiles[pid]
                    cc = None
                    if prof.proxy_id:
                        obs = self.store.proxies[prof.proxy_id].observation
                        if obs is not None:
                            cc = obs.country_code
                    loc, tz, cjk = align_identity_to_egress(cc, prof.locale, prof.timezone)
                    updated = self.store.update_profile(pid, locale=loc, timezone=tz, include_cjk_fonts=cjk)
                    return 200, {
                        "profile_id": updated.profile_id,
                        "locale": updated.locale,
                        "timezone": updated.timezone,
                        "include_cjk_fonts": updated.include_cjk_fonts,
                        "config_pending": updated.config_pending,
                    }
                if action_seg == "clone" and method == "POST":
                    mode = CloneMode(str(body["mode"]))
                    cloned = self.store.clone_profile(
                        pid,
                        mode=mode,
                        new_name=str(body["name"]),
                        snapshot_store=self.snapshots,
                    )
                    return 201, {
                        "profile_id": cloned.profile_id,
                        "mode": mode.value,
                        "fingerprint_seed": cloned.fingerprint_seed,
                        "lineage_root_id": cloned.lineage_root_id,
                    }
                if action_seg == "reset" and method == "POST":
                    updated, safety_id = self.store.reset_profile(pid, snapshot_store=self.snapshots)
                    return 200, {
                        "profile_id": updated.profile_id,
                        "fingerprint_seed": updated.fingerprint_seed,
                        "safety_snapshot_id": safety_id,
                    }
                if action_seg == "preview" and method == "GET":
                    preview = await self.coordinator.capture_preview(pid)
                    return 200, {
                        "profile_id": pid,
                        "available": preview is not None,
                        "content_type": "image/png" if preview else None,
                        "bytes_length": len(preview) if preview else 0,
                    }

            # --- Groups ---
            if path == "/api/v1/groups" and method == "GET":
                return 200, {"items": [asdict(g) for g in self.store.list_groups()]}
            if path == "/api/v1/groups" and method == "POST":
                grp = self.store.create_group(name=str(body["name"]), color=str(body.get("color", "blue")))
                return 201, asdict(grp)
            if path == "/api/v1/groups/reorder" and method == "POST":
                ordered = self.store.reorder_groups([str(x) for x in body.get("group_ids", [])])
                return 200, {"items": [asdict(g) for g in ordered]}
            if len(parts) == 4 and parts[:3] == ["api", "v1", "groups"]:
                gid = parts[3]
                if gid not in self.store.groups:
                    return 404, format_error_response("not_found", f"未找到分组 {gid}")
                if method == "PATCH":
                    updated_g = self.store.update_group(
                        gid,
                        name=body.get("name"),
                        color=body.get("color"),
                        sort_order=body.get("sort_order"),
                    )
                    return 200, asdict(updated_g)
                if method == "DELETE":
                    self.store.delete_group(gid)
                    return 200, {"deleted": gid}

            # --- Proxies ---
            if path == "/api/v1/proxies" and method == "GET":
                items = [_serialize_proxy(p, self.store) for p in self.store.proxies.values()]
                country_filter = query.get("country_code")
                scheme_filter = query.get("scheme")
                if country_filter:
                    cc_u = str(country_filter).upper()
                    items = [i for i in items if (i["observation"] or {}).get("country_code") == cc_u]
                if scheme_filter:
                    sc_l = str(scheme_filter).lower()
                    items = [i for i in items if i["scheme"] == sc_l]
                return 200, {"total": len(items), "items": items}
            if path == "/api/v1/proxies" and method == "POST":
                ep = parse_proxy_url(str(body.get("proxy_url", "")))
                rec = self.store.upsert_proxy(
                    name=body.get("name"),
                    scheme=ep.scheme,
                    host=ep.host,
                    port=ep.port,
                    username=ep.username,
                    password=ep.password,
                    notes=str(body.get("notes") or ""),
                )
                return 201, _serialize_proxy(rec, self.store)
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
                if prx_id not in self.store.proxies:
                    return 404, format_error_response("not_found", f"未找到代理 {prx_id}")
                if method == "PATCH":
                    existing = self.store.proxies[prx_id]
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
                    updated_p = self.store.upsert_proxy(
                        proxy_id=prx_id,
                        name=body.get("name", existing.name),
                        scheme=scheme,
                        host=host,
                        port=port,
                        username=username,
                        password=password,
                        notes=str(body.get("notes", existing.notes)),
                    )
                    return 200, _serialize_proxy(updated_p, self.store)
                if method == "DELETE":
                    used = self.store.proxy_used_by(prx_id)
                    if used:
                        return 409, format_error_response(
                            "proxy_in_use",
                            f"代理正被 {len(used)} 个环境使用，无法删除",
                            retryable=False,
                            details={"used_by_count": len(used), "profiles": [{"profile_id": p, "scope": s} for p, s in used]},
                        )
                    self.store.delete_proxy(prx_id)
                    return 200, {"deleted": prx_id}
            if len(parts) == 5 and parts[:3] == ["api", "v1", "proxies"] and parts[4] == "used-by" and method == "GET":
                prx_id = parts[3]
                if prx_id not in self.store.proxies:
                    return 404, format_error_response("not_found", f"未找到代理 {prx_id}")
                used = self.store.proxy_used_by(prx_id)
                return 200, {
                    "proxy_id": prx_id,
                    "used_by_count": len(used),
                    "items": [
                        {
                            "profile_id": pid,
                            "name": self.store.profiles[pid].name,
                            "scope": scope,
                        }
                        for pid, scope in used
                        if pid in self.store.profiles
                    ],
                }

            # --- Intents ---
            if path == "/api/v1/intents" and method == "GET":
                return 200, {"items": [_serialize_job(j) for j in self.intents._jobs.values()]}
            if path == "/api/v1/intents" and method == "POST":
                act = IntentAction(str(body["action"]))
                job = self.intents.submit(
                    action=act,
                    target_ids=[str(x) for x in body.get("target_ids", [])],
                    idempotency_key=body.get("idempotency_key"),
                    params=dict(body.get("params") or {}),
                )
                return 202, _serialize_job(job)
            if len(parts) == 4 and parts[:3] == ["api", "v1", "intents"] and method == "GET":
                jid = parts[3]
                if jid not in self.intents._jobs:
                    return 404, format_error_response("not_found", f"未找到作业 {jid}")
                return 200, _serialize_job(self.intents.get_job(jid))

            # --- Settings, Resources, Font Sets & Restore Points ---
            if path == "/api/v1/settings" and method == "GET":
                return 200, asdict(self.store.settings)
            if path == "/api/v1/settings" and method == "PATCH":
                allowed = {k: v for k, v in body.items() if k in {"theme", "locale", "idle_sleep_enabled", "idle_sleep_minutes"}}
                updated_s = self.store.update_settings(**allowed)
                return 200, asdict(updated_s)
            if path == "/api/v1/system/resources" and method == "GET":
                return 200, self.system_resources_snapshot()
            if path == "/api/v1/font-sets" and method == "GET":
                return 200, {"items": [asdict(a) for a in self.vault.list_sealed_assets("font_set")]}
            if path == "/api/v1/font-sets/import" and method == "POST":
                src_dir = Path(str(body["source_dir"]))
                platform = str(body["platform"])
                if platform not in {"windows", "macos"}:
                    raise ValueError(f"unsupported platform: {platform!r}")
                sealed = self.vault.import_and_seal_directory(asset_kind="font_set", source_dir=src_dir, platform=platform)
                return 201, asdict(sealed)
            if path == "/api/v1/restore-points" and method == "GET":
                return 200, {"items": [asdict(rp) for rp in self.snapshots.list_restore_points()]}
            if path == "/api/v1/restore-points" and method == "POST":
                rp = self.snapshots.create_restore_point(
                    state_checkpoint_bytes=self.store.export_checkpoint_bytes(),
                    checkpoint_seq=self.store.seq,
                    profile_count=len(self.store.profiles),
                )
                return 201, asdict(rp)
            if path.startswith("/api/v1/restore-points/") and path.endswith("/restore") and method == "POST":
                snap_id = path.split("/")[4]
                ckpt_bytes, manifest = self.snapshots.restore_from_point(snap_id)
                self.store.load_checkpoint_bytes(ckpt_bytes)
                return 200, {"restored": manifest.snapshot_id, "seq": self.store.seq}

            # --- Automation Tokens ---
            if path == "/api/v1/automation/tokens" and method == "GET":
                return 200, {
                    "items": [
                        {
                            "token_id": t.token_id,
                            "name": t.name,
                            "token_prefix_hint": t.token_prefix_hint,
                            "created_at": t.created_at,
                        }
                        for t in self.automation.list_tokens()
                    ]
                }
            if path == "/api/v1/automation/tokens" and method == "POST":
                plain, rec = self.automation.issue_token(name=str(body.get("name") or "default"))
                return 201, {
                    "token_id": rec.token_id,
                    "name": rec.name,
                    "token_prefix_hint": rec.token_prefix_hint,
                    "bearer_token": plain,
                    "created_at": rec.created_at,
                }
            if len(parts) == 5 and parts[:4] == ["api", "v1", "automation", "tokens"] and method == "DELETE":
                tid = parts[4]
                if tid not in self.store.automation_tokens:
                    return 404, format_error_response("not_found", f"未找到自动化令牌 {tid}")
                self.automation.revoke_token(tid)
                return 200, {"revoked": tid}

            return 404, format_error_response("not_found", f"未找到路由 {method} {path}", retryable=False)

        except InsufficientDiskHeadroomError as exc:
            return 507, format_error_response(
                "insufficient_disk_headroom",
                "宿主机剩余磁盘空间不足以安全执行该操作",
                retryable=False,
                details={"bytes_shortfall": exc.bytes_shortfall},
            )
        except (KeyError, ValueError, FileNotFoundError) as exc:
            return 422, format_error_response("validation_error", str(exc), retryable=False)
        except RuntimeError as exc:
            return 409, format_error_response("conflict", str(exc), retryable=False)
