"""Structured errors for the ``cbrowser-agent site`` framework (t0380)."""

from __future__ import annotations

from typing import Any


class SiteError(Exception):
    """Site execution failure carrying a stable machine-readable code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            error["details"] = self.details
        return error


class SiteLoadError(SiteError):
    """Adapter discovery/loading failure (missing dir, import error, bad shape)."""


class RiskBlockedError(SiteError):
    """Platform risk wall hit: abort immediately, never auto-retry (t0380 AC-0006)."""

    def __init__(
        self,
        signal: str,
        message: str,
        *,
        collaboration_url: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        merged = dict(details or {})
        merged["signal"] = signal
        if collaboration_url:
            merged["collaboration_url"] = collaboration_url
        super().__init__("risk_blocked", message, details=merged)
        self.signal = signal
        self.collaboration_url = collaboration_url
