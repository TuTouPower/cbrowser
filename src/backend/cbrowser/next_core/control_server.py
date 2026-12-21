"""Unified single-core control hub: auth, SSE fanout, proxy probe, and HTTP dispatch.

Delegates serialization to ``serializers``, query filtering/sorting to
``profile_queries``, and domain HTTP route handling to ``import_routes``,
``profile_routes``, and ``proxy_and_system_routes``.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import resource
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .cdp_automation import AutomationController
from .chrome_import import ChromeImportEngine
from .import_routes import handle_import_routes
from .intent_engine import IntentEngine, IntentJob
from .profile_routes import handle_profile_routes
from .proxy_and_system_routes import (
    handle_group_routes,
    handle_proxy_routes,
    handle_system_routes,
)
from .proxy_url_parser import (
    GeoResolver,
    ParsedProxyEndpoint,
    TransportFetcher,
    execute_proxy_probe,
    httpx_proxy_transport_fetch,
    make_geoip2_resolver,
)
from .sandbox_zygote import ZygoteSandboxCoordinator
from .serializers import (
    _default_allowed_origin,
    _serialize_probe_job,
    _serialize_profile_detail,
    _serialize_profile_runtime,
    _serialize_proxy,
    format_error_response,
    format_sse_frame,
)
from .session_store import AdminSessionRecord, AdminSessionStore
from .state_store import (
    AuthoritativeStateStore,
    ProfileRecord,
    ProxyObservation,
    ViewDeltaEvent,
)
from .storage_cow import (
    CowSnapshotStore,
    InsufficientDiskHeadroomError,
    SealedAssetVault,
    utc_now_iso,
)

__all__ = [
    "SingleCoreControlHub",
    "_serialize_proxy",
    "format_error_response",
    "format_sse_frame",
]

logger = logging.getLogger("cbrowser.next_core.control_server")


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
        self.on_profile_deleted: Callable[[str], None] | None = None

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

    def _serialize_profile(self, prof: ProfileRecord) -> dict[str, Any]:
        return _serialize_profile_detail(prof, self.store)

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

        import_result = await handle_import_routes(
            self,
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

        parts = path.strip("/").split("/")
        try:
            res = await handle_profile_routes(self, method, path, parts, query, body)
            if res is None:
                res = handle_group_routes(self, method, path, parts, query, body)
            if res is None:
                res = handle_proxy_routes(self, method, path, parts, query, body)
            if res is None:
                res = handle_system_routes(self, method, path, parts, body)
            if res is not None:
                return res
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
