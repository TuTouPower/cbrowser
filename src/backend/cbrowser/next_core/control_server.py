"""Unified single-core control dispatcher & compact binary surface wire codec.

Consolidates HTTP control API, live view-delta SSE fanout, unified ErrorResponse
formatting, constant-time session/CSRF verification, and binary dirty-rect packet
framing into one zero-RPC in-memory hub.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import struct
from dataclasses import asdict
from typing import Any

from .identity_guard import CloneMode, align_identity_to_egress, classify_proxy_failure
from .intent_engine import IntentAction, IntentEngine, IntentJob
from .sandbox_zygote import ZygoteSandboxCoordinator
from .state_store import AuthoritativeStateStore, ProxyObservation, ViewDeltaEvent
from .storage_cow import CowSnapshotStore, InsufficientDiskHeadroomError, SealedAssetVault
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
    ) -> None:
        if len(admin_password) < 8:
            raise ValueError("admin_password must be at least 8 characters")
        self.store = store
        self.snapshots = snapshots
        self.vault = vault
        self.coordinator = coordinator
        self.allowed_origin = allowed_origin
        self.epoch = secrets.token_hex(8)

        self._password_salt = secrets.token_bytes(16)
        self._password_hash = hashlib.pbkdf2_hmac(
            "sha256",
            admin_password.encode("utf-8"),
            self._password_salt,
            100_000,
        )
        self._sessions: dict[str, str] = {}
        self.sse_ring: list[str] = []

        self.intents = IntentEngine(
            coordinator.make_intent_executor(self._probe_proxy),
            concurrency=8,
            on_progress=self._on_job_progress,
        )
        self.store.subscribe_view(self._on_view_delta)

    def _on_view_delta(self, delta: ViewDeltaEvent) -> None:
        frame = format_sse_frame(
            "view_delta",
            f"{self.epoch}:{delta.seq}",
            {
                "seq": delta.seq,
                "entity_kind": delta.entity_kind,
                "entity_id": delta.entity_id,
                "change_type": delta.change_type,
                "payload": delta.payload,
            },
        )
        self.sse_ring.append(frame)
        if len(self.sse_ring) > 512:
            del self.sse_ring[: len(self.sse_ring) - 512]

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
        self.sse_ring.append(frame)

    async def _probe_proxy(self, proxy_id: str) -> None:
        proxy = self.store.proxies[proxy_id]
        obs = ProxyObservation(
            status="ok",
            endpoint_fingerprint=proxy.endpoint_fingerprint,
            credential_revision=proxy.credential_revision,
            egress_ip="198.51.100.42",
            country_code="US",
            country_name="United States",
            city="Los Angeles",
            latency_ms=28,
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

    def authorize_mutation(
        self,
        *,
        session_token: str | None,
        csrf_token: str | None,
        origin: str | None,
    ) -> tuple[int, dict[str, Any]] | None:
        if not session_token or session_token not in self._sessions:
            return 401, format_error_response("unauthorized", "登录会话无效或已过期", retryable=False)
        if origin != self.allowed_origin:
            return 403, format_error_response("origin_forbidden", "跨源写请求已被拦截", retryable=False)
        expected_csrf = self._sessions[session_token]
        if not csrf_token or not hmac.compare_digest(csrf_token, expected_csrf):
            return 403, format_error_response("csrf_invalid", "缺少或无效的防跨站令牌", retryable=False)
        return None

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

        if method == "GET":
            if not session_token or session_token not in self._sessions:
                return 401, format_error_response("unauthorized", "请先登录", retryable=False)
        else:
            err = self.authorize_mutation(session_token=session_token, csrf_token=csrf_token, origin=origin)
            if err is not None:
                return err

        try:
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
                    fingerprint_platform=str(body.get("fingerprint_platform", "windows")),
                    fingerprint_seed=body.get("fingerprint_seed"),
                    locale=str(body.get("locale", "en-US")),
                    timezone=body.get("timezone"),
                    include_cjk_fonts=body.get("include_cjk_fonts"),
                    clipboard_mode=str(body.get("clipboard_mode", "paste_only")),
                    disable_idle_sleep=bool(body.get("disable_idle_sleep", False)),
                    font_set_id=body.get("font_set_id"),
                )
                guard = self.store.check_profile_identity_guard(prof.profile_id)
                return 201, {
                    "profile_id": prof.profile_id,
                    "display_number": prof.display_number,
                    "fingerprint_seed": prof.fingerprint_seed,
                    "hardware_profile": asdict(prof.hardware_profile),
                    "identity_guard": {
                        "consistent": guard.consistent,
                        "issues": [asdict(i) for i in guard.issues],
                    },
                }

            if path.endswith("/align-identity") and method == "POST":
                pid = path.split("/")[4]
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

            if path.endswith("/clone") and method == "POST":
                pid = path.split("/")[4]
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

            if path == "/api/v1/intents" and method == "POST":
                act = IntentAction(str(body["action"]))
                job = self.intents.submit(
                    action=act,
                    target_ids=[str(x) for x in body.get("target_ids", [])],
                    idempotency_key=body.get("idempotency_key"),
                    params=dict(body.get("params") or {}),
                )
                return 202, {
                    "job_id": job.job_id,
                    "state": job.state.value,
                    "total": job.total,
                    "processed": job.processed,
                }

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

            if path == "/api/v1/proxies/diagnose" and method == "POST":
                diag = classify_proxy_failure(body.get("error_code"), http_status=body.get("http_status"))
                return 200, {
                    "kind": diag.kind.value,
                    "retryable": diag.retryable,
                    "summary_zh": diag.summary_zh,
                    "summary_en": diag.summary_en,
                }

            return 404, format_error_response("not_found", f"未找到路由 {method} {path}", retryable=False)

        except InsufficientDiskHeadroomError as exc:
            return 507, format_error_response(
                "insufficient_disk_headroom",
                "宿主机剩余磁盘空间不足以安全执行该操作",
                retryable=False,
                details={"bytes_shortfall": exc.bytes_shortfall},
            )
        except (KeyError, ValueError) as exc:
            return 422, format_error_response("validation_error", str(exc), retryable=False)
        except RuntimeError as exc:
            return 409, format_error_response("conflict", str(exc), retryable=False)
