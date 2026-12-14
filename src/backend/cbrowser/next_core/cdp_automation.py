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
from typing import Any, AsyncIterator

from .sandbox_zygote import ZygoteSandboxCoordinator
from .state_store import AuthoritativeStateStore, ProfileRecord, StoredAutomationToken
from .storage_cow import utc_now_iso

TOKEN_PREFIX = "cbat_"

_REJECT_ALWAYS = frozenset(
    {
        "Browser.close",
        "Browser.setDownloadBehavior",
        "Page.setDownloadBehavior",
        "Network.emulateNetworkConditions",
        "Network.setUserAgentOverride",
    }
)

_REJECT_REASONS = {
    "Browser.close": "Browser.close is rejected: external clients cannot stop the Profile",
    "Browser.setDownloadBehavior": (
        "Browser.setDownloadBehavior is rejected: download capture stays "
        "sandbox-managed during automation sessions"
    ),
    "Page.setDownloadBehavior": (
        "Page.setDownloadBehavior is rejected: download capture stays "
        "sandbox-managed during automation sessions"
    ),
    "Network.emulateNetworkConditions": (
        "emulation override is rejected: it conflicts with the Profile configuration"
    ),
    "Network.setUserAgentOverride": (
        "emulation override is rejected: it conflicts with the Profile anti-fingerprint identity"
    ),
}

_EMULATION_REASON = (
    "emulation override is rejected: it conflicts with the Profile configuration"
)


def _cdp_tunnel_error(msg: dict[str, object], reason: str) -> dict[str, object] | None:
    """Build a stable -32000 CDP rejection, or None when msg carries no id."""
    if "id" not in msg:
        return None
    resp: dict[str, object] = {
        "id": msg["id"],
        "error": {"code": -32000, "message": f"cbrowser tunnel: {reason}"},
    }
    if "sessionId" in msg:
        resp["sessionId"] = msg["sessionId"]
    return resp


class CdpTunnelFilter:
    """Per-connection CDP mediation filter enforcing anti-fingerprint and tab guards.

    - Rejects ``Browser.close`` so external automation never terminates the sandbox.
    - Rejects ``Browser.setDownloadBehavior`` / ``Page.setDownloadBehavior`` so downloads
      always land in ``/exchange/downloads`` for Artifact catalog reconciliation.
    - Rejects ``Emulation.set*``, ``Network.emulateNetworkConditions``, and
      ``Network.setUserAgentOverride`` so automation cannot corrupt CloakBrowser's
      kernel-level fingerprint, locale, or timezone alignment.
    - Protects the last remaining page tab (``last_tab_protected``) against
      ``Target.closeTarget`` and ``Page.close``.
    - Tracks ``Page.addScriptToEvaluateOnNewDocument`` identifiers per connection and
      emits ``Page.removeScriptToEvaluateOnNewDocument`` cleanup commands on disconnect.
    """

    def __init__(self) -> None:
        self._known_pages: set[str] = set()
        self._pending_get_targets: set[int] = set()
        self._pending_attach: dict[int, str] = {}
        self._session_targets: dict[str, str] = {}
        self._pending_script: dict[int, str | None] = {}
        self._scripts: list[tuple[str | None, str]] = []
        self._next_cleanup_id = 900_000

    def filter_outgoing(
        self, msg: dict[str, object]
    ) -> tuple[str, dict[str, object] | None]:
        method = msg.get("method")
        if not isinstance(method, str):
            return "forward", None
        if method in _REJECT_ALWAYS or method.startswith("Emulation.set"):
            reason = _REJECT_REASONS.get(method, _EMULATION_REASON)
            return "reject", _cdp_tunnel_error(msg, reason)
        params = msg.get("params")
        params_dict = params if isinstance(params, dict) else {}
        if method == "Target.closeTarget":
            target_id = params_dict.get("targetId")
            if (
                isinstance(target_id, str)
                and target_id in self._known_pages
                and len(self._known_pages) == 1
            ):
                return "reject", _cdp_tunnel_error(
                    msg,
                    "Target.closeTarget is rejected: refusing to close the "
                    "last remaining page (last_tab_protected)",
                )
            return "forward", None
        if method == "Page.close":
            session_id = msg.get("sessionId")
            target_id = (
                self._session_targets.get(session_id)
                if isinstance(session_id, str)
                else None
            )
            if (
                target_id is not None
                and target_id in self._known_pages
                and len(self._known_pages) == 1
            ):
                return "reject", _cdp_tunnel_error(
                    msg,
                    "Page.close is rejected: refusing to close the last "
                    "remaining page (last_tab_protected)",
                )
            return "forward", None
        msg_id = msg.get("id")
        if isinstance(msg_id, int) and not isinstance(msg_id, bool):
            if method == "Target.getTargets":
                self._pending_get_targets.add(msg_id)
            elif method == "Target.attachToTarget":
                target_id = params_dict.get("targetId")
                if isinstance(target_id, str):
                    self._pending_attach[msg_id] = target_id
            elif method == "Page.addScriptToEvaluateOnNewDocument":
                session_id = msg.get("sessionId")
                self._pending_script[msg_id] = (
                    session_id if isinstance(session_id, str) else None
                )
        return "forward", None

    def observe_incoming(self, msg: dict[str, object]) -> None:
        msg_id = msg.get("id")
        if isinstance(msg_id, int) and not isinstance(msg_id, bool):
            if msg_id in self._pending_get_targets:
                self._pending_get_targets.discard(msg_id)
                result = msg.get("result")
                if "error" not in msg and isinstance(result, dict):
                    infos = result.get("targetInfos", [])
                    if isinstance(infos, list):
                        self._known_pages = {
                            str(t.get("targetId", ""))
                            for t in infos
                            if isinstance(t, dict) and t.get("type") == "page" and t.get("targetId")
                        }
            if msg_id in self._pending_attach:
                target_id = self._pending_attach.pop(msg_id)
                result = msg.get("result")
                session_id = result.get("sessionId") if isinstance(result, dict) else None
                if isinstance(session_id, str):
                    self._session_targets[session_id] = target_id
            if msg_id in self._pending_script:
                session_id = self._pending_script.pop(msg_id)
                result = msg.get("result")
                identifier = result.get("identifier") if isinstance(result, dict) else None
                if isinstance(identifier, str):
                    self._scripts.append((session_id, identifier))
            return

        method = msg.get("method")
        params = msg.get("params")
        params_dict = params if isinstance(params, dict) else {}
        if method == "Target.targetCreated":
            info = params_dict.get("targetInfo")
            if isinstance(info, dict):
                target_id = info.get("targetId")
                if isinstance(target_id, str) and info.get("type") == "page":
                    self._known_pages.add(target_id)
        elif method == "Target.targetDestroyed":
            target_id = params_dict.get("targetId")
            if isinstance(target_id, str):
                self._known_pages.discard(target_id)
        elif method == "Target.attachedToTarget":
            session_id = params_dict.get("sessionId")
            info = params_dict.get("targetInfo")
            if isinstance(session_id, str) and isinstance(info, dict):
                target_id = info.get("targetId")
                if isinstance(target_id, str):
                    self._session_targets[session_id] = target_id
                    if info.get("type") == "page":
                        self._known_pages.add(target_id)
        elif method == "Target.detachedFromTarget":
            session_id = params_dict.get("sessionId")
            if isinstance(session_id, str):
                self._session_targets.pop(session_id, None)

    def disconnect_cleanup_commands(self) -> list[dict[str, object]]:
        commands: list[dict[str, object]] = []
        for session_id, identifier in self._scripts:
            self._next_cleanup_id += 1
            cmd: dict[str, object] = {
                "id": self._next_cleanup_id,
                "method": "Page.removeScriptToEvaluateOnNewDocument",
                "params": {"identifier": identifier},
            }
            if session_id is not None:
                cmd["sessionId"] = session_id
            commands.append(cmd)
        self._scripts.clear()
        return commands


def resolve_profile_selector(store: AuthoritativeStateStore, selector: str) -> ProfileRecord:
    """Resolve a profile by exact profile_id, ``#<display_number>`` / digits, or unique name."""
    raw = selector.strip()
    if not raw:
        raise KeyError("empty_profile_selector")
    if raw in store.profiles:
        return store.profiles[raw]
    num_candidate = raw[1:] if raw.startswith("#") else raw
    if num_candidate.isdigit():
        num = int(num_candidate)
        for prof in store.profiles.values():
            if prof.display_number == num:
                return prof
    by_name = [prof for prof in store.profiles.values() if prof.name == raw]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        ids = ", ".join(sorted(p.profile_id for p in by_name))
        raise ValueError(f"ambiguous_profile_name: multiple profiles named {raw!r} ({ids}); specify profile_id")
    raise KeyError(f"profile_not_found:{raw}")


@dataclass(frozen=True)
class AutomationCredentialRecord:
    token_id: str
    token_prefix_hint: str
    sha256_digest: str
    created_at: str
    name: str = "default"


def is_loopback_address(host: str | None) -> bool:
    """Return True for localhost / loopback IP literals (no DNS resolution)."""
    if not host:
        return False
    text = host.strip().strip("[]")
    if text == "localhost":
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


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


# Dedicated import listener. Docker publishes this port on the host loopback
# only (``127.0.0.1:${CBROWSER_IMPORT_PORT}:...``), so a LAN client cannot reach
# the import surface at the network layer regardless of the Host header.
DEFAULT_IMPORT_PORT = 56662


def is_import_local_port(server: Any, import_port: int | None) -> bool:
    """Return True only when the request arrived on the dedicated import port."""
    if import_port is None:
        return False
    if not isinstance(server, (tuple, list)) or len(server) < 2:
        return False
    try:
        return int(server[1]) == int(import_port)
    except (TypeError, ValueError):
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
        await self.coordinator.sync_background_rendering(profile_id)
        try:
            yield f"unix:///run/cbrowser/socks/{profile_id}/cdp.sock#{spec.runtime_instance_id}"
        finally:
            sig.automation_sessions = max(0, sig.automation_sessions - 1)
            await self.coordinator.sync_background_rendering(profile_id)
            if self._rearm_downloads_cb is not None:
                await self._rearm_downloads_cb(profile_id)
