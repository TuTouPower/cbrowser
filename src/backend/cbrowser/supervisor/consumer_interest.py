"""Consumer-interest projection for on-demand media and idle sleep (t113).

A single source of truth for "does this profile currently have a consumer?".
All signals are best-effort: when a signal is unknown, the profile is treated
as having a consumer so an active session is never torn down by a guess.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ConsumerInterest:
    """Whether a profile currently has a consumer of its runtime.

    ``viewer``: an established WebRTC viewer.
    ``handshaking``: an authenticated viewer mid SDP/DTLS handshake.
    ``automation``: an active CDP automation tunnel.
    ``preview``: a per-profile preview subscriber.
    ``unknown_signals``: at least one signal could not be observed.
    """

    viewer: bool = False
    handshaking: bool = False
    automation: bool = False
    preview: bool = False
    unknown_signals: tuple[str, ...] = ()

    @property
    def has_consumer(self) -> bool:
        if self.unknown_signals:
            return True
        return self.viewer or self.handshaking or self.automation or self.preview

    @property
    def wants_media(self) -> bool:
        """Whether the on-demand stream should be running."""
        return self.viewer or self.handshaking

    def with_signal(self, name: str, value: bool | None) -> "ConsumerInterest":
        """Return a copy with one signal set; None marks it unknown."""
        if value is None:
            unknown = tuple(sorted(set(self.unknown_signals) | {name}))
            return ConsumerInterest(
                self.viewer, self.handshaking, self.automation, self.preview, unknown
            )
        return ConsumerInterest(
            value if name == "viewer" else self.viewer,
            value if name == "handshaking" else self.handshaking,
            value if name == "automation" else self.automation,
            value if name == "preview" else self.preview,
            tuple(s for s in self.unknown_signals if s != name),
        )


def should_idle_sleep(
    interest: ConsumerInterest,
    *,
    idle_seconds: float,
    threshold_seconds: float,
    manually_stopped: bool = False,
) -> bool:
    """t113 AC-005: whether an idle profile may auto-sleep.

    Sleep only when there is no consumer (and no unknown signal), the idle
    duration exceeds the threshold, and the user did not explicitly stop
    the profile. Manual stop always wins and never triggers auto-sleep.
    """
    if manually_stopped:
        return False
    if interest.has_consumer:
        return False
    return idle_seconds >= threshold_seconds


def should_wake(interest: ConsumerInterest) -> bool:
    """t113 AC-005/004: a consumer request wakes/idle-restarts a profile."""
    return interest.has_consumer
