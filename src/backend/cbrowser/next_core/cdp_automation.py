"""Controlled CDP automation token manager, DNS-rebinding guard, and session tracker.

Preserves `/api/v1/automation/profiles/{id}/cdp` security boundaries:
- Constant-time `cbat_...` token verification (never storing plaintext tokens)
- Rejects DNS-rebinding Host headers and unauthorized WebSocket Origins
- Tracks active automation sessions on `ZygoteSandboxCoordinator` so idle sleep
  never kills an active automation run, and guarantees download-capture re-arm
  when the external automation client disconnects.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator

from .sandbox_zygote import ZygoteSandboxCoordinator
from .state_store import AuthoritativeStateStore, StoredAutomationToken
from .storage_cow import utc_now_iso

TOKEN_PREFIX = "cbat_"


@dataclass(frozen=True)
class AutomationCredentialRecord:
    token_id: str
    token_prefix_hint: str
    sha256_digest: str
    created_at: str
    name: str = "default"


def is_loopback_host_header(host_header: str) -> bool:
    """Reject DNS-rebinding domain Host headers targeting loopback CDP."""
    raw = host_header.strip()
    if not raw:
        return False
    if raw.startswith("["):
        end_b = raw.find("]")
        if end_b == -1:
            return False
        host_part = raw[1:end_b]
    else:
        host_part = raw.split(":", 1)[0]

    if host_part == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host_part)
        return ip.is_loopback
    except ValueError:
        return False


class AutomationController:
    """Manages durable automation bearer tokens and fenced CDP session lifecycles."""

    def __init__(
        self,
        coordinator: ZygoteSandboxCoordinator,
        *,
        store: AuthoritativeStateStore | None = None,
        allowed_origins: frozenset[str] = frozenset(),
        rearm_downloads_cb: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.coordinator = coordinator
        self.store = store if store is not None else coordinator.store
        self.allowed_origins = allowed_origins
        self._rearm_downloads_cb = rearm_downloads_cb

    def list_tokens(self) -> list[AutomationCredentialRecord]:
        return [
            AutomationCredentialRecord(
                token_id=t.token_id,
                name=t.name,
                token_prefix_hint=t.token_prefix_hint,
                sha256_digest=t.sha256_digest,
                created_at=t.created_at,
            )
            for t in self.store.automation_tokens.values()
            if not t.revoked
        ]

    def issue_token(self, *, name: str = "default") -> tuple[str, AutomationCredentialRecord]:
        raw_secret = secrets.token_urlsafe(32)
        plaintext = f"{TOKEN_PREFIX}{raw_secret}"
        digest = hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
        token_id = f"tok_{secrets.token_hex(6)}"
        created = utc_now_iso()
        stored = StoredAutomationToken(
            token_id=token_id,
            name=name,
            token_prefix_hint=plaintext[:10],
            sha256_digest=digest,
            created_at=created,
            revoked=False,
        )
        self.store.upsert_automation_token(stored)
        rec = AutomationCredentialRecord(
            token_id=token_id,
            name=name,
            token_prefix_hint=stored.token_prefix_hint,
            sha256_digest=digest,
            created_at=created,
        )
        return plaintext, rec

    def revoke_token(self, token_id: str) -> None:
        if token_id in self.store.automation_tokens:
            self.store.delete_automation_token(token_id)

    def verify_bearer_header(self, authorization: str | None) -> bool:
        if not authorization or not authorization.startswith("Bearer "):
            return False
        candidate = authorization[len("Bearer ") :].strip()
        if not candidate.startswith(TOKEN_PREFIX):
            return False
        cand_digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()
        matched = False
        for rec in self.store.automation_tokens.values():
            if not rec.revoked and hmac.compare_digest(cand_digest, rec.sha256_digest):
                matched = True
        return matched

    def authorize_cdp_handshake(
        self,
        *,
        authorization: str | None,
        host_header: str,
        origin_header: str | None,
    ) -> None:
        if not is_loopback_host_header(host_header):
            raise PermissionError("dns_rebinding_host_rejected")
        if origin_header is not None and origin_header not in self.allowed_origins:
            raise PermissionError("cross_origin_cdp_rejected")
        if not self.verify_bearer_header(authorization):
            raise PermissionError("invalid_automation_token")

    @asynccontextmanager
    async def open_cdp_session(
        self,
        profile_id: str,
        *,
        authorization: str | None,
        host_header: str = "127.0.0.1",
        origin_header: str | None = None,
    ) -> AsyncIterator[str]:
        """Authorize, wake/ensure sandbox running, pin automation activity, and re-arm downloads on exit."""
        self.authorize_cdp_handshake(
            authorization=authorization,
            host_header=host_header,
            origin_header=origin_header,
        )
        spec = await self.coordinator.start_profile(profile_id)
        sig = self.coordinator.activities[profile_id]
        sig.automation_sessions += 1
        sig.idle_since_monotonic = None
        try:
            yield f"unix:///run/cbrowser/socks/{profile_id}/cdp.sock#{spec.runtime_instance_id}"
        finally:
            sig.automation_sessions = max(0, sig.automation_sessions - 1)
            if self._rearm_downloads_cb is not None:
                await self._rearm_downloads_cb(profile_id)
