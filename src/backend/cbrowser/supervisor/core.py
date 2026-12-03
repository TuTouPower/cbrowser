"""cbrowser Runtime Supervisor Core Coordinator.

AC-001 - AC-006:
- Sole Docker socket holder.
- Dual-container lifecycle & port allocation.
- Idempotent lifecycle execution.
- Orderly stop: disconnect viewers, stop Stream/Browser, then release ports.
- Offline event queuing and recovery.
- Three retries with 2s/10s/30s backoff; block after four runtime failures.
- Crash recovery & existing container scanning on startup.
- Authenticated internal RPC to API (/api/v1/internal/supervisor) with Bearer token.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from cbrowser import font_sets
from cbrowser.extensions.manifest import (
    EXTENSION_ASSET_ID_RE,
    EXTENSION_UNAVAILABLE,
    resolve_extensions_root,
    verify_extension_directory,
)
from cbrowser.domain.models import (
    ConfigVersionSnapshot,
    PreviewObservedRequest,
    PreviewPolicySyncRequest,
    ProfileConfig,
)
from cbrowser.shared.endpoints import DEFAULT_GATEWAY_PORT, GatewayEndpoint
from cbrowser.shared.profile_locks import ProfileLockRegistry
from cbrowser.shared.runtime_tuning import (
    IDLE_SLEEP_THRESHOLD_SEC_DEFAULT,
    STREAM_IDLE_GRACE_ENV,
    STREAM_IDLE_GRACE_SEC_DEFAULT,
    STREAM_ON_DEMAND_DEFAULT,
    STREAM_ON_DEMAND_ENV,
    env_flag,
    env_seconds,
    wake_timeout_seconds,
)
from cbrowser.preview import (
    PreviewPolicy,
    clear_preview,
    preview_dir,
    read_meta,
    read_policy,
    write_policy,
)
from cbrowser.runtime_agent.protocol import (
    ControlRequest,
    HealthResponse,
    RuntimeEventRecord,
    SearchDefaultsStatus,
)
from cbrowser.secret_files import read_secret_file
from cbrowser.shared.agent_credentials import AgentCredentials
from cbrowser.supervisor.consumer_interest import ConsumerInterest
from cbrowser.supervisor.container_spec import container_runtime_instance_id
from cbrowser.domain.proxy_endpoint import (
    ProxyEndpoint,
    ProxyLinkError,
    map_endpoint_for_container,
)
from cbrowser.supervisor.docker_adapter import (
    DockerAdapter,
    DockerSandboxError,
)
from cbrowser.supervisor.event_forwarder import (
    DELIVERED,
    REJECTED,
    EventForwarder,
)
from cbrowser.shared.atomic_write import atomic_write_text
from cbrowser.supervisor.gateway_client import GatewayControlClient
from cbrowser.supervisor.operation_journal import (
    DEFAULT_INTERNAL_GLOBAL_LIMIT,
    DEFAULT_INTERNAL_PER_PROFILE_LIMIT,
    OperationJournal,
    is_internal_operation_id,
)
from cbrowser.supervisor.path_validator import (
    PathSecurityError,
    managed_socket_target,
    resolve_socket_root,
)
from cbrowser.supervisor.port_allocator import PortAllocator
from cbrowser.supervisor.protocol import (
    ProfileReadiness,
    ReadinessResponse,
    ReconcileAllResponse,
    TransportObservation,
)
from cbrowser.supervisor.recovery_rules import (
    is_error_exit_health,
    is_normal_exit_health,
)
from cbrowser.shared.state_protocol import StateSnapshot
from cbrowser.supervisor.resource_monitor import ProfileResourceTarget, ResourceMonitor
from cbrowser.supervisor.state_cache import SupervisorStateCache
from cbrowser.supervisor.selkies_tokens import SelkiesTokens
from docker.errors import APIError, DockerException
from pydantic import ValidationError

logger = logging.getLogger("cbrowser.supervisor.core")

UNPROTECTED_SANDBOX_GRACE_SEC = 60.0

PROXY_CREDENTIALS_FILENAME = "proxy_credentials.json"
PROXY_CREDENTIALS_CHANGED = "proxy_credentials_changed"
FONT_SET_UNAVAILABLE = "font_set_unavailable"


class ProxyCredentialsChangedError(RuntimeError):
    """Fail closed when proxy credentials changed after the version was bound.

    The reason string is fixed and non-sensitive: the password is never
    embedded in an exception, log line, or reported runtime state (AC-007).
    """

    def __init__(self) -> None:
        super().__init__(PROXY_CREDENTIALS_CHANGED)


class FontSetUnavailableError(RuntimeError):
    """Fail closed when the bound font set is missing or fails integrity (AC-006).

    The reason is a fixed, non-sensitive string: no font path, platform or
    manifest detail ever reaches the exception, a log line, or the reported
    runtime state. The same shape as ``ProxyCredentialsChangedError`` so the
    launch-failure path reports one stable reason per failure class.
    """

    def __init__(self) -> None:
        super().__init__(FONT_SET_UNAVAILABLE)


class ExtensionUnavailableError(RuntimeError):
    """Fail closed when a bound managed extension directory is missing or corrupt (t104)."""

    def __init__(self) -> None:
        super().__init__(EXTENSION_UNAVAILABLE)


def _positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        logger.warning("Invalid %s=%r; using %s", name, raw, default)
        return default
    return value


def browser_runtime_ready(
    runtime_dir: Path, profile_id: str, instance_id: str, config_version: int
) -> bool:
    """Require current-instance readiness, not files left by a prior Browser."""
    required = ("x11/X99", "pulse/pulse.sock", "Xauthority")
    if not all((runtime_dir / path).exists() for path in required):
        return False
    try:
        info = json.loads((runtime_dir / "runner_info.json").read_text())
        return (
            info["profile_id"] == profile_id
            and info["runtime_instance_id"] == instance_id
            and info["config_version"] == config_version
            and isinstance(info["browser_pid"], int)
            and info["browser_pid"] > 0
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


class LifecycleConflictError(RuntimeError):
    """The requested lifecycle transition conflicts with current state.

    Mapped to HTTP 409 by the control server based on this type alone —
    never on exception message text — and carries no internal details.
    """


class RuntimeUnavailableError(RuntimeError):
    """The runtime agent for a profile cannot be reached right now.

    Mapped to HTTP 503 by the control server based on this type alone.
    """


_BROWSER_FOUND = "found"
_BROWSER_MISSING = "missing"
_BROWSER_INSTANCE_MISMATCH = "instance_mismatch"
_BROWSER_LOOKUP_UNKNOWN = "unavailable"


@dataclass(frozen=True)
class BrowserContainerLookup:
    """Outcome of locating the Browser container for one runtime instance.

    ``missing`` means no Browser sandbox exists for this Profile at all;
    ``instance_mismatch`` means a Browser exists for another instance (a
    fence violation that must never be reported as this instance's exit);
    ``unavailable`` means Docker facts could not be read and the caller
    must stay unresolved.
    """

    outcome: str
    container_status: str | None = None
    # t055 A8: every foreign instance id on mismatch (a single id is a
    # one-element tuple); the caller must be able to tell "several
    # foreign instances" from "one foreign instance".
    observed_instance_id: tuple[str, ...] | None = None


@dataclass
class ActiveSession:
    profile_id: str
    runtime_instance_id: str
    config_version: int
    udp_mux_port: int
    browser_container_id: str
    stream_container_id: str | None = None
    desired_state: str = "running"
    observed_state: str = "running"


@dataclass
class RegistrationState:
    known: bool = False
    lost_at: float | None = None
    # t055 A7: set only by the restore path. The grace belongs to a
    # recovery, not to a lost registration: a restore-armed state
    # survives gateway-unreachable passes (without re-arming), while a
    # transition-armed state is still dropped at the lifecycle boundary
    # (t026 stale-grace regression).
    recovery_armed: bool = False


@dataclass(frozen=True)
class MediaAttachmentOutcome:
    """Result of the session-independent media attachment convergence.

    ``status`` is one of the module-level ``MEDIA_ATTACH_*`` values; the
    caller decides how to report it because the offline recovery path
    must stay observation-free (t049 AC-004).
    """

    status: str
    media: dict[str, Any] | None = None


MEDIA_ATTACH_OK = "ok"
MEDIA_ATTACH_DRIFT = "media_drift"
MEDIA_ATTACH_INSPECT_FAILED = "inspect_failed"
MEDIA_ATTACH_GATEWAY_MISSING = "gateway_missing"
MEDIA_ATTACH_FAILED = "attach_failed"


class SupervisorCore:
    def __init__(
        self,
        docker_adapter: DockerAdapter,
        port_allocator: PortAllocator,
        event_forwarder: EventForwarder,
        api_client: httpx.AsyncClient,
        gateway_url: str | None = None,
        token_file: Path | str | None = None,
        agent_key_file: Path | str | None = None,
        gateway_control: GatewayControlClient | None = None,
        gateway_container_id: str | None = None,
        gateway_port: int | None = None,
        stream_on_demand: bool | None = None,
        idle_sleep_enabled: bool | None = None,
        idle_sleep_threshold_seconds: float | None = None,
        stop_journal_per_profile_limit: int | None = None,
        stop_journal_global_limit: int | None = None,
    ):
        self.docker = docker_adapter
        # t081: mounted-set verification verdicts, fenced per
        # (profile_id, runtime_instance_id, config_version, platform,
        # set_id).  A verdict is reused only for the same instance
        # started from the same config version; a new instance or a new
        # config version always re-verifies the set it actually mounts.
        # Entries are bounded by the number of (profile, instance,
        # version) starts in this process's lifetime.
        self._font_verified: set[tuple[str, str, int, str, str]] = set()
        self._extension_verified: set[
            tuple[str, str, int, tuple[str, ...]]
        ] = set()
        self.ports = port_allocator
        self.events = event_forwarder
        self.api = api_client
        # t083: the minimal batch state protocol is the only view of
        # API intent for recovery, reconcile, readiness and control
        # operations; see supervisor/state_cache.py.
        self.state_cache = SupervisorStateCache(self._fetch_state_snapshot)
        configured_port = (
            gateway_port if gateway_port is not None else DEFAULT_GATEWAY_PORT
        )
        endpoint = GatewayEndpoint.from_url(
            gateway_url or GatewayEndpoint(port=configured_port).ws_url
        )
        if gateway_port is not None and endpoint.port != gateway_port:
            raise ValueError(
                "Gateway URL port does not match the configured Gateway port"
            )
        self.gateway_endpoint = GatewayEndpoint(
            host=endpoint.host, port=endpoint.port, secure=endpoint.secure
        )
        self.gateway_url = gateway_url or self.gateway_endpoint.ws_url
        self.gateway_port = self.gateway_endpoint.port
        self._token_file = Path(token_file) if token_file else None
        self.agent_credentials = (
            AgentCredentials(agent_key_file) if agent_key_file else None
        )
        self.gateway_control = gateway_control
        self.resource_monitor: ResourceMonitor | None = None
        self.gateway_container_id = gateway_container_id
        # t113 AC-004/005: on-demand stream and idle sleep, config-gated
        # (env-overridable). Off by default keeps the existing always-on
        # media path; enable in deployment after s030 feasibility proof.
        self.stream_on_demand = (
            stream_on_demand
            if stream_on_demand is not None
            else env_flag(STREAM_ON_DEMAND_ENV, STREAM_ON_DEMAND_DEFAULT)
        )
        self.idle_sleep_enabled = (
            True if idle_sleep_enabled is None else idle_sleep_enabled
        )
        self.idle_sleep_threshold_seconds = (
            IDLE_SLEEP_THRESHOLD_SEC_DEFAULT
            if idle_sleep_threshold_seconds is None
            else idle_sleep_threshold_seconds
        )
        self.stream_idle_grace_seconds = env_seconds(
            STREAM_IDLE_GRACE_ENV, STREAM_IDLE_GRACE_SEC_DEFAULT
        )
        self._consumer_interest: dict[str, ConsumerInterest] = {}
        self._consumer_revision: dict[str, int] = {}
        self._gateway_epochs: dict[str, str] = {}
        self._idle_since: dict[str, float] = {}
        self._stream_idle_since: dict[str, float] = {}
        self._stream_start_locks: dict[str, asyncio.Lock] = {}
        self._manual_stopped_profiles: set[str] = set()
        self._cdp_tunnel_counts: dict[str, int] = {}
        self._automation_demand_until: dict[str, float] = {}
        self._browser_consumer_active: dict[tuple[str, str], bool] = {}

        self._sessions: dict[str, ActiveSession] = {}
        self.socket_root: Path | None = None
        self._uds_instance_hints: dict[str, str] = {}
        self._preview_request_ids: dict[str, str] = {}
        self._preview_captured_at: dict[str, str | None] = {}
        # t113 AC-002: pending preview ACKs with capped exponential backoff.
        self._pending_preview_ack: dict[str, PreviewObservedRequest] = {}
        self._preview_ack_backoff: dict[str, tuple[int, float]] = {}
        self._preview_interest_expiry: dict[str, float] = {}
        self._preview_ack_backoff_base_sec = 1.0
        self._preview_ack_backoff_cap_sec = 60.0
        self._preview_warning_at: dict[str, float] = {}
        self._profile_locks = ProfileLockRegistry()
        self._global_lock = asyncio.Lock()
        self._native_exit_instances: dict[
            tuple[str, str, int], tuple[str, str]
        ] = {}
        self._terminal_observations: set[tuple[str, str, int]] = set()
        # t026 convergence state (in-memory only; a restart re-derives it
        # from the same scans that rebuild sessions).
        self._transport: dict[str, TransportObservation] = {}
        self._registration: dict[str, RegistrationState] = {}
        self._offline_attach_log_at: dict[str, float] = {}
        self._stream_replace_attempts: dict[str, list[float]] = {}
        self._policy_fail_closed: set[tuple[str, str]] = set()
        # t082: security-isolation ownership.  _policy_paused records
        # only targets THIS mechanism paused (profile, instance); only
        # those may be resumed, and only while they are still the
        # current desired=running instance with re-verified rules.
        # _policy_unknown_since arms the 30 s isolation budget per
        # (profile, instance, role) while policy state is unconfirmed.
        self._policy_paused: dict[tuple[str, str], float] = {}
        self._policy_unknown_since: dict[tuple[str, str, str], float] = {}
        self._unprotected_since: dict[str, float] = {}
        self._scan_requested: bool = False
        self._event_cursors: dict[str, dict[str, list]] = self._load_event_cursors()
        self._event_cursor_file = (
            self.docker.validator.data_root / "control" / "event_cursors.json"
        )
        self.operations = OperationJournal(
            self.docker.validator.validate_safe_path(
                self.docker.validator.data_root / "control" / "operations",
                allow_create=True,
            ),
            internal_per_profile_limit=(
                stop_journal_per_profile_limit
                if stop_journal_per_profile_limit is not None
                else _positive_int_env(
                    "CBROWSER_STOP_JOURNAL_PER_PROFILE",
                    DEFAULT_INTERNAL_PER_PROFILE_LIMIT,
                )
            ),
            internal_global_limit=(
                stop_journal_global_limit
                if stop_journal_global_limit is not None
                else _positive_int_env(
                    "CBROWSER_STOP_JOURNAL_GLOBAL",
                    DEFAULT_INTERNAL_GLOBAL_LIMIT,
                )
            ),
        )

    def _get_bearer_token(self) -> str | None:
        if self._token_file and self._token_file.is_file():
            return read_secret_file(
                self._token_file, label="Supervisor service token"
            )
        return None

    async def _fetch_state_snapshot(
        self, cursor: str | None, limit: int
    ) -> StateSnapshot:
        """One batch of the API state snapshot (state_cache fetcher)."""
        params: dict[str, Any] = {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        resp = await self.api.get(
            "/api/v1/internal/supervisor/state/snapshot",
            headers=self._auth_headers(),
            params=params,
        )
        resp.raise_for_status()
        return StateSnapshot.model_validate(resp.json())

    async def _ensure_authoritative(self) -> bool:
        """Drive the snapshot schedule; True only when the cache holds
        a complete, current view of API state.

        When a snapshot is already in flight the caller awaits it
        (bounded by the HTTP client's timeout, exactly like the former
        list request), while steady-state calls return from memory with
        no HTTP at all.
        """
        await self.state_cache.maintain()
        if (
            not self.state_cache.authoritative()
            or self.state_cache.resync_pending
        ) and self.state_cache.has_inflight:
            await self.state_cache.sync_now()
        return self.state_cache.authoritative()

    async def _state_entries(self) -> list[dict[str, Any]] | None:
        """Cached minimal states, or None while not authoritative.

        A None result carries the same meaning as the former per-tick
        API failure: coordination pauses and nothing is torn down.
        """
        if not await self._ensure_authoritative():
            return None
        return self.state_cache.entries()

    async def _state_entry(
        self, profile_id: str
    ) -> dict[str, Any] | None:
        """One cached minimal state; None when unknown/unauthoritative."""
        if not await self._ensure_authoritative():
            return None
        return self.state_cache.get(profile_id)

    def _auth_headers(self) -> dict[str, str]:
        token = self._get_bearer_token()
        return {"Authorization": f"Bearer {token}"} if token else {}

    def get_session(self, profile_id: str) -> ActiveSession | None:
        """Read-only session lookup for health checks and tests."""
        return self._sessions.get(profile_id)

    def terminal_observation_acknowledged(
        self, profile_id: str, runtime_instance_id: str, config_version: int
    ) -> bool:
        """Whether the API already acknowledged this terminal observation."""
        return (
            profile_id,
            runtime_instance_id,
            config_version,
        ) in self._terminal_observations

    def pop_scan_requested(self) -> bool:
        """Consume any pending cleanup-scan wake requested by terminal events."""
        requested = self._scan_requested
        self._scan_requested = False
        return requested

    async def query_agent_health(self, profile_id: str):
        """Public health probe used by tests and diagnostics."""
        return await self._query_agent_health(profile_id)

    def profile_lock(self, profile_id: str) -> asyncio.Lock:
        """The per-profile serialization lock (shared registry, t062)."""
        return self._profile_locks.lock_for(profile_id)

    def is_profile_locked(self, profile_id: str) -> bool:
        """Whether some task currently holds ``profile_id``'s lock."""
        return self._profile_locks.is_locked(profile_id)

    # ---------------- t026 convergence & observation ----------------

    _NON_FIXABLE_REJECTION_CODES = frozenset(
        {
            "unsupported_version",
            "unauthorized",
            "identity_mismatch",
            "invalid_payload",
            "instance_not_bound",
        }
    )
    _STREAM_REPLACE_WINDOW_SEC = 300.0
    _STREAM_REPLACE_MAX = 3
    # t082: drift detection and security isolation share one 30 s
    # budget: unconfirmed policy state older than this isolates the
    # exact target (Browser: pause; Stream: bounded replacement).
    _POLICY_ISOLATION_BUDGET_SEC = 30.0
    # A registered-then-unregistered transition is a recovery transient
    # until proven otherwise: after a Gateway outage/restart the healthy
    # Stream agent backs off up to 30s before re-registering, so an
    # unregistered reading shortly after a known registration must not
    # cost the Stream its container. Covers the worst-case backoff step
    # plus registration roundtrip and converge passes. A profile that
    # was never registered is unaffected and still replaces immediately.
    _REGISTRATION_LOSS_GRACE_SEC = 90.0
    # t055 A6: offline attachment recovery logs a non-OK status at most
    # once per profile per interval; the pass itself retries every cycle.
    _OFFLINE_ATTACH_LOG_INTERVAL_SEC = 60.0

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(UTC).isoformat()

    def _update_transport(self, profile_id: str, **fields: Any) -> None:
        current = self._transport.get(profile_id)
        if current is None:
            current = TransportObservation(profile_id=profile_id)
            self._transport[profile_id] = current
        for key, value in fields.items():
            setattr(current, key, value)

    def get_transport_observation(self, profile_id: str) -> TransportObservation:
        cached = self._transport.get(profile_id)
        if cached is not None:
            return cached
        return TransportObservation(profile_id=profile_id)

    def _resolve_gateway_id(self) -> str | None:
        resolver = getattr(self.docker, "resolve_gateway_container_id", None)
        resolved = resolver() if resolver is not None else None
        return resolved or self.gateway_container_id

    def _stream_replacement_allowed(self, profile_id: str, instance_id: str) -> bool:
        key = f"{profile_id}:{instance_id}"
        now = time.monotonic()
        attempts = [
            stamp
            for stamp in self._stream_replace_attempts.get(key, [])
            if now - stamp <= self._STREAM_REPLACE_WINDOW_SEC
        ]
        self._stream_replace_attempts[key] = attempts
        return len(attempts) < self._STREAM_REPLACE_MAX

    def _record_stream_replacement(self, profile_id: str, instance_id: str) -> None:
        key = f"{profile_id}:{instance_id}"
        self._stream_replace_attempts.setdefault(key, []).append(time.monotonic())

    def _within_registration_recovery_grace(self, profile_id: str) -> bool:
        """Whether a registration loss is still within the recovery grace.

        Only applies to a registered-then-unregistered transition: the
        first such pass arms the grace, later passes inside the window
        defer replacement, and expiry falls through to replacement.
        """
        state = self._registration.get(profile_id)
        if state is None:
            state = RegistrationState()
            self._registration[profile_id] = state
        now = time.monotonic()
        if state.lost_at is None:
            state.lost_at = now
            return True
        return now - state.lost_at < self._REGISTRATION_LOSS_GRACE_SEC

    @staticmethod
    def _should_drop_registration_on_gateway_outage(
        state: RegistrationState | None,
    ) -> bool:
        """Whether a registration entry should be dropped across Gateway outages.

        Only unconfirmed prior losses (``known=False`` and not ``recovery_armed``)
        are cleared at ``gateway_missing`` / ``gateway_unreachable`` boundaries.
        Actively registered sessions (``known=True``) and restore-armed sessions
        (``recovery_armed=True``) retain recovery eligibility so a StreamAgent
        in reconnect backoff gets its 90s grace after Gateway restarts (t091).
        """
        return state is not None and not state.known and not state.recovery_armed

    async def _repair_media_topology_if_needed(
        self, profile_id: str, session: ActiveSession
    ) -> bool:
        """Repair media network/gateway attachment without starting Stream.

        Used by the zero-viewer convergence path and before an on-demand
        Stream start. A missing or non-conforming network is rebuilt while
        the Browser stays attached through the adapter's reconnect path.
        """
        inspector = getattr(self.docker, "inspect_media_network", None)
        if not callable(inspector):
            # Test doubles that predate media topology still exercise the
            # Stream-only path; production adapters always implement it.
            return True
        try:
            media = await asyncio.to_thread(inspector, profile_id)
        except DockerSandboxError:
            self._update_transport(
                profile_id,
                transport_state="failed",
                last_error="media_inspect_failed",
                last_error_at=self._now_iso(),
            )
            return False
        try:
            gateway_id = await asyncio.to_thread(self._resolve_gateway_id)
        except DockerSandboxError:
            self._update_transport(
                profile_id,
                transport_state="recovering",
                last_error="gateway_missing",
                last_error_at=self._now_iso(),
            )
            return False
        if gateway_id is None:
            self._update_transport(
                profile_id,
                transport_state="recovering",
                last_error="gateway_missing",
                last_error_at=self._now_iso(),
            )
            return False
        if (
            media.get("exists")
            and media.get("conforms")
            and media.get("gateway_attached_id") == gateway_id
        ):
            return True
        if not media.get("exists") or not media.get("conforms"):
            try:
                await asyncio.to_thread(
                    self.docker.rebuild_media_network, profile_id
                )
            except DockerSandboxError:
                self._update_transport(
                    profile_id,
                    transport_state="failed",
                    last_error="media_network_repair_failed",
                    last_error_at=self._now_iso(),
                )
                return False
        try:
            attach = await asyncio.to_thread(
                self.docker.attach_profile_infrastructure,
                profile_id,
                gateway_id,
                gateway_port=self.gateway_port,
            )
        except DockerSandboxError:
            self._update_transport(
                profile_id,
                transport_state="failed",
                last_error="media_attach_failed",
                last_error_at=self._now_iso(),
            )
            return False
        self._update_transport(
            profile_id,
            runtime_instance_id=session.runtime_instance_id,
            gateway_endpoint=attach.get("gateway_ip"),
            last_attached_at=self._now_iso(),
        )
        return True

    async def _ensure_media_attachment(
        self, profile_id: str, instance_id: str
    ) -> MediaAttachmentOutcome:
        """Converge the Gateway attachment on the Profile media network.

        This is infrastructure topology, not business state: it needs only
        the label-verified runtime instance, never a live session nor any
        Gateway visibility/registration reading (t049). The offline
        recovery path and session convergence share it so a rebuilt
        Gateway is re-attached regardless of which caller notices first.

        An absent or non-conforming media network is reported as drift and
        left untouched; the caller keeps the existing Stream-only
        replacement semantics instead of mounting onto a drifted network.
        """
        try:
            media = await asyncio.to_thread(
                self.docker.inspect_media_network, profile_id
            )
        except DockerSandboxError:
            return MediaAttachmentOutcome(MEDIA_ATTACH_INSPECT_FAILED)
        plan = media.get("plan")
        if plan is not None:
            self._update_transport(
                profile_id, gateway_endpoint=plan.gateway_endpoint
            )
        if not media["exists"] or not media["conforms"]:
            return MediaAttachmentOutcome(MEDIA_ATTACH_DRIFT, media=media)
        try:
            gateway_id = await asyncio.to_thread(self._resolve_gateway_id)
        except DockerSandboxError:
            # t055 A6: a gateway scan failure is a transient topology
            # fact, not a crash: report it as a missing gateway so the
            # caller converges to "recovering" instead of failing the pass.
            return MediaAttachmentOutcome(
                MEDIA_ATTACH_GATEWAY_MISSING, media=media
            )
        if gateway_id is None:
            return MediaAttachmentOutcome(
                MEDIA_ATTACH_GATEWAY_MISSING, media=media
            )
        if media["gateway_attached_id"] == gateway_id:
            return MediaAttachmentOutcome(MEDIA_ATTACH_OK, media=media)
        try:
            attach = await asyncio.to_thread(
                self.docker.attach_profile_infrastructure,
                profile_id,
                gateway_id,
                self.gateway_port,
            )
        except DockerSandboxError:
            return MediaAttachmentOutcome(MEDIA_ATTACH_FAILED, media=media)
        self._update_transport(
            profile_id,
            runtime_instance_id=instance_id,
            transport_state="recovering",
            gateway_endpoint=attach["gateway_ip"],
            last_attached_at=self._now_iso(),
        )
        return MediaAttachmentOutcome(MEDIA_ATTACH_OK, media=media)


    # ---------------- t082: policy verification, isolation, resume --------

    async def _verify_with_agent_recovery(
        self,
        profile_id: str,
        instance_id: str,
        role: str,
        container: Any,
        spec: dict[str, Any],
    ) -> bool:
        """Verify policy through the target's Policy Agent.

        An unavailable Agent is repaired in place (the Agent container
        is rebuilt, never the target) and the verification retried
        once.  While confirmation is outstanding the per-target
        isolation budget clock runs; the caller decides isolation when
        :meth:`_policy_unknown_expired` fires.  Raises
        DockerSandboxError when the state stays unconfirmed.
        """
        key = (profile_id, instance_id, role)
        try:
            result = await asyncio.to_thread(
                self.docker.verify_container_policy, container, spec
            )
            self._policy_unknown_since.pop(key, None)
            return result
        except DockerSandboxError:
            self._policy_unknown_since.setdefault(key, time.monotonic())
            repair = getattr(
                self.docker, "ensure_policy_agent_for_container", None
            )
            if repair is not None:
                try:
                    await asyncio.to_thread(repair, container)
                    result = await asyncio.to_thread(
                        self.docker.verify_container_policy, container, spec
                    )
                    self._policy_unknown_since.pop(key, None)
                    return result
                except DockerSandboxError:
                    pass
            raise

    def _policy_unknown_expired(
        self, profile_id: str, instance_id: str, role: str
    ) -> bool:
        since = self._policy_unknown_since.get((profile_id, instance_id, role))
        return (
            since is not None
            and (time.monotonic() - since) >= self._POLICY_ISOLATION_BUDGET_SEC
        )

    async def _isolate_browser(
        self, profile_id: str, instance_id: str, browser_c: Any, error: str
    ) -> None:
        """Pause the exact Browser target and record mechanism ownership.

        Only targets recorded here may ever be resumed by this
        mechanism; user pauses, stops and replacements are never
        touched (their (profile, instance) keys are never recorded).
        """
        pause = getattr(self.docker, "pause_container", None)
        if pause is not None:
            try:
                await asyncio.to_thread(pause, browser_c)
            except DockerSandboxError:
                pause = None
        if pause is None:
            self._update_transport(
                profile_id,
                transport_state="recovering",
                last_error="browser_policy_isolation_failed",
                last_error_at=self._now_iso(),
            )
            return
        self._policy_paused[(profile_id, instance_id)] = time.monotonic()
        logger.warning(
            "Browser isolated by policy mechanism: profile=%s instance=%s "
            "reason=%s",
            profile_id,
            instance_id,
            error,
        )
        self._update_transport(
            profile_id,
            transport_state="failed",
            last_error=error,
            last_error_at=self._now_iso(),
        )

    async def _attempt_policy_resume(
        self,
        profile_id: str,
        session: ActiveSession,
        browser_c: Any,
        browser_spec: dict[str, Any],
    ) -> bool:
        """Try to resume a target this mechanism paused.

        Resume requires the live rules to verify against the current
        desired spec (one reinstall attempt is made when they do not);
        the caller guarantees the session is still the paused instance
        with desired=running.  Anything else stays paused.
        """
        instance_id = session.runtime_instance_id
        try:
            verified = await asyncio.to_thread(
                self.docker.verify_container_policy, browser_c, browser_spec
            )
        except DockerSandboxError:
            verified = False
        if not verified:
            reinstall = getattr(
                self.docker, "reinstall_container_policy", None
            )
            if reinstall is not None:
                try:
                    await asyncio.to_thread(reinstall, browser_c, browser_spec)
                    verified = await asyncio.to_thread(
                        self.docker.verify_container_policy,
                        browser_c,
                        browser_spec,
                    )
                except DockerSandboxError:
                    verified = False
        if not verified:
            self._update_transport(
                profile_id,
                transport_state="failed",
                last_error="browser_policy_isolated",
                last_error_at=self._now_iso(),
            )
            return False
        try:
            await asyncio.to_thread(self.docker.unpause_container, browser_c)
        except DockerSandboxError:
            self._update_transport(
                profile_id,
                transport_state="recovering",
                last_error="browser_policy_resume_failed",
                last_error_at=self._now_iso(),
            )
            return False
        self._policy_paused.pop((profile_id, instance_id), None)
        self._policy_unknown_since.pop((profile_id, instance_id, "browser"), None)
        logger.info(
            "Browser resumed after policy re-verification: profile=%s "
            "instance=%s",
            profile_id,
            instance_id,
        )
        return True

    async def note_policy_agent_event(self, profile_id: str) -> None:
        """Targeted Policy Agent repair after an Agent lifecycle event.

        Agent events never wake the full business scan (that would be
        self-exciting); they repair only the affected Profile's Agents.
        """
        session = self._sessions.get(profile_id)
        if session is None or self.is_profile_locked(profile_id):
            return
        ensure = getattr(self.docker, "ensure_policy_agent_for_container", None)
        if ensure is None:
            return
        objects = await asyncio.to_thread(
            self.docker.get_profile_containers, profile_id
        )
        # t097: only the Browser has a Policy Agent; Stream containers
        # never get one, so agent lifecycle events repair Browsers only.
        container = objects.get("browser")
        if container is not None:
            try:
                await asyncio.to_thread(ensure, container)
            except DockerSandboxError:
                logger.warning(
                    "Policy agent targeted repair failed: profile=%s role=%s",
                    profile_id,
                    "browser",
                )

    async def _converge_session(
        self,
        profile_id: str,
        session: ActiveSession,
        scan_roles: dict[str, Any],
    ) -> None:
        """Steady-state convergence for a running pair (t026 AC-002..008).

        Runs inside the existing reconciliation pass while the profile is
        not operation-locked. Only the drifted layer is repaired: media
        attachment and Stream policy/registration problems are Stream-only
        fixes; a Browser policy drift fails closed and is reported, never
        torn down from here.
        """
        instance_id = session.runtime_instance_id
        stream_role = scan_roles.get("stream")
        self._update_transport(
            profile_id,
            runtime_instance_id=instance_id,
            browser_state=(
                "running" if scan_roles["browser"]["status"] == "running" else "error"
            ),
            stream_state=(
                "running"
                if stream_role and stream_role["status"] == "running"
                else ("stopped" if self.stream_on_demand and stream_role is None else "error")
            ),
            config_version=session.config_version,
            protocol_version="v2",
        )
        objects = await asyncio.to_thread(
            self.docker.get_profile_containers, profile_id
        )
        browser_c = objects.get("browser")
        stream_c = objects.get("stream")
        if browser_c is None:
            return
        # Stream egress is installed at the media bridge before startup.
        # Always verify Browser Policy Agent even when Stream is idle-absent.
        browser_spec = await asyncio.to_thread(
            self.docker.browser_policy_spec, profile_id, browser_c
        )
        if (profile_id, instance_id) in self._policy_paused:
            if session.desired_state != "running":
                self._update_transport(
                    profile_id,
                    transport_state="failed",
                    last_error="browser_policy_isolated",
                    last_error_at=self._now_iso(),
                )
                return
            if not await self._attempt_policy_resume(
                profile_id, session, browser_c, browser_spec
            ):
                return
        else:
            try:
                browser_policy_ok = await self._verify_with_agent_recovery(
                    profile_id, instance_id, "browser", browser_c, browser_spec
                )
            except DockerSandboxError:
                if self._policy_unknown_expired(
                    profile_id, instance_id, "browser"
                ):
                    await self._isolate_browser(
                        profile_id,
                        instance_id,
                        browser_c,
                        "browser_policy_unverifiable",
                    )
                else:
                    self._update_transport(
                        profile_id,
                        transport_state="recovering",
                        last_error="policy_verify_unavailable",
                        last_error_at=self._now_iso(),
                    )
                return
            if not browser_policy_ok:
                key = (profile_id, instance_id)
                if key not in self._policy_fail_closed:
                    try:
                        await asyncio.to_thread(
                            self.docker.fail_close_container, browser_c
                        )
                    except DockerSandboxError:
                        logger.warning(
                            "Browser fail-close failed; isolating: "
                            "profile=%s",
                            profile_id,
                        )
                        await self._isolate_browser(
                            profile_id,
                            instance_id,
                            browser_c,
                            "browser_policy_drift",
                        )
                        return
                    self._policy_fail_closed.add(key)
                self._update_transport(
                    profile_id,
                    transport_state="failed",
                    last_error="browser_policy_drift",
                    last_error_at=self._now_iso(),
                )
                return
        if stream_c is None:
            if self.stream_on_demand and not self.get_consumer_interest(profile_id).wants_media:
                self._update_transport(
                    profile_id,
                    stream_state="stopped",
                    transport_state="ready",
                    last_error=None,
                    rejection_code=None,
                )
            return
        attachment = await self._ensure_media_attachment(
            profile_id, instance_id
        )
        if attachment.status == MEDIA_ATTACH_INSPECT_FAILED:
            self._update_transport(
                profile_id,
                transport_state="failed",
                last_error="media_inspect_failed",
                last_error_at=self._now_iso(),
            )
            return
        media = attachment.media or {}
        if attachment.status == MEDIA_ATTACH_DRIFT:
            if self._stream_replacement_allowed(profile_id, instance_id):
                logger.warning(
                    "Stream-only replacement: media_network_drift profile=%s "
                    "instance=%s exists=%s conforms=%s",
                    profile_id,
                    instance_id,
                    media.get("exists"),
                    media.get("conforms"),
                )
                await self._replace_stream_if_needed(
                    profile_id, session, rebuild_network=True
                )
            else:
                self._update_transport(
                    profile_id,
                    transport_state="failed",
                    last_error="media_network_drift",
                    last_error_at=self._now_iso(),
                )
            return
        if attachment.status == MEDIA_ATTACH_GATEWAY_MISSING:
            if self._should_drop_registration_on_gateway_outage(
                self._registration.get(profile_id)
            ):
                self._registration.pop(profile_id, None)
            self._update_transport(
                profile_id,
                transport_state="recovering",
                last_error="gateway_missing",
                last_error_at=self._now_iso(),
            )
            return
        if attachment.status == MEDIA_ATTACH_FAILED:
            self._update_transport(
                profile_id,
                transport_state="failed",
                last_error="media_attach_failed",
                last_error_at=self._now_iso(),
            )
            return
        if self.gateway_control is None:
            self._update_transport(profile_id, transport_state="unknown")
            return
        registered = await self.gateway_control.agent_registered(
            profile_id, instance_id
        )
        if registered is None:
            # t091 / t055 A7: symmetric with gateway_missing — preserve live
            # `known=True` and restore-armed sessions; drop unconfirmed stale losses.
            if self._should_drop_registration_on_gateway_outage(
                self._registration.get(profile_id)
            ):
                self._registration.pop(profile_id, None)
            self._update_transport(
                profile_id,
                transport_state="recovering",
                last_error="gateway_unreachable",
                last_error_at=self._now_iso(),
            )
            return
        status = await self.gateway_control.registration_status(profile_id)
        if status is not None:
            self._update_transport(
                profile_id,
                agent_build_id=status.get("agent_build_id"),
                gateway_build_id=status.get("gateway_build_id"),
                selkies_version=status.get("selkies_version"),
            )
        if registered:
            self._registration[profile_id] = RegistrationState(known=True)
            self._update_transport(
                profile_id,
                transport_state="ready",
                last_registered_at=self._now_iso(),
                last_error=None,
                rejection_code=None,
            )
            return
        state = self._registration.get(profile_id)
        previously_known = state.known if state is not None else False
        if state is None:
            state = RegistrationState()
            self._registration[profile_id] = state
        state.known = False
        rejection = (status or {}).get("rejection") or {}
        rejection_code = rejection.get("code")
        if (status or {}).get("rejection_runtime_instance_id") != instance_id:
            rejection_code = None
        if rejection_code in self._NON_FIXABLE_REJECTION_CODES:
            self._update_transport(
                profile_id,
                transport_state="failed",
                last_error=f"registration_rejected:{rejection_code}",
                rejection_code=rejection_code,
                last_error_at=self._now_iso(),
            )
            return
        if (
            previously_known or state.lost_at is not None
        ) and self._within_registration_recovery_grace(profile_id):
            self._update_transport(
                profile_id,
                transport_state="recovering",
                last_error="registration_recovery_grace",
                last_error_at=self._now_iso(),
            )
            return
        if self._stream_replacement_allowed(profile_id, instance_id):
            logger.warning(
                "Stream-only replacement: stream_unregistered profile=%s "
                "instance=%s rejection=%s",
                profile_id,
                instance_id,
                rejection_code,
            )
            await self._replace_stream_if_needed(
                profile_id, session, rebuild_network=False
            )
        else:
            self._update_transport(
                profile_id,
                transport_state="failed",
                last_error="stream_unregistered",
                rejection_code=rejection_code,
                last_error_at=self._now_iso(),
            )

    async def _replace_stream_only(
        self,
        profile_id: str,
        session: ActiveSession,
        *,
        rebuild_network: bool,
    ) -> bool:
        """Rebuild only the Stream layer of a running pair.

        The Browser container, IPC/X11 endpoints, Profile data, runtime
        instance and ports are untouched. When the media network itself
        drifted from the fixed-endpoint spec it is rebuilt first (which
        briefly detaches the Gateway); the Stream is then recreated
        against the same instance secret and Selkies credential files.
        """
        instance_id = session.runtime_instance_id
        # AC-008: a missing Gateway is never a reason to tear down the
        # Stream. Resolve it before touching anything; only a reachable
        # replacement target justifies the rebuild below.
        gateway_id = await asyncio.to_thread(self._resolve_gateway_id)
        if gateway_id is None and (
            self.gateway_container_id is not None
            or getattr(self.docker, "resolve_gateway_container_id", None) is not None
            or not self.gateway_url
        ):
            self._update_transport(
                profile_id,
                transport_state="recovering",
                last_error="gateway_missing",
                last_error_at=self._now_iso(),
            )
            return False
        self._update_transport(
            profile_id,
            transport_state="recovering",
            stream_state="stopped",
            last_error="stream_replacement",
            last_error_at=self._now_iso(),
        )
        validator = self.docker.validator
        start_attempted = False
        try:
            stream_name = self.docker.get_stream_container_name(profile_id)
            await asyncio.to_thread(
                self.docker.cleanup_container_by_name, stream_name
            )
            attach: dict[str, Any] | None = None
            if gateway_id is not None:
                if rebuild_network:
                    # The Browser stays attached throughout: the adapter
                    # disconnects/reconnects endpoints around the rebuild
                    # (cleanup_network_by_name rightly refuses this with
                    # runtime containers attached).
                    await asyncio.to_thread(
                        self.docker.rebuild_media_network, profile_id
                    )
                attach = await asyncio.to_thread(
                    self.docker.attach_profile_infrastructure,
                    profile_id,
                    gateway_id,
                    gateway_port=self.gateway_port,
                )
            dirs = {
                "runtime": validator.get_runtime_dir(profile_id),
                "secret": validator.get_secret_dir(profile_id),
            }
            secret_file, selkies_file = self._prepare_stream_secrets(
                profile_id, instance_id, overwrite_agent_secret=False
            )
            objects = await asyncio.to_thread(
                self.docker.get_profile_containers, profile_id
            )
            browser_container = objects.get("browser")
            if browser_container is None:
                self._update_transport(
                    profile_id,
                    transport_state="failed",
                    last_error="browser_missing",
                    last_error_at=self._now_iso(),
                )
                return False
            stream_kwargs: dict[str, Any] = {
                "profile_id": profile_id,
                "runtime_instance_id": instance_id,
                "browser_container_name": browser_container.name,
                "udp_mux_port": session.udp_mux_port,
                "gateway_url": (attach.get("gateway_url") if attach else None)
                or self.gateway_url,
                "agent_secret_path": secret_file,
                "selkies_tokens_path": selkies_file,
                "snapshot_json_path": dirs["runtime"] / "snapshot.json",
                "gateway_port": self.gateway_port,
            }
            # A missing Stream for fresh demand consumes budget only when
            # the start actually fails. Replacing an existing Stream counts
            # every attempt, because a Docker success that leaves the Stream
            # unregistered is still a replacement failure loop.
            replacing_existing = session.stream_container_id is not None
            if not self._stream_replacement_allowed(profile_id, instance_id):
                self._update_transport(
                    profile_id,
                    transport_state="failed",
                    stream_state="stopped",
                    last_error="stream_replacement_budget_exhausted",
                    last_error_at=self._now_iso(),
                )
                return False
            if replacing_existing:
                self._record_stream_replacement(profile_id, instance_id)
            # The Stream UDP mux binds loopback only (t054): there is no
            # runtime binding to carry here.
            start_attempted = True
            stream_container = await self.docker.start_stream_container(
                **stream_kwargs
            )
            session.stream_container_id = stream_container.id
            self._record_stream_transition(profile_id)
            self._update_transport(
                profile_id,
                stream_state="running",
                gateway_endpoint=attach.get("gateway_ip") if attach else None,
                last_attached_at=self._now_iso(),
            )
            return True
        except (DockerSandboxError, OSError, ValueError) as exc:
            if start_attempted and not replacing_existing:
                self._record_stream_replacement(profile_id, instance_id)
            logger.warning(
                "Stream-only replacement failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
            self._update_transport(
                profile_id,
                transport_state="failed",
                last_error=f"stream_replacement_failed:{type(exc).__name__}",
                last_error_at=self._now_iso(),
            )
            return False

    async def _recover_attachment_offline(
        self, profile_id: str, scan_instance_id: str | None = None
    ) -> None:
        """API-offline recovery (t026 AC-006): re-attach media only.

        Lifecycle and session state are never touched here; the profile
        is re-attached by label/instance consistency so viewers recover
        once the Gateway path is whole again. Instance consistency
        comes from the tracked session when one exists, otherwise from
        the scan's label-verified pair the caller already
        integrity-checked — a Supervisor restart must not strand
        existing sandboxes.
        """
        session = self._sessions.get(profile_id)
        instance_id = (
            session.runtime_instance_id
            if session is not None
            else scan_instance_id
        )
        if instance_id is None:
            return
        outcome = await self._ensure_media_attachment(profile_id, instance_id)
        # t055 A6: consume the return value; a non-OK status is logged
        # (rate-limited per profile) instead of being silently dropped.
        if outcome.status != MEDIA_ATTACH_OK:
            now = time.monotonic()
            last = self._offline_attach_log_at.get(profile_id)
            if last is None or now - last >= self._OFFLINE_ATTACH_LOG_INTERVAL_SEC:
                self._offline_attach_log_at[profile_id] = now
                logger.warning(
                    "Offline attachment recovery: profile=%s status=%s",
                    profile_id,
                    outcome.status,
                )

    async def reconcile_all(self) -> ReconcileAllResponse:
        """One full convergence pass over every live pair (t026 AC-009)."""
        scanned = await self.scan_and_reconcile_existing()
        return ReconcileAllResponse(
            scanned=len(scanned),
            profiles=sorted({item["profile_id"] for item in scanned}),
        )

    async def readiness(self) -> ReadinessResponse:
        """Deployment readiness over every desired=running Profile.

        Any unknown (API unreachable, no session, unverifiable policy or
        registration) makes the result not ready; the response carries
        per-Profile redacted diagnostics instead of a bare boolean.
        """
        # t083: readiness reads the maintained state cache — never a
        # live per-Profile probe.  An unauthoritative cache (API state
        # unknown) is an explicit not-ready, never a guessed ready.
        profiles = await self._state_entries()
        if profiles is None:
            return ReadinessResponse(
                ready=False,
                reason="api_state_unknown",
            )
        results: list[ProfileReadiness] = []
        for entry in profiles:
            profile_id = entry.get("id") or entry.get("profile_id")
            if not profile_id:
                continue
            runtime = entry
            if runtime.get("desired_state") != "running":
                continue
            try:
                results.append(
                    await self._profile_readiness(profile_id, runtime)
                )
            except Exception as exc:  # noqa: BLE001 - one Profile's Docker failure must not 500 the whole readiness view (AC-009)
                results.append(
                    ProfileReadiness(
                        profile_id=profile_id,
                        ready=False,
                        checks={"instance": None},
                        diagnostics=[
                            f"readiness_check_failed:{type(exc).__name__}"
                        ],
                    )
                )
        return ReadinessResponse(
            ready=all(item.ready for item in results),
            profiles=results,
        )

    async def _profile_readiness(
        self, profile_id: str, runtime: dict[str, Any]
    ) -> ProfileReadiness:
        instance_id = runtime.get("runtime_instance_id")
        checks: dict[str, bool | None] = {}
        diagnostics: list[str] = []
        session = self._sessions.get(profile_id)
        checks["instance"] = bool(
            session is not None and session.runtime_instance_id == instance_id
        )
        if not checks["instance"]:
            diagnostics.append("session_instance_mismatch")
        roles: dict[str, Any] | None = None
        if session is not None:
            roles = await asyncio.to_thread(
                self.docker.get_profile_containers, profile_id
            )
        checks["browser"] = bool(
            roles
            and roles.get("browser") is not None
            and roles["browser"].status == "running"
        )
        has_stream_container = bool(
            roles and roles.get("stream") is not None
        )
        stream_demanded = (
            not self.stream_on_demand
            or self.get_consumer_interest(profile_id).wants_media
        )
        if (
            self.stream_on_demand
            and not stream_demanded
            and not has_stream_container
            and (session is None or session.stream_container_id is None)
        ):
            # t113 AC-004: pure-browser runtime with zero media demand is
            # ready once browser, network attach, and policy checks pass.
            checks["stream"] = True
            checks["registration"] = True
        else:
            checks["stream"] = bool(
                roles
                and roles.get("stream") is not None
                and roles["stream"].status == "running"
            )
            if self.gateway_control is not None and instance_id:
                registered = await self.gateway_control.agent_registered(
                    profile_id, instance_id
                )
                checks["registration"] = registered
                if registered is None:
                    diagnostics.append("registration_unverifiable")
                elif registered is not True:
                    diagnostics.append("agent_not_registered")
            else:
                checks["registration"] = None
                diagnostics.append("registration_unverifiable")
        media = await asyncio.to_thread(
            self.docker.inspect_media_network, profile_id
        )
        gateway_id = await asyncio.to_thread(self._resolve_gateway_id)
        checks["attach"] = bool(
            media["conforms"]
            and gateway_id is not None
            and media["gateway_attached_id"] == gateway_id
        )
        if not checks["attach"]:
            diagnostics.append("gateway_not_attached_at_fixed_endpoint")
        if roles and roles.get("browser") is not None and session is not None:
            try:
                # This check is for the Browser Policy Agent. Stream uses
                # the bridge ACL installed at creation or Supervisor startup.
                browser_spec = await asyncio.to_thread(
                    self.docker.browser_policy_spec, profile_id, roles["browser"]
                )
                browser_ok = await asyncio.to_thread(
                    self.docker.verify_container_policy,
                    roles["browser"],
                    browser_spec,
                )
                checks["policy"] = bool(browser_ok)
            except DockerSandboxError:
                checks["policy"] = None
                diagnostics.append("policy_verify_unavailable")
        else:
            checks["policy"] = None
            diagnostics.append("policy_unverifiable")
        ready = all(value is True for value in checks.values())
        return ProfileReadiness(
            profile_id=profile_id,
            runtime_instance_id=instance_id,
            ready=ready,
            checks=checks,
            diagnostics=diagnostics,
        )

    async def _reserve_ports_from_docker_facts(
        self, containers: list[dict[str, Any]]
    ) -> None:
        client = getattr(self.docker, "client", None)
        api = getattr(client, "api", None) if client is not None else None
        inspect = getattr(api, "inspect_container", None) if api is not None else None
        unresolved: set[str] = set()
        for item in containers:
            if item.get("role") != "stream":
                continue
            pid = item.get("profile_id")
            if not isinstance(pid, str) or not pid:
                continue
            port = None
            if inspect is not None:
                try:
                    data = await asyncio.to_thread(inspect, item["id"])
                    bindings = (
                        (data.get("HostConfig", {}) or {}).get("PortBindings", {})
                        or {}
                    )
                    for key, value in bindings.items():
                        if key.endswith("/udp") and value:
                            port = int(value[0]["HostPort"])
                            break
                except Exception as exc:  # noqa: BLE001 - one unreadable binding must not abort the scan
                    logger.warning(
                        "Stream port evidence unavailable: container=%s "
                        "error_type=%s",
                        item.get("id"),
                        type(exc).__name__,
                    )
            if port is None:
                session = self._sessions.get(pid)
                if session is not None:
                    port = session.udp_mux_port
            if port is None:
                port = self.ports.get_port(pid)
            if port is None:
                logger.warning(
                    "Stream port evidence unverifiable; resource retained: "
                    "profile=%s",
                    pid,
                )
                unresolved.add(pid)
                continue
            try:
                await self.ports.restore(pid, port)
            except ValueError as exc:
                logger.warning(
                    "Stream port reservation conflict: profile=%s error_type=%s",
                    pid,
                    type(exc).__name__,
                )
                unresolved.add(pid)
        await self.ports.sync_pending(unresolved)

    async def _confirm_sandbox_gone(self, profile_id: str) -> bool:
        try:
            containers = await asyncio.to_thread(
                self.docker.scan_active_containers
            )
        except Exception as exc:  # noqa: BLE001 - unverifiable removal keeps the port reserved
            logger.warning(
                "Sandbox removal verification unavailable: profile=%s "
                "error_type=%s",
                profile_id,
                type(exc).__name__,
            )
            return False
        return not any(
            item.get("profile_id") == profile_id
            and item.get("role") in ("browser", "stream")
            for item in containers
        )

    async def scan_and_reconcile_existing(self) -> list[dict[str, Any]]:
        """Reconcile Docker labels and ports with authenticated API state."""
        scan_started_at = time.monotonic()
        containers = await asyncio.to_thread(self.docker.scan_active_containers)
        logger.info(f"Container scan found {len(containers)} containers.")
        await self._reserve_ports_from_docker_facts(containers)

        profiles_found: dict[str, dict[str, Any]] = {}
        for c in containers:
            pid = c.get("profile_id")
            role = c.get("role")
            if pid and role:
                profiles_found.setdefault(pid, {})[role] = c

        for pid, roles in profiles_found.items():
            try:
                await self._reconcile_profile(
                    pid, roles, scan_started_at=scan_started_at
                )
            except DockerException as exc:
                if not isinstance(exc, APIError):
                    raise
                logger.warning(
                    "Profile reconciliation failed: profile=%s error_type=%s",
                    pid,
                    type(exc).__name__,
                )
            except Exception as exc:  # noqa: BLE001 - one Profile failure must not block the others
                logger.warning(
                    "Profile reconciliation failed: profile=%s error_type=%s",
                    pid,
                    type(exc).__name__,
                )
        for item in containers:
            if item.get("role") == "stream":
                state = self._registration.get(item.get("profile_id"))
                if state is not None:
                    item["registered"] = state.known
        return containers

    async def _reconcile_profile(
        self,
        pid: str,
        roles: dict[str, Any],
        *,
        scan_started_at: float | None = None,
    ) -> None:
        """Reconcile one Profile; callers isolate failures per Profile."""
        if self._profile_locks.is_locked(pid):
            return
        b_c = roles.get("browser")
        s_c = roles.get("stream")

        # Integrity check: the Browser anchors the pair. A missing
        # Stream is a convergence target (AC-008), not a reason to
        # retain silently — it is handled once the API confirms the
        # desired state and the tracked session below.
        if not b_c:
            logger.warning(
                "Incomplete sandbox retained: profile=%s browser=%s stream=%s",
                pid,
                bool(b_c),
                bool(s_c),
            )
            return

        # Integrity check: instance_id on both containers must match
        b_inst = b_c.get("instance_id")
        s_inst = s_c.get("instance_id") if s_c else b_inst
        if not b_inst or b_inst != s_inst:
            logger.warning(
                "Sandbox instance mismatch: profile=%s browser=%s stream=%s",
                pid,
                b_inst,
                s_inst,
            )
            return

        # t083: desired state comes from the minimal state cache, not
        # a per-Profile HTTP read.  An unauthoritative cache keeps the
        # former API-unreachable posture (attachment recovery only,
        # lifecycle never touched); a Profile absent from an
        # authoritative snapshot is retained, never torn down on
        # unknown state.
        rt = await self._state_entry(pid)
        if rt is None:
            if self.state_cache.authoritative():
                # Absent from an authoritative snapshot: the Profile
                # was deleted from the API (the former 404 branch).
                logger.info(
                    "Cleaning orphan sandbox after API state absence: "
                    "profile=%s",
                    pid,
                )
                self._forget_preview_state(pid)
                await self.docker.teardown_profile(pid)
                if await self._confirm_sandbox_gone(pid):
                    await self.ports.release(pid)
                    self._sessions.pop(pid, None)
                else:
                    logger.warning(
                        "Orphan sandbox removal unverified; port retained "
                        "pending cleanup: profile=%s",
                        pid,
                    )
            else:
                logger.warning("API unavailable; retaining profile=%s", pid)
                # t026 AC-006: while the API is unreachable, only the
                # media attachment may be recovered; lifecycle is never
                # touched.  The pair's labels/instance consistency was
                # verified above, so recovery does not depend on an
                # in-memory session.
                await self._recover_attachment_offline(pid, b_inst)
            return

        if rt is not None:
            if self._profile_locks.is_locked(pid):
                return
            desired = rt.get("desired_state", "stopped")
            desired_source = rt.get("desired_state_source", "manual")
            if desired == "stopped" and desired_source != "idle_sleep":
                self._manual_stopped_profiles.add(pid)
            elif desired == "running":
                self._manual_stopped_profiles.discard(pid)
            api_inst = rt.get("runtime_instance_id")
            session = self._sessions.get(pid)
            bound_version = int(
                rt.get("config_version", b_c.get("config_version", 1))
            )

            # Fence check: if API instance does not match container instance
            if desired == "running" and api_inst != b_inst:
                # If API already released runtime_instance_id while an already
                # locally-terminated normal-exit generation still sits uncleaned,
                # finish reclaiming the exited sandbox instead of wedging.
                normal_exit_terminated = (
                    self._native_terminal_observation(pid, b_inst, bound_version)
                    == ("stopped", "normal_exit")
                    or (
                        session is not None
                        and session.runtime_instance_id == b_inst
                        and session.observed_state == "stopped"
                        and session.desired_state == "stopped"
                    )
                )
                if api_inst is None and normal_exit_terminated:
                    logger.info(
                        "Reclaiming terminated normal-exit sandbox before unbound start: "
                        "profile=%s instance=%s",
                        pid,
                        b_inst,
                    )
                    await self.stop_profile(
                        pid,
                        expected_instance=b_inst,
                        operation_id=f"reconcile_normal_exit:{pid}:{b_inst}",
                    )
                    return
                logger.warning(
                    "Instance fence mismatch: profile=%s docker=%s api=%s",
                    pid,
                    b_inst,
                    api_inst,
                )
                return
            if (
                desired == "running"
                and s_c is None
                and session is not None
                and session.runtime_instance_id == b_inst
            ):
                if (
                    self.stream_on_demand
                    and session.stream_container_id is None
                    and not self.get_consumer_interest(pid).wants_media
                ):
                    obs = await self._reconcile_instance_observation(
                        pid, b_inst, bound_version, container_status=b_c.get("status")
                    )
                    if obs == "running" and session.observed_state in ("error", "starting"):
                        session.observed_state = "running"
                        self._terminal_observations = {
                            item
                            for item in self._terminal_observations
                            if not (item[0] == pid and item[1] == b_inst)
                        }
                    if session.observed_state == "running" and b_c["status"] == "running":
                        if await self._repair_media_topology_serialized(pid, session):
                            await self._converge_session(pid, session, roles)
                    return
                # Stream demanded (or always-on mode): rebuild only Stream.
                rebuild_network = False
                try:
                    media = await asyncio.to_thread(
                        self.docker.inspect_media_network, pid
                    )
                    rebuild_network = not (
                        media.get("exists") and media.get("conforms")
                    )
                except DockerSandboxError:
                    rebuild_network = False
                if not self._stream_replacement_allowed(pid, b_inst):
                    if rebuild_network:
                        # Topology repair does not consume the Stream start
                        # budget; give the zero-demand repair path a chance
                        # even when the 300s start window is exhausted.
                        await self._repair_media_topology_serialized(pid, session)
                    self._update_transport(
                        pid,
                        transport_state="failed",
                        stream_state="missing",
                        last_error="stream_missing_budget_exhausted",
                        last_error_at=self._now_iso(),
                    )
                    return
                await self._replace_stream_if_needed(
                    pid,
                    session,
                    rebuild_network=rebuild_network,
                    scan_started_at=scan_started_at,
                )
                return
            if s_c is None:
                if (
                    desired == "running"
                    and self.stream_on_demand
                    and not self.get_consumer_interest(pid).wants_media
                ):
                    # t113 AC-004: restore a pure-browser runtime after
                    # Supervisor restart without creating any Stream container.
                    obs = await self._reconcile_instance_observation(
                        pid, b_inst, bound_version, container_status=b_c.get("status")
                    )
                    if obs in ("stopped", "error"):
                        return
                    port = await self.ports.allocate(pid)
                    restored_state = (
                        "paused"
                        if b_c.get("status") == "paused"
                        else ("running" if obs == "running" else "starting")
                    )
                    self._sessions[pid] = ActiveSession(
                        profile_id=pid,
                        runtime_instance_id=b_inst,
                        config_version=bound_version,
                        udp_mux_port=port,
                        browser_container_id=b_c.get("id") or "",
                        stream_container_id=None,
                        desired_state="running",
                        observed_state=restored_state,
                    )
                    if b_c.get("status") == "paused":
                        self._policy_paused[(pid, b_inst)] = time.monotonic()
                    if self._sessions[pid].observed_state == "running":
                        if not await self._repair_media_topology_serialized(
                            pid, self._sessions[pid]
                        ):
                            return
                    await self._converge_session(pid, self._sessions[pid], roles)
                    return
                if desired != "stopped":
                    logger.warning(
                        "Stream missing without tracked session; retained: "
                        "profile=%s",
                        pid,
                    )
                    return
            if desired == "running":
                obs = await self._reconcile_instance_observation(
                    pid, b_inst, bound_version, container_status=b_c.get("status")
                )
                if obs in ("stopped", "error"):
                    return
                if (
                    obs == "running"
                    and session is not None
                    and session.runtime_instance_id == b_inst
                    and session.observed_state in ("error", "starting")
                ):
                    # Release a locally latched container_exit error, or
                    # confirm a restored session whose health was unknown
                    # (t055 A7: restore presets "starting", never
                    # "running"): the authoritative observation (Browser
                    # running + Agent health for this very instance)
                    # supersedes it. Without the release, the
                    # same-instance branch below can neither report
                    # running nor converge again for this instance
                    # (t026_code_f014). The terminal-observation dedupe
                    # key goes with the release: the generation
                    # demonstrably did not terminate, so a later terminal
                    # fact for this same instance must be reportable
                    # again (t026_code_f015).
                    session.observed_state = "running"
                    self._terminal_observations = {
                        item
                        for item in self._terminal_observations
                        if not (item[0] == pid and item[1] == b_inst)
                    }

            if (
                desired == "running"
                and session is not None
                and session.runtime_instance_id == b_inst
            ):
                # Same generation is already tracked. Docker "running" must
                # never overwrite an error observation from the Agent.
                if any(item["status"] != "running" for item in (b_c, s_c)):
                    if (
                        (pid, b_inst) in self._policy_paused
                        and b_c["status"] == "paused"
                        and s_c["status"] == "running"
                    ):
                        # t082: this mechanism paused the Browser for
                        # policy isolation.  Convergence owns its
                        # verified resume; the pause is not a container
                        # exit and must never be reported as one.
                        await self._converge_session(pid, session, roles)
                        return
                    if (
                        (pid, b_inst) in self._policy_paused
                        and b_c["status"] == "paused"
                        and s_c["status"] != "running"
                        and self._stream_replacement_allowed(pid, b_inst)
                    ):
                        # t082: while the Browser is policy-isolated,
                        # a lost Stream is still repaired Stream-only
                        # (bounded by the same replacement budget);
                        # the Browser stays paused and resumes through
                        # the verified path once the pair is whole.
                        await self._replace_stream_if_needed(
                            pid,
                            session,
                            rebuild_network=False,
                            scan_started_at=scan_started_at,
                        )
                        return
                    if (
                        b_c["status"] == "running"
                        and s_c["status"] != "running"
                        and self._stream_replacement_allowed(pid, b_inst)
                    ):
                        # AC-008: a stopped/exited Stream is repaired in
                        # place within the replacement budget; the
                        # running Browser and the pair are left alone
                        # instead of escalating to a whole-pair error.
                        await self._replace_stream_if_needed(
                            pid,
                            session,
                            rebuild_network=False,
                            scan_started_at=scan_started_at,
                        )
                        return
                    if session.observed_state != "error":
                        session.observed_state = "error"
                        await self.report_terminal_observation(
                            pid,
                            b_inst,
                            int(rt.get("config_version", session.config_version)),
                            observed_state="error",
                            reason="container_exit",
                        )
                elif (
                    session.observed_state == "running"
                    and rt.get("observed_state") != "running"
                ):
                    await self._report_observed(
                        pid,
                        b_inst,
                        "running",
                        int(rt.get("config_version", session.config_version)),
                    )
                if (
                    session.observed_state == "running"
                    and all(item["status"] == "running" for item in (b_c, s_c))
                ):
                    await self._converge_session(pid, session, roles)
                return

            if desired == "running" and any(
                item["status"] != "running" for item in (b_c, s_c)
            ):
                if not (
                    b_c["status"] == "paused" and s_c["status"] == "running"
                ):
                    await self.report_terminal_observation(
                        pid,
                        b_inst,
                        int(rt.get("config_version", b_c.get("config_version", 1))),
                        observed_state="error",
                        reason="container_exit",
                    )
                    return
                # t082: a paused Browser with a running Stream and no
                # tracked session is a policy isolation whose owner
                # process is gone.  Fall through to the restore flow
                # below, which re-registers the isolation ownership
                # and resumes only after re-verification — the pause
                # is never reported as a container exit.

            if desired == "stopped":
                await self._reconcile_stopped_intent(pid, rt, b_c, s_c, b_inst)
            else:
                # The per-container gate protects Browser. Stream is
                # guarded by the media bridge ACL before startup or adoption.
                if b_c.get("policy_ready") is not True:
                    first_seen = self._unprotected_since.setdefault(
                        pid, time.monotonic()
                    )
                    age = time.monotonic() - first_seen
                    if age < UNPROTECTED_SANDBOX_GRACE_SEC:
                        logger.warning(
                            "Unprotected sandbox awaiting policy: profile=%s "
                            "age=%.1fs",
                            pid,
                            age,
                        )
                        return
                    logger.error(
                        "Unprotected sandbox exceeded grace; tearing down: "
                        "profile=%s age=%.1fs",
                        pid,
                        age,
                    )
                    self._unprotected_since.pop(pid, None)
                    await self.disconnect_viewers(pid)
                    teardown_failed = False
                    try:
                        await self.docker.teardown_profile(pid)
                    except Exception as exc:  # noqa: BLE001 - unprotected sandbox teardown error isolated and logged
                        teardown_failed = True
                        logger.error(
                            "Unprotected sandbox teardown failed: profile=%s "
                            "error_type=%s",
                            pid,
                            type(exc).__name__,
                        )
                    if teardown_failed or not await self._confirm_sandbox_gone(pid):
                        logger.warning(
                            "Unprotected sandbox removal unverified; port "
                            "retained pending cleanup: profile=%s",
                            pid,
                        )
                        return
                    await self.ports.release(pid)
                    self._sessions.pop(pid, None)
                    self.forget_instance_events(pid, b_inst)
                    await self._report_observed(
                        pid,
                        b_inst,
                        "error",
                        int(rt.get("config_version", 1)),
                        reason="unprotected_sandbox",
                    )
                    return
                # t049: restoring an existing sandbox is a one-way,
                # deterministic flow. Instance consistency is already
                # established by the container labels above and the API
                # fence, so nothing here may depend on Gateway business
                # visibility or Agent registration: a rebuilt Gateway
                # that has not (re)seen the Agent yet reports 503, and
                # gating on that reading is what closed the upgrade
                # deadlock.
                # Restore UDP port from Stream container HostConfig port bindings
                actual_port = None
                try:
                    s_inspect = await asyncio.to_thread(
                        self.docker.client.api.inspect_container, s_c["id"]
                    )
                    port_bindings = s_inspect.get("HostConfig", {}).get(
                        "PortBindings", {}
                    )
                    for k, v in port_bindings.items():
                        if k.endswith("/udp") and v:
                            actual_port = int(v[0]["HostPort"])
                            break
                except Exception as e:  # noqa: BLE001 - stream port inspection failure logged before raising sandbox error
                    logger.warning(
                        "Stream port inspection failed: container=%s error_type=%s",
                        s_c["id"],
                        type(e).__name__,
                    )

                if actual_port:
                    port = await self.ports.restore(pid, actual_port)
                else:
                    raise DockerSandboxError(
                        "Existing Stream has no verified UDP mux mapping"
                    )

                if self._profile_locks.is_locked(pid):
                    return
                self._unprotected_since.pop(pid, None)
                logger.info(
                    "Restoring running session: profile=%s port=%s",
                    pid,
                    port,
                )
                self._sessions[pid] = ActiveSession(
                    profile_id=pid,
                    runtime_instance_id=b_inst,
                    config_version=rt.get("config_version", 1),
                    udp_mux_port=port,
                    browser_container_id=b_c["id"],
                    stream_container_id=s_c["id"],
                    desired_state="running",
                    # t055 A7: Agent health is unknown at restore time;
                    # never preset "running". Normal convergence upgrades
                    # this to "running" once health confirms it, and the
                    # CDP proxy rejects connections until then.
                    observed_state="starting",
                )
                # A freshly restored Supervisor has no registration
                # history, so treat the first unregistered reading as the
                # same recovery transient a live Supervisor sees after a
                # Gateway restart: arm the grace before converging, or the
                # next convergence would replace a Stream that only needs
                # the Gateway attachment repaired. The grace starts at
                # the restore time and is armed for this recovery only.
                self._registration[pid] = RegistrationState(
                    lost_at=time.monotonic(), recovery_armed=True
                )
                # Same pass convergence: the restored session immediately
                # converges transport topology (Gateway re-attachment)
                # rather than waiting for a later cycle.
                if b_c.get("status") == "paused":
                    # t082: nothing but this mechanism pauses a Browser
                    # (stop flows stop/remove containers; user intent
                    # arrives via the API, never as a docker pause).  A
                    # Browser found paused at restore time is an
                    # isolation whose ownership died with the previous
                    # Supervisor process: re-register it so convergence
                    # resumes it only after re-verification.
                    self._policy_paused[(pid, b_inst)] = time.monotonic()
                session = self._sessions[pid]
                await self._converge_session(pid, session, roles)

    def _quarantine_event_file(
        self, event_file: Path, profile_id: str, instance_id: str, reason: str
    ) -> bool:
        """Move an invalid journal file aside; True only when it landed.

        Callers advance the delivery cursor only on True: when the
        dead-letter move itself fails, the event stays pending (and keeps
        alarming on later scans) instead of being silently skipped past
        (review t022_code_f013).
        """
        try:
            target_dir = self.docker.validator.validate_safe_path(
                self.docker.validator.data_root
                / "quarantine"
                / "runtime-events"
                / profile_id
                / instance_id,
                allow_create=True,
            )
            target_dir.mkdir(parents=True, exist_ok=True)
            os.replace(event_file, target_dir / event_file.name)
            logger.warning(
                "Quarantined runtime event: profile=%s instance=%s reason=%s",
                profile_id,
                instance_id,
                reason,
            )
            return True
        except (OSError, PathSecurityError) as exc:
            logger.warning(
                "Runtime event quarantine failed: reason=%s error_type=%s",
                reason,
                type(exc).__name__,
            )
            return False

    @staticmethod
    def _parse_disk_event(data: Any, profile_id: str, instance_id: str) -> str | None:
        """Return a quarantine reason when the journal entry is not trustworthy."""
        if not isinstance(data, dict):
            return "not_object"
        try:
            record = RuntimeEventRecord.model_validate(data)
        except ValidationError:
            return "schema"
        if record.profile_id != profile_id:
            return "profile_mismatch"
        if record.runtime_instance_id != instance_id:
            return "instance_mismatch"
        if record.event_type == "exit" and record.exit_code is None:
            return "missing_exit_code"
        return None

    def _load_event_cursors(self) -> dict[str, dict[str, list]]:
        path = self.docker.validator.data_root / "control" / "event_cursors.json"
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return {}
            cursors: dict[str, dict[str, list]] = {}
            for profile_id, instances in raw.items():
                if not isinstance(instances, dict):
                    continue
                for instance_id, marker in instances.items():
                    if (
                        isinstance(marker, list)
                        and len(marker) == 2
                        and type(marker[0]) is int
                        and isinstance(marker[1], str)
                    ):
                        cursors.setdefault(str(profile_id), {})[
                            str(instance_id)
                        ] = marker
            return cursors
        except (OSError, ValueError, UnicodeError):
            logger.warning("Event cursor file unreadable; rebuilding from archives")
            return {}

    def _save_event_cursors(self) -> None:
        try:
            atomic_write_text(
                self._event_cursor_file,
                json.dumps(self._event_cursors),
                mode=0o600,
            )
        except OSError as exc:
            logger.warning(
                "Event cursor persistence failed: error_type=%s", type(exc).__name__
            )

    def _advance_event_cursor(
        self, profile_id: str, instance_id: str, marker: tuple[int, str]
    ) -> None:
        self._event_cursors.setdefault(profile_id, {})[instance_id] = list(marker)

    def _archive_event_file(
        self, event_file: Path, profile_id: str, instance_id: str
    ) -> None:
        """Move handled journals into a bounded per-instance archive."""
        try:
            archive = self.docker.validator.validate_safe_path(
                self.docker.validator.data_root
                / "runtime-events"
                / profile_id
                / "archive"
                / instance_id,
                allow_create=True,
            )
            archive.mkdir(parents=True, exist_ok=True)
            for directory in (archive.parent, archive):
                directory.chmod(0o750)
                self._assign_runtime_ownership(directory, "event archive directory")
            os.replace(event_file, archive / event_file.name)
            archived = sorted(
                archive.glob("*.json"), key=lambda p: p.stat().st_mtime_ns
            )
            for stale in archived[:-200]:
                stale.unlink(missing_ok=True)
        except (OSError, PathSecurityError) as exc:
            logger.warning(
                "Event archive failed: error_type=%s", type(exc).__name__
            )

    @staticmethod
    def _classify_native_exit(data: dict[str, Any]) -> tuple[str, str]:
        if (
            data.get("event_type") == "exit"
            and data.get("exit_code") == 0
            and data.get("exit_reason") == "normal"
        ):
            return ("stopped", "normal_exit")
        return ("error", "agent_exit")

    def _native_terminal_observation(
        self, profile_id: str, instance_id: str, config_version: int
    ) -> tuple[str, str] | None:
        return self._native_exit_instances.get(
            (profile_id, instance_id, config_version)
        )

    def forget_instance_events(
        self, profile_id: str, runtime_instance_id: str
    ) -> None:
        """Drop per-instance memory when a runtime generation ends."""
        self._forget_preview_state(profile_id)
        self._native_exit_instances = {
            key: value
            for key, value in self._native_exit_instances.items()
            # t055 A5: keys are (profile_id, instance_id, config_version);
            # drop only this instance's records, never the whole profile.
            if not (key[0] == profile_id and key[1] == runtime_instance_id)
        }
        self._terminal_observations = {
            item
            for item in self._terminal_observations
            if not (item[0] == profile_id and item[1] == runtime_instance_id)
        }
        instances = self._event_cursors.get(profile_id)
        if instances is not None:
            instances.pop(runtime_instance_id, None)
            if not instances:
                self._event_cursors.pop(profile_id, None)

    async def consume_disk_events(self) -> int:
        """Forward validated journals newer than the per-instance cursor."""
        total_forwarded = 0
        changed = False
        events_root = self.docker.validator.data_root / "runtime-events"
        if not events_root.is_dir():
            return 0
        for p_dir in events_root.iterdir():
            if not p_dir.is_dir():
                continue
            profile_id = p_dir.name
            runtime_events = p_dir / "events" / "runtime"

            def _marker(path: Path) -> tuple[int, str]:
                try:
                    return (path.stat().st_mtime_ns, path.name)
                except OSError:
                    return (0, path.name)

            for evt_file in sorted(runtime_events.glob("*/*.json"), key=_marker):
                instance_id = evt_file.parent.name
                try:
                    stat = evt_file.stat()
                except OSError:
                    continue
                marker = (stat.st_mtime_ns, evt_file.name)
                cursor = self._event_cursors.get(profile_id, {}).get(instance_id)
                if cursor is not None and marker <= (cursor[0], cursor[1]):
                    continue
                try:
                    self.docker.validator.validate_safe_path(evt_file)
                    data = json.loads(evt_file.read_text(encoding="utf-8"))
                except (OSError, ValueError, PathSecurityError, UnicodeError) as exc:
                    logger.warning(
                        "Disk event processing failed: error_type=%s",
                        type(exc).__name__,
                    )
                    if self._quarantine_event_file(
                        evt_file, profile_id, instance_id, "unreadable"
                    ):
                        self._advance_event_cursor(profile_id, instance_id, marker)
                        changed = True
                    continue

                invalid_reason = self._parse_disk_event(
                    data, profile_id, instance_id
                )
                if invalid_reason is not None:
                    if self._quarantine_event_file(
                        evt_file, profile_id, instance_id, invalid_reason
                    ):
                        self._advance_event_cursor(profile_id, instance_id, marker)
                        changed = True
                    continue

                etype = data["event_type"]
                ecode = data.get("exit_code")
                config_version = int(data.get("config_version", 1))

                if etype == "exit":
                    # A native exit journal is local truth: it must suppress
                    # synthetic Docker/missing exits even when the first
                    # upload is unavailable and the event stays queued
                    # (docs/specs/runtime_lifecycle.md).
                    self._native_exit_instances[
                        (profile_id, instance_id, config_version)
                    ] = self._classify_native_exit(data)

                evt_id = data.get("event_id", evt_file.stem)
                outcome = await self.events.emit_event_with_outcome(
                    event_id=evt_id,
                    profile_id=profile_id,
                    runtime_instance_id=instance_id,
                    event_type=etype,
                    exit_code=ecode,
                    exit_reason=data.get("exit_reason"),
                    config_version=config_version,
                    payload=data.get("payload", {}),
                    # Core owns the single dead letter (the journal
                    # original); the forwarder must not quarantine a
                    # second copy of the same event.
                    dead_letter_spool=False,
                )
                if outcome == REJECTED:
                    # Permanent semantic refusal: dead-letter the original
                    # file exactly once and persist the cursor past it, so it
                    # is never re-delivered. Diagnostic delivery must not
                    # advance business runtime state, so no observation
                    # reconciliation happens on this path. If the
                    # dead-letter move itself fails the cursor stays put
                    # and the event remains pending.
                    if self._quarantine_event_file(
                        evt_file, profile_id, instance_id, "rejected"
                    ):
                        self._advance_event_cursor(profile_id, instance_id, marker)
                        changed = True
                    continue
                if outcome != DELIVERED:
                    # Temporarily unavailable: stays pending for a later scan.
                    continue
                total_forwarded += 1
                if etype == "exit" and self._native_exit_instances.get(
                    (profile_id, instance_id, config_version)
                ) == ("stopped", "normal_exit"):
                    self._scan_requested = True
                await self._reconcile_instance_observation(
                    profile_id, instance_id, config_version
                )
                self._archive_event_file(evt_file, profile_id, instance_id)
                self._advance_event_cursor(profile_id, instance_id, marker)
                changed = True
        if changed:
            self._save_event_cursors()
        return total_forwarded

    async def _lookup_browser_container(
        self, profile_id: str, instance_id: str
    ) -> BrowserContainerLookup:
        """Locate this Profile's Browser sandbox by ownership labels.

        Unlike name-based lookup this works for restored and renamed
        sandboxes; unlike a blind first-container read it distinguishes a
        missing sandbox from another instance's sandbox (fence violation).
        Candidate ownership is filtered by labels; the per-launch runtime
        instance is then matched from each candidate's runtime
        configuration (``com.cbrowser.instance-id`` is the deployment
        identity, not the runtime session).
        """
        try:
            label_filters = [
                f"com.cbrowser.prefix={self.docker.resource_prefix}",
                f"com.cbrowser.profile-id={profile_id}",
                "com.cbrowser.role=browser",
            ]
            # A59/AC-021: when this deployment has an identity, only its
            # own sandboxes are candidates; another deployment's sandbox
            # is never even returned for the runtime instance comparison.
            if self.docker.deployment_instance_id:
                label_filters.append(
                    "com.cbrowser.instance-id="
                    f"{self.docker.deployment_instance_id}"
                )
            containers = await asyncio.to_thread(
                self.docker.client.containers.list,
                all=True,
                filters={"label": label_filters},
            )
        except Exception as exc:  # noqa: BLE001 - Docker facts unavailable: stay unresolved
            # t055 A8: the NotFound branch was unreachable (docker-py
            # list returns [] for a missing container, it never raises
            # NotFound), so it is deleted; any other failure is logged
            # with its type instead of being swallowed silently.
            logger.warning(
                "Browser container lookup failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
            return BrowserContainerLookup(_BROWSER_LOOKUP_UNKNOWN)
        if not containers:
            return BrowserContainerLookup(_BROWSER_MISSING)
        for container in containers:
            if container_runtime_instance_id(container) == instance_id:
                return BrowserContainerLookup(
                    _BROWSER_FOUND,
                    container_status=getattr(container, "status", None),
                    observed_instance_id=(instance_id,),
                )
        # t055 A8: report every foreign instance id, not just the first
        # container's, so the caller can tell several foreign instances
        # from one.
        observed = tuple(
            dict.fromkeys(
                filter(
                    None,
                    (
                        container_runtime_instance_id(container)
                        for container in containers
                    ),
                )
            )
        )
        return BrowserContainerLookup(
            _BROWSER_INSTANCE_MISMATCH, observed_instance_id=observed
        )

    async def _reconcile_instance_observation(
        self,
        profile_id: str,
        instance_id: str,
        config_version: int,
        *,
        container_status: str | None = None,
    ) -> str | None:
        """Query actual Docker / Agent state and report authoritative observation.

        Returns 'stopped', 'error', 'running', or None if unresolved / unacknowledged.
        """
        native = self._native_terminal_observation(
            profile_id, instance_id, config_version
        )
        if container_status is None:
            lookup = await self._lookup_browser_container(profile_id, instance_id)
            if lookup.outcome == _BROWSER_INSTANCE_MISMATCH:
                logger.warning(
                    "Container instance mismatch: profile=%s docker=%s expected=%s",
                    profile_id,
                    ", ".join(lookup.observed_instance_id or ()),
                    instance_id,
                )
                return None
            if lookup.outcome == _BROWSER_MISSING:
                container_status = "not_found"
            elif lookup.outcome == _BROWSER_FOUND:
                container_status = lookup.container_status
            else:
                container_status = None

        if container_status in ("exited", "dead", "not_found"):
            observed_state, reason = native or ("error", "container_exit")
            delivered = await self.report_terminal_observation(
                profile_id,
                instance_id,
                config_version,
                observed_state=observed_state,
                reason=reason,
            )
            return observed_state if delivered else None

        if container_status == "running":
            self._uds_instance_hints[profile_id] = instance_id
            try:
                health = await self._query_agent_health(profile_id)
            finally:
                self._uds_instance_hints.pop(profile_id, None)
            if health is None:
                return None
            if not (
                health.profile_id == profile_id
                and health.runtime_instance_id == instance_id
                and health.config_version == config_version
            ):
                logger.warning(
                    "Agent identity mismatch: profile=%s (expected %s) "
                    "instance=%s (expected %s) version=%s (expected %s)",
                    health.profile_id,
                    profile_id,
                    health.runtime_instance_id,
                    instance_id,
                    health.config_version,
                    config_version,
                )
                return None

            if is_normal_exit_health(health.details):
                logger.info(
                    "Normal Chrome exit verified via Agent UDS: profile=%s",
                    profile_id,
                )
                delivered = await self.report_terminal_observation(
                    profile_id,
                    instance_id,
                    config_version,
                    observed_state="stopped",
                    reason="normal_exit",
                )
                return "stopped" if delivered else None
            elif is_error_exit_health(health.details):
                exit_reason_map = {
                    "process_observation_lost": "process_lost",
                    FONT_SET_UNAVAILABLE: FONT_SET_UNAVAILABLE,
                    EXTENSION_UNAVAILABLE: EXTENSION_UNAVAILABLE,
                }
                reason = exit_reason_map.get(
                    str(health.details.get("exit_reason") or ""), "agent_exit"
                )
                delivered = await self.report_terminal_observation(
                    profile_id,
                    instance_id,
                    config_version,
                    observed_state="error",
                    reason=reason,
                )
                return "error" if delivered else None
            return "running"

        return None

    def _socket_root(self) -> Path:
        if self.socket_root is not None:
            return Path(self.socket_root)
        return Path(
            getattr(self.docker.validator, "socket_root", None)
            or resolve_socket_root()
        )

    def _instance_id(
        self, profile_id: str, runtime_instance_id: str | None
    ) -> str | None:
        if runtime_instance_id is not None:
            return runtime_instance_id
        hint = self._uds_instance_hints.get(profile_id)
        if hint is not None:
            return hint
        session = self.get_session(profile_id)
        return session.runtime_instance_id if session else None

    @asynccontextmanager
    async def _agent_uds_client(
        self, profile_id: str, runtime_instance_id: str | None = None
    ) -> AsyncIterator[httpx.AsyncClient | None]:
        """Yield an HTTP client bound to the runtime agent's bounded UDS root.

        Yields None when the managed socket does not exist. Directory-fd
        consistency and ownership checks replace the old proc/relative path
        shortening; callers own error mapping.
        """
        instance_id = self._instance_id(profile_id, runtime_instance_id)
        if instance_id is None:
            yield None
            return
        with managed_socket_target(
            self._socket_root(), profile_id, instance_id
        ) as uds_target:
            if not Path(uds_target).is_socket():
                yield None
                return
            transport = httpx.AsyncHTTPTransport(uds=uds_target)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://uds", timeout=2.0
            ) as client:
                yield client

    async def _query_agent_health(self, profile_id: str) -> HealthResponse | None:
        """Query Agent UDS /health; validate runtime path and reject if inaccessible."""
        try:
            async with self._agent_uds_client(profile_id) as client:
                if client is None:
                    return None
                resp = await client.get("/health")
                if resp.status_code != 200:
                    return None
                health = HealthResponse.model_validate(resp.json())
        except Exception as exc:  # noqa: BLE001 - agent UDS health query failure safely returns None
            logger.debug(
                "Agent health query failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
            return None
        await self._observe_preview_capture(profile_id, health)
        return health

    def _forget_preview_state(self, profile_id: str) -> None:
        self._preview_request_ids.pop(profile_id, None)
        self._preview_captured_at.pop(profile_id, None)
        self._preview_warning_at.pop(profile_id, None)
        self._pending_preview_ack.pop(profile_id, None)
        self._preview_ack_backoff.pop(profile_id, None)
        self._preview_interest_expiry.pop(profile_id, None)

    def _warn_preview_observation(self, profile_id: str, error_type: str) -> None:
        now = time.monotonic()
        last = self._preview_warning_at.get(profile_id)
        if last is None or now - last >= 30.0:
            self._preview_warning_at[profile_id] = now
            logger.warning(
                "Preview observation failed: profile=%s error_type=%s",
                profile_id,
                error_type,
            )

    def _seed_preview_watermark_from_entry(self, entry: dict[str, Any]) -> None:
        profile_id = entry.get("profile_id") or entry.get("id")
        captured_at = entry.get("preview_captured_at")
        if not isinstance(profile_id, str) or not profile_id:
            return
        if isinstance(captured_at, str) and captured_at:
            self._preview_captured_at[profile_id] = captured_at
            pending = self._pending_preview_ack.get(profile_id)
            if pending is not None and pending.captured_at == captured_at:
                self._pending_preview_ack.pop(profile_id, None)
                self._preview_ack_backoff.pop(profile_id, None)

    async def load_preview_watermarks(self) -> None:
        """t113 AC-002: restore persisted preview watermarks from the batch state
        protocol so a Supervisor restart never re-POSTs already-ACKed frames."""
        try:
            entries = await self._state_entries()
            if entries is None:
                await self.state_cache.sync_now()
                entries = await self._state_entries()
            if entries is None:
                return
            for entry in entries:
                self._seed_preview_watermark_from_entry(entry)
        except Exception as exc:  # noqa: BLE001 - restore is best-effort
            logger.warning(
                "Preview watermark restore failed: error_type=%s",
                type(exc).__name__,
            )

    def update_consumer_interest(
        self, profile_id: str, **signals: bool | None
    ) -> ConsumerInterest:
        """t113 AC-004/005: update one profile's consumer-interest signals."""
        interest = self._consumer_interest.get(profile_id, ConsumerInterest())
        for name, value in signals.items():
            interest = interest.with_signal(name, value)
        self._consumer_interest[profile_id] = interest
        self._consumer_revision[profile_id] = self._consumer_revision.get(profile_id, 0) + 1
        return interest

    def get_consumer_interest(self, profile_id: str) -> ConsumerInterest:
        return self._consumer_interest.get(profile_id, ConsumerInterest())

    def set_automation_interest(self, profile_id: str, active: bool | None) -> None:
        """t113 AC-008/011: feed CDP automation activity into the single
        consumer-interest source so throttling lifts for automation sessions."""
        self.update_consumer_interest(profile_id, automation=active)

    async def set_preview_interest(
        self,
        profile_id: str,
        active: bool | None,
        ttl_seconds: float | None = None,
    ) -> None:
        """t113 AC-003: propagate per-Profile preview interest to Browser Agent.

        The lease itself is owned here as well as in the API: an API restart
        must not leave a permanent ``preview=True`` signal that prevents idle
        sleep. A missing TTL uses the same bounded default as the API.
        """
        self.update_consumer_interest(profile_id, preview=active)
        if active:
            ttl = 30.0 if ttl_seconds is None else max(1.0, float(ttl_seconds))
            self._preview_interest_expiry[profile_id] = time.monotonic() + ttl
        else:
            self._preview_interest_expiry.pop(profile_id, None)
        session = self._sessions.get(profile_id)
        if session is None or session.observed_state != "running":
            return
        control = ControlRequest(
            action="preview_interest",
            params={"active": bool(active)},
        ).model_dump()
        try:
            async with self._agent_uds_client(profile_id) as client:
                if client is not None:
                    await client.post("/control", json=control)
        except Exception as exc:  # noqa: BLE001 - best-effort control signal
            logger.debug(
                "Preview interest forward failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
        await self.sync_consumer_browser_state(profile_id)

    async def sync_consumer_browser_state(self, profile_id: str) -> None:
        """t113 AC-008: freeze/throttle idle Chrome pages; unfreeze immediately on consumer arrival."""
        session = self._sessions.get(profile_id)
        if session is None or session.observed_state != "running":
            return
        active = bool(self.get_consumer_interest(profile_id).has_consumer)
        key = (profile_id, session.runtime_instance_id)
        if self._browser_consumer_active.get(key) is active:
            return
        control = ControlRequest(
            action="consumer_state",
            params={"active": active},
        ).model_dump()
        try:
            async with self._agent_uds_client(profile_id) as client:
                if client is not None:
                    resp = await client.post("/control", json=control)
                    if resp.status_code == 200:
                        try:
                            body = resp.json()
                        except ValueError:
                            body = {}
                        nested = body.get("data") if isinstance(body, dict) else None
                        failed = isinstance(body, dict) and (
                            body.get("status") == "error"
                            or (isinstance(nested, dict) and nested.get("status") == "error")
                        )
                        if not failed:
                            self._browser_consumer_active[key] = active
        except Exception as exc:  # noqa: BLE001 - throttling sync never breaks sampling loop
            logger.debug(
                "Browser consumer state sync failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )

    def _stream_lock(self, profile_id: str) -> asyncio.Lock:
        locks = getattr(self, "_stream_start_locks", None)
        if locks is None:
            locks = {}
            self._stream_start_locks = locks
        return locks.setdefault(profile_id, asyncio.Lock())

    def _record_stream_transition(self, profile_id: str) -> None:
        stamps = getattr(self, "_stream_replacement_stamps", None)
        if stamps is None:
            stamps = {}
            self._stream_replacement_stamps = stamps
        stamps[profile_id] = time.monotonic()

    async def _replace_stream_if_needed(
        self,
        profile_id: str,
        session: ActiveSession,
        *,
        rebuild_network: bool,
        scan_started_at: float | None = None,
    ) -> bool:
        """Skip stream self-heal when an on-demand transition holds the lock or finished after snapshot."""
        lock = self._stream_lock(profile_id)
        if lock.locked():
            return False
        async with lock:
            stamps = getattr(self, "_stream_replacement_stamps", None) or {}
            last_transition = stamps.get(profile_id)
            if (
                scan_started_at is not None
                and last_transition is not None
                and last_transition >= scan_started_at
            ):
                return False
            return await self._replace_stream_only(
                profile_id, session, rebuild_network=rebuild_network
            )

    async def _repair_media_topology_serialized(
        self, profile_id: str, session: ActiveSession
    ) -> bool:
        """Repair topology under the Stream singleflight lock.

        The scan must not race an on-demand start or another repair. If a
        Stream appeared while waiting, the scan snapshot is stale and the
        repair is skipped; the owner of that transition converged it.
        """
        lock = self._stream_lock(profile_id)
        if lock.locked():
            return False
        async with lock:
            if session.stream_container_id is not None:
                return False
            return await self._repair_media_topology_if_needed(
                profile_id, session
            )

    async def ensure_stream_for_consumer(self, profile_id: str) -> bool:
        """t113 AC-004: lazily start the stream when a viewer wants media.

        Reuses the self-heal replacement path under a singleflight lock so
        concurrent viewers launch only once and instance identity, IPC and
        ports stay stable (s030/d056). Returns True when a stream is present
        or was started; False when start failed.
        """
        lock = self._stream_lock(profile_id)
        async with lock:
            session = self._sessions.get(profile_id)
            if session is None or not self.stream_on_demand:
                return False
            interest = self.get_consumer_interest(profile_id)
            if not interest.wants_media:
                return False
            self._stream_idle_since.pop(profile_id, None)
            if session.stream_container_id:
                return True
            if not await self._repair_media_topology_if_needed(
                profile_id, session
            ):
                return False
            if not self._stream_replacement_allowed(
                profile_id, session.runtime_instance_id
            ):
                self._update_transport(
                    profile_id,
                    transport_state="failed",
                    stream_state="stopped",
                    last_error="stream_replacement_budget_exhausted",
                    last_error_at=self._now_iso(),
                )
                return False
            try:
                started = await self._replace_stream_only(
                    profile_id, session, rebuild_network=False
                )
                ok = bool(started and session.stream_container_id)
                if ok:
                    self._record_stream_transition(profile_id)
                    self._registration[profile_id] = RegistrationState(
                        lost_at=time.monotonic(), recovery_armed=True
                    )
                return ok
            except Exception as exc:  # noqa: BLE001 - start failure is reported by caller
                logger.warning(
                    "On-demand stream start failed: profile=%s error_type=%s",
                    profile_id,
                    type(exc).__name__,
                )
                return False

    async def _maybe_teardown_idle_stream(
        self, profile_id: str, session: ActiveSession, interest: ConsumerInterest
    ) -> bool:
        """t113 AC-004: destroy only the idle Stream container after grace."""
        if not self.stream_on_demand or not session.stream_container_id:
            return False
        if (
            interest.wants_media
            or "viewer" in interest.unknown_signals
            or "handshaking" in interest.unknown_signals
        ):
            self._stream_idle_since.pop(profile_id, None)
            return False
        now = time.monotonic()
        since = self._stream_idle_since.setdefault(profile_id, now)
        if now - since < self.stream_idle_grace_seconds:
            return False
        lock = self._stream_lock(profile_id)
        async with lock:
            latest = self.get_consumer_interest(profile_id)
            if self._sessions.get(profile_id) is not session:
                return False
            if (
                latest.wants_media
                or "viewer" in latest.unknown_signals
                or "handshaking" in latest.unknown_signals
            ):
                self._stream_idle_since.pop(profile_id, None)
                return False
            if not session.stream_container_id:
                return False
            stream_name = self.docker.get_stream_container_name(profile_id)
            await asyncio.to_thread(self.docker.cleanup_container_by_name, stream_name)
            session.stream_container_id = None
            self._record_stream_transition(profile_id)
            self._stream_idle_since.pop(profile_id, None)
            self._registration.pop(profile_id, None)
            self._update_transport(
                profile_id,
                stream_state="stopped",
                transport_state="ready",
                last_error=None,
            )
            logger.info("Tore down idle Stream container: profile=%s", profile_id)
            return True

    async def _send_wake_intent(
        self, profile_id: str, expected_generation: int | None
    ) -> None:
        headers = dict(
            self._auth_headers(),
            **{"X-Cbrowser-Intent-Source": "wake"},
        )
        if isinstance(expected_generation, int):
            headers["X-Cbrowser-Expected-Intent-Generation"] = str(
                expected_generation
            )
        try:
            resp = await self.api.patch(
                f"/api/v1/internal/supervisor/profiles/{quote(profile_id, safe='')}/runtime/desired-state",
                headers=headers,
                json={"desired_state": "running"},
            )
            if resp.status_code in (200, 202):
                self.state_cache.note_local_write()
                self._scan_requested = True
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Idle sleep wake failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )

    async def _reconcile_stopped_intent(
        self,
        pid: str,
        rt: dict[str, Any],
        b_c: dict[str, Any],
        s_c: dict[str, Any] | None,
        b_inst: str,
    ) -> None:
        desired_source = rt.get("desired_state_source", "manual")
        if desired_source == "idle_sleep":
            if self.get_consumer_interest(pid).has_consumer:
                # A late consumer arrived while the sleep PATCH was in
                # flight (or compensation failed). Never tear down a
                # Browser that now has a lawful consumer; wake it first.
                logger.info(
                    "Idle-sleep stop cancelled by consumer: profile=%s",
                    pid,
                )
                await self.handle_consumer_demand(pid, active=True)
                return
            global_enabled, profile_exempt, _ = self._resolved_idle_sleep_policy(
                pid, rt
            )
            if not global_enabled or profile_exempt:
                logger.info(
                    "Idle-sleep stop cancelled by policy exemption: profile=%s",
                    pid,
                )
                await self._send_wake_intent(pid, rt.get("intent_generation"))
                return
        logger.info("Stopping sandbox for stopped intent: profile=%s", pid)
        if pid not in self._sessions:
            self._sessions[pid] = ActiveSession(
                pid,
                b_inst,
                rt.get("config_version", 1),
                0,
                b_c["id"],
                s_c["id"] if s_c is not None else None,
                desired_state="stopped",
            )
        await self.stop_profile(pid)

    async def handle_consumer_demand(
        self,
        profile_id: str,
        *,
        viewer_handshake: bool = False,
        automation: bool = False,
        active: bool = True,
    ) -> dict[str, Any]:
        """t113 AC-004/005/008: record lawful demand, wake idle-sleep profiles, and trigger stream."""
        from cbrowser.supervisor.consumer_interest import should_wake

        if viewer_handshake:
            self.update_consumer_interest(profile_id, handshaking=active)
        elif not active:
            # A viewer release has no handshake flag of its own; ask the
            # Gateway for an authoritative snapshot before clearing anything.
            # A late release therefore cannot wipe a newer viewer/handshake.
            await self._sync_viewer_presence(profile_id)
        if automation:
            demand_until = getattr(self, "_automation_demand_until", None)
            if not isinstance(demand_until, dict):
                demand_until = {}
                self._automation_demand_until = demand_until
            if active:
                wake_timeout = wake_timeout_seconds()
                demand_until[profile_id] = time.monotonic() + max(5.0, wake_timeout) + 15.0
                self.set_automation_interest(profile_id, True)
            else:
                demand_until.pop(profile_id, None)
                if self._cdp_tunnel_counts.get(profile_id, 0) == 0:
                    self.set_automation_interest(profile_id, False)
        interest = self.get_consumer_interest(profile_id)
        if active:
            self._idle_since.pop(profile_id, None)
            self._stream_idle_since.pop(profile_id, None)

        entry = await self._state_entry(profile_id)
        if entry is not None:
            desired = entry.get("desired_state")
            source = entry.get("desired_state_source", "manual")
            if desired == "stopped" and source != "idle_sleep":
                self._manual_stopped_profiles.add(profile_id)
                if active:
                    return {
                        "profile_id": profile_id,
                        "stream_requested": False,
                        "status": "manually_stopped",
                        "waking": False,
                    }
            if active and desired == "stopped" and source == "idle_sleep" and should_wake(interest):
                await self._send_wake_intent(profile_id, entry.get("intent_generation"))
                return {
                    "profile_id": profile_id,
                    "stream_requested": bool(viewer_handshake),
                    "status": "waking",
                    "waking": True,
                }
        elif active and profile_id in self._manual_stopped_profiles:
            return {
                "profile_id": profile_id,
                "stream_requested": False,
                "status": "manually_stopped",
                "waking": False,
            }

        session = self._sessions.get(profile_id)
        if session is not None and session.observed_state == "running":
            await self.sync_consumer_browser_state(profile_id)
            if viewer_handshake and active and self.stream_on_demand:
                ok = await self.ensure_stream_for_consumer(profile_id)
                return {
                    "profile_id": profile_id,
                    "stream_requested": True,
                    "status": "ready" if ok else "stream_starting",
                    "waking": False,
                }
        return {
            "profile_id": profile_id,
            "stream_requested": bool(viewer_handshake and active and self.stream_on_demand),
            "status": "ok",
            "waking": False,
        }

    def _resolved_idle_sleep_policy(
        self, profile_id: str, cached: dict[str, Any] | None = None
    ) -> tuple[bool, bool, float]:
        """Return (global_enabled, profile_exempt, threshold_seconds) (t119)."""
        policy = self.state_cache.idle_sleep_policy
        if policy is not None:
            global_enabled = policy.enabled
            threshold_seconds = float(policy.minutes) * 60.0
        else:
            global_enabled = self.idle_sleep_enabled
            threshold_seconds = self.idle_sleep_threshold_seconds
        entry = cached if cached is not None else self.state_cache.get(profile_id)
        profile_exempt = (
            bool(entry.get("disable_idle_sleep", False))
            if entry is not None
            else False
        )
        return global_enabled, profile_exempt, threshold_seconds

    def _eligible_idle_sleep_generation(
        self,
        profile_id: str,
        idle_seconds: float,
        manually_stopped: bool | None,
    ) -> int | None:
        from cbrowser.supervisor.consumer_interest import should_idle_sleep

        if self._sessions.get(profile_id) is None:
            return None
        cached = (
            self.state_cache.get(profile_id)
            if self.state_cache.authoritative()
            else None
        )
        # Sleeping without an authoritative current generation is a guess;
        # wait for the state cache/snapshot instead of racing a manual write.
        if cached is None or cached.get("desired_state") == "stopped":
            return None
        gen = cached.get("intent_generation")
        if not isinstance(gen, int):
            return None
        global_enabled, profile_exempt, threshold_seconds = (
            self._resolved_idle_sleep_policy(profile_id, cached)
        )
        if not global_enabled or profile_exempt:
            return None
        is_manual = (
            manually_stopped
            if manually_stopped is not None
            else (profile_id in self._manual_stopped_profiles)
        )
        interest = self.get_consumer_interest(profile_id)
        if not should_idle_sleep(
            interest,
            idle_seconds=idle_seconds,
            threshold_seconds=threshold_seconds,
            manually_stopped=is_manual,
        ):
            return None
        latest_enabled, latest_exempt, _ = self._resolved_idle_sleep_policy(
            profile_id, self.state_cache.get(profile_id)
        )
        if not latest_enabled or latest_exempt:
            return None
        if self.get_consumer_interest(profile_id).has_consumer:
            return None
        return gen

    @staticmethod
    def _extract_response_generation(response: Any) -> int | None:
        headers = getattr(response, "headers", None)
        raw_generation = (
            headers.get("X-Cbrowser-Intent-Generation")
            if headers is not None
            else None
        )
        if raw_generation is not None:
            try:
                return int(raw_generation)
            except (TypeError, ValueError):
                pass
        decoder = getattr(response, "json", None)
        if callable(decoder):
            try:
                body = decoder()
            except ValueError:
                body = None
            if isinstance(body, dict) and isinstance(
                body.get("intent_generation"), int
            ):
                return body["intent_generation"]
        return None

    async def _compensate_idle_sleep_if_consumer_arrived(
        self, profile_id: str, response: Any
    ) -> bool:
        if not self.get_consumer_interest(profile_id).has_consumer:
            return False
        wake_headers = dict(
            self._auth_headers(),
            **{"X-Cbrowser-Intent-Source": "wake"},
        )
        generation = self._extract_response_generation(response)
        if generation is not None:
            wake_headers["X-Cbrowser-Expected-Intent-Generation"] = str(generation)
        try:
            wake = await self.api.patch(
                f"/api/v1/internal/supervisor/profiles/{quote(profile_id, safe='')}/runtime/desired-state",
                headers=wake_headers,
                json={"desired_state": "running"},
            )
            wake.raise_for_status()
            self.state_cache.note_local_write()
            self._scan_requested = True
        except Exception as exc:  # noqa: BLE001 - compensation is best-effort; scanner retries
            logger.warning(
                "Idle sleep compensation wake failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
        logger.info("Idle sleep cancelled by late consumer: profile=%s", profile_id)
        return True

    async def maybe_idle_sleep(
        self,
        profile_id: str,
        idle_seconds: float,
        *,
        manually_stopped: bool | None = None,
    ) -> bool:
        """t113 AC-005 / t119: converge an idle profile to stopped when safe.

        Uses the single consumer-interest source plus authoritative global
        and per-profile idle-sleep settings; unknown signals, manual
        stop/start priority, disabled global setting, or per-profile
        exemption never trigger sleep. Writes a new desired-state intent with
        ``idle_sleep`` source and fences against concurrent manual writes.
        """
        expected_generation = self._eligible_idle_sleep_generation(
            profile_id, idle_seconds, manually_stopped
        )
        if expected_generation is None:
            return False
        headers = dict(
            self._auth_headers(),
            **{
                "X-Cbrowser-Intent-Source": "idle_sleep",
                "X-Cbrowser-Idle-Decision-At": f"{time.time():.6f}",
                "X-Cbrowser-Expected-Intent-Generation": str(expected_generation),
            },
        )
        response = await self.api.patch(
            f"/api/v1/internal/supervisor/profiles/{quote(profile_id, safe='')}/runtime/desired-state",
            headers=headers,
            json={"desired_state": "stopped"},
        )
        response.raise_for_status()
        self.state_cache.note_local_write()
        # The PATCH round-trip is not atomic with consumer arrival. If a
        # lawful consumer landed while it was in flight, compensate with a
        # wake intent before the scanner tears down the already-handshaking
        # Viewer.
        if await self._compensate_idle_sleep_if_consumer_arrived(
            profile_id, response
        ):
            return False
        logger.info("Idle sleep intent written for profile=%s", profile_id)
        return True

    async def _deliver_preview_ack(
        self, profile_id: str, request: PreviewObservedRequest, captured_at: str
    ) -> None:
        """t113 AC-002: deliver a preview ACK with capped exponential backoff."""
        pending = self._pending_preview_ack.get(profile_id)
        if pending is not None and pending.captured_at == captured_at:
            request = pending
        elif pending is not None and request.captured_at != pending.captured_at:
            # A newer captured frame supersedes the stale pending retry/backoff.
            self._preview_ack_backoff.pop(profile_id, None)
        now = time.monotonic()
        backoff = self._preview_ack_backoff.get(profile_id)
        if backoff is not None and now < backoff[1]:
            self._pending_preview_ack[profile_id] = request
            return
        url = (
            f"/api/v1/internal/supervisor/profiles/"
            f"{quote(profile_id, safe='')}/preview"
        )
        try:
            resp = await self.api.post(
                url, headers=self._auth_headers(), json=request.model_dump()
            )
            ok = resp.status_code == 200
        except Exception:  # noqa: BLE001 - retry after backoff
            ok = False
        if ok:
            self._pending_preview_ack.pop(profile_id, None)
            self._preview_ack_backoff.pop(profile_id, None)
            self._preview_captured_at[profile_id] = captured_at
            self._preview_warning_at.pop(profile_id, None)
            return
        failures = (backoff[0] if backoff else 0) + 1
        delay = min(
            self._preview_ack_backoff_cap_sec,
            self._preview_ack_backoff_base_sec * (2 ** (failures - 1)),
        )
        self._preview_ack_backoff[profile_id] = (failures, now + delay)
        self._pending_preview_ack[profile_id] = request
        self._warn_preview_observation(profile_id, "ack_retry")

    async def _observe_preview_capture(
        self, profile_id: str, health: HealthResponse
    ) -> None:
        try:
            captured_at = health.details.get("preview_captured_at")
            if not isinstance(captured_at, str):
                captured_at = None
            if profile_id not in self._preview_captured_at and self.state_cache.authoritative():
                entry = self.state_cache.get(profile_id)
                if entry is not None:
                    self._seed_preview_watermark_from_entry(entry)
            if self._preview_captured_at.get(profile_id) == captured_at:
                return
            if captured_at is None:
                return
            directory = preview_dir(self.docker.validator.data_root, profile_id)
            policy = read_policy(directory)
            meta = read_meta(directory)
            if policy is None or not policy.enabled or meta is None:
                return
            if meta.policy_epoch != policy.epoch:
                return
            if meta.runtime_instance_id != health.runtime_instance_id:
                return
            if (
                policy.runtime_instance_id != health.runtime_instance_id
                or meta.captured_at != captured_at
            ):
                return
            request = PreviewObservedRequest(
                captured_at=captured_at,
                runtime_instance_id=health.runtime_instance_id,
                policy_epoch=policy.epoch,
            )
            await self._deliver_preview_ack(profile_id, request, captured_at)
        except Exception as exc:  # noqa: BLE001 - observation failure never blocks the health path
            self._warn_preview_observation(profile_id, type(exc).__name__)

    async def get_search_defaults(
        self, profile_id: str
    ) -> tuple[str | None, SearchDefaultsStatus | None]:
        """Current search-defaults status for the live instance, if any.

        Returns (live runtime_instance_id, status). The status is only
        surfaced when the agent's health identity matches the session's
        instance; anything else yields (instance, None).
        """
        session = self.get_session(profile_id)
        if session is None:
            return None, None
        health = await self._query_agent_health(profile_id)
        if health is None or health.runtime_instance_id != session.runtime_instance_id:
            return session.runtime_instance_id, None
        status = health.search_defaults
        # The status payload carries its own instance: only surface it when
        # it belongs to the same live instance as the health report itself.
        if status is not None and status.runtime_instance_id != session.runtime_instance_id:
            status = None
        return session.runtime_instance_id, status

    async def retry_search_defaults(
        self, profile_id: str, runtime_instance_id: str, request_id: str
    ) -> None:
        """Forward a fenced, idempotent search-defaults retry to the agent.

        The supervisor fences against its own live session first; the
        agent re-fences against its runner metadata and deduplicates by
        request_id, so retries never restart or disturb the browser.
        """
        session = self.get_session(profile_id)
        if session is None:
            raise RuntimeUnavailableError("No live runtime session")
        if session.runtime_instance_id != runtime_instance_id:
            raise LifecycleConflictError("Search defaults retry instance fence")
        request = ControlRequest(
            action="retry_search_defaults",
            params={
                "profile_id": profile_id,
                "runtime_instance_id": runtime_instance_id,
                "request_id": request_id,
            },
        )
        try:
            async with self._agent_uds_client(profile_id) as client:
                if client is None:
                    raise RuntimeUnavailableError("Runtime agent socket unavailable")
                resp = await client.post("/control", json=request.model_dump())
        except RuntimeUnavailableError:
            raise
        except Exception as exc:  # noqa: BLE001 - transport failure maps to 503 without internals
            raise RuntimeUnavailableError(
                f"Runtime agent control failed: {type(exc).__name__}"
            ) from None
        if resp.status_code == 403:
            raise LifecycleConflictError("Search defaults retry rejected by agent")
        if resp.status_code != 200:
            raise RuntimeUnavailableError("Runtime agent control unavailable")

    async def apply_preview_policy(
        self, profile_id: str, request: PreviewPolicySyncRequest
    ) -> None:
        directory = preview_dir(self.docker.validator.data_root, profile_id)
        current = read_policy(directory)
        if current is not None and request.epoch < current.epoch:
            logger.debug(
                "Preview policy stale epoch skipped: profile=%s", profile_id
            )
            return
        if self._preview_request_ids.get(profile_id) == request.request_id:
            logger.debug(
                "Preview policy dispatch skipped for duplicate request: profile=%s",
                profile_id,
            )
            return
        session = self._sessions.get(profile_id)
        if (
            session is None
            or session.runtime_instance_id != request.runtime_instance_id
        ):
            logger.debug(
                "Preview policy dispatch skipped for stale instance: profile=%s",
                profile_id,
            )
            return
        policy = PreviewPolicy(
            enabled=request.enabled,
            epoch=request.epoch,
            runtime_instance_id=request.runtime_instance_id,
        )
        if getattr(self.docker, "manage_ownership", False):
            try:
                write_policy(
                    directory,
                    policy,
                    uid=self.docker.runtime_uid,
                    gid=self.docker.runtime_gid,
                )
            except OSError as exc:
                logger.error(
                    "Preview policy write failed: profile=%s error_type=%s",
                    profile_id,
                    type(exc).__name__,
                )
                raise DockerSandboxError(
                    "Cannot assign preview policy ownership: "
                    f"{type(exc).__name__}"
                ) from None
        else:
            write_policy(directory, policy)
        if not request.enabled:
            clear_preview(directory)

        control = ControlRequest(
            action="preview_policy",
            params={
                "enabled": request.enabled,
                "epoch": request.epoch,
                "runtime_instance_id": request.runtime_instance_id,
                "request_id": request.request_id,
            },
        ).model_dump()
        try:
            async with self._agent_uds_client(profile_id) as client:
                if client is None:
                    logger.error(
                        "Preview policy dispatch failed: profile=%s error_type=%s",
                        profile_id,
                        "AgentUnavailable",
                    )
                    raise RuntimeUnavailableError(
                        "Runtime agent socket unavailable"
                    )
                resp = await client.post("/control", json=control)
            if resp.status_code != 200:
                logger.error(
                    "Preview policy control rejected: profile=%s status_code=%s",
                    profile_id,
                    resp.status_code,
                )
                raise RuntimeUnavailableError(
                    "Runtime agent control unavailable"
                )
        except RuntimeUnavailableError:
            raise
        except Exception as exc:  # noqa: BLE001 - dispatch failure keeps pending for retry
            logger.error(
                "Preview policy control failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
            raise RuntimeUnavailableError(
                f"Runtime agent control failed: {type(exc).__name__}"
            ) from None
        self._preview_request_ids[profile_id] = request.request_id

    async def release_dialog_attendant(self, profile_id: str) -> bool:
        """Best-effort release of the Agent's resident dialog attendant.

        Called by the Supervisor close-tunnels cascade during a
        takeover (t031). Returns True only when the Agent acknowledges
        or when no Agent process exists (vacuous: a dead Agent holds no
        attendant state, so there is nothing to release -- without this
        case every close for a never-started profile would stay pending
        forever). False degrades to the attendant's own release-on-stop
        path and never blocks the tunnel close.
        """
        try:
            async with self._agent_uds_client(profile_id) as client:
                if client is None:
                    return True
                request = ControlRequest(
                    action="release_attendant",
                    params={"profile_id": profile_id},
                )
                resp = await client.post(
                    "/control", json=request.model_dump()
                )
        except Exception:  # noqa: BLE001 - release failure degrades, never blocks
            return False
        return resp.status_code == 200

    async def list_attendant_dialogs(
        self, profile_id: str
    ) -> list[dict] | None:
        """Peek held dialogs from the Agent's resident attendant.

        Returns None when the Agent is unreachable (the caller treats
        it as "no held dialog known"); an empty list means the
        attendant is reachable and holds nothing.
        """
        try:
            async with self._agent_uds_client(profile_id) as client:
                if client is None:
                    return None
                request = ControlRequest(
                    action="list_attendant_dialogs",
                    params={"profile_id": profile_id},
                )
                resp = await client.post(
                    "/control", json=request.model_dump()
                )
        except Exception:  # noqa: BLE001 - unreachable Agent degrades to unknown
            return None
        if resp.status_code != 200:
            return None
        try:
            body = resp.json()
        except ValueError:
            return None
        data = body.get("data") or {}
        dialogs = data.get("dialogs")
        return dialogs if isinstance(dialogs, list) else None

    async def answer_attendant_dialog(
        self,
        profile_id: str,
        target_id: str,
        accept: bool,
        prompt_text: str | None = None,
    ) -> dict | None:
        """Answer a held dialog through the attendant's session.

        Returns the answered dialog record, or None when no dialog is
        held for the target or the Agent is unreachable.
        """
        try:
            async with self._agent_uds_client(profile_id) as client:
                if client is None:
                    return None
                params: dict[str, Any] = {
                    "profile_id": profile_id,
                    "target_id": target_id,
                    "accept": accept,
                }
                if prompt_text is not None:
                    params["prompt_text"] = prompt_text
                request = ControlRequest(
                    action="answer_attendant_dialog",
                    params=params,
                )
                resp = await client.post(
                    "/control", json=request.model_dump()
                )
        except Exception:  # noqa: BLE001 - unreachable Agent degrades to unknown
            return None
        if resp.status_code != 200:
            return None
        try:
            body = resp.json()
        except ValueError:
            return None
        data = body.get("data") or {}
        dialog = data.get("dialog")
        return dialog if isinstance(dialog, dict) else None

    def has_native_exit(
        self, profile_id: str, instance_id: str, config_version: int
    ) -> bool:
        """A native exit awaiting delivery takes precedence over synthetic exits."""
        return (profile_id, instance_id, config_version) in self._native_exit_instances

    async def _resolve_proxy_credentials(
        self, profile_id: str, config: ProfileConfig, config_version: int
    ) -> dict[str, Any] | None:
        """Fetch current proxy credentials for the bound config version.

        Returns ``None`` when the profile has no proxy. Raises
        ``ProxyCredentialsChangedError`` when the proxy's current credential
        revision differs from the frozen revision in the bound version, so a
        version bound before a password change can never be launched with the
        new credentials (AC-007 fail-closed).
        """
        if not config.proxy_id:
            return None
        resp = await self.api.get(
            f"/api/v1/internal/supervisor/proxies/{quote(config.proxy_id, safe='')}/credentials"
            f"?profile_id={quote(profile_id, safe='')}&version={config_version}",
            headers=self._auth_headers(),
        )
        if resp.status_code == 404:
            raise ProxyCredentialsChangedError()
        if resp.status_code != 200:
            raise RuntimeError("Proxy credentials unavailable")
        try:
            data = resp.json()
            current = data["credential_revision"]
            frozen = data.get("proxy_credential_revision")
            scheme = data["scheme"]
            host = data["host"]
            port = data["port"]
            username = data.get("username")
            password = data.get("password")
        except (ValueError, KeyError, TypeError):
            raise ProxyCredentialsChangedError() from None
        if (
            type(current) is not int
            or not isinstance(scheme, str)
            or not isinstance(host, str)
            or type(port) is not int
        ):
            raise ProxyCredentialsChangedError()
        if frozen is not None and type(frozen) is int and current != frozen:
            logger.error(
                "Proxy credential revision changed; refusing launch: "
                "proxy_credentials_changed profile=%s",
                profile_id,
            )
            raise ProxyCredentialsChangedError()
        return {
            "scheme": scheme,
            "host": host,
            "port": port,
            "username": username,
            "password": password,
            "credential_revision": current,
            "proxy_credential_revision": frozen if frozen is not None else current,
        }

    def _write_proxy_credentials(
        self, path: Path, credentials: dict[str, Any]
    ) -> None:
        """Write the credentials file (0600) to the Profile secret dir.

        t052 AC-010: a loopback host is rewritten to the host-gateway
        hostname here, so the Browser container reaches the host-local
        proxy.  The stored endpoint (and its fingerprint) keeps the
        loopback host; only this runtime copy is mapped.
        """
        runtime_credentials = dict(credentials)
        host = runtime_credentials.get("host")
        if isinstance(host, str) and host:
            try:
                endpoint = ProxyEndpoint(
                    scheme=runtime_credentials.get("scheme", "http"),
                    host=host,
                    port=runtime_credentials.get("port", 0),
                    username=runtime_credentials.get("username"),
                    password=runtime_credentials.get("password"),
                )
            except (ProxyLinkError, TypeError, ValueError):
                endpoint = None
            if endpoint is not None:
                runtime_credentials["host"] = map_endpoint_for_container(
                    endpoint
                ).host
        atomic_write_text(path, json.dumps(runtime_credentials), mode=0o600)
        self._assign_runtime_ownership(path, "proxy credentials")

    def _assign_runtime_ownership(self, path: Path, label: str) -> None:
        if not getattr(self.docker, "manage_ownership", False):
            return
        try:
            os.chown(path, self.docker.runtime_uid, self.docker.runtime_gid)
        except OSError as exc:
            raise DockerSandboxError(
                f"Cannot assign {label} ownership: {type(exc).__name__}"
            ) from None

    def _prepare_secret_dir(self, profile_id: str) -> Path:
        secret_dir = self.docker.validator.get_secret_dir(profile_id)
        secret_dir.mkdir(parents=True, exist_ok=True)
        self._assign_runtime_ownership(secret_dir.parent, "secrets root")
        secret_dir.chmod(0o700)
        self._assign_runtime_ownership(secret_dir, "secret directory")
        return secret_dir

    def _prepare_stream_secrets(
        self,
        profile_id: str,
        instance_id: str,
        *,
        overwrite_agent_secret: bool,
    ) -> tuple[Path, Path]:
        secret_dir = self._prepare_secret_dir(profile_id)
        agent_secret = secret_dir / "agent_secret.txt"
        if overwrite_agent_secret or not agent_secret.exists():
            token = self.agent_credentials.token_for(profile_id, instance_id)
            atomic_write_text(agent_secret, token, mode=0o600)
        self._assign_runtime_ownership(agent_secret, "agent secret")
        selkies_tokens = SelkiesTokens.generate()
        selkies_file = selkies_tokens.provision_credentials_file(
            secret_dir, instance_id
        )
        self._assign_runtime_ownership(selkies_file, "selkies credentials")
        return agent_secret, selkies_file

    def _read_browser_version(self, profile_id: str) -> tuple[str | None, str | None]:
        """Read CDP browser version facts from the live runner metadata.

        The Runner writes ``browser_product`` / ``browser_user_agent`` into
        ``runner_info.json`` (also surfaced in the Agent health payload). They
        are only reported for a running generation; stopped/error reports
        leave them unset so the repository can clear the persisted values.
        """
        info_path = self.docker.validator.get_runtime_dir(profile_id) / "runner_info.json"
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, None
        if not isinstance(info, dict):
            return None, None
        product = info.get("browser_product")
        user_agent = info.get("browser_user_agent")
        return (
            product if isinstance(product, str) else None,
            user_agent if isinstance(user_agent, str) else None,
        )

    def _write_runtime_snapshot(
        self, snap_path: Path, snapshot: ConfigVersionSnapshot
    ) -> None:
        atomic_write_text(snap_path, snapshot.model_dump_json(indent=2), mode=0o600)
        self._assign_runtime_ownership(snap_path, "runtime snapshot")

    def _validate_font_set(
        self,
        config: ProfileConfig,
        runtime_instance_id: str | None = None,
        *,
        profile_id: str | None = None,
        config_version: int | None = None,
    ) -> None:
        """Fail closed when the font binding cannot be trusted (AC-006).

        t075: every Profile must be bound — the backend resolves the
        binding from the catalog at creation and the migration binds
        legacy rows — so a null ``font_set_id`` refuses the launch
        like any other unusable binding. A bound set must exist,
        declare the matching platform, and pass its integrity check;
        anything else refuses the launch with one fixed, non-sensitive
        reason so the Browser container is never started on unusable
        fonts.

        t081: the full verification runs against the set this instance
        will actually mount, once per (profile_id, runtime_instance_id,
        config_version, platform, set_id); repeat starts of the same
        instance from the same config version reuse the verdict, and
        health/status reads never re-run it.
        """
        if not config.font_set_id:
            logger.warning(
                "Profile has no font set bound; refusing to start: "
                "platform=%s",
                config.fingerprint_platform,
            )
            raise FontSetUnavailableError()
        fence = (
            profile_id,
            runtime_instance_id,
            config_version,
            config.fingerprint_platform,
            config.font_set_id,
        )
        if runtime_instance_id is not None and fence in self._font_verified:
            return
        found = font_sets.get_font_set(
            config.fingerprint_platform, config.font_set_id
        )
        if found is None:
            raise FontSetUnavailableError()
        directory, manifest = found
        if manifest.get("platform") != config.fingerprint_platform:
            raise FontSetUnavailableError()
        if not font_sets.check_font_set(directory)["ok"]:
            raise FontSetUnavailableError()
        if runtime_instance_id is not None:
            self._font_verified.add(fence)

    def _resolve_extensions_root_path(self) -> Path:
        planner = getattr(self.docker, "mount_planner", None)
        ext_root = (
            Path(planner.extensions_root)
            if planner is not None and getattr(planner, "extensions_root", None) is not None
            else resolve_extensions_root(
                data_root=getattr(
                    getattr(self.docker, "validator", None), "data_root", None
                )
            )
        )
        if ext_root is None:
            raise ExtensionUnavailableError()
        return ext_root

    @staticmethod
    def _verify_single_extension_dir(ext_root: Path, asset_id: str) -> str:
        if not EXTENSION_ASSET_ID_RE.fullmatch(asset_id):
            raise ExtensionUnavailableError()
        ext_dir = ext_root / asset_id
        if ext_dir.is_symlink() or not ext_dir.is_dir():
            raise ExtensionUnavailableError()
        verdict = verify_extension_directory(ext_dir, expected_asset_id=asset_id)
        if not verdict["ok"] or not verdict.get("chromium_id"):
            raise ExtensionUnavailableError()
        return str(verdict["chromium_id"])

    def _validate_extensions(
        self,
        config: ProfileConfig,
        runtime_instance_id: str | None = None,
        *,
        profile_id: str | None = None,
        config_version: int | None = None,
    ) -> None:
        """Fail closed when allow_extensions binds missing or tampered managed assets."""
        if not config.allow_extensions or not config.extension_ids:
            return
        fence = (
            profile_id or "",
            runtime_instance_id or "",
            config_version or 0,
            tuple(config.extension_ids),
        )
        if runtime_instance_id is not None and fence in self._extension_verified:
            return

        ext_root = self._resolve_extensions_root_path()
        seen_chromium_ids: set[str] = set()
        for asset_id in config.extension_ids:
            cid = self._verify_single_extension_dir(ext_root, asset_id)
            if cid in seen_chromium_ids:
                raise ExtensionUnavailableError()
            seen_chromium_ids.add(cid)

        if runtime_instance_id is not None:
            self._extension_verified.add(fence)

    async def start_profile(
        self,
        profile_id: str,
        config: ProfileConfig,
        config_version: int = 1,
        force: bool = False,
        operation_id: str | None = None,
        profile_number: int | None = None,
    ) -> ActiveSession:
        """Idempotently start dual-container runtime for profile_id."""
        if self.agent_credentials is None:
            raise ValueError("Explicit Agent authentication key file is required")
        if profile_number is not None:
            self.docker.remember_profile_number(profile_id, profile_number)
        lock = self._profile_locks.lock_for(profile_id)
        async with lock:
            running, stale = self._start_session_precheck(profile_id)
            if running is not None:
                return running
            await self._assert_start_intent(profile_id, force, operation_id)
            if stale is not None:
                await self._stop_session_unlocked(
                    profile_id,
                    expected_instance=stale.runtime_instance_id,
                    operation_id=(
                        f"prestart_cleanup:{profile_id}:"
                        f"{stale.runtime_instance_id}"
                    ),
                    report_to_api=False,
                )

            runtime_instance_id = f"inst_{uuid.uuid4().hex[:12]}"
            self._native_exit_instances = {
                key: value
                for key, value in self._native_exit_instances.items()
                if key[0] != profile_id
            }
            dirs = self.docker.prepare_profile_directories(profile_id)
            snap_path = dirs["runtime"] / "snapshot.json"
            secret_dir = self._prepare_secret_dir(profile_id)
            creds_path = secret_dir / PROXY_CREDENTIALS_FILENAME

            await self._bind_runtime_instance(
                profile_id, runtime_instance_id, config_version
            )
            try:
                await self._prepare_start_artifacts(
                    profile_id,
                    config,
                    config_version,
                    runtime_instance_id,
                    dirs,
                    snap_path,
                    creds_path,
                )
                port, media_addresses, browser, stream = (
                    await self._launch_runtime_containers(
                        profile_id,
                        config_version,
                        runtime_instance_id,
                        dirs,
                        snap_path,
                    )
                )
                # Publish observed_state='running' only AFTER committing the
                # authoritative session entry so immediate CDP/viewer dials
                # never hit 4404 across the API DB -> Supervisor window.
                session = self._commit_started_session(
                    profile_id,
                    config_version,
                    runtime_instance_id,
                    port,
                    media_addresses,
                    browser,
                    stream,
                )
                await self._report_observed(
                    profile_id, runtime_instance_id, "running", config_version
                )
                return session
            except Exception as err:
                await self._handle_start_failure(
                    profile_id, runtime_instance_id, config_version, err
                )
                raise

    def _start_session_precheck(
        self, profile_id: str
    ) -> tuple[ActiveSession | None, ActiveSession | None]:
        if profile_id not in self._sessions:
            return None, None
        session = self._sessions[profile_id]
        if session.observed_state == "running":
            logger.info(
                "Profile already active: profile=%s instance=%s",
                profile_id,
                session.runtime_instance_id,
            )
            return session, None
        if (
            session.observed_state == "stopped"
            and session.desired_state == "stopped"
        ):
            return None, session
        raise LifecycleConflictError(
            "Existing runtime must finish cleanup before a new start"
        )

    async def _assert_start_intent(
        self, profile_id: str, force: bool, operation_id: str | None
    ) -> None:
        if force:
            if not operation_id:
                raise ValueError("Manual retry requires an idempotent operation ID")
            await self.reset_blocked(profile_id, operation_id)
        runtime = await self._state_entry(profile_id)
        if runtime is None:
            raise LifecycleConflictError("API runtime state is unavailable")
        if runtime["desired_state"] != "running":
            raise LifecycleConflictError(
                "API running intent is required before starting a runtime"
            )
        if runtime["restart_blocked"]:
            raise LifecycleConflictError(
                "Automatic retries exhausted; manual retry required"
            )

    async def _bind_runtime_instance(
        self, profile_id: str, runtime_instance_id: str, config_version: int
    ) -> None:
        try:
            bind_resp = await self.api.post(
                f"/api/v1/internal/supervisor/runtimes/bind?profile_id={quote(profile_id, safe='')}",
                headers=self._auth_headers(),
                json={
                    "runtime_instance_id": runtime_instance_id,
                    "config_version": config_version,
                },
            )
            if bind_resp.status_code != 200:
                raise RuntimeError(
                    f"API instance binding failed: status={bind_resp.status_code}"
                )
            self.state_cache.note_local_write()
        except Exception as e:
            logger.error("Instance binding failed: error_type=%s", type(e).__name__)
            raise

    async def _prepare_start_artifacts(
        self,
        profile_id: str,
        config: ProfileConfig,
        config_version: int,
        runtime_instance_id: str,
        dirs: dict[str, Path],
        snap_path: Path,
        creds_path: Path,
    ) -> None:
        self._validate_font_set(
            config,
            runtime_instance_id,
            profile_id=profile_id,
            config_version=config_version,
        )
        self._validate_extensions(
            config,
            runtime_instance_id,
            profile_id=profile_id,
            config_version=config_version,
        )
        proxy_credentials = await self._resolve_proxy_credentials(
            profile_id, config, config_version
        )
        snapshot = ConfigVersionSnapshot(
            id=f"snap_{uuid.uuid4().hex[:12]}",
            profile_id=profile_id,
            version=config_version,
            config=config.model_dump(),
            proxy_credential_revision=(
                proxy_credentials["proxy_credential_revision"]
                if proxy_credentials is not None
                else None
            ),
            created_at=datetime.now(UTC).isoformat(),
        )
        self._write_runtime_snapshot(snap_path, snapshot)
        (dirs["runtime"] / PROXY_CREDENTIALS_FILENAME).unlink(missing_ok=True)
        if proxy_credentials is not None:
            self._write_proxy_credentials(
                creds_path,
                {
                    "scheme": proxy_credentials["scheme"],
                    "host": proxy_credentials["host"],
                    "port": proxy_credentials["port"],
                    "username": proxy_credentials["username"],
                    "password": proxy_credentials["password"],
                    "credential_revision": proxy_credentials[
                        "credential_revision"
                    ],
                },
            )
        else:
            creds_path.unlink(missing_ok=True)

    async def _launch_runtime_containers(
        self,
        profile_id: str,
        config_version: int,
        runtime_instance_id: str,
        dirs: dict[str, Path],
        snap_path: Path,
    ) -> tuple[int, dict[str, Any] | None, Any, Any]:
        port = await self.ports.allocate(profile_id)
        await self.docker.create_profile_network(profile_id)
        media_addresses: dict[str, Any] | None = None
        resolved_gateway = await asyncio.to_thread(self._resolve_gateway_id)
        if resolved_gateway:
            media_addresses = await asyncio.to_thread(
                self.docker.attach_profile_infrastructure,
                profile_id,
                resolved_gateway,
                gateway_port=self.gateway_endpoint.port,
            )
        await self._report_observed(
            profile_id, runtime_instance_id, "starting", config_version
        )
        browser = await self.docker.start_browser_container(
            profile_id=profile_id,
            runtime_instance_id=runtime_instance_id,
            snapshot_json_path=snap_path,
        )
        for _ in range(150):
            if browser_runtime_ready(
                dirs["runtime"], profile_id, runtime_instance_id, config_version
            ):
                break
            await asyncio.sleep(0.2)
        if not browser_runtime_ready(
            dirs["runtime"], profile_id, runtime_instance_id, config_version
        ):
            raise DockerSandboxError(
                "Timed out waiting for current Browser instance readiness"
            )

        (dirs["runtime"] / "agent_secret.txt").unlink(missing_ok=True)
        agent_secret, selkies_tokens_file = self._prepare_stream_secrets(
            profile_id,
            runtime_instance_id,
            overwrite_agent_secret=True,
        )
        if self.stream_on_demand and not self.get_consumer_interest(profile_id).wants_media:
            # t113 AC-004: pure-browser startup — do not create a Stream
            # container until an authenticated viewer or handshake demands it.
            return port, media_addresses, browser, None

        stream = await self.docker.start_stream_container(
            profile_id=profile_id,
            runtime_instance_id=runtime_instance_id,
            browser_container_name=browser.name,
            udp_mux_port=port,
            gateway_url=(
                media_addresses.get("gateway_url") if media_addresses else None
            )
            or self.gateway_url,
            agent_secret_path=agent_secret,
            selkies_tokens_path=selkies_tokens_file,
            snapshot_json_path=snap_path,
            gateway_port=self.gateway_endpoint.port,
        )
        if self.gateway_control is None:
            raise RuntimeError("Gateway control RPC is required for readiness")
        async with asyncio.timeout(15):
            while True:
                await asyncio.to_thread(stream.reload)
                if stream.status != "running":
                    raise DockerSandboxError("Stream exited before registration")
                try:
                    await self.gateway_control.has_foreground_viewers(
                        profile_id, runtime_instance_id
                    )
                    break
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 503:
                        raise
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.1)
        return port, media_addresses, browser, stream

    def _commit_started_session(
        self,
        profile_id: str,
        config_version: int,
        runtime_instance_id: str,
        port: int,
        media_addresses: dict[str, Any] | None,
        browser: Any,
        stream: Any,
    ) -> ActiveSession:
        stream_id = stream.id if stream is not None else None
        session = ActiveSession(
            profile_id=profile_id,
            runtime_instance_id=runtime_instance_id,
            config_version=config_version,
            udp_mux_port=port,
            browser_container_id=browser.id,
            stream_container_id=stream_id,
            desired_state="running",
            observed_state="running",
        )
        self._sessions[profile_id] = session
        if stream is not None:
            self._registration[profile_id] = RegistrationState(known=True)
        self._update_transport(
            profile_id,
            runtime_instance_id=runtime_instance_id,
            browser_state="running",
            stream_state="running" if stream is not None else "stopped",
            transport_state="ready",
            config_version=config_version,
            protocol_version="v2",
            gateway_endpoint=(
                media_addresses.get("gateway_ip") if media_addresses else None
            ),
            last_attached_at=self._now_iso(),
            last_registered_at=self._now_iso() if stream is not None else None,
            last_error=None,
        )
        return session

    @staticmethod
    def _start_failure_reason(err: Exception) -> str:
        if isinstance(err, ProxyCredentialsChangedError):
            return PROXY_CREDENTIALS_CHANGED
        if isinstance(err, FontSetUnavailableError):
            return FONT_SET_UNAVAILABLE
        if isinstance(err, ExtensionUnavailableError):
            return EXTENSION_UNAVAILABLE
        return "startup_failure"

    async def _handle_start_failure(
        self,
        profile_id: str,
        runtime_instance_id: str,
        config_version: int,
        err: Exception,
    ) -> None:
        logger.error(
            "Sandbox launch failed for %s: error_type=%s error=%s",
            profile_id,
            type(err).__name__,
            err,
        )
        await self.report_terminal_observation(
            profile_id,
            runtime_instance_id,
            config_version,
            observed_state="error",
            reason=self._start_failure_reason(err),
        )
        try:
            cleanup_confirmed = False
            try:
                await self.docker.teardown_profile(profile_id)
                cleanup_confirmed = await self._confirm_sandbox_gone(profile_id)
            except Exception as cleanup_exc:  # noqa: BLE001 - launch failure cleanup error logged without overriding original startup error
                logger.error(
                    "Launch cleanup failed: profile=%s error_type=%s",
                    profile_id,
                    type(cleanup_exc).__name__,
                )
            if cleanup_confirmed:
                await self.ports.release(profile_id)
            else:
                logger.warning(
                    "Launch cleanup unverified; port retained pending "
                    "cleanup: profile=%s",
                    profile_id,
                )
        finally:
            await self.events.emit_event(
                event_id=f"startup_failure:{runtime_instance_id}",
                profile_id=profile_id,
                runtime_instance_id=runtime_instance_id,
                event_type="exit",
                exit_code=1,
                exit_reason="startup_failure",
                config_version=config_version,
            )

    async def stop_profile(
        self,
        profile_id: str,
        *,
        expected_instance: str | None = None,
        operation_id: str | None = None,
    ) -> dict[str, Any]:
        """Orderly stop (AC-002):
        1. Mark stopping / unavailable.
        2. Disconnect Viewers via Gateway hook.
        3. Stop Stream container.
        4. Stop Browser container.
        5. Release UDP mux port.
        """
        lock = self._profile_locks.lock_for(profile_id)
        async with self._global_lock, lock:
            return await self._stop_session_unlocked(
                profile_id,
                expected_instance=expected_instance,
                operation_id=operation_id,
                report_to_api=True,
            )

    async def _stop_session_unlocked(
        self,
        profile_id: str,
        *,
        expected_instance: str | None = None,
        operation_id: str | None = None,
        report_to_api: bool = True,
    ) -> dict[str, Any]:
        """Stop & tear down the active sandbox; caller must hold the profile lock."""
        session = self._sessions.get(profile_id)
        target = expected_instance or (
            session.runtime_instance_id if session else None
        )
        if target is None:
            self._registration.pop(profile_id, None)
            self._forget_preview_state(profile_id)
            return {
                "profile_id": profile_id,
                "status": "already_absent",
                "runtime_instance_id": None,
            }
        command_id = operation_id or f"reconcile_stop:{profile_id}:{target}"
        internal = operation_id is None or is_internal_operation_id(operation_id)
        request = {"profile_id": profile_id, "runtime_instance_id": target}
        previous = self.operations.begin(
            command_id, request, internal=internal
        )
        if previous is not None:
            return previous
        result = {
            "profile_id": profile_id,
            "runtime_instance_id": target,
            "status": "stopped",
        }
        if session is not None and session.runtime_instance_id != target:
            # The target instance was superseded by a newer one. The
            # command is a no-op result: the replacement is protected
            # and must not be reported as stopped.
            superseded = {
                "profile_id": profile_id,
                "runtime_instance_id": target,
                "status": "superseded_noop",
            }
            self.operations.complete(
                command_id, request, superseded, internal=internal
            )
            return superseded
        if session is None:
            owned = [
                item
                for item in await asyncio.to_thread(
                    self.docker.scan_active_containers
                )
                if item["profile_id"] == profile_id
            ]
            matching = [item for item in owned if item["instance_id"] == target]
            if not matching:
                absent = {
                    "profile_id": profile_id,
                    "runtime_instance_id": target,
                    "status": "already_absent",
                }
                self.operations.complete(
                    command_id, request, absent, internal=internal
                )
                return absent
            if len(matching) != len(owned):
                raise DockerSandboxError(
                    "Mixed runtime instances require reconciliation"
                )
            config_version = int(matching[0]["config_version"])
            session = ActiveSession(
                profile_id,
                target,
                config_version,
                0,
                "",
                "",
                observed_state="stopping",
            )
            self._sessions[profile_id] = session
        curr_inst = session.runtime_instance_id if session else "unknown"
        cfg_ver = session.config_version if session else 1

        if report_to_api:
            await self._report_observed(
                profile_id, curr_inst, "stopping", cfg_ver, reason="stop_requested"
            )
        if session is not None:
            session.observed_state = "stopping"

        await self.disconnect_viewers(profile_id)

        teardown_error: Exception | None = None
        try:
            await self.docker.teardown_profile(profile_id)
        except Exception as exc:  # noqa: BLE001 - teardown failure recorded for controlled propagation
            teardown_error = exc
            logger.error(
                "Sandbox teardown failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
        if teardown_error is not None:
            logger.warning(
                "Sandbox teardown failed; port retained pending cleanup: "
                "profile=%s",
                profile_id,
            )
            raise DockerSandboxError(
                "Sandbox teardown failed; residual containers require cleanup"
            ) from teardown_error
        if not await self._confirm_sandbox_gone(profile_id):
            logger.warning(
                "Sandbox removal unverified; port retained pending cleanup: "
                "profile=%s",
                profile_id,
            )
            raise DockerSandboxError(
                "Sandbox removal unverified; residual containers require cleanup"
            )
        if self._sessions.get(profile_id) is session:
            await self.ports.release(profile_id)
            self._sessions.pop(profile_id, None)
            self._terminal_observations.discard(
                (profile_id, curr_inst, cfg_ver)
            )
            self._policy_paused.pop((profile_id, curr_inst), None)
            self._policy_fail_closed.discard((profile_id, curr_inst))
            self.forget_instance_events(profile_id, curr_inst)
        self._stream_idle_since.pop(profile_id, None)
        self._idle_since.pop(profile_id, None)
        self._consumer_interest.pop(profile_id, None)
        self._consumer_revision.pop(profile_id, None)
        self._gateway_epochs.pop(profile_id, None)
        self._preview_interest_expiry.pop(profile_id, None)
        self._browser_consumer_active = {
            k: v for k, v in self._browser_consumer_active.items() if k[0] != profile_id
        }

        if report_to_api:
            await self._report_observed(
                profile_id, curr_inst, "stopped", cfg_ver, reason="stop_requested"
            )
        self.operations.complete(
            command_id, request, result, internal=internal
        )
        self._registration.pop(profile_id, None)
        self._update_transport(
            profile_id,
            browser_state="stopped",
            stream_state="stopped",
            transport_state="unknown",
        )
        logger.info(
            f"Profile {profile_id} cleanly stopped and resources reclaimed."
        )
        return result

    async def disconnect_viewers(self, profile_id: str) -> None:
        """Best-effort viewer closure; teardown never depends on signaling."""
        session = self._sessions.get(profile_id)
        if session is None:
            return
        if self.gateway_control is None:
            logger.warning(
                "Viewer disconnect skipped: Gateway control is not configured "
                "(profile=%s)",
                profile_id,
            )
            return
        try:
            async with asyncio.timeout(2.0):
                await self.gateway_control.disconnect_viewers(
                    profile_id, session.runtime_instance_id
                )
        except (httpx.HTTPError, OSError, TimeoutError) as exc:
            logger.warning(
                "Viewer disconnect failed; continuing teardown: profile=%s "
                "error_type=%s",
                profile_id,
                type(exc).__name__,
            )

    async def reset_blocked(self, profile_id: str, operation_id: str) -> None:
        response = await self.api.patch(
            f"/api/v1/internal/supervisor/profiles/{quote(profile_id, safe='')}/runtime/desired-state",
            headers=dict(self._auth_headers(), **{"Idempotency-Key": operation_id}),
            json={"desired_state": "running"},
        )
        response.raise_for_status()
        # t083: the intent change is ours; realign the mirrored state.
        self.state_cache.note_local_write()

    async def apply_profile_quota(self, profile_id: str, quota: dict[str, Any]) -> None:
        session = self._sessions.get(profile_id)
        if (
            session is None
            or session.runtime_instance_id != quota["runtime_instance_id"]
        ):
            return
        if self.gateway_control is None:
            raise RuntimeError("Gateway control RPC is not configured")
        await self.gateway_control.set_quota(
            profile_id,
            session.runtime_instance_id,
            quota["max_fps_cap"],
        )

    async def _viewer_presence_signals(
        self, profile_id: str, runtime_instance_id: str
    ) -> tuple[bool | None, bool | None, bool | None]:
        """Read Gateway-authored viewer/handshake presence.

        Returns ``(viewer, handshaking, foreground)``. A missing or failed
        presence read is unknown for all three, never a guessed zero: the
        caller must fail safe and keep the consumer alive. Older test doubles
        without ``viewer_presence`` fall back to the legacy foreground read.
        """
        if self.gateway_control is None:
            return None, None, None
        presence_method = getattr(self.gateway_control, "viewer_presence", None)
        if callable(presence_method):
            try:
                presence = await presence_method(profile_id, runtime_instance_id)
            except (httpx.HTTPError, OSError, ValueError) as exc:
                logger.warning(
                    "Viewer presence unavailable: profile=%s error_type=%s",
                    profile_id,
                    type(exc).__name__,
                )
                return None, None, None
            viewer = (
                presence.active_viewer_sockets > 0 or presence.foreground
            )
            previous_epoch = self._gateway_epochs.get(profile_id)
            if presence.gateway_epoch:
                if previous_epoch != presence.gateway_epoch:
                    self._gateway_epochs[profile_id] = presence.gateway_epoch
                    if not viewer and presence.handshaking == 0:
                        # First snapshot after a Gateway restart is not a
                        # zero proof yet; require a second stable snapshot.
                        return None, None, None
            return viewer, presence.handshaking > 0, presence.foreground
        try:
            foreground = await self.gateway_control.has_foreground_viewers(
                profile_id, runtime_instance_id
            )
        except (httpx.HTTPError, OSError, ValueError) as exc:
            logger.warning(
                "Visibility unavailable: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
            return None, None, None
        last_hs = getattr(self.gateway_control, "last_handshaking", None)
        handshaking = (
            bool(last_hs(profile_id, runtime_instance_id))
            if callable(last_hs)
            else None
        )
        return foreground, handshaking, foreground

    async def _sync_viewer_presence(self, profile_id: str) -> None:
        session = self._sessions.get(profile_id)
        if session is None:
            return
        revision = self._consumer_revision.get(profile_id, 0)
        viewer, handshaking, _foreground = await self._viewer_presence_signals(
            profile_id, session.runtime_instance_id
        )
        if self._consumer_revision.get(profile_id, 0) != revision:
            # A new demand/release landed while the snapshot was in flight;
            # it is newer than this response and must win.
            return
        updates: dict[str, bool | None] = {"viewer": viewer}
        if handshaking is not None:
            updates["handshaking"] = handshaking
        self.update_consumer_interest(profile_id, **updates)

    async def _expire_preview_interest_if_due(self, profile_id: str) -> None:
        preview_deadline = self._preview_interest_expiry.get(profile_id)
        if preview_deadline is not None and time.monotonic() >= preview_deadline:
            self._preview_interest_expiry.pop(profile_id, None)
            await self.set_preview_interest(profile_id, False)

    def _reap_expired_automation_demand(self, profile_id: str) -> None:
        demand_until = getattr(self, "_automation_demand_until", None)
        if not isinstance(demand_until, dict) or profile_id not in demand_until:
            return
        if self._cdp_tunnel_counts.get(profile_id, 0) > 0:
            demand_until.pop(profile_id, None)
        elif time.monotonic() >= demand_until[profile_id]:
            demand_until.pop(profile_id, None)
            self.set_automation_interest(profile_id, False)

    def _update_idle_sleep_timer(
        self, profile_id: str, interest: Any
    ) -> float:
        # t113 AC-005 / t119: track idle duration only while managed by
        # auto-sleep; consumers, disabled global setting, or per-profile
        # exemption clear it so recovery restarts the idle timer cleanly.
        global_enabled, profile_exempt, _ = self._resolved_idle_sleep_policy(
            profile_id
        )
        if interest.has_consumer or not global_enabled or profile_exempt:
            self._idle_since.pop(profile_id, None)
            return 0.0
        started = self._idle_since.setdefault(profile_id, time.monotonic())
        return time.monotonic() - started

    async def _sample_running_session(
        self, session: ActiveSession
    ) -> ProfileResourceTarget | None:
        revision = self._consumer_revision.get(session.profile_id, 0)
        viewer_signal, handshaking_signal, foreground = (
            await self._viewer_presence_signals(
                session.profile_id, session.runtime_instance_id
            )
        )
        if self._sessions.get(session.profile_id) is not session:
            return None
        # t113 AC-001/007: feed the single consumer-interest source.
        # A failed presence read is "unknown" (fail-safe: keep the
        # instance up), never an excuse to sleep or tear down media.
        # A snapshot that raced a newer demand/release is dropped.
        if self._consumer_revision.get(session.profile_id, 0) == revision:
            updates: dict[str, bool | None] = {"viewer": viewer_signal}
            if handshaking_signal is not None:
                updates["handshaking"] = handshaking_signal
            self.update_consumer_interest(session.profile_id, **updates)
        await self._expire_preview_interest_if_due(session.profile_id)
        self._reap_expired_automation_demand(session.profile_id)
        interest = self.get_consumer_interest(session.profile_id)
        if self.stream_on_demand:
            if interest.wants_media:
                await self.ensure_stream_for_consumer(session.profile_id)
            else:
                await self._maybe_teardown_idle_stream(
                    session.profile_id, session, interest
                )
        await self.sync_consumer_browser_state(session.profile_id)
        interest = self.get_consumer_interest(session.profile_id)
        idle_seconds = self._update_idle_sleep_timer(session.profile_id, interest)
        await self.maybe_idle_sleep(session.profile_id, idle_seconds)
        if interest.viewer or interest.handshaking or interest.automation:
            visible_for_target: bool | None = True
        elif foreground is None:
            visible_for_target = None
        else:
            visible_for_target = False
        container_ids = tuple(
            cid
            for cid in (session.browser_container_id, session.stream_container_id)
            if cid
        )
        return ProfileResourceTarget(
            session.profile_id,
            session.runtime_instance_id,
            container_ids,
            visible_for_target,
        )

    async def sample_resources(self) -> None:
        if self.gateway_control is None or self.resource_monitor is None:
            raise RuntimeError("Supervisor resource control is not configured")
        targets = []
        for session in list(self._sessions.values()):
            if session.observed_state != "running":
                continue
            target = await self._sample_running_session(session)
            if target is not None:
                targets.append(target)
        await self.resource_monitor.sample(targets)

    async def report_terminal_observation(
        self,
        profile_id: str,
        runtime_instance_id: str,
        config_version: int,
        *,
        observed_state: str,
        reason: str,
    ) -> bool:
        """Report a terminal Agent/Docker fact once per runtime generation."""
        key = (profile_id, runtime_instance_id, config_version)
        if key in self._terminal_observations:
            return False
        delivered = await self._report_observed(
            profile_id,
            runtime_instance_id,
            observed_state,
            config_version,
            reason=reason,
        )
        if delivered:
            self._terminal_observations.add(key)
            session = self._sessions.get(profile_id)
            if (
                session is not None
                and session.runtime_instance_id == runtime_instance_id
            ):
                session.observed_state = observed_state
                if observed_state == "stopped" and reason == "normal_exit":
                    session.desired_state = "stopped"
            if observed_state == "stopped":
                self._scan_requested = True
            return True
        return False

    async def _report_observed(
        self,
        profile_id: str,
        runtime_instance_id: str,
        state: str,
        config_version: int,
        *,
        reason: str | None = None,
    ) -> bool:
        payload = {
            "runtime_instance_id": runtime_instance_id,
            "observed_state": state,
            "config_version": config_version,
            "reason": reason,
        }
        # Browser version facts belong to a running generation only; stopped
        # and error reports leave them unset so the repository clears them.
        version_fields: dict[str, Any] = {}
        if state == "running":
            product, user_agent = self._read_browser_version(profile_id)
            version_fields = {
                "browser_product": product,
                "browser_user_agent": user_agent,
            }
        url = (
            f"/api/v1/internal/supervisor/runtimes/observed?profile_id={quote(profile_id, safe='')}"
        )
        try:
            resp = await self.api.post(
                url,
                headers=self._auth_headers(),
                json={**payload, **version_fields},
            )
            # A 422 is a contract rejection, reported as not delivered
            # (t069): the payload is never resent with fields dropped
            # to appease an older request model, so a failed report
            # cannot masquerade as convergence.
            delivered = resp.status_code == 200
            if delivered:
                # t083: our own write changed the mirrored state.
                self.state_cache.note_local_write()
            return delivered
        except Exception as e:  # noqa: BLE001 - API state report network failure logged and returns False
            logger.warning(
                "Observed state report failed: state=%s error_type=%s",
                state,
                type(e).__name__,
            )
            return False
