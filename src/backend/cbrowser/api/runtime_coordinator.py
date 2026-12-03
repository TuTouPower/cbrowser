"""Runtime Coordinator and SSE Broadcaster for cbrowser Control API."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
import uuid
from collections import deque
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import httpx

from cbrowser.domain.models import (
    PreviewPolicySyncRequest,
    ProfilePreviewEvent,
    ProfileRuntimeEvent,
    ProfileRuntimeEventData,
    SearchDefaultsStatusData,
    TransportObservationData,
)
from cbrowser.api.v1.runtime_views import make_runtime_event_data
from cbrowser.font_sets.manifest import PLATFORM_DETECTION_LABELS
from cbrowser.services.pending_delivery import PendingDeliveryDriver
from cbrowser.services.profile_service import ProfileNotFoundError, ProfileService
from cbrowser.shared.fencing import fence_by_instance
from cbrowser.api.state_projection import profile_state_from_runtime
from cbrowser.shared.state_protocol import (
    API_EPOCH,
    MAX_STATE_BATCH,
    IdleSleepPolicy,
    StateChangeNotice,
)
from pydantic import SecretStr

logger = logging.getLogger("cbrowser.api.runtime_coordinator")

_PLATFORM_DETECTION_LABELS = PLATFORM_DETECTION_LABELS


@dataclass(frozen=True)
class TypedSseEvent:
    """An SSE event with an arbitrary name and a JSON-serializable payload.

    Used for t094 probe-job progress so the event participates in the same
    replay history and `Last-Event-ID` semantics as runtime_state events.
    """

    id: str
    event: str
    data: Any

    def payload_json(self) -> str:
        if hasattr(self.data, "model_dump_json"):
            return self.data.model_dump_json()
        return json.dumps(self.data, separators=(",", ":"))


class ReconcileOutcome(Enum):
    CONVERGED = "converged"
    RETRYABLE = "retryable"
    TERMINATED = "terminated"


class SearchDefaultsConflictError(RuntimeError):
    """The search-defaults retry names a stale instance (HTTP 409)."""


class SearchDefaultsUnavailableError(RuntimeError):
    """The search-defaults operation cannot reach the runtime (HTTP 503)."""


class RuntimeEventBroadcaster:
    """In-memory event hub for Server-Sent Events (SSE) with history ring buffer."""

    def __init__(self, maxlen: int = 1000):
        self._epoch = secrets.token_hex(16)
        self._next_event_id: int = 1
        self._history: deque[ProfileRuntimeEvent | TypedSseEvent] = deque(maxlen=maxlen)
        self._subscribers: set[asyncio.Queue[ProfileRuntimeEvent | TypedSseEvent | str]] = set()
        self._lock = asyncio.Lock()

    def _format_event_id(self, sequence: int) -> str:
        return f"{self._epoch}:{sequence}"

    @staticmethod
    def _parse_event_id(event_id: str) -> tuple[str, int] | None:
        try:
            epoch, sequence = event_id.rsplit(":", 1)
            return epoch, int(sequence)
        except (AttributeError, ValueError):
            return None

    async def publish(self, data: ProfileRuntimeEventData) -> ProfileRuntimeEvent:
        async with self._lock:
            event_id = self._format_event_id(self._next_event_id)
            self._next_event_id += 1
            event = ProfileRuntimeEvent(id=event_id, event="runtime_state", data=data)
            self._history.append(event)
            for q in list(self._subscribers):
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    # Drop oldest from full subscriber queue to keep real-time
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        q.put_nowait(event)
                    except asyncio.QueueFull:
                        pass
            return event

    async def publish_typed(self, event_name: str, data: Any) -> TypedSseEvent:
        """Publish a named event into the replay history (t094)."""
        async with self._lock:
            event_id = self._format_event_id(self._next_event_id)
            self._next_event_id += 1
            event = TypedSseEvent(id=event_id, event=event_name, data=data)
            self._history.append(event)
            for q in list(self._subscribers):
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        q.put_nowait(event)
                    except asyncio.QueueFull:
                        pass
            return event

    @staticmethod
    def _payload(event: ProfileRuntimeEvent | TypedSseEvent) -> str:
        return (
            event.payload_json()
            if isinstance(event, TypedSseEvent)
            else event.data.model_dump_json()
        )

    async def publish_transient(self, event_name: str, data: Any) -> None:
        payload = (
            data.model_dump_json()
            if hasattr(data, "model_dump_json")
            else json.dumps(data, separators=(",", ":"))
        )
        frame = f"event: {event_name}\ndata: {payload}\n\n"
        async with self._lock:
            for q in list(self._subscribers):
                try:
                    q.put_nowait(frame)
                except asyncio.QueueFull:
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        q.put_nowait(frame)
                    except asyncio.QueueFull:
                        pass

    async def subscribe(
        self,
        last_event_id: str | None = None,
        initial_snapshot_provider: Callable[[], list[ProfileRuntimeEventData]]
        | None = None,
    ) -> AsyncGenerator[str, None]:
        q: asyncio.Queue[ProfileRuntimeEvent | str] = asyncio.Queue(maxsize=100)
        initial_events: list[ProfileRuntimeEvent] = []
        resync_required = False
        async with self._lock:
            replayed = False
            if last_event_id:
                parsed = self._parse_event_id(last_event_id)
                if parsed is not None:
                    target_epoch, target_id = parsed
                    history_sequences = [
                        int(event.id.rsplit(":", 1)[1]) for event in self._history
                    ]
                    last_published = self._next_event_id - 1
                    if target_epoch == self._epoch and target_id <= last_published:
                        if not history_sequences or (
                            min(history_sequences) - 1
                            <= target_id
                            <= max(history_sequences)
                        ):
                            # The shared history still covers the gap (or the
                            # subscriber is already up to date): replay only
                            # what is missing, nothing is rebuilt.
                            initial_events = [
                                event
                                for event in self._history
                                if int(event.id.rsplit(":", 1)[1]) > target_id
                            ]
                            replayed = True
                        # else: the id fell out of the retained window; fall
                        # through to an explicit snapshot rebuild below.

            if not replayed and initial_snapshot_provider is not None:
                # One consistent read under the same lock publish() uses, so
                # the snapshot, its live base point and the subscriber
                # registration share a single ordering: no live event can be
                # missed or delivered before older snapshot state. Snapshot
                # frames are private to this subscriber — they never enter
                # the shared history — and all carry the base point id (the
                # last live sequence at snapshot time), so a later reconnect
                # resumes replay exactly after the base point.
                raw_res = initial_snapshot_provider()
                if asyncio.iscoroutine(raw_res):
                    snapshot_data_list = await raw_res
                else:
                    snapshot_data_list = raw_res
                base_id = self._format_event_id(self._next_event_id - 1)
                for data in snapshot_data_list:
                    # A snapshot provider may include typed events (e.g.
                    # in-flight t094 probe jobs) alongside runtime data so a
                    # reconnect can rebuild job progress after the ring buffer
                    # window is exceeded (t094 AC-004/AC-005).
                    if isinstance(data, TypedSseEvent):
                        initial_events.append(data)
                    else:
                        initial_events.append(
                            ProfileRuntimeEvent(
                                id=base_id, event="runtime_state", data=data
                            )
                        )
            elif not replayed and last_event_id:
                # The caller asked to resume from an id we cannot serve and
                # no snapshot provider exists: say so explicitly instead of
                # silently truncating the stream.
                resync_required = True

            # Register only after the snapshot/catch-up is built while holding
            # the same lock as publish(), so no live event can fall into the
            # gap between the snapshot base point and live delivery.
            self._subscribers.add(q)

        try:
            if resync_required:
                yield ": resync-required\n\n"
            for event in initial_events:
                payload = self._payload(event)
                yield f"id: {event.id}\nevent: {event.event}\ndata: {payload}\n\n"

            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=15.0)
                    if isinstance(event, str):
                        yield event
                        continue
                    payload = self._payload(event)
                    yield f"id: {event.id}\nevent: {event.event}\ndata: {payload}\n\n"
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            self._subscribers.discard(q)


CONVERGENCE_DEADLINE_SECONDS = 300.0


class RuntimeCoordinator:
    """Coordinates Profile runtime desires with external Supervisor via RPC."""

    def __init__(
        self,
        supervisor_url: str | None,
        supervisor_token: SecretStr | str | None,
        profile_service: ProfileService,
        require_supervisor: bool = False,
        max_retries: int | None = None,
        stop_max_retries: int = 5,
        initial_backoff: float = 0.5,
        max_backoff: float = 10.0,
        backoff_factor: float = 2.0,
        transport: httpx.AsyncBaseTransport | None = None,
        event_broadcaster: RuntimeEventBroadcaster | None = None,
        geoip_db_path: str | Path | None = None,
        convergence_clock: Callable[[], float] | None = None,
    ):
        clean_url = supervisor_url.strip().rstrip("/") if supervisor_url else None
        token_val = None
        if supervisor_token is not None:
            token_val = (
                supervisor_token.get_secret_value()
                if isinstance(supervisor_token, SecretStr)
                else str(supervisor_token).strip()
            )

        if require_supervisor and (not clean_url or not token_val):
            raise RuntimeError("Supervisor URL and token must be configured")

        self.supervisor_url = clean_url
        self._token_str = token_val
        self.profile_service = profile_service
        self.require_supervisor = require_supervisor
        self.max_retries = max_retries
        self.stop_max_retries = stop_max_retries
        self.initial_backoff = initial_backoff
        self.max_backoff = max_backoff
        self.backoff_factor = backoff_factor
        self.transport = transport
        self.broadcaster = event_broadcaster or RuntimeEventBroadcaster()
        # t096 AC-002: resolved once at the composition root (app.py) and
        # handed to the probe runner; never read from env inside probe I/O.
        self.geoip_db_path = geoip_db_path

        # t115: (intent_generation, started_monotonic); keyed by persisted
        # generation so a new intent resets the deadline.
        self._intent_since: dict[str, tuple[int, float]] = {}
        self._clock = convergence_clock or time.monotonic
        self._search_defaults: dict[str, SearchDefaultsStatusData | None] = {}
        self._transport: dict[str, TransportObservationData | None] = {}
        self._active_tasks: dict[str, asyncio.Task] = {}
        self._publish_tasks: set[asyncio.Task[None]] = set()
        self._client: httpx.AsyncClient | None = None
        self._pending_preview_policy: dict[str, PreviewPolicySyncRequest] = {}
        self._preview_interest_until: dict[str, float] = {}
        # t117 AC-005: independent observer leases. The aggregate map above
        # remains the per-Profile Supervisor lease (latest observer deadline).
        self._preview_interest_observers: dict[str, dict[str, float]] = {}
        self._preview_interest_lock = asyncio.Lock()
        self._preview_rebuild_task: asyncio.Task[None] | None = None
        self._preview_interest_default_ttl = float(
            os.environ.get("CBROWSER_PREVIEW_INTEREST_TTL_SEC", "30")
        )
        # t112: side-effect deliveries (preview policy, close-tunnel
        # confirmation) are owned by a fenced, backed-off driver — not by
        # the per-profile convergence loop. They are driven by the
        # observation sweep with explicit backoff and expiry.
        self._deliveries = PendingDeliveryDriver(
            on_expired=self._on_delivery_expired,
        )
        self._running: bool = False
        self._observation_task: asyncio.Task | None = None
        # t031: set by app lifespan after the control service is built.
        # None in tests that construct the coordinator standalone.
        self.control_service = None

    def is_enabled(self) -> bool:
        return bool(self.supervisor_url and self._token_str)

    @staticmethod
    def _is_running_converged(runtime: Any) -> bool:
        return (
            getattr(runtime, "desired_state", None) == "running"
            and getattr(runtime, "observed_state", None) == "running"
            and getattr(runtime, "runtime_instance_id", None) is not None
        )

    def get_last_error(
        self, profile_id: str, runtime: Any = None
    ) -> str | None:
        """Read the intent-bound error (t115).

        Pure read: an error settles when a new intent generation supersedes
        it or when an instance of its target version (or newer) is running.
        There is no independent error store and no clear path.
        """
        del profile_id
        if runtime is None:
            return None
        if getattr(runtime, "desired_state", None) != "running":
            return None
        message = getattr(runtime, "last_error", None)
        if not message:
            return None
        bound_generation = getattr(runtime, "last_error_intent_generation", None)
        if bound_generation is None or bound_generation != getattr(
            runtime, "intent_generation", None
        ):
            return None
        if not self._is_running_converged(runtime):
            return message
        bound_version = getattr(runtime, "last_error_config_version", None)
        if bound_version is None:
            return None
        runtime_version = getattr(runtime, "config_version", None)
        if isinstance(runtime_version, int) and runtime_version >= bound_version:
            return None
        return message

    def egress_probe_runner(self):
        """Production egress-probe runner (t094, injection made explicit in
        t096): in-process, explicit-proxy only. The container sandbox and
        Supervisor RPC were removed; the runner is always available and
        never falls back to direct egress. Its GeoIpLookup is built from
        the path injected by the caller, not from hidden environment.
        """
        from cbrowser.services.egress_probe import InProcessEgressProbeRunner
        from cbrowser.shared.egress import GeoIpLookup

        return InProcessEgressProbeRunner(
            geoip=GeoIpLookup(db_path=self.geoip_db_path)
        )

    async def get_font_runtime(
        self, profile_id: str, runtime=None
    ) -> tuple[str | None, list[str]]:
        """Resolve the bound font set and its missing detection fonts.

        t081: the answer comes from the font asset catalog (metadata
        recorded at verification time) — this path never opens font
        bytes or hashes content, so REST/SSE/list reads cost the same
        for any set size.  When a runtime record is supplied, the
        reported set is the one the RUNNING instance was bound to (the
        config at ``runtime.config_version``), so a pending config
        change is never reported as the live instance's fonts; without
        a runtime record the profile's current config is reported
        (stopped state).  A set the catalog does not record as verified
        reports every detection font as uncovered; the Supervisor's
        launch gate still fails closed on it separately.  Any read
        failure degrades to the set id with an empty missing list and
        never breaks a runtime response.
        """
        try:
            profile = await self.profile_service.get_profile(profile_id)
        except Exception:  # noqa: BLE001
            return None, []
        if runtime is not None and runtime.config_version != profile.current_config_version:
            try:
                snapshot = await self.profile_service.get_config_version(
                    profile_id, runtime.config_version
                )
            except Exception:  # noqa: BLE001
                snapshot = None
            if snapshot is None:
                # AC-006: never report the pending (current) config as
                # the running instance's fonts.  Without the bound
                # snapshot the honest answer is "unknown", not the
                # newer config the instance never started with.
                return None, []
            return await self._font_runtime_from(
                snapshot.config.get("font_set_id"),
                snapshot.config.get("fingerprint_platform"),
            )
        config = profile.config
        return await self._font_runtime_from(
            config.font_set_id, config.fingerprint_platform
        )

    async def _font_runtime_from(
        self, font_set_id, platform
    ) -> tuple[str | None, list[str]]:
        from cbrowser.font_sets import DETECTION_FONTS

        if not font_set_id:
            # t075: bindings are guaranteed by creation/migration; a
            # missing one is reported as "no binding known", never as
            # the abolished base-fonts "unconfigured" state.
            return None, []
        if platform not in _PLATFORM_DETECTION_LABELS:
            return str(font_set_id), []
        labels = _PLATFORM_DETECTION_LABELS[platform]
        try:
            record = await self.profile_service.font_catalog().get_asset(
                platform, str(font_set_id)
            )
        except Exception:  # noqa: BLE001
            return str(font_set_id), []
        if record is None or not record.verified:
            return str(font_set_id), sorted(
                {
                    name
                    for label in labels
                    for name in DETECTION_FONTS.get(label, ())
                }
            )
        detection = record.detection
        missing = sorted(
            {
                name
                for label in labels
                for name in detection.get(label, {}).get("missing", [])
            }
        )
        return str(font_set_id), missing

    def get_search_defaults(
        self, profile_id: str
    ) -> SearchDefaultsStatusData | None:
        return self._search_defaults.get(profile_id)

    def fenced_search_defaults(
        self, profile_id: str, runtime_instance_id: str | None
    ) -> SearchDefaultsStatusData | None:
        """Cached status only when it belongs to the given live instance.

        Every surface that pairs a status with an instance id (REST view,
        SSE snapshot, live publish) must apply this fence, or an instance
        switch can briefly broadcast the old instance's status under the
        new instance's id (review t022_code_f010).
        """
        return fence_by_instance(
            self._search_defaults.get(profile_id), runtime_instance_id
        )

    async def refresh_search_defaults(
        self, profile_id: str
    ) -> SearchDefaultsStatusData | None:
        """Best-effort refresh of the cached search-defaults status.

        Reads the supervisor's fenced observation of the live agent. Any
        failure keeps the previously cached value; this status never
        affects runtime readiness.
        """
        if not self.is_enabled():
            return self.get_search_defaults(profile_id)
        import httpx

        if not self._client:
            self._client = httpx.AsyncClient(
                transport=self.transport, timeout=10.0, trust_env=False
            )
        url = (
            f"{self.supervisor_url}/supervisor/v1/profiles/"
            f"{quote(profile_id, safe='')}/search-defaults"
        )
        headers = {"Authorization": f"Bearer {self._token_str}"}
        try:
            resp = await self._client.get(url, headers=headers)
        except Exception:  # noqa: BLE001 - status refresh is best-effort only
            return self.get_search_defaults(profile_id)
        if resp.status_code != 200:
            return self.get_search_defaults(profile_id)
        try:
            payload = resp.json()
            raw_status = payload.get("search_defaults")
            status = (
                SearchDefaultsStatusData.model_validate(raw_status)
                if raw_status is not None
                else None
            )
            # Only surface a status that belongs to the instance the
            # supervisor currently fenced for this profile.
            if status is not None and (
                payload.get("runtime_instance_id") is None
                or status.runtime_instance_id != payload.get("runtime_instance_id")
            ):
                status = None
        except Exception:  # noqa: BLE001 - malformed supervisor payload keeps the cache
            return self.get_search_defaults(profile_id)
        self._search_defaults[profile_id] = status
        return status

    async def close_supervisor_tunnels(
        self, profile_id: str, generation: int
    ) -> bool:
        """Ask the Supervisor to close its tunnels for the profile (t031).

        A failed close registers a fenced delivery with the driver; the
        observation sweep retries it with bounded backoff/expiry. The
        control record's pending flag remains authoritative until the
        confirmation succeeds.
        """
        if not self.is_enabled():
            return False
        import httpx

        if not self._client:
            self._client = httpx.AsyncClient(
                transport=self.transport, timeout=10.0, trust_env=False
            )
        url = (
            f"{self.supervisor_url}/supervisor/v1/profiles/"
            f"{quote(profile_id, safe='')}/control/close-tunnels"
        )
        headers = {"Authorization": f"Bearer {self._token_str}"}
        try:
            resp = await self._client.post(
                url, json={"generation": generation}, headers=headers
            )
        except Exception:  # noqa: BLE001 - close failure degrades to pending
            self._register_close_delivery(profile_id, generation)
            return False
        if resp.status_code != 200:
            self._register_close_delivery(profile_id, generation)
            return False
        try:
            body = resp.json()
        except Exception:  # noqa: BLE001 - undecodable close is unconfirmed
            self._register_close_delivery(profile_id, generation)
            return False
        if body.get("attendant_released") is not True:
            self._register_close_delivery(profile_id, generation)
            return False
        self._deliveries.clear(f"close:{profile_id}", generation=generation)
        return True

    async def _on_delivery_expired(self, key: str) -> None:
        """t112: an expired delivery must not leave a durable pending flag
        with no retry path. Fail-open: clear the pending close so the
        stale control generation stops blocking; the user-visible state
        remains authoritative in the API."""
        if key.startswith("close:"):
            profile_id = key.split(":", 1)[1]
            control = self.control_service
            if control is not None:
                try:
                    await control.clear_pending_supervisor_close(profile_id)
                except Exception:  # noqa: BLE001 - best-effort cleanup
                    logger.warning(
                        "Failed clearing expired close pending: profile=%s",
                        profile_id,
                    )

    def _register_close_delivery(self, profile_id: str, generation: int) -> None:
        self._deliveries.register(
            key=f"close:{profile_id}",
            generation=generation,
            payload=(profile_id, generation),
            deliver=self._deliver_close,
        )

    async def _deliver_close(self, payload: object) -> bool:
        profile_id, generation = payload  # type: ignore[misc]
        control = self.control_service
        if control is None:
            return False
        confirmed = await control.retry_pending_supervisor_close(profile_id)
        if confirmed:
            self._deliveries.clear(f"close:{profile_id}", generation=generation)
        return confirmed is True

    async def list_attendant_dialogs(
        self, profile_id: str
    ) -> list[dict] | None:
        """Peek held dialogs via the Supervisor (t031 answer path).

        Returns None when the Supervisor is disabled or unreachable;
        an empty list means the attendant is reachable and holds
        nothing for this profile.
        """
        if not self.is_enabled():
            return None
        import httpx

        if not self._client:
            self._client = httpx.AsyncClient(
                transport=self.transport, timeout=10.0, trust_env=False
            )
        url = (
            f"{self.supervisor_url}/supervisor/v1/profiles/"
            f"{quote(profile_id, safe='')}/control/dialogs"
        )
        headers = {"Authorization": f"Bearer {self._token_str}"}
        try:
            resp = await self._client.get(url, headers=headers)
        except Exception:  # noqa: BLE001 - unreachable Supervisor degrades
            return None
        if resp.status_code != 200:
            return None
        try:
            body = resp.json()
        except ValueError:
            return None
        dialogs = body.get("dialogs")
        return dialogs if isinstance(dialogs, list) else None

    async def answer_attendant_dialog(
        self,
        profile_id: str,
        target_id: str,
        accept: bool,
        prompt_text: str | None = None,
    ) -> dict | None:
        """Answer a held dialog via the Supervisor (t031 answer path)."""
        if not self.is_enabled():
            return None
        import httpx

        if not self._client:
            self._client = httpx.AsyncClient(
                transport=self.transport, timeout=10.0, trust_env=False
            )
        url = (
            f"{self.supervisor_url}/supervisor/v1/profiles/"
            f"{quote(profile_id, safe='')}/control/answer-dialog"
        )
        headers = {"Authorization": f"Bearer {self._token_str}"}
        payload: dict[str, Any] = {"target_id": target_id, "accept": accept}
        if prompt_text is not None:
            payload["prompt_text"] = prompt_text
        try:
            resp = await self._client.post(
                url, json=payload, headers=headers
            )
        except Exception:  # noqa: BLE001 - unreachable Supervisor degrades
            return None
        if resp.status_code != 200:
            return None
        try:
            body = resp.json()
        except ValueError:
            return None
        dialog = body.get("dialog")
        return dialog if isinstance(dialog, dict) else None

    def get_transport(
        self, profile_id: str
    ) -> TransportObservationData | None:
        return self._transport.get(profile_id)

    def fenced_transport(
        self, profile_id: str, runtime_instance_id: str | None
    ) -> TransportObservationData | None:
        """Cached observation only when it belongs to the live instance.

        Same fence rationale as search-defaults: an instance switch must
        never broadcast the old generation's transport state under the
        new instance's id.
        """
        return fence_by_instance(
            self._transport.get(profile_id), runtime_instance_id
        )

    async def refresh_transport(
        self, profile_id: str
    ) -> TransportObservationData | None:
        """Best-effort refresh of the cached transport observation.

        Any failure keeps the previously cached value; before the first
        successful report the value stays absent (rendered as unknown).
        """
        if not self.is_enabled():
            return self.get_transport(profile_id)
        import httpx

        if not self._client:
            self._client = httpx.AsyncClient(
                transport=self.transport, timeout=10.0, trust_env=False
            )
        url = (
            f"{self.supervisor_url}/supervisor/v1/profiles/"
            f"{quote(profile_id, safe='')}/transport"
        )
        headers = {"Authorization": f"Bearer {self._token_str}"}
        try:
            resp = await self._client.get(url, headers=headers)
        except Exception:  # noqa: BLE001 - observation refresh is best-effort only
            return self.get_transport(profile_id)
        if resp.status_code != 200:
            return self.get_transport(profile_id)
        try:
            payload = resp.json()
            raw = payload.get("transport")
            observation = (
                TransportObservationData.model_validate(raw)
                if raw is not None
                else None
            )
            if observation is not None and (
                payload.get("runtime_instance_id") is None
                or observation.runtime_instance_id
                != payload.get("runtime_instance_id")
            ):
                observation = None
        except Exception:  # noqa: BLE001 - malformed supervisor payload keeps the cache
            return self.get_transport(profile_id)
        self._transport[profile_id] = observation
        return observation

    async def retry_search_defaults(
        self, profile_id: str, request_id: str | None = None
    ) -> SearchDefaultsStatusData | None:
        """Ask the supervisor to retry search-defaults on the live instance.

        Fenced to the instance recorded in the runtime state. The
        request_id is the end-to-end idempotency key: callers repeating a
        submission pass the same key (the router maps the Idempotency-Key
        header), and the supervisor/agent deduplicate on it, so a retried
        HTTP call cannot execute the initialization twice. Without a
        caller key a fresh one is generated for this single call.
        """
        runtime = await self.profile_service.get_runtime(profile_id)
        if not self.is_enabled():
            raise SearchDefaultsUnavailableError("Supervisor is not configured")
        if not runtime.runtime_instance_id:
            raise SearchDefaultsUnavailableError("Profile runtime is not running")
        import httpx

        if not self._client:
            self._client = httpx.AsyncClient(
                transport=self.transport, timeout=10.0, trust_env=False
            )
        url = f"{self.supervisor_url}/supervisor/v1/profiles/search-defaults/retry"
        headers = {"Authorization": f"Bearer {self._token_str}"}
        body = {
            "profile_id": profile_id,
            "runtime_instance_id": runtime.runtime_instance_id,
            "request_id": request_id or f"sd-retry-{uuid.uuid4().hex}",
        }
        try:
            resp = await self._client.post(url, json=body, headers=headers)
        except httpx.TransportError as e:
            raise SearchDefaultsUnavailableError(
                f"Supervisor unreachable: {type(e).__name__}"
            ) from None
        if resp.status_code == 409:
            raise SearchDefaultsConflictError(
                "Search defaults retry conflicts with the live instance"
            )
        if resp.status_code != 200:
            raise SearchDefaultsUnavailableError(
                f"Supervisor search-defaults retry failed ({resp.status_code})"
            )
        # The retry is consumed asynchronously by the runner (request
        # file + status file). Poll the status briefly until the runner
        # reports an outcome stamped with THIS request_id, so the
        # response and the SSE publish reflect this retry's terminal
        # state instead of the stale pre-retry failure (review
        # t022_code_f011). The wait is bounded; on timeout the latest
        # known status is returned and later refreshes converge.
        effective_request_id = body["request_id"]
        status = await self.refresh_search_defaults(profile_id)
        deadline = time.monotonic() + 5.0
        while (
            status is None or status.request_id != effective_request_id
        ) and time.monotonic() < deadline:
            await asyncio.sleep(0.25)
            status = await self.refresh_search_defaults(profile_id)
        await self.publish_profile_change(profile_id)
        return status

    # t083: transport/search-defaults observations are maintained by
    # this bounded background loop; runtime GETs never refresh them
    # synchronously.  The bound caps concurrent downstream reads no
    # matter how many Profiles are running.
    OBSERVATION_REFRESH_INTERVAL_SEC = 15.0
    OBSERVATION_REFRESH_CONCURRENCY = 4

    async def _observation_refresh_loop(self) -> None:
        semaphore = asyncio.Semaphore(self.OBSERVATION_REFRESH_CONCURRENCY)

        async def refresh_one(profile_id: str) -> None:
            async with semaphore:
                await self.refresh_transport(profile_id)
                await self.refresh_search_defaults(profile_id)

        while self._running:
            try:
                # t113 AC-003: expire lapsed per-Profile preview interest leases.
                await self._expire_preview_interests()
                await self._renew_preview_interests()
                # t112: side-effect deliveries (preview policy, close
                # confirmation) are driven here — the observation sweep —
                # with the driver's own backoff/expiry, NOT by the
                # per-profile convergence decision loop. The coordinator
                # only projects state; delivery responsibility is the
                # fenced driver's.
                for pending_profile, request in list(
                    self._pending_preview_policy.items()
                ):
                    key = f"preview:{pending_profile}"
                    if not self._deliveries.has_pending(key):
                        self._deliveries.register(
                            key=key,
                            generation=request.epoch,
                            payload=(pending_profile, request),
                            deliver=self._deliver_preview_policy,
                        )
                await self._deliveries.drive_all(
                    list(self._deliveries._entries.keys())
                )
                targets: list[str] = []
                # t083: select targets one batch at a time (one SELECT
                # per batch) instead of one runtime read per Profile.
                after: str | None = None
                while True:
                    batch = await self.profile_service.list_runtime_batch(
                        after_profile_id=after, limit=MAX_STATE_BATCH
                    )
                    if not batch:
                        break
                    for rt in batch:
                        if (
                            rt.desired_state == "running"
                            and rt.runtime_instance_id is not None
                        ):
                            targets.append(rt.profile_id)
                    after = batch[-1].profile_id
                    if len(batch) < MAX_STATE_BATCH:
                        break
                if targets:
                    await asyncio.gather(
                        *(refresh_one(pid) for pid in targets),
                        return_exceptions=True,
                    )
            except Exception as exc:  # noqa: BLE001 - the sweep must survive any single failure
                logger.warning(
                    "Observation refresh sweep failed: error_type=%s",
                    type(exc).__name__,
                )
            await asyncio.sleep(self.OBSERVATION_REFRESH_INTERVAL_SEC)

    async def rebuild_preview_policies_from_authority(self) -> None:
        """Rebuild preview policy deliveries from DB/authoritative state.

        Pending preview policy and interest leases are process memory only;
        a restart must not leave the Agent on a stale epoch or leave an
        expired interest permanently blocking idle sleep.
        """
        try:
            profiles = await self.profile_service.list_profiles()
        except Exception as exc:  # noqa: BLE001 - rebuild is best-effort
            logger.warning(
                "Preview policy startup rebuild failed: error_type=%s",
                type(exc).__name__,
            )
            return
        for profile in profiles:
            try:
                policy = await self.profile_service.get_preview_policy(profile.id)
                if policy is None:
                    continue
                enabled, epoch = policy
                try:
                    rt = await self.profile_service.get_runtime(profile.id)
                except ProfileNotFoundError:
                    continue
                await self.request_preview_policy(
                    profile.id,
                    bool(enabled),
                    int(epoch),
                    rt.runtime_instance_id,
                )
            except Exception as exc:  # noqa: BLE001 - one Profile must not block the rest
                logger.warning(
                    "Preview policy rebuild skipped: profile=%s error_type=%s",
                    profile.id,
                    type(exc).__name__,
                )

    async def start(self) -> None:
        import httpx

        self._running = True
        self._client = httpx.AsyncClient(
            transport=self.transport,
            timeout=10.0,
            trust_env=False,
        )
        if not self.is_enabled():
            logger.warning("Runtime Coordinator is disabled: supervisor not configured")
            return
        self._observation_task = asyncio.create_task(
            self._observation_refresh_loop()
        )

        # t112: rebuild pending side-effect deliveries after an API
        # restart. The durable control flag is the source of truth;
        # the in-memory driver schedule is reconstructed from it.
        control = self.control_service
        if control is not None:
            try:
                pending = await control.list_pending_supervisor_close()
                for profile_id, generation in pending:
                    self._register_close_delivery(profile_id, generation)
            except Exception as exc:  # noqa: BLE001 - startup rebuild best-effort
                logger.warning(
                    "Pending close delivery rebuild failed: error_type=%s",
                    type(exc).__name__,
                )

        # Preview policy is durable (DB epoch + instance-bound policy
        # file); the in-memory delivery/interest maps are not. Rebuild in
        # the background so a suspended Supervisor cannot delay API startup
        # by one request timeout per Profile.
        self._preview_rebuild_task = asyncio.create_task(
            self.rebuild_preview_policies_from_authority()
        )

        # Startup reconciliation: converge any running desired state
        # without an active instance
        try:
            profiles = await self.profile_service.list_profiles()
            for p in profiles:
                try:
                    rt = await self.profile_service.get_runtime(p.id)
                    if rt.desired_state == "running" and (
                        rt.observed_state != "running" or rt.runtime_instance_id is None
                    ):
                        logger.info(
                            "Scheduling startup convergence for running profile %s",
                            p.id,
                        )
                        self.trigger_reconcile(p.id)
                    elif rt.desired_state == "stopped" and (
                        rt.observed_state != "stopped"
                        or rt.runtime_instance_id is not None
                    ):
                        logger.info(
                            "Scheduling startup convergence for stopped profile %s",
                            p.id,
                        )
                        self.trigger_reconcile(p.id)
                except Exception as e:  # noqa: BLE001 - startup scan must isolate per-profile inspection failure
                    logger.warning(
                        "Error checking runtime on startup for %s: %s", p.id, e
                    )
        except Exception as e:  # noqa: BLE001 - top-level startup task boundary prevents worker crash
            logger.error("Failed to run startup reconciliation scan: %s", e)

    def has_active_task(self, profile_id: str) -> bool:
        """Whether a runtime task is active for the profile."""
        return profile_id in self._active_tasks

    @property
    def publish_task_count(self) -> int:
        """Number of in-flight publish tasks."""
        return len(self._publish_tasks)

    async def stop(self) -> None:
        self._running = False
        preview_rebuild_task = self._preview_rebuild_task
        if preview_rebuild_task is not None and not preview_rebuild_task.done():
            preview_rebuild_task.cancel()
            await asyncio.gather(preview_rebuild_task, return_exceptions=True)
        self._preview_rebuild_task = None
        observation_task = getattr(self, "_observation_task", None)
        if observation_task is not None and not observation_task.done():
            observation_task.cancel()
            await asyncio.gather(observation_task, return_exceptions=True)
        self._observation_task = None
        tasks = list(self._active_tasks.values())
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._active_tasks.clear()

        publish_tasks = list(self._publish_tasks)
        for task in publish_tasks:
            if not task.done():
                task.cancel()
        if publish_tasks:
            await asyncio.gather(*publish_tasks, return_exceptions=True)
        self._publish_tasks.clear()

        if self._client:
            await self._client.aclose()
            self._client = None

    def _on_publish_task_done(self, task: asyncio.Task[None]) -> None:
        self._publish_tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            logger.warning("Background runtime publish failed: %s", error)

    def publish_profile_change_later(self, profile_id: str) -> None:
        """Schedule an SSE publish owned by the coordinator's task set."""
        task = asyncio.create_task(self.publish_profile_change(profile_id))
        self._publish_tasks.add(task)
        task.add_done_callback(self._on_publish_task_done)

    def publish_reference_change_later(
        self, event_name: str, entity_id: str | None = None
    ) -> None:
        """Schedule a transient reference-data change event (t056 A31):
        ``groups_changed`` / ``proxies_changed``.  The payload carries
        only the changed entity id (or null for a reorder); receivers
        invalidate their group/proxy/profile lists and refetch."""
        task = asyncio.create_task(
            self.broadcaster.publish_transient(
                event_name, {"entity_id": entity_id}
            )
        )
        self._publish_tasks.add(task)
        task.add_done_callback(self._on_publish_task_done)

    async def _notify_supervisor_state(
        self,
        *,
        runtime: ProfileRuntime | None = None,
        removed_profile_id: str | None = None,
        idle_sleep: IdleSleepPolicy | None = None,
    ) -> None:
        """Push one minimal state notice to the Supervisor (t083, t119).

        Best-effort by design: a lost notice is realigned by the
        Supervisor's 30-second snapshot fallback, so failures —
        including DTO projection failures — are logged and never
        propagated into the publish path.
        """
        if not self.is_enabled():
            return
        import httpx

        if not self._client:
            self._client = httpx.AsyncClient(
                transport=self.transport, timeout=10.0, trust_env=False
            )
        url = f"{self.supervisor_url}/supervisor/v1/state-changes"
        headers = {"Authorization": f"Bearer {self._token_str}"}
        try:
            notice = StateChangeNotice(
                api_epoch=API_EPOCH,
                states=[profile_state_from_runtime(runtime)] if runtime is not None else [],
                removed=[removed_profile_id] if removed_profile_id else [],
                idle_sleep=idle_sleep,
            )
            resp = await self._client.post(
                url, headers=headers, json=notice.model_dump()
            )
            if resp.status_code != 200:
                logger.warning(
                    "Supervisor state notice rejected: status=%s",
                    resp.status_code,
                )
        except Exception as exc:  # noqa: BLE001 - notice delivery is best-effort
            logger.warning(
                "Supervisor state notice failed: error_type=%s",
                type(exc).__name__,
            )

    async def publish_idle_sleep_policy(self, policy: IdleSleepPolicy) -> None:
        await self._notify_supervisor_state(idle_sleep=policy)

    async def publish_profile_change(self, profile_id: str) -> None:
        try:
            rt = await self.profile_service.get_runtime(profile_id)
            profile = await self.profile_service.get_profile(profile_id)
            await self._notify_supervisor_state(runtime=rt)
            err = self.get_last_error(profile_id, runtime=rt)
            control = None
            if self.control_service is not None:
                try:
                    control = await self.control_service.get_state(profile_id)
                except Exception:  # noqa: BLE001 - control is advisory here
                    control = None
            font_set_id, missing_fonts = await self.get_font_runtime(
                profile_id, runtime=rt
            )
            data = make_runtime_event_data(
                rt,
                profile.current_config_version,
                last_coordinator_error=err,
                search_defaults=self.fenced_search_defaults(
                    profile_id, rt.runtime_instance_id
                ),
                transport=self.fenced_transport(
                    profile_id, rt.runtime_instance_id
                ),
                control=control,
                font_set_id=font_set_id,
                missing_fonts=missing_fonts,
            )
            await self.broadcaster.publish(data)
        except ProfileNotFoundError:
            # The Profile is gone: tell the Supervisor to drop its
            # cached state so no lifecycle action targets it (t083).
            await self._notify_supervisor_state(
                removed_profile_id=profile_id
            )
        except Exception as e:  # noqa: BLE001 - event broadcaster boundary protects coordinator loop
            logger.warning("Error publishing profile runtime change: %s", e)

    async def _post_preview_policy(
        self,
        profile_id: str,
        pending: PreviewPolicySyncRequest,
    ) -> None:
        import httpx

        if not self._client:
            self._client = httpx.AsyncClient(
                transport=self.transport, timeout=10.0, trust_env=False
            )
        url = (
            f"{self.supervisor_url}/supervisor/v1/profiles/"
            f"{quote(profile_id, safe='')}/preview-policy"
        )
        headers = {"Authorization": f"Bearer {self._token_str}"}
        body = pending.model_dump()
        resp = await self._client.post(url, json=body, headers=headers)
        if resp.status_code != 200:
            raise RuntimeError(f"Preview policy sync failed ({resp.status_code})")

    async def request_preview_policy(
        self,
        profile_id: str,
        enabled: bool,
        epoch: int,
        instance: str | None,
    ) -> None:
        pending = self._pending_preview_policy.get(profile_id)
        if pending is not None and pending.epoch > epoch:
            return
        key = f"preview:{profile_id}"
        if pending is None or (
            pending.enabled, pending.epoch, pending.runtime_instance_id
        ) != (enabled, epoch, instance):
            request = PreviewPolicySyncRequest(
                enabled=enabled,
                epoch=epoch,
                runtime_instance_id=instance,
                request_id=uuid.uuid4().hex,
            )
            self._pending_preview_policy[profile_id] = request
            # Register with the fenced delivery driver; a newer epoch
            # supersedes the old delivery entirely.
            self._deliveries.register(
                key=key,
                generation=epoch,
                payload=(profile_id, request),
                deliver=self._deliver_preview_policy,
            )
        elif not self._deliveries.has_pending(key):
            # The driver expired the delivery while the authoritative
            # policy still needs syncing (e.g. Supervisor/API restart).
            # Re-register the same pending request so the observation sweep
            # keeps trying instead of leaving the Agent on a stale epoch.
            self._deliveries.register(
                key=key,
                generation=pending.epoch,
                payload=(profile_id, pending),
                deliver=self._deliver_preview_policy,
            )
        await self.flush_pending_preview_policy(profile_id)

    async def _deliver_preview_policy(self, payload: object) -> bool:
        profile_id, request = payload  # type: ignore[misc]
        try:
            await self._post_preview_policy(profile_id, request)
        except Exception:  # noqa: BLE001 - driver schedules the retry
            return False
        if self._pending_preview_policy.get(profile_id) is request:
            self._pending_preview_policy.pop(profile_id, None)
            self._deliveries.clear(f"preview:{profile_id}", generation=request.epoch)
        return True

    async def flush_pending_preview_policy(self, profile_id: str) -> None:
        """Immediate first attempt; retries are owned by the driver."""
        pending = self._pending_preview_policy.get(profile_id)
        if pending is None or not self.is_enabled():
            return
        try:
            await self._post_preview_policy(profile_id, pending)
        except Exception as exc:  # noqa: BLE001 - driver owns the retry
            logger.warning(
                "Preview policy delivery failed: profile=%s error_type=%s",
                profile_id,
                type(exc).__name__,
            )
            return
        if self._pending_preview_policy.get(profile_id) is pending:
            self._pending_preview_policy.pop(profile_id, None)
            self._deliveries.clear(
                f"preview:{profile_id}", generation=pending.epoch
            )

    def has_pending_preview_policy(self, profile_id: str) -> bool:
        return profile_id in self._pending_preview_policy

    async def _post_supervisor_control(
        self, path: str, payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        if not self.is_enabled():
            return None
        import httpx

        if not self._client:
            self._client = httpx.AsyncClient(
                transport=self.transport, timeout=10.0, trust_env=False
            )
        url = f"{self.supervisor_url}{path}"
        headers = {"Authorization": f"Bearer {self._token_str}"}
        try:
            resp = await self._client.post(url, json=payload, headers=headers)
            if resp.status_code == 200:
                return resp.json()
        except Exception as exc:  # noqa: BLE001 - best-effort control notification
            logger.debug(
                "Supervisor control post failed: path=%s error_type=%s",
                path,
                type(exc).__name__,
            )
        return None

    async def set_preview_interest(
        self,
        profile_id: str,
        *,
        active: bool,
        ttl_seconds: float | None = None,
        observer_id: str = "default",
    ) -> None:
        """Track independent observer leases and sync the Profile lease.

        t117 AC-005: a Viewer tab or API session is one observer. Releasing
        one observer must not cancel capture while another observer is still
        within its TTL. The Supervisor only receives a boolean per Profile,
        so the API holds the observer set and derives the aggregate lease.
        Lease mutation and Supervisor posts are serialized per coordinator so
        an expiring old observer cannot deliver active=False after a new
        observer's active=True.
        """
        async with self._preview_interest_lock:
            await self._set_preview_interest_locked(
                profile_id,
                active=active,
                ttl_seconds=ttl_seconds,
                observer_id=observer_id,
            )

    async def _set_preview_interest_locked(
        self,
        profile_id: str,
        *,
        active: bool,
        ttl_seconds: float | None,
        observer_id: str,
    ) -> None:
        now = self._clock()
        observers = self._preview_interest_observers.setdefault(profile_id, {})
        if active:
            ttl = max(1.0, ttl_seconds or self._preview_interest_default_ttl)
            previous = self._preview_interest_until.get(profile_id, 0.0)
            observers[observer_id] = now + ttl
            aggregate = max(observers.values())
            self._preview_interest_until[profile_id] = aggregate
            remaining = max(1.0, aggregate - now)
            # Post when the aggregate lease appears or extends, or when it
            # is near expiry. A short-lived second observer must not leave
            # the Supervisor holding only the first observer's shorter TTL.
            if (
                previous <= now
                or aggregate > previous
                or (aggregate - now) < ttl / 2
            ):
                await self._post_supervisor_control(
                    f"/supervisor/v1/profiles/{quote(profile_id, safe='')}/preview-interest",
                    {"active": True, "ttl_seconds": remaining},
                )
            return
        observers.pop(observer_id, None)
        if observers:
            self._preview_interest_until[profile_id] = max(observers.values())
            return
        self._preview_interest_observers.pop(profile_id, None)
        self._preview_interest_until.pop(profile_id, None)
        await self._post_supervisor_control(
            f"/supervisor/v1/profiles/{quote(profile_id, safe='')}/preview-interest",
            {"active": False},
        )

    async def _expire_preview_interests(self) -> None:
        async with self._preview_interest_lock:
            await self._expire_preview_interests_locked()

    async def _expire_preview_interests_locked(self) -> None:
        now = self._clock()
        for pid, observers in list(self._preview_interest_observers.items()):
            for observer_id, deadline in list(observers.items()):
                if deadline <= now:
                    observers.pop(observer_id, None)
            if not observers:
                self._preview_interest_observers.pop(pid, None)
                self._preview_interest_until.pop(pid, None)
                await self._post_supervisor_control(
                    f"/supervisor/v1/profiles/{quote(pid, safe='')}/preview-interest",
                    {"active": False},
                )
                continue
            self._preview_interest_until[pid] = max(observers.values())

    async def _renew_preview_interests(self) -> None:
        """Reassert active leases so a Supervisor restart can be recovered.

        The API lease itself is memory-only; after an API restart it is not
        restored and the Supervisor-side lease expires. While the API is
        alive, this periodic reassertion makes a Supervisor restart harmless.
        """
        async with self._preview_interest_lock:
            now = self._clock()
            semaphore = asyncio.Semaphore(4)

            async def _renew(profile_id: str, remaining: float) -> None:
                async with semaphore:
                    await self._post_supervisor_control(
                        f"/supervisor/v1/profiles/{quote(profile_id, safe='')}/preview-interest",
                        {"active": True, "ttl_seconds": max(1.0, remaining)},
                    )

            await asyncio.gather(
                *(
                    _renew(profile_id, deadline - now)
                    for profile_id, deadline in list(
                        self._preview_interest_until.items()
                    )
                    if deadline - now > 0
                )
            )

    async def request_consumer_demand(
        self,
        profile_id: str,
        *,
        viewer_handshake: bool = False,
        automation: bool = False,
        active: bool = True,
    ) -> dict[str, Any]:
        """t113 AC-004/005: forward authenticated viewer/automation demand."""
        res = await self._post_supervisor_control(
            f"/supervisor/v1/profiles/{quote(profile_id, safe='')}/consumer-demand",
            {
                "viewer_handshake": viewer_handshake,
                "automation": automation,
                "active": active,
            },
        )
        return res or {
            "profile_id": profile_id,
            "stream_requested": False,
            "status": "supervisor_unavailable",
            "waking": False,
        }

    async def publish_profile_preview(
        self, profile_id: str, captured_at: str
    ) -> None:
        data = ProfilePreviewEvent(
            profile_id=profile_id, captured_at=captured_at
        )
        await self.broadcaster.publish_transient("profile_preview", data)

    def trigger_reconcile(self, profile_id: str) -> None:
        if not self.is_enabled():
            return

        existing = self._active_tasks.get(profile_id)
        if existing and not existing.done():
            existing.cancel()

        task = asyncio.create_task(self._reconcile_profile_loop(profile_id))
        self._active_tasks[profile_id] = task

    async def reconcile_profile_now(
        self, profile_id: str, *, operation_id: str | None = None
    ) -> ReconcileOutcome:
        if not self.is_enabled():
            return ReconcileOutcome.CONVERGED

        # t112: the Coordinator only observes authoritative state. It
        # never issues a start/stop command and never turns a transport
        # exception into a user-visible convergence error.
        # t112: side-effect deliveries are NOT driven by the convergence
        # loop. They are registered with the fenced delivery driver and
        # retried by the observation sweep with bounded backoff/expiry.
        try:
            runtime = await self.profile_service.get_runtime(profile_id)
        except ProfileNotFoundError:
            return ReconcileOutcome.CONVERGED

        converged = (
            runtime.desired_state == "running"
            and runtime.observed_state == "running"
            and runtime.runtime_instance_id is not None
        ) or (
            runtime.desired_state == "stopped"
            and runtime.observed_state == "stopped"
            and runtime.runtime_instance_id is None
        )
        # t112: fence the deadline by the user-intent generation, not by
        # state_revision, which authority reports also advance.
        generation = (
            runtime.intent_generation
            if hasattr(runtime, "intent_generation")
            else runtime.state_revision
        )
        if converged:
            self._intent_since.pop(profile_id, None)
        else:
            current = self._intent_since.get(profile_id)
            now = self._clock()
            if current is None or current[0] != generation:
                self._intent_since[profile_id] = (generation, now)
            elif now - current[1] > CONVERGENCE_DEADLINE_SECONDS:
                if (
                    runtime.failure_count == 0
                    and not runtime.restart_blocked
                ):
                    await self.profile_service.set_runtime_error(
                        profile_id,
                        "Runtime convergence deadline exceeded",
                        config_version=runtime.config_version,
                    )
                    await self.publish_profile_change(profile_id)

        # t115: the retry budget is never an error source. An authoritative
        # error observation writes the error itself on the runtime row,
        # bound to the intent that produced it.
        if runtime.desired_state == "running":
            return await self._reconcile_running(profile_id, runtime)
        if runtime.desired_state == "stopped":
            return await self._reconcile_stopped(profile_id, runtime)
        return ReconcileOutcome.CONVERGED

    async def _reconcile_running(
        self, profile_id: str, runtime, *, operation_id: str | None = None
    ) -> ReconcileOutcome:
        """Observe the authoritative running state; never command it.

        t112: Supervisor is the sole convergence engine. A start RPC is
        not a fact — a slow-but-successful cold start is still a success.
        Only authoritative observations decide convergence; transport
        failures are retried silently.
        """
        del operation_id
        if (
            runtime.observed_state == "running"
            and runtime.runtime_instance_id is not None
        ):
            return ReconcileOutcome.CONVERGED
        await self.publish_profile_change(profile_id)
        return ReconcileOutcome.RETRYABLE

    async def _reconcile_stopped(
        self, profile_id: str, runtime, *, operation_id: str | None = None
    ) -> ReconcileOutcome:
        """Observe the authoritative stopped state; never command it."""
        del operation_id
        if (
            runtime.observed_state == "stopped"
            and runtime.runtime_instance_id is None
        ):
            return ReconcileOutcome.CONVERGED
        await self.publish_profile_change(profile_id)
        return ReconcileOutcome.RETRYABLE

    async def _reconcile_profile_loop(self, profile_id: str) -> None:
        backoff = self.initial_backoff
        retries = 0
        round_operation_id = f"coord_round_{uuid.uuid4().hex}"
        try:
            while self._running:
                try:
                    success = await self.reconcile_profile_now(
                        profile_id, operation_id=round_operation_id
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logger.warning(
                        "Coordinator observation failed for %s: %s",
                        profile_id,
                        type(e).__name__,
                    )
                    success = False
                if isinstance(success, ReconcileOutcome):
                    outcome = success
                else:
                    outcome = (
                        ReconcileOutcome.CONVERGED
                        if success
                        else ReconcileOutcome.RETRYABLE
                    )
                if outcome is ReconcileOutcome.CONVERGED:
                    break
                if outcome is ReconcileOutcome.TERMINATED:
                    # Blocked intent keeps its last error; a manual reset creates
                    # a fresh reconcile round with cleared errors.
                    break
                retries += 1
                limit = self.max_retries
                if limit is None and self.stop_max_retries is not None:
                    try:
                        rt = await self.profile_service.get_runtime(profile_id)
                        if rt.desired_state == "stopped":
                            limit = self.stop_max_retries
                    except Exception as exc:  # noqa: BLE001 - non-critical query failure falls back to default limit
                        logger.debug(
                            "Failed querying runtime for stop retries: %s",
                            type(exc).__name__,
                        )
                if limit is not None and retries >= limit:
                    logger.warning(
                        "Coordinator observation stopped at retry limit: profile=%s limit=%s",
                        profile_id,
                        limit,
                    )
                    break
                await asyncio.sleep(min(backoff, self.max_backoff))
                backoff *= self.backoff_factor
        except asyncio.CancelledError:
            # Task superseded or coordinator stopped
            pass
        finally:
            if self._active_tasks.get(profile_id) is asyncio.current_task():
                self._active_tasks.pop(profile_id, None)
