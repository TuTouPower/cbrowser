"""Coordinator arbitration and confirmed delivery for automation render-wait mode (t0396)."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Callable, Mapping
from typing import Any

logger = logging.getLogger("cbrowser.next_core.render_wait_policy")


def compute_background_render_target(
    sig: Any | None,
    tunnels: Mapping[str, bool],
) -> tuple[bool, bool]:
    """Return ``(enabled, wait_mode)`` for sandbox background occlusion arbitration.

    Idle occlusion (``wait_mode=False``) engages when zero viewers, zero
    automation sessions, zero active CDP tunnels, zero audible audio, and
    zero active transfers are present. Automation wait occlusion
    (``wait_mode=True``) engages only when every active automation session maps
    to an open tunnel whose wait bit is explicitly enabled, with zero viewers,
    audible audio, downloads, or uploads.
    """
    if sig is None:
        return (False, False)
    if (
        sig.viewer_count != 0
        or sig.unmuted_audio_playing
        or sig.active_downloads != 0
        or sig.active_uploads != 0
    ):
        return (False, False)
    if sig.automation_sessions == 0:
        return (True, False) if not tunnels else (False, False)
    if len(tunnels) == sig.automation_sessions and all(tunnels.values()):
        return (True, True)
    return (False, False)


def _setter_accepts_wait_mode(setter: Any) -> bool:
    try:
        params = inspect.signature(setter).parameters
    except (TypeError, ValueError):
        return False
    return "wait_mode" in params or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
    )


class RenderWaitTracker:
    """Per-profile render-wait arbitration, sequence fencing, and guest sync."""

    def __init__(self) -> None:
        self.rendered: dict[str, bool] = {}
        self.rendered_mode: dict[str, tuple[bool, bool]] = {}
        self._sync_locks: dict[str, asyncio.Lock] = {}
        self._tunnels: dict[str, dict[str, bool]] = {}
        self._seqs: dict[str, dict[str, int]] = {}
        self._warned: set[str] = set()

    def sync_lock(self, profile_id: str) -> asyncio.Lock:
        return self._sync_locks.setdefault(profile_id, asyncio.Lock())

    def register_tunnel(self, profile_id: str, tunnel_id: str) -> None:
        self._tunnels.setdefault(profile_id, {})[tunnel_id] = False
        self._seqs.setdefault(profile_id, {}).setdefault(tunnel_id, -1)

    def unregister_tunnel(self, profile_id: str, tunnel_id: str) -> None:
        prof_tunnels = self._tunnels.get(profile_id)
        if prof_tunnels is not None:
            prof_tunnels.pop(tunnel_id, None)
            if not prof_tunnels:
                self._tunnels.pop(profile_id, None)
        prof_seqs = self._seqs.get(profile_id)
        if prof_seqs is not None:
            prof_seqs.pop(tunnel_id, None)
            if not prof_seqs:
                self._seqs.pop(profile_id, None)

    def tunnel_count(self, profile_id: str) -> int:
        return len(self._tunnels.get(profile_id, ()))

    def is_tunnel_waiting(self, profile_id: str, tunnel_id: str) -> bool:
        return bool(self._tunnels.get(profile_id, {}).get(tunnel_id, False))

    def clear_profile(self, profile_id: str) -> None:
        self.rendered.pop(profile_id, None)
        self.rendered_mode.pop(profile_id, None)
        self._tunnels.pop(profile_id, None)
        self._seqs.pop(profile_id, None)

    async def send_background_rendering(
        self,
        profile_id: str,
        *,
        handle: Any,
        backend: Any,
        enabled: bool,
        wait_mode: bool = False,
    ) -> bool:
        if backend is None or handle is None:
            return False
        setter = getattr(backend, "set_background_rendering", None)
        if setter is None:
            if profile_id not in self._warned:
                self._warned.add(profile_id)
                logger.warning(
                    "backend lacks set_background_rendering; background_rendering enabled=%s for profile=%s not delivered",
                    enabled,
                    profile_id,
                )
            return False
        try:
            if _setter_accepts_wait_mode(setter):
                raw_res = await setter(profile_id, handle, bool(enabled), wait_mode=bool(wait_mode))
            else:
                raw_res = await setter(profile_id, handle, bool(enabled))
        except Exception:  # noqa: BLE001 - best-effort rendering optimization
            logger.warning(
                "background_rendering enabled=%s send failed profile=%s",
                enabled,
                profile_id,
                exc_info=True,
            )
            return False
        confirmed = raw_res is True
        if not confirmed:
            logger.warning(
                "background_rendering enabled=%s not confirmed by guest profile=%s",
                enabled,
                profile_id,
            )
            return False
        self.rendered[profile_id] = bool(enabled)
        self.rendered_mode[profile_id] = (bool(enabled), bool(wait_mode) if enabled else False)
        return True

    async def _sync_unlocked(
        self,
        profile_id: str,
        *,
        handle: Any,
        sig: Any,
        backend: Any,
        refresh_cb: Callable[[str], Any] | None = None,
    ) -> None:
        if handle is None or sig is None:
            self.rendered.pop(profile_id, None)
            self.rendered_mode.pop(profile_id, None)
            return
        if refresh_cb is not None:
            refresh_cb(profile_id)
        desired_enabled, desired_wait = compute_background_render_target(
            sig, self._tunnels.get(profile_id, {})
        )
        cur_enabled = bool(self.rendered.get(profile_id, False))
        cur_wait = bool(self.rendered_mode.get(profile_id, (False, False))[1])
        if (desired_enabled, desired_wait) == (cur_enabled, cur_wait):
            return
        await self.send_background_rendering(
            profile_id,
            handle=handle,
            backend=backend,
            enabled=desired_enabled,
            wait_mode=desired_wait,
        )

    async def sync_background_rendering(
        self,
        profile_id: str,
        *,
        handle_lookup: Callable[[], Any],
        sig_lookup: Callable[[], Any],
        backend: Any,
        refresh_cb: Callable[[str], Any] | None = None,
    ) -> None:
        async with self.sync_lock(profile_id):
            await self._sync_unlocked(
                profile_id,
                handle=handle_lookup(),
                sig=sig_lookup(),
                backend=backend,
                refresh_cb=refresh_cb,
            )

    async def set_tunnel_wait(
        self,
        profile_id: str,
        tunnel_id: str,
        *,
        enabled: bool,
        seq: int | None = None,
        phase: str = "",
        handle_lookup: Callable[[], Any],
        sig_lookup: Callable[[], Any],
        backend: Any,
        refresh_cb: Callable[[str], Any] | None = None,
    ) -> dict[str, Any]:
        del phase
        async with self.sync_lock(profile_id):
            prof_tunnels = self._tunnels.get(profile_id)
            if prof_tunnels is None or tunnel_id not in prof_tunnels:
                return {
                    "ok": False,
                    "error": "tunnel_not_active",
                    "applied": False,
                    "occluded": False,
                    "waitMode": False,
                }
            prof_seqs = self._seqs.setdefault(profile_id, {})
            last_seq = prof_seqs.get(tunnel_id, -1)
            if seq is not None and seq <= last_seq:
                occluded_now = bool(self.rendered.get(profile_id, False))
                wait_now = bool(self.rendered_mode.get(profile_id, (False, False))[1])
                return {
                    "ok": True,
                    "enabled": bool(prof_tunnels.get(tunnel_id, False)),
                    "applied": False,
                    "stale": True,
                    "occluded": occluded_now,
                    "waitMode": wait_now,
                }
            if seq is not None:
                prof_seqs[tunnel_id] = seq
            target = bool(enabled)
            prof_tunnels[tunnel_id] = target
            was_occluded = bool(self.rendered.get(profile_id, False))
            await self._sync_unlocked(
                profile_id,
                handle=handle_lookup(),
                sig=sig_lookup(),
                backend=backend,
                refresh_cb=refresh_cb,
            )
            occluded_now = bool(self.rendered.get(profile_id, False))
            wait_now = bool(self.rendered_mode.get(profile_id, (False, False))[1])
            if not target and was_occluded and occluded_now:
                return {
                    "ok": False,
                    "error": "restore_failed",
                    "enabled": False,
                    "applied": False,
                    "stale": False,
                    "occluded": True,
                    "waitMode": wait_now,
                }
            return {
                "ok": True,
                "enabled": target,
                "applied": True,
                "stale": False,
                "occluded": occluded_now,
                "waitMode": wait_now,
            }

    async def clear_tunnel_wait_if_active(
        self,
        profile_id: str,
        tunnel_id: str,
        *,
        handle_lookup: Callable[[], Any],
        sig_lookup: Callable[[], Any],
        backend: Any,
        refresh_cb: Callable[[str], Any] | None = None,
    ) -> bool:
        async with self.sync_lock(profile_id):
            prof_tunnels = self._tunnels.get(profile_id)
            was_waiting = bool(prof_tunnels and prof_tunnels.get(tunnel_id, False))
            any_occluded = bool(self.rendered.get(profile_id, False))
            if prof_tunnels is not None and tunnel_id in prof_tunnels:
                prof_tunnels[tunnel_id] = False
            if not was_waiting and not any_occluded:
                return True
            await self._sync_unlocked(
                profile_id,
                handle=handle_lookup(),
                sig=sig_lookup(),
                backend=backend,
                refresh_cb=refresh_cb,
            )
            return not bool(self.rendered.get(profile_id, False))
