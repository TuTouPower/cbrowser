"""Durable-enough delivery retries for API -> Supervisor side effects (t112).

The two remaining pending side effects — preview policy sync and the
post-handoff Supervisor tunnel close — are *deliveries*, not lifecycle
convergence. They are owned here, not in the runtime coordinator's
convergence loop. Each entry is fenced by the generation/epoch that
created it, has bounded exponential backoff, and expires so a stale
delivery can never override a newer intent.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from cbrowser.domain.models import PreviewPolicySyncRequest

logger = logging.getLogger("cbrowser.delivery_retry")

MAX_ATTEMPTS = 8
INITIAL_BACKOFF_SEC = 1.0
MAX_BACKOFF_SEC = 30.0
EXPIRY_SEC = 300.0


@dataclass
class _Entry:
    """One pending delivery with its fence and retry schedule."""

    key: str
    generation: int
    payload: object
    deliver: Callable[[object], Awaitable[bool]]
    attempts: int = 0
    next_at: float = field(default_factory=time.monotonic)
    created_at: float = field(default_factory=time.monotonic)


class PendingDeliveryDriver:
    """Owns fenced, backed-off delivery retries for side effects.

    ``clock`` is injectable so the backoff and expiry can be verified
    with a frozen clock. The driver never decides lifecycle convergence;
    it only re-delivers a side effect until confirmed, superseded by a
    newer generation/epoch, or expired.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        max_attempts: int = MAX_ATTEMPTS,
        initial_backoff: float = INITIAL_BACKOFF_SEC,
        max_backoff: float = MAX_BACKOFF_SEC,
        expiry: float = EXPIRY_SEC,
        on_expired: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self._clock = clock or time.monotonic
        self._max_attempts = max_attempts
        self._initial_backoff = initial_backoff
        self._max_backoff = max_backoff
        self._expiry = expiry
        self._on_expired = on_expired
        self._entries: dict[str, _Entry] = {}

    def register(
        self,
        *,
        key: str,
        generation: int,
        payload: object,
        deliver: Callable[[object], Awaitable[bool]],
    ) -> None:
        """Register (or replace) a pending delivery.

        A newer generation supersedes the old entry entirely; the old
        delivery can no longer be retried.
        """
        existing = self._entries.get(key)
        if existing is not None and existing.generation >= generation:
            return
        now = self._clock()
        self._entries[key] = _Entry(
            key=key,
            generation=generation,
            payload=payload,
            deliver=deliver,
            attempts=0,
            next_at=now,
            created_at=now,
        )

    def has_pending(self, key: str) -> bool:
        return key in self._entries

    def clear(self, key: str, *, generation: int | None = None) -> None:
        entry = self._entries.get(key)
        if entry is None:
            return
        if generation is None or entry.generation <= generation:
            self._entries.pop(key, None)

    async def drive(self, key: str) -> bool:
        """Attempt one due delivery. Returns True when confirmed/cleared."""
        entry = self._entries.get(key)
        if entry is None:
            return False
        now = self._clock()
        if now - entry.created_at >= self._expiry:
            self._entries.pop(key, None)
            logger.warning("Delivery expired: key=%s", key)
            if self._on_expired is not None:
                try:
                    await self._on_expired(key)
                except Exception:  # noqa: BLE001 - expiry cleanup best-effort
                    logger.warning("Delivery expiry cleanup failed: key=%s", key)
            return False
        if now < entry.next_at:
            return False
        try:
            confirmed = await entry.deliver(entry.payload)
        except Exception as exc:  # noqa: BLE001 - retry on next drive
            logger.warning(
                "Delivery failed: key=%s error_type=%s", key, type(exc).__name__
            )
            confirmed = False
        if confirmed:
            self._entries.pop(key, None)
            return True
        entry.attempts += 1
        if entry.attempts >= self._max_attempts:
            self._entries.pop(key, None)
            logger.warning("Delivery attempts exhausted: key=%s", key)
            if self._on_expired is not None:
                try:
                    await self._on_expired(key)
                except Exception:  # noqa: BLE001 - cleanup best-effort
                    logger.warning("Delivery cleanup failed: key=%s", key)
            return False
        backoff = min(
            self._initial_backoff * (2 ** (entry.attempts - 1)),
            self._max_backoff,
        )
        entry.next_at = now + backoff
        return False

    async def drive_all(self, keys: list[str]) -> None:
        for key in list(keys):
            await self.drive(key)


__all__ = ["PendingDeliveryDriver", "PreviewPolicySyncRequest"]
