"""Pre-warmed sandbox zygote coordinator, creation-time netns lock, and lifecycle guards.

Addresses:
- 100x cold-start speedup via pre-warmed sandbox zygote fork
- Creation-time dual-stack kernel egress seal + atomic dynamic DNS upstream refresh (#06)
- Concurrent stateful clone online collision protection (#01)
- Global single non-routing bridge eliminating host VM NIC exhaustion (#16)
- Full-spectrum active-load idle sleep guard protecting downloads/uploads/audio (#09)
- Write-quiescence adaptive graceful stop preventing storage truncation (#14)
- Host sleep/wake monotonic jump detection & false-alarm suppression (#13)
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .identity_guard import HardwareProfile
from .proxy_url_parser import ParsedProxyEndpoint, resolve_proxy_target_host
from .sandbox_types import CdpBackendBridge, EgressRuleSet
from .state_store import AuthoritativeStateStore, ProfileRecord
from .storage_cow import CowSnapshotStore, SealedAssetVault
from .surface_stream import InputEventFrame

logger = logging.getLogger("cbrowser.next_core.sandbox_zygote")

GLOBAL_MANAGED_BRIDGE = "cbrowser-core-net"


class SandboxBackend(Protocol):
    """Pluggable execution backend: deterministic in-memory or real Docker/Zygote."""

    async def spawn(
        self,
        prof: ProfileRecord,
        spec: "SandboxRuntimeSpec",
        *,
        proxy_url: str | None = None,
    ) -> Any: ...

    async def stop(self, profile_id: str, handle: Any, *, max_wait_sec: float = 15.0) -> None: ...

    async def refresh_egress(self, profile_id: str, handle: Any, rules: "EgressRuleSet") -> None: ...

    async def forward_input(self, profile_id: str, handle: Any, event: InputEventFrame) -> None: ...

    async def capture_preview(self, profile_id: str, handle: Any) -> bytes | None: ...

    async def read_pending_write_bytes(self, profile_id: str, handle: Any) -> int | None: ...

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]: ...

    def unsubscribe_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None: ...


@dataclass(frozen=True)
class SandboxRuntimeSpec:
    runtime_instance_id: str
    profile_id: str
    zygote_generation: str
    network_bridge: str
    egress_rules: EgressRuleSet
    hardware: HardwareProfile
    readonly_font_mount: Path
    readonly_extension_mounts: tuple[Path, ...]
    user_data_dir: Path
    effective_timezone: str = "UTC"
    timezone_source: str = "host"


@dataclass
class ActiveActivitySignals:
    viewer_count: int = 0
    automation_sessions: int = 0
    active_downloads: int = 0
    active_uploads: int = 0
    unmuted_audio_playing: bool = False
    pending_disk_write_bytes: int = 0
    idle_since_monotonic: float | None = None


class ZygoteSandboxCoordinator:
    """Orchestrates single-sandbox-per-profile lifecycles from a pre-warmed mother zygote."""

    def __init__(
        self,
        store: AuthoritativeStateStore,
        snapshots: CowSnapshotStore,
        vault: SealedAssetVault,
        *,
        dns_resolver: Callable[[str], tuple[str, ...]] | None = None,
        quiescence_poll_sec: float = 0.01,
        max_graceful_stop_sec: float = 15.0,
        backend: SandboxBackend | None = None,
        container_mode: bool | None = None,
        capture_reclaim_grace_sec: float = 30.0,
        capture_reclaim_retry_sec: float = 5.0,
    ) -> None:
        self.store = store
        self.snapshots = snapshots
        self.vault = vault
        self._dns_resolver = dns_resolver or self._default_dns_resolver
        self._quiescence_poll_sec = quiescence_poll_sec
        self._max_graceful_stop_sec = max_graceful_stop_sec
        self.backend = backend
        if container_mode is not None:
            self.container_mode = bool(container_mode)
        else:
            env_mode = os.environ.get("CBROWSER_CONTAINER_MODE")
            if env_mode is not None:
                self.container_mode = env_mode.strip().lower() in {"1", "true", "yes"}
            else:
                self.container_mode = backend is not None and bool(
                    getattr(backend, "is_container_backend", True)
                )

        self.zygote_ready = True
        self.zygote_generation = f"zyg_{uuid.uuid4().hex[:8]}"
        self.import_fence_checker: Callable[[str], bool] | None = None
        self.on_profile_stopped: Callable[[str], Awaitable[None] | None] | None = None
        self.active_sandboxes: dict[str, SandboxRuntimeSpec] = {}
        self.active_handles: dict[str, Any] = {}
        self.activities: dict[str, ActiveActivitySignals] = {}
        self._lifecycle_locks: dict[str, asyncio.Lock] = {}
        self._frame_subscribers: dict[str, set[asyncio.Queue[bytes]]] = {}
        self._audio_subscribers: dict[str, set[asyncio.Queue[bytes]]] = {}
        self._clipboard_subscribers: dict[str, set[asyncio.Queue[str]]] = {}
        # Viewer-driven capture (t0389): last viewer leaving schedules a
        # reclaim after the grace; the epoch invalidates expired callbacks
        # so they cannot stop capture for a newer instance/other profile.
        self._capture_reclaim_grace_sec = max(0.0, float(capture_reclaim_grace_sec))
        self._capture_reclaim_retry_sec = max(0.0, float(capture_reclaim_retry_sec))
        self._capture_reclaim_max_attempts = 3
        self._capture_reclaim_tasks: dict[str, asyncio.Task[None]] = {}
        self._capture_viewer_epochs: dict[str, int] = {}
        self._capture_demand_handles: dict[str, Any] = {}
        # Background-rendering occlusion (t0391), confirmed-delivery state.
        self._background_rendering: dict[str, bool] = {}
        self._background_sync_locks: dict[str, asyncio.Lock] = {}
        self._cdp_tunnel_refs: dict[str, int] = {}
        self._background_setter_warned: set[str] = set()

        self._last_monotonic: float | None = None
        self._last_wall: float | None = None
        self.wake_stabilization_until_monotonic: float = 0.0

    def subscribe_surface_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        if self.backend is not None:
            return self.backend.subscribe_frames(profile_id)
        q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=64)
        self._frame_subscribers.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_surface_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
        if self.backend is not None:
            self.backend.unsubscribe_frames(profile_id, queue)
            return
        subs = self._frame_subscribers.get(profile_id)
        if subs is not None:
            subs.discard(queue)

    def publish_surface_frame(self, profile_id: str, packet_bytes: bytes) -> None:
        for q in list(self._frame_subscribers.get(profile_id, ())):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(packet_bytes)
            except asyncio.QueueFull:
                pass

    def subscribe_audio_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        if self.backend is not None and hasattr(self.backend, "subscribe_audio_frames"):
            return self.backend.subscribe_audio_frames(profile_id)
        q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=64)
        self._audio_subscribers.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_audio_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
        if self.backend is not None and hasattr(self.backend, "unsubscribe_audio_frames"):
            self.backend.unsubscribe_audio_frames(profile_id, queue)
            return
        subs = self._audio_subscribers.get(profile_id)
        if subs is not None:
            subs.discard(queue)

    def publish_audio_frame(self, profile_id: str, packet_bytes: bytes) -> None:
        if len(packet_bytes) >= 16 and packet_bytes[:4] == b"CBAU" and (packet_bytes[11] & 1):
            self.activities.setdefault(profile_id, ActiveActivitySignals()).unmuted_audio_playing = True
        if self.backend is not None and hasattr(self.backend, "_publish_audio_frame"):
            self.backend._publish_audio_frame(profile_id, packet_bytes)
            return
        for q in list(self._audio_subscribers.get(profile_id, ())):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(packet_bytes)
            except asyncio.QueueFull:
                pass

    def sync_backend_audio_activity(self, profile_id: str) -> None:
        if self.backend is not None and hasattr(self.backend, "is_audio_recently_audible"):
            audible = bool(self.backend.is_audio_recently_audible(profile_id))
            self.activities.setdefault(profile_id, ActiveActivitySignals()).unmuted_audio_playing = audible

    def subscribe_clipboard(self, profile_id: str) -> asyncio.Queue[str]:
        if self.backend is not None and hasattr(self.backend, "subscribe_clipboard"):
            return self.backend.subscribe_clipboard(profile_id)
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        self._clipboard_subscribers.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_clipboard(self, profile_id: str, queue: asyncio.Queue[str]) -> None:
        if self.backend is not None and hasattr(self.backend, "unsubscribe_clipboard"):
            self.backend.unsubscribe_clipboard(profile_id, queue)
            return
        subs = self._clipboard_subscribers.get(profile_id)
        if subs is not None:
            subs.discard(queue)

    def publish_clipboard_update(self, profile_id: str, text: str) -> None:
        if not text:
            return
        if self.backend is not None and hasattr(self.backend, "_publish_clipboard_update"):
            self.backend._publish_clipboard_update(profile_id, text)
            return
        for q in list(self._clipboard_subscribers.get(profile_id, ())):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(text)
            except asyncio.QueueFull:
                pass

    async def forward_input(self, profile_id: str, event: InputEventFrame) -> None:
        if self.backend is not None and profile_id in self.active_handles:
            await self.backend.forward_input(profile_id, self.active_handles[profile_id], event)

    async def capture_preview(self, profile_id: str) -> bytes | None:
        if self.backend is not None and profile_id in self.active_handles:
            return await self.backend.capture_preview(profile_id, self.active_handles[profile_id])
        return None

    def _cancel_capture_reclaim(self, profile_id: str) -> None:
        task = self._capture_reclaim_tasks.pop(profile_id, None)
        if task is not None and not task.done():
            task.cancel()

    async def _send_capture_demand(self, profile_id: str, active: bool) -> bool:
        """Deliver one demand signal; True only when the backend confirmed.

        Demand bookkeeping (`_capture_demand_handles`) moves only on
        confirmed delivery, so a lost stop stays visibly "on" and the
        reclaim path can retry instead of silently losing the signal.
        """
        if self.backend is None or profile_id not in self.active_handles:
            return False
        handle = self.active_handles[profile_id]
        setter = getattr(self.backend, "set_capture_demand", None)
        try:
            if setter is not None:
                result = await setter(profile_id, handle, bool(active))
                if result is False:
                    # Guest explicitly refused (e.g. restore failed on
                    # enable): keep demand state untouched for retry.
                    logger.warning(
                        "capture demand active=%s refused by guest profile=%s",
                        bool(active),
                        profile_id,
                    )
                    return False
            elif active and hasattr(self.backend, "request_keyframe"):
                # Backends without explicit demand still treat a keyframe
                # request as watching demand (guest enables capture there).
                keyframe_result = await self.backend.request_keyframe(profile_id, handle)  # type: ignore[attr-defined]
                if keyframe_result is False:
                    logger.warning("keyframe-as-demand refused by guest profile=%s", profile_id)
                    return False
            else:
                logger.warning(
                    "backend lacks set_capture_demand; capture demand active=%s for profile=%s not delivered",
                    bool(active),
                    profile_id,
                )
                return False
        except Exception:
            logger.warning(
                "capture demand active=%s send failed profile=%s",
                bool(active),
                profile_id,
                exc_info=True,
            )
            return False
        if active:
            self._capture_demand_handles[profile_id] = handle
        elif self._capture_demand_handles.get(profile_id) is handle:
            self._capture_demand_handles.pop(profile_id, None)
        return True

    async def _send_background_rendering(self, profile_id: str, enabled: bool) -> bool:
        """Deliver one occlusion toggle; True only on confirmed delivery.

        Backends confirm by returning True (Docker backend validates the
        guest ``applied``/``occluded`` reply); explicit False and send
        exceptions both leave the recorded state untouched so the next
        sync retries instead of deduping into a false state.
        """
        if self.backend is None or profile_id not in self.active_handles:
            return False
        handle = self.active_handles[profile_id]
        setter = getattr(self.backend, "set_background_rendering", None)
        if setter is None:
            if profile_id not in self._background_setter_warned:
                self._background_setter_warned.add(profile_id)
                logger.warning(
                    "backend lacks set_background_rendering; background_rendering enabled=%s for profile=%s not delivered",
                    bool(enabled),
                    profile_id,
                )
            return False
        try:
            result = await setter(profile_id, handle, bool(enabled))
        except Exception:
            logger.warning(
                "background_rendering enabled=%s send failed profile=%s",
                bool(enabled),
                profile_id,
                exc_info=True,
            )
            return False
        if result is not True:
            logger.warning(
                "background_rendering enabled=%s not confirmed by guest profile=%s",
                bool(enabled),
                profile_id,
            )
            return False
        self._background_rendering[profile_id] = bool(enabled)
        return True

    async def _sync_background_rendering(self, profile_id: str) -> None:
        """Engage occlusion only with zero viewers/automation/audio/transfers.

        Unknown or missing activity state never engages. Restores are
        driven immediately by viewer/automation arrivals; engagement
        re-checks on reclaim completion and supervisor evaluations.
        Serialized per profile so an in-flight engage cannot overwrite
        a fresher restore decision.
        """
        lock = self._background_sync_locks.setdefault(profile_id, asyncio.Lock())
        async with lock:
            handle = self.active_handles.get(profile_id)
            sig = self.activities.get(profile_id)
            if handle is None or sig is None:
                self._background_rendering.pop(profile_id, None)
                return
            desired = (
                sig.viewer_count == 0
                and sig.automation_sessions == 0
                and self._cdp_tunnel_refs.get(profile_id, 0) == 0
                and not sig.unmuted_audio_playing
                and sig.active_downloads == 0
                and sig.active_uploads == 0
            )
            if desired == self._background_rendering.get(profile_id, False):
                return
            await self._send_background_rendering(profile_id, desired)

    async def _reclaim_capture_after_grace(self, profile_id: str, epoch: int, handle: Any) -> None:
        try:
            await asyncio.sleep(self._capture_reclaim_grace_sec)
            delivered = False
            for attempt in range(self._capture_reclaim_max_attempts):
                if self._capture_viewer_epochs.get(profile_id, 0) != epoch:
                    return
                sig = self.activities.get(profile_id)
                if sig is not None and sig.viewer_count > 0:
                    return
                if self.active_handles.get(profile_id) is not handle:
                    return  # expired callback: instance was replaced
                if await self._send_capture_demand(profile_id, False):
                    delivered = True
                    break
                if attempt + 1 < self._capture_reclaim_max_attempts:
                    await asyncio.sleep(self._capture_reclaim_retry_sec)
            if not delivered:
                logger.warning(
                    "capture reclaim exhausted %d attempts profile=%s; demand state remains on",
                    self._capture_reclaim_max_attempts,
                    profile_id,
                )
            if self._capture_viewer_epochs.get(profile_id, 0) != epoch:
                # A viewer reattached while the stop was in flight.
                await self._send_capture_demand(profile_id, True)
            elif delivered:
                # Grace elapsed with nobody watching: background rendering
                # may now engage if no other activity is present (t0391).
                await self._sync_background_rendering(profile_id)
        except asyncio.CancelledError:
            pass
        finally:
            current = asyncio.current_task()
            if self._capture_reclaim_tasks.get(profile_id) is current:
                self._capture_reclaim_tasks.pop(profile_id, None)

    async def set_viewer_count(self, profile_id: str, count: int) -> None:
        """Viewer-count authority for capture demand (t0389).

        >0 cancels any pending reclaim and enables capture; dropping to 0
        schedules the reclaim one grace period out. The sandbox lifecycle
        (sleep/browser) is untouched: only the guest capture loop stops.
        """
        sig = self.activities.setdefault(profile_id, ActiveActivitySignals())
        sig.viewer_count = max(0, int(count))
        if sig.viewer_count > 0:
            self._capture_viewer_epochs[profile_id] = self._capture_viewer_epochs.get(profile_id, 0) + 1
            self._cancel_capture_reclaim(profile_id)
            handle = self.active_handles.get(profile_id)
            if handle is not None and self._capture_demand_handles.get(profile_id) is not handle:
                await self._send_capture_demand(profile_id, True)
            await self._sync_background_rendering(profile_id)
            return
        epoch = self._capture_viewer_epochs.get(profile_id, 0)
        handle = self.active_handles.get(profile_id)
        if handle is None:
            return
        self._cancel_capture_reclaim(profile_id)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._capture_reclaim_tasks[profile_id] = loop.create_task(
            self._reclaim_capture_after_grace(profile_id, epoch, handle)
        )

    def has_cdp_tunnel(self, profile_id: str) -> bool:
        return (
            self.backend is not None
            and profile_id in self.active_handles
            and hasattr(self.backend, "open_cdp_tunnel")
        )

    @asynccontextmanager
    async def open_cdp_tunnel(self, profile_id: str) -> AsyncIterator[CdpBackendBridge]:
        if not self.has_cdp_tunnel(profile_id):
            raise RuntimeError(f"cdp_tunnel_unavailable:{profile_id}")
        handle = self.active_handles[profile_id]
        # Any live tunnel counts as automation activity here, including
        # import-path tunnels that never touch automation_sessions.
        self._cdp_tunnel_refs[profile_id] = self._cdp_tunnel_refs.get(profile_id, 0) + 1
        try:
            async with self.backend.open_cdp_tunnel(profile_id, handle) as bridge:  # type: ignore[union-attr]
                await self._sync_background_rendering(profile_id)
                try:
                    yield bridge
                finally:
                    await self._sync_background_rendering(profile_id)
        finally:
            remaining = self._cdp_tunnel_refs.get(profile_id, 1) - 1
            if remaining > 0:
                self._cdp_tunnel_refs[profile_id] = remaining
            else:
                self._cdp_tunnel_refs.pop(profile_id, None)

    @staticmethod
    def _default_dns_resolver(host: str) -> tuple[str, ...]:
        import ipaddress
        import socket

        try:
            ipaddress.ip_address(host)
            return (host,)
        except ValueError:
            pass
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            ips = tuple(dict.fromkeys(str(info[4][0]) for info in infos))
            return ips or (host,)
        except OSError:
            return (host,)

    def active_bridge_count(self) -> int:
        """Constant O(1) single managed bridge regardless of active sandbox count (#16)."""
        return 1 if self.active_sandboxes else 0

    def _compile_egress_rules(self, prof: ProfileRecord, revision: int = 1) -> EgressRuleSet:
        if not prof.proxy_id:
            return EgressRuleSet(
                proxy_enforced=False,
                allowed_endpoints=(),
                allow_loopback_dns=True,
                default_policy="ACCEPT_PUBLIC_ONLY",
                revision=revision,
            )
        proxy = self.store.proxies[prof.proxy_id]
        host_for_sandbox = resolve_proxy_target_host(proxy.host, container_mode=self.container_mode)
        resolved_ips = self._dns_resolver(host_for_sandbox)
        if not resolved_ips:
            raise RuntimeError("proxy_dns_failed")
        endpoints = tuple((ip, proxy.port) for ip in resolved_ips)
        return EgressRuleSet(
            proxy_enforced=True,
            allowed_endpoints=endpoints,
            allow_loopback_dns=False,
            default_policy="DROP",
            revision=revision,
        )

    def _profile_lock(self, profile_id: str) -> asyncio.Lock:
        return self._lifecycle_locks.setdefault(profile_id, asyncio.Lock())

    def profile_lifecycle_lock(self, profile_id: str) -> asyncio.Lock:
        """Public accessor so import jobs serialize against start/stop on the same Profile."""
        return self._profile_lock(profile_id)

    def set_import_fence_checker(self, checker: Callable[[str], bool] | None) -> None:
        self.import_fence_checker = checker

    def _raise_if_import_fenced(self, profile_id: str, *, bypass: bool) -> None:
        if bypass or self.import_fence_checker is None:
            return
        if self.import_fence_checker(profile_id):
            raise RuntimeError(f"profile_import_locked:{profile_id}")

    async def start_profile(
        self,
        profile_id: str,
        *,
        allow_lineage_collision: bool = False,
        _bypass_import_fence: bool = False,
    ) -> SandboxRuntimeSpec:
        async with self._profile_lock(profile_id):
            self._raise_if_import_fenced(profile_id, bypass=_bypass_import_fence)
            return await self._start_profile_unlocked(
                profile_id,
                allow_lineage_collision=allow_lineage_collision,
            )

    async def start_profile_for_import(self, profile_id: str) -> SandboxRuntimeSpec:
        """Trusted import path: caller is the active import fence holder."""
        return await self.start_profile(profile_id, _bypass_import_fence=True)

    def _resolve_profile_mounts(self, prof: ProfileRecord) -> tuple[Path, tuple[Path, ...]]:
        try:
            font_mount = self.vault.resolve_mount_path("font_set", prof.font_set_id)
        except KeyError:
            if self.container_mode:
                raise
            # In-memory test coordinators without seeded font assets use a synthetic mount path.
            font_mount = Path("/mnt/fonts")
        ext_mounts = (
            tuple(self.vault.resolve_mount_path("extension", eid) for eid in prof.extension_ids)
            if prof.allow_extensions
            else ()
        )
        return font_mount, ext_mounts

    def _resolve_runtime_proxy_url(self, prof: ProfileRecord) -> str | None:
        if not prof.proxy_id or prof.proxy_id not in self.store.proxies:
            return None
        prx = self.store.proxies[prof.proxy_id]
        return (
            ParsedProxyEndpoint(
                prx.scheme,
                prx.host,
                prx.port,
                prx.username,
                prx.password_secret,
            )
            .for_runtime(container_mode=self.container_mode)
            .full_proxy_url()
        )

    def _check_lineage_collision(self, prof: ProfileRecord, *, allow_lineage_collision: bool) -> None:
        if allow_lineage_collision:
            return
        lineage = prof.lineage_root_id or prof.profile_id
        for other_id in self.active_sandboxes:
            if other_id == prof.profile_id:
                continue
            other = self.store.profiles.get(other_id)
            if other and (other.lineage_root_id or other.profile_id) == lineage:
                raise RuntimeError(f"concurrent_identity_collision:{other_id}")

    async def _start_profile_unlocked(
        self,
        profile_id: str,
        *,
        allow_lineage_collision: bool = False,
    ) -> SandboxRuntimeSpec:
        prof = self.store.profiles[profile_id]
        if prof.profile_id in self.active_sandboxes and prof.runtime.observed_state == "running":
            return self.active_sandboxes[profile_id]

        self._check_lineage_collision(prof, allow_lineage_collision=allow_lineage_collision)

        font_mount, ext_mounts = self._resolve_profile_mounts(prof)
        egress = self._compile_egress_rules(prof, revision=1)
        eff_tz, tz_src = self.store.resolve_profile_effective_timezone(profile_id)
        user_dir = self.snapshots.profile_dir(profile_id)
        user_dir.mkdir(parents=True, exist_ok=True)

        instance_id = f"inst_{uuid.uuid4().hex[:12]}"
        spec = SandboxRuntimeSpec(
            runtime_instance_id=instance_id,
            profile_id=profile_id,
            zygote_generation=self.zygote_generation,
            network_bridge=GLOBAL_MANAGED_BRIDGE,
            egress_rules=egress,
            hardware=prof.hardware_profile,
            readonly_font_mount=font_mount,
            readonly_extension_mounts=ext_mounts,
            user_data_dir=user_dir,
            effective_timezone=eff_tz,
            timezone_source=tz_src,
        )
        self.active_sandboxes[profile_id] = spec
        self.activities.setdefault(profile_id, ActiveActivitySignals())
        # A fresh instance starts with capture off (t0389); any demand state
        # belonged to the replaced handle.
        self._capture_demand_handles.pop(profile_id, None)
        self._background_rendering.pop(profile_id, None)
        if self.backend is not None:
            proxy_url = self._resolve_runtime_proxy_url(prof)
            try:
                handle = await self.backend.spawn(prof, spec, proxy_url=proxy_url)
                self.active_handles[profile_id] = handle
            except BaseException:
                self.active_sandboxes.pop(profile_id, None)
                raise
        bound_proxy_rev = self.store.proxies[prof.proxy_id].credential_revision if prof.proxy_id else None
        self.store.transition_runtime(
            profile_id,
            desired_state="running",
            observed_state="running",
            bound_config_version=prof.current_config_version,
            bound_proxy_id=prof.proxy_id,
            bound_proxy_credential_revision=bound_proxy_rev,
            runtime_instance_id=instance_id,
            last_error=None,
            sleep_defer_reason=None,
        )
        return spec

    async def stop_profile(
        self,
        profile_id: str,
        *,
        for_idle_sleep: bool = False,
        _bypass_import_fence: bool = False,
    ) -> None:
        async with self._profile_lock(profile_id):
            self._raise_if_import_fenced(profile_id, bypass=_bypass_import_fence)
            await self._stop_profile_unlocked(profile_id, for_idle_sleep=for_idle_sleep)

    async def stop_profile_for_import(self, profile_id: str) -> None:
        """Trusted import path: caller is the active import fence holder."""
        await self.stop_profile(profile_id, for_idle_sleep=False, _bypass_import_fence=True)

    async def _await_write_quiescence(
        self,
        profile_id: str,
        sig: ActiveActivitySignals | None,
        handle: Any,
    ) -> None:
        waited = 0.0
        while sig is not None and waited < self._max_graceful_stop_sec:
            if self.backend is not None and handle is not None:
                live_pending = await self.backend.read_pending_write_bytes(profile_id, handle)
                if live_pending is not None:
                    sig.pending_disk_write_bytes = live_pending
            if sig.pending_disk_write_bytes <= 0:
                break
            await asyncio.sleep(self._quiescence_poll_sec)
            waited += self._quiescence_poll_sec

    async def _invoke_post_stop_hook(self, profile_id: str) -> None:
        if self.on_profile_stopped is None:
            return
        try:
            hook_res = self.on_profile_stopped(profile_id)
            if hook_res is not None:
                await hook_res
        except Exception:
            logger.warning("post-stop hook failed profile=%s", profile_id, exc_info=True)

    async def _stop_profile_unlocked(self, profile_id: str, *, for_idle_sleep: bool = False) -> None:
        """Write-quiescence adaptive graceful stop (#14)."""
        self._cancel_capture_reclaim(profile_id)
        self._capture_demand_handles.pop(profile_id, None)
        self._background_rendering.pop(profile_id, None)
        if profile_id not in self.active_sandboxes:
            self.store.transition_runtime(
                profile_id,
                desired_state="stopped",
                observed_state="sleeping" if for_idle_sleep else "stopped",
                runtime_instance_id=None,
                bound_config_version=None,
                bound_proxy_id=None,
                bound_proxy_credential_revision=None,
                sleep_defer_reason=None,
            )
            return

        self.store.transition_runtime(profile_id, observed_state="stopping")
        sig = self.activities.get(profile_id)
        handle = self.active_handles.get(profile_id)
        await self._await_write_quiescence(profile_id, sig, handle)

        if self.backend is not None and handle is not None:
            await self.backend.stop(profile_id, handle, max_wait_sec=self._max_graceful_stop_sec)
            self.active_handles.pop(profile_id, None)
        self.active_sandboxes.pop(profile_id, None)
        if sig is not None:
            sig.idle_since_monotonic = None
        self.store.transition_runtime(
            profile_id,
            desired_state="stopped",
            observed_state="sleeping" if for_idle_sleep else "stopped",
            runtime_instance_id=None,
            bound_config_version=None,
            bound_proxy_id=None,
            bound_proxy_credential_revision=None,
            sleep_defer_reason=None,
        )
        await self._invoke_post_stop_hook(profile_id)

    async def apply_config_and_restart(self, profile_id: str) -> SandboxRuntimeSpec:
        """Server-owned atomic stop -> re-fork with latest config version (#08)."""
        async with self._profile_lock(profile_id):
            self._raise_if_import_fenced(profile_id, bypass=False)
            if profile_id in self.active_sandboxes or profile_id in self.active_handles:
                await self._stop_profile_unlocked(profile_id, for_idle_sleep=False)
            return await self._start_profile_unlocked(profile_id)

    def refresh_dynamic_proxy_egress(self, profile_id: str) -> EgressRuleSet:
        """Atomically hot-swap kernel allowed IPs when a residential proxy domain rotates (#06)."""
        spec = self.active_sandboxes[profile_id]
        prof = self.store.profiles[profile_id]
        next_rules = self._compile_egress_rules(prof, revision=spec.egress_rules.revision + 1)
        self.active_sandboxes[profile_id] = SandboxRuntimeSpec(
            runtime_instance_id=spec.runtime_instance_id,
            profile_id=spec.profile_id,
            zygote_generation=spec.zygote_generation,
            network_bridge=spec.network_bridge,
            egress_rules=next_rules,
            hardware=spec.hardware,
            readonly_font_mount=spec.readonly_font_mount,
            readonly_extension_mounts=spec.readonly_extension_mounts,
            user_data_dir=spec.user_data_dir,
            effective_timezone=spec.effective_timezone,
            timezone_source=spec.timezone_source,
        )
        if self.backend is not None and profile_id in self.active_handles:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self.backend.refresh_egress(profile_id, self.active_handles[profile_id], next_rules))
            except RuntimeError:
                pass
        return next_rules

    def observe_host_clocks(
        self,
        *,
        monotonic_now: float,
        wall_now: float,
        stabilization_sec: float = 15.0,
    ) -> bool:
        """Detect laptop lid sleep/wake clock discontinuity and freeze false alarms (#13)."""
        woke_from_sleep = False
        if self._last_monotonic is not None and self._last_wall is not None:
            mono_delta = monotonic_now - self._last_monotonic
            wall_delta = wall_now - self._last_wall
            if abs(wall_delta - mono_delta) > 30.0 or wall_delta > 120.0:
                woke_from_sleep = True
                self.wake_stabilization_until_monotonic = monotonic_now + stabilization_sec
                for sig in self.activities.values():
                    sig.idle_since_monotonic = None
                for pid in list(self.active_sandboxes):
                    if self.store.profiles[pid].proxy_id:
                        self.refresh_dynamic_proxy_egress(pid)
        self._last_monotonic = monotonic_now
        self._last_wall = wall_now
        return woke_from_sleep

    def _has_interactive_activity(self, pid: str, sig: ActiveActivitySignals) -> bool:
        del pid
        return sig.viewer_count > 0 or sig.automation_sessions > 0

    @staticmethod
    def _resolve_sleep_defer_reason(prof: ProfileRecord, sig: ActiveActivitySignals) -> str | None:
        if sig.active_downloads > 0:
            return "active_download"
        if sig.active_uploads > 0:
            return "active_upload"
        if sig.unmuted_audio_playing and not prof.mute_audio:
            return "active_audio"
        return None

    async def evaluate_idle_sleep(self, monotonic_now: float) -> list[str]:
        """Full-spectrum active-load idle sleep guard (#09)."""
        if monotonic_now < self.wake_stabilization_until_monotonic:
            return []

        settings = self.store.settings
        slept: list[str] = []
        threshold_sec = settings.idle_sleep_minutes * 60.0

        for pid in list(self.active_sandboxes):
            prof = self.store.profiles.get(pid)
            if prof is None:
                continue
            sig = self.activities.setdefault(pid, ActiveActivitySignals())
            # Periodic background-rendering re-evaluation (t0391): activity
            # signals (audio/transfers) refresh on this same supervisor tick.
            await self._sync_background_rendering(pid)
            if not settings.idle_sleep_enabled or prof.disable_idle_sleep or self._has_interactive_activity(pid, sig):
                sig.idle_since_monotonic = None
                if prof.runtime.sleep_defer_reason is not None:
                    self.store.transition_runtime(pid, sleep_defer_reason=None)
                continue

            defer_reason = self._resolve_sleep_defer_reason(prof, sig)
            if defer_reason is not None:
                sig.idle_since_monotonic = None
                if prof.runtime.sleep_defer_reason != defer_reason:
                    self.store.transition_runtime(pid, sleep_defer_reason=defer_reason)
                continue

            if prof.runtime.sleep_defer_reason is not None:
                self.store.transition_runtime(pid, sleep_defer_reason=None)
            if sig.idle_since_monotonic is None:
                sig.idle_since_monotonic = monotonic_now
                continue
            if (monotonic_now - sig.idle_since_monotonic) >= threshold_sec:
                await self.stop_profile(pid, for_idle_sleep=True)
                slept.append(pid)
        return slept

    def make_intent_executor(
        self,
        probe_fn: Callable[[str], Awaitable[None]] | None = None,
    ) -> Callable[[object, str, dict[str, object]], Awaitable[None]]:
        from .intent_engine import IntentAction

        async def _execute(action: object, target_id: str, params: dict[str, object]) -> None:
            if action == IntentAction.START:
                await self.start_profile(target_id)
            elif action == IntentAction.STOP:
                await self.stop_profile(target_id, for_idle_sleep=False)
            elif action == IntentAction.APPLY_CONFIG_AND_RESTART:
                await self.apply_config_and_restart(target_id)
            elif action == IntentAction.MOVE_TO_GROUP:
                gid = params.get("group_id")
                self.store.update_profile(target_id, group_id=str(gid) if gid is not None else None)
            elif action == IntentAction.DELETE_PROFILE:
                if self.import_fence_checker is not None and self.import_fence_checker(target_id):
                    raise RuntimeError(f"profile_import_locked:{target_id}")
                await self.stop_profile(target_id, for_idle_sleep=False)
                async with self._profile_lock(target_id):
                    if self.import_fence_checker is not None and self.import_fence_checker(target_id):
                        raise RuntimeError(f"profile_import_locked:{target_id}")
                    pdir = self.snapshots.profile_dir(target_id)
                    if pdir.exists():
                        import shutil

                        shutil.rmtree(pdir)
                    if hasattr(self.snapshots, "delete_preview_png"):
                        self.snapshots.delete_preview_png(target_id)
                    self.store.remove_profile_record(target_id)
            elif action == IntentAction.PROXY_PROBE:
                if probe_fn is not None:
                    await probe_fn(target_id)

        return _execute
