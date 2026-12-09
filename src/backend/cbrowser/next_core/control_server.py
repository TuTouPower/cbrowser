"""Unified single-core control dispatcher & compact binary surface wire codec.

Consolidates HTTP control API, live view-delta SSE fanout, unified ErrorResponse
formatting, constant-time session/CSRF verification, real proxy probing, and
binary dirty-rect packet framing into one zero-RPC in-memory hub.
"""

from __future__ import annotations

import array
import asyncio
import hashlib
import hmac
import json
import logging
import os
import resource
import secrets
import struct
import sys
import uuid
import zlib
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .cdp_automation import (
    AutomationController,
    is_import_local_port,
    is_loopback_host_header,
)
from .chrome_import import (
    ChromeImportEngine,
    ChromeImportError,
    ImportJobRequest,
)
from .chrome_import_bundle import DEFAULT_IMPORT_TOKEN_TTL_SECONDS
from .migrated_profile_repair import repair_migrated_profiles
from .identity_guard import CloneMode, classify_proxy_failure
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
from .sandbox_zygote import UnsupportedPlatformError, ZygoteSandboxCoordinator
from .session_store import AdminSessionRecord, AdminSessionStore
from .state_store import (
    INSTANT_FIELDS,
    METADATA_FIELDS,
    RUNTIME_CONFIG_FIELDS,
    AuthoritativeStateStore,
    GroupRecord,
    ProfileRecord,
    ProxyObservation,
    ProxyRecord,
    ViewDeltaEvent,
)

_ALLOWED_PROFILE_WRITE_FIELDS = (
    METADATA_FIELDS | INSTANT_FIELDS | RUNTIME_CONFIG_FIELDS | frozenset({"clipboard_sync"})
)
from .storage_cow import (
    CowSnapshotStore,
    InsufficientDiskHeadroomError,
    SealedAssetRecord,
    SealedAssetVault,
    utc_now_iso,
)
from .surface_stream import StreamMode, SurfaceFramePacket

SURFACE_MAGIC = b"CBSF"
AUDIO_MAGIC = b"CBAU"
_HEADER_STRUCT = struct.Struct("!4sIBhhH")
_TILE_STRUCT = struct.Struct("!HHHHI")
_AUDIO_HEADER_STRUCT = struct.Struct("!4sIHBBI")
_MODE_TO_BYTE = {
    StreamMode.STATIC_ZERO_FRAME: 0,
    StreamMode.LOSSLESS_DIRTY_TILES: 1,
    StreamMode.REGIONAL_MOTION: 2,
}
_BYTE_TO_MODE = {v: k for k, v in _MODE_TO_BYTE.items()}


logger = logging.getLogger("cbrowser.next_core.control_server")

@dataclass(frozen=True)
class AudioFramePacket:
    seq: int
    sample_rate: int
    channels: int
    is_audible: bool
    pcm_s16le: bytes
    compressed_bytes: int


def encode_audio_packet(
    *,
    seq: int,
    pcm_s16le: bytes,
    sample_rate: int = 24000,
    channels: int = 1,
    audible_peak_threshold: int = 96,
) -> tuple[bytes, bool]:
    """Pack a 16-bit little-endian PCM chunk into a binary `CBAU` packet with audible energy flag."""
    even_len = len(pcm_s16le) & ~1
    is_audible = False
    if even_len >= 2:
        samples = array.array("h")
        samples.frombytes(pcm_s16le[:even_len])
        if sys.byteorder != "little":
            samples.byteswap()
        peak = max((abs(s) for s in samples), default=0)
        is_audible = peak >= audible_peak_threshold
    compressed = zlib.compress(pcm_s16le, level=1)
    flags = 1 if is_audible else 0
    header = _AUDIO_HEADER_STRUCT.pack(
        AUDIO_MAGIC,
        seq & 0xFFFFFFFF,
        sample_rate,
        channels,
        flags,
        len(compressed),
    )
    return header + compressed, is_audible


def decode_audio_packet(buf: bytes) -> AudioFramePacket:
    """Unpack a binary `CBAU` buffer back into an `AudioFramePacket`."""
    if len(buf) < _AUDIO_HEADER_STRUCT.size:
        raise ValueError("truncated audio packet header")
    magic, seq, sample_rate, channels, flags, length = _AUDIO_HEADER_STRUCT.unpack_from(buf, 0)
    if magic != AUDIO_MAGIC:
        raise ValueError(f"invalid audio packet magic: {magic!r}")
    end = _AUDIO_HEADER_STRUCT.size + length
    if end > len(buf):
        raise ValueError("truncated audio packet payload")
    pcm = zlib.decompress(buf[_AUDIO_HEADER_STRUCT.size : end])
    return AudioFramePacket(
        seq=seq,
        sample_rate=sample_rate,
        channels=channels,
        is_audible=bool(flags & 1),
        pcm_s16le=pcm,
        compressed_bytes=length,
    )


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


def _normalize_observed_state(state: str) -> str:
    if state == "sleeping":
        return "stopped"
    if state in {"stopped", "starting", "running", "stopping", "error"}:
        return state
    return "stopped"


def _normalize_desired_state(state: str) -> str:
    return "running" if state == "running" else "stopped"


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
        d = classify_proxy_failure(obs.error_code if obs.status == "failed" else None, http_status=200 if obs.status == "ok" else None)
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
    *,
    runnable_platforms: tuple[str, ...] | list[str] = ("windows", "macos"),
) -> dict[str, Any]:
    grp = store.groups.get(prof.group_id) if prof.group_id else None
    prx = store.proxies.get(prof.proxy_id) if prof.proxy_id else None
    eff_tz, tz_src = store.resolve_profile_effective_timezone(prof.profile_id)
    rt_proj = _serialize_runtime_projection(prof)
    unrunnable_on_host = prof.fingerprint_platform not in runnable_platforms
    unrunnable_reason = (
        f"Platform '{prof.fingerprint_platform}' is not runnable on this host"
        if unrunnable_on_host
        else None
    )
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
        "unrunnable_on_host": unrunnable_on_host,
        "unrunnable_reason": unrunnable_reason,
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


def _default_allowed_origin() -> str:
    from ..network_config import DEFAULT_HTTPS_PORT

    return f"http://127.0.0.1:{DEFAULT_HTTPS_PORT},http://localhost:{DEFAULT_HTTPS_PORT}"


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
        allowed_origin: str | None = None,
        geoip_db_path: Path | None = None,
        transport_fetch: TransportFetcher | None = None,
        geo_resolve: GeoResolver | None = None,
        automation: AutomationController | None = None,
        import_engine: ChromeImportEngine | None = None,
        container_mode: bool | None = None,
        session_store_path: Path | None = None,
        session_ttl_seconds: int | str | None = None,
        session_clock: Callable[[], float] | None = None,
        import_port: int | None = None,
    ) -> None:
        if len(admin_password) < 8:
            raise ValueError("admin_password must be at least 8 characters")
        self.store = store
        self.snapshots = snapshots
        self.vault = vault
        self.coordinator = coordinator
        self.container_mode = (
            bool(coordinator.container_mode) if container_mode is None else bool(container_mode)
        )
        self.import_port = import_port
        resolved_origin = allowed_origin if allowed_origin is not None else _default_allowed_origin()
        parsed_origins = [o.strip() for o in resolved_origin.split(",") if o.strip()]
        self.allowed_origin = parsed_origins[0] if parsed_origins else ""
        self.allowed_origins: frozenset[str] = frozenset(parsed_origins)
        self.epoch = secrets.token_hex(8)
        self._transport_fetch: TransportFetcher = transport_fetch or httpx_proxy_transport_fetch
        self._geo_resolve: GeoResolver = geo_resolve or make_geoip2_resolver(geoip_db_path)
        self.automation = automation or AutomationController(
            coordinator,
            store=store,
            allowed_origins=self.allowed_origins,
        )
        self.import_engine = import_engine or ChromeImportEngine(
            store,
            snapshots,
            coordinator,
            vault=vault,
            container_mode=self.container_mode,
            workspace_root=snapshots.root / "import_jobs",
        )

        self._password_salt = secrets.token_bytes(16)
        self._password_hash = hashlib.pbkdf2_hmac(
            "sha256",
            admin_password.encode("utf-8"),
            self._password_salt,
            100_000,
        )
        resolved_session_path = (
            session_store_path
            if session_store_path is not None
            else (store.storage_dir.parent / "auth" / "admin_sessions.json")
        )
        self.session_store = AdminSessionStore(
            resolved_session_path,
            ttl_seconds=session_ttl_seconds,
            clock=session_clock,
        )
        self.session_ttl_seconds = self.session_store.ttl_seconds
        self._deletions: dict[str, dict[str, Any]] = {}
        self._deletion_batches: dict[str, list[str]] = {}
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
        # Emit OpenAPI v1 SSE frames consumed by the restored original frontend
        if delta.entity_kind == "profile" and delta.entity_id in self.store.profiles:
            prof = self.store.profiles[delta.entity_id]
            rt_evt = _serialize_profile_runtime(prof)
            self._emit_sse(format_sse_frame("runtime_state", f"{self.epoch}:rt:{delta.seq}", rt_evt))
        elif delta.entity_kind == "group":
            self._emit_sse(
                format_sse_frame(
                    "groups_changed",
                    f"{self.epoch}:grp:{delta.seq}",
                    {"event": "groups_changed", "entity_id": delta.entity_id},
                )
            )
        elif delta.entity_kind == "proxy":
            self._emit_sse(
                format_sse_frame(
                    "proxies_changed",
                    f"{self.epoch}:prx:{delta.seq}",
                    {"event": "proxies_changed", "entity_id": delta.entity_id},
                )
            )
        elif delta.entity_kind == "import_binding":
            self._emit_sse(
                format_sse_frame(
                    "import_bindings_changed",
                    f"{self.epoch}:imp:{delta.seq}",
                    {
                        "event": "import_bindings_changed",
                        "profile_id": delta.entity_id,
                        "change_type": delta.change_type,
                    },
                )
            )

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
        self._emit_sse(
            format_sse_frame(
                "probe_job_progress",
                f"{self.epoch}:pjob:{job.job_id}:{job.processed}",
                _serialize_probe_job(job),
            )
        )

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
        ).for_runtime(container_mode=self.container_mode)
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
        raw_handle, rec = self.session_store.create_session()
        return 200, {"session_token": raw_handle, "csrf_token": rec.csrf_token}

    def verify_session(self, session_token: str | None) -> AdminSessionRecord | None:
        return self.session_store.verify_session(session_token)

    def authorize_read(
        self,
        session_token: str | None,
        *,
        message: str = "请先登录",
    ) -> tuple[int, dict[str, Any]] | None:
        if self.verify_session(session_token) is None:
            return 401, format_error_response("unauthorized", message, retryable=False)
        return None

    def logout(self, session_token: str | None) -> tuple[int, dict[str, Any]]:
        self.session_store.revoke_session(session_token)
        return 200, {"authenticated": False}

    def authorize_mutation(
        self,
        *,
        session_token: str | None,
        csrf_token: str | None,
        origin: str | None,
    ) -> tuple[int, dict[str, Any]] | None:
        rec = self.verify_session(session_token)
        if rec is None:
            return 401, format_error_response("unauthorized", "登录会话无效或已过期", retryable=False)
        if not origin or origin not in self.allowed_origins:
            return 403, format_error_response("origin_forbidden", "跨源写请求已被拦截", retryable=False)
        if not csrf_token or not hmac.compare_digest(csrf_token, rec.csrf_token):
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

    def runtime_capabilities(self) -> dict[str, Any]:
        backend = self.coordinator.backend
        desktop_mode = bool(getattr(self.coordinator, "desktop_mode", False))
        supported_platforms = getattr(self.coordinator, "supported_platforms", None)
        runnable_platforms = (
            list(supported_platforms) if supported_platforms is not None else ["windows", "macos"]
        )
        remote_display_supported = bool(self.coordinator.remote_display_supported)
        window_activation_supported = (
            bool(getattr(backend, "window_activation_supported", desktop_mode))
            if backend is not None
            else desktop_mode
        )
        ip_protection_level = (
            str(getattr(backend, "ip_protection_level", "browser_args_only" if desktop_mode else "container_netns"))
            if backend is not None
            else ("browser_args_only" if desktop_mode else "container_netns")
        )
        runtime_mode = "desktop" if desktop_mode else "container"
        return {
            "runtime_mode": runtime_mode,
            "container_mode": bool(self.container_mode),
            "remote_display_supported": remote_display_supported,
            "window_activation_supported": window_activation_supported,
            "runnable_platforms": runnable_platforms,
            "ip_protection_level": ip_protection_level,
            "import_port": self.import_port,
        }

    def _serialize_profile(self, prof: ProfileRecord) -> dict[str, Any]:
        caps = self.runtime_capabilities()
        return _serialize_profile_detail(
            prof,
            self.store,
            runnable_platforms=caps["runnable_platforms"],
        )

    def _default_font_set_map(self) -> dict[str, str | None]:
        defaults: dict[str, str | None] = {"windows": None, "macos": None}
        for asset in self.vault.list_sealed_assets("font_set"):
            plat = (asset.platform or "").lower()
            if plat in defaults and defaults[plat] is None:
                defaults[plat] = asset.asset_id
        return defaults

    def _normalize_profile_patch(self, pid: str, raw: dict[str, Any]) -> dict[str, Any]:
        unknown = set(raw.keys()) - _ALLOWED_PROFILE_WRITE_FIELDS
        if unknown:
            raise ValueError(f"unsupported profile fields: {sorted(unknown)}")
        changes: dict[str, Any] = {}
        prof = self.store.profiles[pid]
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
                    changes["font_set_id"] = self._default_font_set_map().get(plat) or f"default_{plat}"
                else:
                    changes["font_set_id"] = str(v)
            else:
                changes[k] = v
        return changes

    def _filter_serialized_proxies(
        self,
        items: list[dict[str, Any]],
        filters: dict[str, Any],
    ) -> list[dict[str, Any]]:
        search = str(filters.get("search") or "").strip().lower()
        country_filter = filters.get("country_code")
        city_filter = filters.get("city")
        scheme_filter = filters.get("scheme")
        status_filter = filters.get("status")
        out = items
        if country_filter and str(country_filter).lower() != "all":
            cc_u = str(country_filter).upper()
            out = [i for i in out if (i["country_code"] or "").upper() == cc_u]
        if city_filter and str(city_filter).lower() != "all":
            ct_l = str(city_filter).lower()
            out = [i for i in out if (i["city"] or "").lower() == ct_l]
        if scheme_filter and str(scheme_filter).lower() != "all":
            sc_l = str(scheme_filter).lower()
            out = [i for i in out if i["scheme"] == sc_l]
        if status_filter and str(status_filter).lower() != "all":
            st_l = str(status_filter).lower()
            out = [i for i in out if (i["observation_status"] or "unknown").lower() == st_l]
        if search:
            out = [
                i
                for i in out
                if search
                in f"{i['name']} {i['host']} {i['port']} {i['notes'] or ''} {i['city'] or ''} {i['country_name'] or ''} {i['region_label'] or ''}".lower()
            ]
        return out

    def _filter_and_sort_profiles(self, query: dict[str, Any]) -> tuple[int, int, int, list[ProfileRecord]]:
        search = str(query.get("search") or query.get("q") or "").strip().lower()
        status = query.get("status") or query.get("state")
        group_id = query.get("group_id")
        platform = query.get("platform")
        proxy_id = query.get("proxy_id")
        sort_by = str(query.get("sort") or "default")
        page = max(1, int(query.get("page", 1)))
        page_size = max(1, min(200, int(query.get("page_size", 50))))

        matched: list[ProfileRecord] = []
        for prof in self.store.profiles.values():
            obs = _normalize_observed_state(prof.runtime.observed_state)
            if status and status != "all":
                if status == "running_exact":
                    if obs != "running":
                        continue
                elif status == "running" and obs not in {"running", "starting"}:
                    continue
                elif status == "stopped" and obs not in {"stopped", "stopping"}:
                    continue
                elif status not in {"running", "stopped"} and obs != status:
                    continue
            if group_id == "ungrouped":
                if prof.group_id is not None:
                    continue
            elif group_id and prof.group_id != group_id:
                continue
            if platform and prof.fingerprint_platform != platform:
                continue
            if proxy_id == "direct":
                if prof.proxy_id is not None:
                    continue
            elif proxy_id and prof.proxy_id != proxy_id:
                continue
            if search:
                prx_name = (
                    self.store.proxies[prof.proxy_id].name
                    if prof.proxy_id and prof.proxy_id in self.store.proxies
                    else ""
                )
                hay = f"{prof.name} {prof.notes} {prx_name} #{prof.display_number}".lower()
                if search not in hay:
                    continue
            matched.append(prof)

        if sort_by == "name":
            matched.sort(key=lambda p: (p.name.lower(), p.display_number))
        elif sort_by == "name_desc":
            matched.sort(key=lambda p: p.display_number)
            matched.sort(key=lambda p: p.name.lower(), reverse=True)
        elif sort_by == "status":
            env_status_rank = {
                "running": 0,
                "starting": 1,
                "stopping": 2,
                "error": 3,
                "stopped": 4,
            }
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
                key=lambda p: max(
                    p.runtime.last_started_at or "",
                    p.runtime.last_stopped_at or "",
                ),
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

        total = len(matched)
        start = (page - 1) * page_size
        return total, page, page_size, matched[start : start + page_size]

    async def _execute_profile_deletion(self, op_id: str) -> dict[str, Any]:
        op = self._deletions[op_id]
        pid = op["profile_id"]
        op["stage"] = "stopping"
        op["updated_at"] = utc_now_iso()
        try:
            if self.import_engine.is_fenced(pid):
                op["stage"] = "postponed"
                op["error"] = "import_in_progress"
                op["updated_at"] = utc_now_iso()
                return op
            if pid in self.coordinator.active_sandboxes:
                try:
                    await self.coordinator.stop_profile(pid, for_idle_sleep=False)
                except RuntimeError as exc:
                    if "profile_import_locked" in str(exc):
                        op["stage"] = "postponed"
                        op["error"] = "import_in_progress"
                        op["updated_at"] = utc_now_iso()
                        return op
                    raise
            op["stage"] = "cleaning"
            op["updated_at"] = utc_now_iso()
            async with self.coordinator.profile_lifecycle_lock(pid):
                # Re-check under the same lock the import fence uses; a fence may
                # have been registered after the request was accepted (f0016).
                if self.import_engine.is_fenced(pid):
                    op["stage"] = "postponed"
                    op["error"] = "import_in_progress"
                    op["updated_at"] = utc_now_iso()
                    return op
                if pid in self.store.profiles:
                    self.store.remove_profile_record(pid)
                self.snapshots.purge_profile_state(pid)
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

    def _import_admin_guard(
        self,
        *,
        session_token: str | None,
        csrf_token: str | None,
        origin: str | None,
        mutate: bool,
    ) -> tuple[int, Any] | None:
        """Admin-origin import control plane (token mint, job/binding views).

        These routes live on the main admin API (same origin as the web UI), so
        admin session + CSRF/Origin is the whole gate; no import-port or Host
        requirement applies (f0020).
        """
        if mutate:
            return self.authorize_mutation(
                session_token=session_token, csrf_token=csrf_token, origin=origin
            )
        return self.authorize_read(session_token)

    def _import_submit_guard(
        self,
        *,
        session_token: str | None,
        csrf_token: str | None,
        origin: str | None,
        import_token: str | None,
        host_header: str | None,
        local_port: int | None,
        allow_token: bool,
    ) -> tuple[tuple[int, Any] | None, bool]:
        """Bundle submission gate: dedicated import port + loopback Host.

        Reachability is enforced by the loopback-only published port and the
        mandatory loopback ``Host``; peer IP is deliberately not consulted
        because Docker bridge peers are the gateway even for host-loopback
        clients (f0021).
        """
        if not is_import_local_port((None, local_port), self.import_port):
            return (
                403,
                format_error_response(
                    "import_listener_required", "导入接口仅接受专用导入端口", retryable=False
                ),
            ), False
        # A missing Host is not a pass: HTTP/1.0 clients could otherwise bypass
        # the loopback gate entirely (f0015).
        if host_header is None or not is_loopback_host_header(host_header):
            return (
                403,
                format_error_response(
                    "import_loopback_required", "导入接口仅接受回环 Host", retryable=False
                ),
            ), False
        if allow_token:
            if import_token:
                if not self.import_engine.tokens.is_valid(import_token):
                    return (
                        403,
                        format_error_response(
                            "import_token_invalid", "一次性导入令牌无效或已过期", retryable=False
                        ),
                    ), False
                return None, True
            admin_err = self.authorize_mutation(
                session_token=session_token, csrf_token=csrf_token, origin=origin
            )
            return admin_err, False
        admin_err = self.authorize_mutation(
            session_token=session_token, csrf_token=csrf_token, origin=origin
        )
        return admin_err, False

    async def _import_token_route(
        self,
        method: str,
        body: dict[str, Any],
        *,
        session_token: str | None,
        csrf_token: str | None,
        origin: str | None,
    ) -> tuple[int, Any]:
        err = self._import_admin_guard(
            session_token=session_token,
            csrf_token=csrf_token,
            origin=origin,
            mutate=True,
        )
        if err is not None:
            return err
        raw_ttl = body.get("ttl_seconds")
        try:
            ttl_seconds = int(raw_ttl) if raw_ttl is not None else DEFAULT_IMPORT_TOKEN_TTL_SECONDS
        except (TypeError, ValueError):
            return 400, format_error_response(
                "invalid_request", "ttl_seconds 必须为整数", retryable=False
            )
        if ttl_seconds <= 0:
            return 400, format_error_response(
                "invalid_request", "ttl_seconds 必须为正整数", retryable=False
            )
        plaintext, expires_at = self.import_engine.issue_import_token(ttl_seconds=ttl_seconds)
        return 201, {"token": plaintext, "expires_at": expires_at, "scope": "import"}

    async def _import_job_routes(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
        *,
        session_token: str | None,
        csrf_token: str | None,
        origin: str | None,
        import_token: str | None,
        host_header: str | None,
        local_port: int | None,
        bundle_path: Path | None,
    ) -> tuple[int, Any]:
        parts = path.strip("/").split("/")
        is_submit = method == "POST" and len(parts) == 3
        if is_submit:
            err, used_token = self._import_submit_guard(
                session_token=session_token,
                csrf_token=csrf_token,
                origin=origin,
                import_token=import_token,
                host_header=host_header,
                local_port=local_port,
                allow_token=True,
            )
            if err is not None:
                return err
            if used_token and not self.import_engine.tokens.consume(import_token):
                return 403, format_error_response(
                    "import_token_invalid", "一次性导入令牌无效或已过期", retryable=False
                )
            if bundle_path is None:
                return 400, format_error_response(
                    "invalid_request", "缺少导入包请求体", retryable=False
                )
            try:
                request = ImportJobRequest.from_body(body)
                job = await self.import_engine.create_job(request, bundle_path)
            except ChromeImportError as exc:
                code = 409 if exc.reason in {
                    "target_not_stopped",
                    "binding_conflict",
                    "idempotency_key_conflict",
                    "import_in_progress",
                } else 422
                return code, format_error_response(exc.reason, str(exc), retryable=False)
            return 201, job.to_dict()

        err = self._import_admin_guard(
            session_token=session_token,
            csrf_token=csrf_token,
            origin=origin,
            mutate=method == "POST",
        )
        if err is not None:
            return err
        if method == "GET" and len(parts) == 4:
            job = self.import_engine.get_job(parts[3])
            if job is None:
                return 404, format_error_response("not_found", "未找到导入作业", retryable=False)
            return 200, job.to_dict()
        if method == "GET" and len(parts) == 3:
            jobs = list(self.import_engine._jobs.values())
            return 200, {"items": [j.to_dict() for j in jobs[-100:]]}
        if method == "POST" and len(parts) == 5 and parts[4] == "cancel":
            cancelled = self.import_engine.cancel(parts[3])
            if not cancelled:
                return 409, format_error_response(
                    "job_not_cancellable", "作业不存在或已结束", retryable=False
                )
            return 200, {"job_id": parts[3], "cancelled": True}
        return 404, format_error_response(
            "not_found", f"未找到路由 {method} {path}", retryable=False
        )

    async def _import_binding_routes(
        self,
        method: str,
        path: str,
        *,
        session_token: str | None,
        csrf_token: str | None,
        origin: str | None,
    ) -> tuple[int, Any]:
        parts = path.strip("/").split("/")
        err = self._import_admin_guard(
            session_token=session_token,
            csrf_token=csrf_token,
            origin=origin,
            mutate=method == "DELETE",
        )
        if err is not None:
            return err
        if len(parts) == 3 and method == "GET":
            return 200, {
                "items": [_serialize_import_binding(b) for b in self.store.list_import_bindings()]
            }
        if len(parts) == 5 and method == "GET":
            binding = self.store.get_import_binding(parts[3])
            if binding is None:
                return 404, format_error_response(
                    "not_found", "该环境没有导入来源绑定", retryable=False
                )
            return 200, _serialize_import_binding(binding)
        if len(parts) == 5 and method == "DELETE":
            if self.store.get_import_binding(parts[3]) is None:
                return 404, format_error_response(
                    "not_found", "该环境没有导入来源绑定", retryable=False
                )
            self.store.delete_import_binding(parts[3])
            return 200, {"profile_id": parts[3], "unbound": True}
        return 404, format_error_response(
            "not_found", f"未找到路由 {method} {path}", retryable=False
        )

    async def _handle_import_routes(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any],
        query: dict[str, Any],
        session_token: str | None,
        csrf_token: str | None,
        origin: str | None,
        import_token: str | None,
        host_header: str | None,
        local_port: int | None,
        bundle_path: Path | None,
    ) -> tuple[int, Any] | None:
        if path == "/api/v1/import-tokens":
            if method != "POST":
                return 405, format_error_response(
                    "method_not_allowed", "导入令牌仅支持 POST", retryable=False
                )
            return await self._import_token_route(
                method,
                body,
                session_token=session_token,
                csrf_token=csrf_token,
                origin=origin,
            )
        parts = path.strip("/").split("/")
        if parts[:3] == ["api", "v1", "import-jobs"]:
            return await self._import_job_routes(
                method,
                path,
                body,
                session_token=session_token,
                csrf_token=csrf_token,
                origin=origin,
                import_token=import_token,
                host_header=host_header,
                local_port=local_port,
                bundle_path=bundle_path,
            )
        if (len(parts) == 3 and parts == ["api", "v1", "import-bindings"]) or (
            len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"] and parts[4] == "import-binding"
        ):
            return await self._import_binding_routes(
                method,
                path,
                session_token=session_token,
                csrf_token=csrf_token,
                origin=origin,
            )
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
        import_bundle_path: Path | None = None,
        import_token: str | None = None,
        host_header: str | None = None,
        local_port: int | None = None,
    ) -> tuple[int, Any]:
        query = query or {}
        body = body or {}

        import_result = await self._handle_import_routes(
            method,
            path,
            body=body,
            query=query,
            session_token=session_token,
            csrf_token=csrf_token,
            origin=origin,
            import_token=import_token,
            host_header=host_header,
            local_port=local_port,
            bundle_path=import_bundle_path,
        )
        if import_result is not None:
            return import_result

        if path == "/api/v1/health" and method == "GET":
            return 200, {
                "status": "ok",
                "seq": self.store.seq,
                "active_sandboxes": len(self.coordinator.active_sandboxes),
                "managed_bridges": self.coordinator.active_bridge_count(),
            }

        if path == "/api/v1/auth/login" and method == "POST":
            return self.login(str(body.get("password", "")))

        if path in {"/api/v1/auth/me", "/api/v1/auth/session"} and method == "GET":
            rec = self.verify_session(session_token)
            if rec is None:
                return 401, format_error_response("unauthorized", "请先登录", retryable=False)
            return 200, {"authenticated": True, "csrf_token": rec.csrf_token}

        if method == "GET":
            read_err = self.authorize_read(session_token)
            if read_err is not None:
                return read_err
        else:
            err = self.authorize_mutation(session_token=session_token, csrf_token=csrf_token, origin=origin)
            if err is not None:
                return err

        if path == "/api/v1/auth/logout" and method == "POST":
            return self.logout(session_token)

        try:
            # --- Profiles ---
            if path == "/api/v1/profiles" and method == "GET":
                ordered = sorted(self.store.profiles.values(), key=lambda p: (p.sort_order, p.display_number))
                return 200, [self._serialize_profile(p) for p in ordered]

            if path == "/api/v1/profiles/collection" and method == "GET":
                total, page, page_size, page_items = self._filter_and_sort_profiles(query)
                return 200, {
                    "total": total,
                    "page": page,
                    "page_size": page_size,
                    "seq": self.store.seq,
                    "items": [self._serialize_profile(p) for p in page_items],
                }

            if path == "/api/v1/profiles/candidates" and method == "GET":
                q = str(query.get("search") or "").strip().lower()
                limit = max(1, min(100, int(query.get("limit", 20))))
                rows = [
                    {"id": p.profile_id, "name": p.name}
                    for p in sorted(self.store.profiles.values(), key=lambda x: (x.sort_order, x.display_number))
                    if not q or q in p.name.lower()
                ][:limit]
                return 200, rows

            if path == "/api/v1/profiles/runtime-alerts" and method == "GET":
                entries = [
                    {"profile_id": p.profile_id, "last_coordinator_error": p.runtime.last_error}
                    for p in self.store.profiles.values()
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
                font_id = body.get("font_set_id") or self._default_font_set_map().get(plat)
                prof = self.store.create_profile(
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
                return 201, self._serialize_profile(prof)

            # --- Profile Deletions (t078 batch API) ---
            if path == "/api/v1/profile-deletions" and method == "POST":
                pids = [str(x) for x in body.get("profile_ids", [])]
                fenced = [pid for pid in pids if self.import_engine.is_fenced(pid)]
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
                    prof = self.store.profiles.get(pid)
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
                    self._deletions[op_id] = op
                    op_ids.append(op_id)
                    ops.append(await self._execute_profile_deletion(op_id))
                self._deletion_batches[batch_id] = op_ids
                return 202, {"batch_id": batch_id, "operations": ops}

            parts = path.strip("/").split("/")
            if len(parts) == 5 and parts[:4] == ["api", "v1", "profile-deletions", "batches"] and method == "GET":
                bid = parts[4]
                if bid not in self._deletion_batches:
                    return 404, format_error_response("not_found", f"未找到删除批次 {bid}")
                return 200, {
                    "batch_id": bid,
                    "operations": [self._deletions[oid] for oid in self._deletion_batches[bid]],
                }
            if len(parts) == 4 and parts[:3] == ["api", "v1", "profile-deletions"] and method == "GET":
                oid = parts[3]
                if oid not in self._deletions:
                    return 404, format_error_response("not_found", f"未找到删除任务 {oid}")
                return 200, self._deletions[oid]
            if len(parts) == 5 and parts[:3] == ["api", "v1", "profile-deletions"] and parts[4] == "retry" and method == "POST":
                oid = parts[3]
                if oid not in self._deletions:
                    return 404, format_error_response("not_found", f"未找到删除任务 {oid}")
                return 200, await self._execute_profile_deletion(oid)

            # --- Profile Batch Jobs (t094) ---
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
                job = self.intents.submit(action=action_map[raw_action], target_ids=pids, params=params)
                return 202, _serialize_probe_job(job)
            if len(parts) == 4 and parts[:3] == ["api", "v1", "profile-batch-jobs"] and method == "GET":
                jid = parts[3]
                if jid not in self.intents._jobs:
                    return 404, format_error_response("not_found", f"未找到批量任务 {jid}")
                return 200, _serialize_probe_job(self.intents.get_job(jid))

            if len(parts) == 4 and parts[:3] == ["api", "v1", "profiles"]:
                pid = parts[3]
                if method == "GET":
                    if pid not in self.store.profiles:
                        return 404, format_error_response("not_found", f"未找到环境 {pid}")
                    return 200, self._serialize_profile(self.store.profiles[pid])
                if method == "PATCH":
                    if pid not in self.store.profiles:
                        return 404, format_error_response("not_found", f"未找到环境 {pid}")
                    patch_fields = self._normalize_profile_patch(pid, body)
                    updated = self.store.update_profile(pid, **patch_fields) if patch_fields else self.store.profiles[pid]
                    return 200, self._serialize_profile(updated)
                if method == "DELETE":
                    if pid not in self.store.profiles:
                        return 404, format_error_response("not_found", f"未找到环境 {pid}")
                    if self.import_engine.is_fenced(pid):
                        return 409, format_error_response(
                            "import_in_progress", "环境正在导入，暂不能删除", retryable=True
                        )
                    job = self.intents.submit(action=IntentAction.DELETE_PROFILE, target_ids=[pid])
                    return 202, _serialize_job(job)

            if len(parts) == 5 and parts[:3] == ["api", "v1", "profiles"]:
                pid, action_seg = parts[3], parts[4]
                if pid not in self.store.profiles:
                    return 404, format_error_response("not_found", f"未找到环境 {pid}")
                if action_seg == "runtime" and method == "GET":
                    return 200, _serialize_profile_runtime(self.store.profiles[pid])
                if action_seg == "stop" and method == "POST":
                    await self.coordinator.stop_profile(pid, for_idle_sleep=False)
                    return 200, _serialize_profile_runtime(self.store.profiles[pid])
                if action_seg == "restart" and method == "POST":
                    await self.coordinator.apply_config_and_restart(pid)
                    return 200, _serialize_profile_runtime(self.store.profiles[pid])
                if action_seg == "automation" and method == "GET":
                    prof = self.store.profiles[pid]
                    return 200, {
                        "profile_id": pid,
                        "cdp_ws_path": f"/api/v1/automation/profiles/{pid}/cdp",
                        "supervisor_configured": True,
                        "runtime_observed_state": _normalize_observed_state(prof.runtime.observed_state),
                        "runtime_instance_id": prof.runtime.runtime_instance_id,
                        "token_header": "Authorization: Bearer <cbat_...>",
                    }
                if action_seg == "duplicate" and method == "POST":
                    src = self.store.profiles[pid]
                    include_state = bool(body.get("include_browser_state", False))
                    mode = CloneMode.STATEFUL_MIGRATION if include_state else CloneMode.TEMPLATE_NEW_IDENTITY
                    new_name = str(body.get("name") or f"{src.name} (Copy)")
                    cloned = self.store.clone_profile(pid, mode=mode, new_name=new_name, snapshot_store=self.snapshots)
                    return 201, self._serialize_profile(cloned)
                if action_seg == "clone" and method == "POST":
                    mode = CloneMode(str(body["mode"]))
                    cloned = self.store.clone_profile(
                        pid,
                        mode=mode,
                        new_name=str(body["name"]),
                        snapshot_store=self.snapshots,
                    )
                    return 201, {
                        **self._serialize_profile(cloned),
                        "mode": mode.value,
                    }
                if action_seg == "reset" and method == "POST":
                    async with self.coordinator.profile_lifecycle_lock(pid):
                        if self.import_engine.is_fenced(pid):
                            return 409, format_error_response(
                                "import_in_progress", "环境正在导入，暂不能重置", retryable=True
                            )
                        updated, safety_id = self.store.reset_profile(pid, snapshot_store=self.snapshots)
                    return 200, {
                        **self._serialize_profile(updated),
                        "safety_snapshot_id": safety_id,
                    }
                if action_seg == "preview" and method == "GET":
                    prof = self.store.profiles[pid]
                    preview = await self.coordinator.capture_preview(pid)
                    if not preview and prof.capture_preview and prof.runtime.preview_captured_at:
                        preview = self.snapshots.load_preview_png(pid)
                    return 200, {
                        "profile_id": pid,
                        "available": preview is not None,
                        "content_type": "image/png" if preview else None,
                        "bytes_length": len(preview) if preview else 0,
                    }
                if action_seg == "preview" and method == "POST":
                    def _preview_guard(target: Any) -> tuple[int, dict[str, Any]] | None:
                        if target is None:
                            return 404, format_error_response(
                                "not_found", f"未找到环境 {pid}"
                            )
                        if _normalize_observed_state(target.runtime.observed_state) != "running":
                            return 409, format_error_response(
                                "profile_not_running", "环境未运行，无法采集预览", retryable=False
                            )
                        if not target.capture_preview:
                            return 409, format_error_response(
                                "preview_disabled", "该环境已关闭预览采集", retryable=False
                            )
                        return None

                    guard_err = _preview_guard(self.store.profiles.get(pid))
                    if guard_err is not None:
                        return guard_err
                    preview = await self.coordinator.capture_preview(pid)
                    # Re-check after awaiting capture in case concurrent delete/stop/disable occurred.
                    guard_err = _preview_guard(self.store.profiles.get(pid))
                    if guard_err is not None:
                        return guard_err
                    if not preview:
                        return 404, format_error_response(
                            "preview_not_available", "暂无实时缩略图", retryable=False
                        )
                    self.snapshots.save_preview_png(pid, preview)
                    updated = self.store.transition_runtime(
                        pid, preview_captured_at=utc_now_iso()
                    )
                    payload = _serialize_profile_runtime(updated)
                    payload["captured_bytes"] = len(preview)
                    return 200, payload
                if action_seg == "activate" and method == "POST":
                    activated = await self.coordinator.activate_profile_window(pid)
                    return 200, {
                        "profile_id": pid,
                        "activated": bool(activated),
                    }

            if len(parts) == 6 and parts[:3] == ["api", "v1", "profiles"]:
                pid, seg4, seg5 = parts[3], parts[4], parts[5]
                if pid not in self.store.profiles:
                    return 404, format_error_response("not_found", f"未找到环境 {pid}")
                if seg4 == "runtime" and seg5 == "desired-state" and method == "PATCH":
                    desired = str(body.get("desired_state") or "")
                    if desired == "running":
                        await self.coordinator.start_profile(pid)
                    elif desired == "stopped":
                        await self.coordinator.stop_profile(pid, for_idle_sleep=False)
                    else:
                        raise ValueError(f"invalid desired_state: {desired!r}")
                    return 200, _serialize_profile_runtime(self.store.profiles[pid])
                if seg4 == "control" and seg5 == "restore" and method == "POST":
                    prof = self.store.profiles[pid]
                    return 200, _serialize_profile_runtime(prof)["control"]

            if len(parts) == 7 and parts[:3] == ["api", "v1", "profiles"] and parts[4:7] == ["runtime", "search-defaults", "retry"] and method == "POST":
                pid = parts[3]
                if pid not in self.store.profiles:
                    return 404, format_error_response("not_found", f"未找到环境 {pid}")
                return 200, _serialize_profile_runtime(self.store.profiles[pid])

            # --- Groups ---
            if path == "/api/v1/groups" and method == "GET":
                return 200, [_serialize_group(g) for g in self.store.list_groups()]
            if path == "/api/v1/groups/collection" and method == "GET":
                q = str(query.get("search") or "").strip().lower()
                page = max(1, int(query.get("page", 1)))
                page_size = max(1, min(200, int(query.get("page_size", 50))))
                matched_g = [g for g in self.store.list_groups() if not q or q in g.name.lower()]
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
                    for g in self.store.list_groups()
                    if not q or q in g.name.lower()
                ][:limit]
            if path == "/api/v1/groups" and method == "POST":
                grp = self.store.create_group(name=str(body["name"]), color=str(body.get("color", "blue")))
                return 201, _serialize_group(grp)
            if path == "/api/v1/groups/reorder" and method == "POST":
                ids = body.get("ordered_ids") if "ordered_ids" in body else body.get("group_ids", [])
                ordered = self.store.reorder_groups([str(x) for x in ids])
                return 200, [_serialize_group(g) for g in ordered]
            if len(parts) == 4 and parts[:3] == ["api", "v1", "groups"]:
                gid = parts[3]
                if gid not in self.store.groups:
                    return 404, format_error_response("not_found", f"未找到分组 {gid}")
                if method == "GET":
                    return 200, _serialize_group(self.store.groups[gid])
                if method == "PATCH":
                    updated_g = self.store.update_group(
                        gid,
                        name=body.get("name"),
                        color=body.get("color"),
                        sort_order=body.get("sort_order"),
                    )
                    return 200, _serialize_group(updated_g)
                if method == "DELETE":
                    self.store.delete_group(gid)
                    return 200, {"deleted": gid}

            # --- Proxies & Probe Jobs ---
            if path == "/api/v1/proxies" and method == "GET":
                items = [_serialize_proxy(p, self.store) for p in self.store.proxies.values()]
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
                items = [_serialize_proxy(p, self.store) for p in self.store.proxies.values()]
                items = self._filter_serialized_proxies(items, query)
                proxy_status_rank = {"ok": 0, "pending": 1, "unknown": 2, "failed": 3}
                if sort_by == "name":
                    items.sort(key=lambda i: i["name"].lower())
                elif sort_by == "name_desc":
                    items.sort(key=lambda i: i["name"].lower(), reverse=True)
                elif sort_by == "latency":
                    items.sort(
                        key=lambda i: (
                            0
                            if i["observation_status"] == "ok"
                            and i["latency_ms"] is not None
                            else 1,
                            i["latency_ms"]
                            if i["observation_status"] == "ok"
                            and i["latency_ms"] is not None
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
                            if i["observation_status"] == "ok"
                            and i["latency_ms"] is not None
                            else 10**9,
                            i["name"].lower(),
                        )
                    )
                else:
                    items.sort(key=lambda i: i["name"].lower())
                    items.sort(key=lambda i: i["created_at"], reverse=True)
                total = len(items)
                start = (page - 1) * page_size
                return 200, {
                    "items": items[start : start + page_size],
                    "total": total,
                    "page": page,
                    "page_size": page_size,
                }
            if path == "/api/v1/proxies/candidates" and method == "GET":
                q = str(query.get("search") or "").strip().lower()
                limit = max(1, min(100, int(query.get("limit", 20))))
                out: list[dict[str, Any]] = []
                for p in sorted(self.store.proxies.values(), key=lambda x: x.name.lower()):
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
                return 200, out
            if path == "/api/v1/proxies/countries" and method == "GET":
                by_cc: dict[str, tuple[str | None, set[str]]] = {}
                for p in self.store.proxies.values():
                    obs = p.observation
                    if not obs or not obs.country_code:
                        continue
                    cc = obs.country_code.upper()
                    cname, cities = by_cc.get(cc, (obs.country_name, set()))
                    if obs.city:
                        cities.add(obs.city)
                    by_cc[cc] = (cname or obs.country_name, cities)
                return 200, [
                    {"country_code": cc, "country_name": cname, "cities": sorted(cities)}
                    for cc, (cname, cities) in sorted(by_cc.items())
                ]
            if path == "/api/v1/proxies/probe-jobs" and method == "POST":
                req_ids = body.get("proxy_ids")
                if req_ids:
                    targets = [str(x) for x in req_ids if str(x) in self.store.proxies]
                else:
                    filters = body.get("filters") or {}
                    serialized = [_serialize_proxy(p, self.store) for p in self.store.proxies.values()]
                    targets = [str(i["id"]) for i in self._filter_serialized_proxies(serialized, filters)]
                job = self.intents.submit(action=IntentAction.PROXY_PROBE, target_ids=targets)
                return 202, _serialize_probe_job(job)
            if len(parts) == 5 and parts[:4] == ["api", "v1", "proxies", "probe-jobs"] and method == "GET":
                jid = parts[4]
                if jid not in self.intents._jobs:
                    return 404, format_error_response("not_found", f"未找到探测任务 {jid}")
                return 200, _serialize_probe_job(self.intents.get_job(jid))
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
                    region_label=body.get("region_label"),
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
                if method == "GET":
                    return 200, _serialize_proxy(self.store.proxies[prx_id], self.store)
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
                        notes=str(body.get("notes") if body.get("notes") is not None else existing.notes),
                        region_label=body.get("region_label", existing.region_label),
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
                entries = [
                    {
                        "profile_id": pid,
                        "name": self.store.profiles[pid].name,
                        "kind": scope,
                        "scope": scope,
                        "observed_state": _normalize_observed_state(self.store.profiles[pid].runtime.observed_state),
                    }
                    for pid, scope in used
                    if pid in self.store.profiles
                ]
                return 200, {
                    "proxy_id": prx_id,
                    "used_by_count": len(entries),
                    "entries": entries,
                    "items": entries,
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
                allowed = {k: v for k, v in body.items() if k in {"theme", "locale", "idle_sleep_enabled", "idle_sleep_minutes", "allow_lan_access"}}
                updated_s = self.store.update_settings(**allowed)
                return 200, asdict(updated_s)
            if path == "/api/v1/system/resources" and method == "GET":
                return 200, self.system_resources_snapshot()
            if path == "/api/v1/system/capabilities" and method == "GET":
                return 200, self.runtime_capabilities()
            if path == "/api/v1/font-sets" and method == "GET":
                assets = self.vault.list_sealed_assets("font_set")
                return 200, {
                    "items": [_serialize_font_set(a, self.store) for a in assets],
                    "default_font_set_id": self._default_font_set_map(),
                }
            if path == "/api/v1/font-sets/import" and method == "POST":
                src_dir = Path(str(body["source_dir"]))
                platform = str(body["platform"])
                if platform not in {"windows", "macos"}:
                    raise ValueError(f"unsupported platform: {platform!r}")
                sealed = self.vault.import_and_seal_directory(asset_kind="font_set", source_dir=src_dir, platform=platform)
                return 201, _serialize_font_set(sealed, self.store)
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
                report = repair_migrated_profiles(self.snapshots.root.parent)
                if report.repaired:
                    logger.info(
                        "repaired migrated profiles after restore %s: %s",
                        manifest.snapshot_id,
                        ", ".join(report.repaired),
                    )
                if report.failed:
                    logger.warning(
                        "migrated profile repair failed after restore %s: %s",
                        manifest.snapshot_id,
                        ", ".join(f"{pid} ({reason})" for pid, reason in report.failed),
                    )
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
        except UnsupportedPlatformError as exc:
            return 422, format_error_response(
                "unsupported_platform",
                str(exc),
                retryable=False,
                details={
                    "platform": exc.platform,
                    "supported_platforms": list(exc.supported_platforms),
                },
            )
        except (KeyError, ValueError, FileNotFoundError) as exc:
            return 422, format_error_response("validation_error", str(exc), retryable=False)
        except RuntimeError as exc:
            return 409, format_error_response("conflict", str(exc), retryable=False)
