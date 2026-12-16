"""Shared execution base for site adapters (t0380).

Strictly layered over the existing controlled surfaces: an
``ExecutorSession`` over the fenced CDP tunnel plus the
``ControlPlaneClient`` bootstrap.  This module never opens a bare CDP
connection, never uses Playwright and never exports cookies.

Public surface used by unit/CLI tests and by later site tasks:

- network-policy precheck: :func:`check_network_policy` /
  :func:`assert_network_policy`
- risk breaker: :func:`detect_risk_signal`, :class:`RiskBlockedError`
- confirmation gate: :func:`assert_confirmed`
- big-int safe same-origin fetch: :func:`build_same_origin_fetch_js`,
  :func:`stringify_big_int_ids`, :func:`parse_fetch_payload`
- page helpers on :class:`SiteContext`: blank-host wait, Cloudflare
  wait, homepage warmup + in-page navigation, ``about:blank`` guard
- single-profile serial lock: :class:`ProfileLock`
- non-profile site config: :class:`SiteConfigStore` (``0600`` atomic)
- credential providers + secret scrubbing: :class:`Credential`,
  :func:`scrub_secrets`, :func:`redact_sensitive_text`
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import os
import re
import time
import weakref
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from cbrowser.redact import redact as _shared_redact
from cbrowser.shared.atomic_write import atomic_write_text

from .errors import RiskBlockedError, SiteError
from .registry import ActionDef, SiteAdapter

# ---------------------------------------------------------------------------
# Network policy precheck (AC-0004)
# ---------------------------------------------------------------------------

DOMESTIC_DIRECT = "domestic_direct"
OVERSEAS_PROXY = "overseas_proxy"


def _profile_has_proxy(profile: dict[str, Any]) -> bool:
    proxy_id = profile.get("proxy_id")
    if proxy_id:
        return True
    # Some projections nest the binding; absence still means direct.
    return bool(profile.get("proxy_name"))


def check_network_policy(
    policy: str, profile: dict[str, Any]
) -> dict[str, Any]:
    """Return a mismatch detail dict, or ``{}`` when the policy holds."""
    has_proxy = _profile_has_proxy(profile)
    profile_id = profile.get("profile_id") or profile.get("id")
    if policy == DOMESTIC_DIRECT and has_proxy:
        return {
            "expected": DOMESTIC_DIRECT,
            "actual": "proxy_bound",
            "profile_id": profile_id,
            "proxy_id": profile.get("proxy_id"),
            "message": "domestic_direct requires a direct profile without proxy",
        }
    if policy == OVERSEAS_PROXY and not has_proxy:
        return {
            "expected": OVERSEAS_PROXY,
            "actual": "direct",
            "profile_id": profile_id,
            "message": "overseas_proxy requires a profile bound to a proxy",
        }
    if policy not in (DOMESTIC_DIRECT, OVERSEAS_PROXY):
        return {
            "expected": policy,
            "actual": "unknown_policy",
            "profile_id": profile_id,
            "message": f"unknown network policy {policy!r}",
        }
    return {}


def assert_network_policy(policy: str, profile: dict[str, Any]) -> None:
    mismatch = check_network_policy(policy, profile)
    if mismatch:
        raise SiteError(
            "network_policy_mismatch",
            str(mismatch.pop("message")),
            details=mismatch,
        )


# ---------------------------------------------------------------------------
# Risk breaker (AC-0006)
# ---------------------------------------------------------------------------

_RISK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("captcha", re.compile(r"验证码|滑块|滑动验证|拖动验证|captcha|nocaptcha|nc_1_wrapper|baxia-dialog", re.IGNORECASE)),
    ("turnstile", re.compile(r"turnstile|challenges\.cloudflare\.com", re.IGNORECASE)),
    ("punish", re.compile(r"punish|baxia|risk_handler|verify_check|sec-check|__bx__|x5sec", re.IGNORECASE)),
    ("rate_limited", re.compile(r"\b429\b|rate.?limit|too many requests|请求过于频繁|访问频繁", re.IGNORECASE)),
    ("login_wall", re.compile(r"passport\.|二次登录|重新登录|登录已过期|session expired|FAIL_SYS_SESSION_EXPIRED", re.IGNORECASE)),
    ("account_security", re.compile(r"账号安全|账户安全|account.?suspend|账号已被|访问被拒绝|access denied", re.IGNORECASE)),
)

_CLOUDFLARE_MARKERS = ("just a moment", "attention required", "checking your browser")


def detect_risk_signal(text: str | None) -> str | None:
    """Return the first risk signal name found in ``text``, else ``None``."""
    if not text:
        return None
    for signal, pattern in _RISK_PATTERNS:
        if pattern.search(text):
            return signal
    return None


def is_cloudflare_challenge(title: str | None, url: str | None, body: str | None = "") -> bool:
    haystack = f"{title or ''} {body or ''}".lower()
    if any(marker in haystack for marker in _CLOUDFLARE_MARKERS):
        return True
    return bool(url and ("__cf_chl" in url or "cf-chl" in url))


# ---------------------------------------------------------------------------
# Confirmation gate (AC-0007)
# ---------------------------------------------------------------------------


def requires_confirmation(action: ActionDef) -> bool:
    return bool(action.requires_confirm or action.requires_publish or action.level == "write")


def assert_confirmed(
    action: ActionDef, *, confirm: bool, publish: bool = False
) -> None:
    if action.requires_publish and not publish:
        raise SiteError(
            "confirmation_required",
            f"action {action.name!r} publishes publicly; pass --publish",
            details={"action": action.name, "missing": "publish"},
        )
    if action.requires_publish and not confirm:
        raise SiteError(
            "confirmation_required",
            f"action {action.name!r} is irreversible; pass --confirm",
            details={"action": action.name, "missing": "confirm"},
        )
    if requires_confirmation(action) and not action.requires_publish and not confirm:
        raise SiteError(
            "confirmation_required",
            f"action {action.name!r} requires explicit --confirm",
            details={"action": action.name, "missing": "confirm"},
        )


# ---------------------------------------------------------------------------
# Secret scrubbing (AC-0008)
# ---------------------------------------------------------------------------

REDACTED = "[redacted]"

_SUBSCRIPTION_URL_RE = re.compile(
    r"(?:ssr?|vmess|vless|trojan|hysteria2?|clash)://[^\s\"'<>]+", re.IGNORECASE
)
_SUBSCRIPTION_HTTP_RE = re.compile(
    r"https?://[^\s\"'<>]*(?:/sub(?:scribe)?(?:/|[\?#\s\"'<>]|$)|token=[^\s\"'<>]+)[^\s\"'<>]*",
    re.IGNORECASE,
)
# Path-token subscription links (/link/<token>, /s/<token>, …) carry no
# "token=" marker; long opaque path segments are treated as secrets.
_SUBSCRIPTION_PATH_RE = re.compile(
    r"https?://[^\s\"'<>]+/(?:link|sub|subscribe|s)/[A-Za-z0-9_\-]{8,}[^\s\"'<>]*",
    re.IGNORECASE,
)
_GROUPED_CARD_RE = re.compile(r"\b\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}\b")
_CARD_CONTEXT_RE = re.compile(
    r"(?i)(?<![-\w.])(card(?:_number|_no|num)?|pan)\b(\s*[:=]\s*)[\"']?\d[\d\- ]{10,22}\d[\"']?"
)
_CVV_RE = re.compile(r"(?i)(?<![-\w.])(cvv|cvc)\b(\s*[:=]\s*)\d{3,4}\b")
_SENSITIVE_KEY_RE = re.compile(
    r"(?i)^(password|passwd|secret|api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"authorization|cookie|set-cookie|cvv|cvc|card[_-]?(?:number|no|num|pan)|"
    r"subscription(?:[_-]?url)?|subscribe[_-]?url|private[_-]?key)$"
)


def redact_sensitive_text(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Scrub known secrets plus credential/card/subscription shapes."""
    out = text
    for secret in secrets:
        if secret:
            out = out.replace(secret, REDACTED)
    out = _SUBSCRIPTION_URL_RE.sub(REDACTED, out)
    out = _SUBSCRIPTION_HTTP_RE.sub(REDACTED, out)
    out = _SUBSCRIPTION_PATH_RE.sub(REDACTED, out)
    out = _GROUPED_CARD_RE.sub(REDACTED, out)
    out = _CARD_CONTEXT_RE.sub(rf"\1\2{REDACTED}", out)
    out = _CVV_RE.sub(rf"\1\2{REDACTED}", out)
    return _shared_redact(out)


def scrub_secrets(value: Any, secrets: tuple[str, ...] = ()) -> Any:
    """Recursively scrub secret-shaped values from a JSON-able payload.

    Cyclic containers are replaced with ``[circular]`` instead of
    recursing forever (t0380 code review f0010).
    """
    return _scrub_secrets(value, secrets, set())


def _scrub_secrets(value: Any, secrets: tuple[str, ...], seen: set[int]) -> Any:
    if isinstance(value, dict):
        marker = id(value)
        if marker in seen:
            return "[circular]"
        seen.add(marker)
        try:
            out: dict[str, Any] = {}
            for key, item in value.items():
                if _SENSITIVE_KEY_RE.match(str(key)):
                    out[key] = REDACTED
                else:
                    out[key] = _scrub_secrets(item, secrets, seen)
            return out
        finally:
            seen.discard(marker)
    if isinstance(value, (list, tuple)):
        marker = id(value)
        if marker in seen:
            return "[circular]"
        seen.add(marker)
        try:
            return [_scrub_secrets(item, secrets, seen) for item in value]
        finally:
            seen.discard(marker)
    if isinstance(value, str):
        return redact_sensitive_text(value, secrets)
    return value


# ---------------------------------------------------------------------------
# Credential providers (AC-0008 interface; no hard-coded entries/paths)
# ---------------------------------------------------------------------------


@dataclass
class Credential:
    username: str = ""
    password: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def __repr__(self) -> str:  # never leak plaintext via repr/logs
        return "Credential(username=<redacted>, password=<redacted>)"


class CredentialProvider(Protocol):
    def get(self, alias: str) -> Credential | None: ...


class CallableCredentialProvider:
    """Adapt any ``alias -> Credential|dict|None`` callable."""

    def __init__(self, fn: Any) -> None:
        self._fn = fn

    def get(self, alias: str) -> Credential | None:
        result = self._fn(alias)
        if result is None or isinstance(result, Credential):
            return result
        if isinstance(result, dict):
            return Credential(
                username=str(result.get("username", "")),
                password=str(result.get("password", "")),
                extra={k: v for k, v in result.items() if k not in ("username", "password")},
            )
        raise SiteError("credential_unavailable", f"unsupported credential shape for {alias!r}")


class EnvCredentialProvider:
    """Read ``<PREFIX><ALIAS>_USERNAME/_PASSWORD`` from the environment."""

    def __init__(self, prefix: str = "CBROWSER_SITE_CREDENTIAL_") -> None:
        self._prefix = prefix

    def get(self, alias: str) -> Credential | None:
        key = re.sub(r"[^A-Z0-9]+", "_", alias.upper())
        username = os.environ.get(f"{self._prefix}{key}_USERNAME", "")
        password = os.environ.get(f"{self._prefix}{key}_PASSWORD", "")
        if not username and not password:
            return None
        return Credential(username=username, password=password)


def resolve_credential(alias: str, provider: CredentialProvider | None) -> Credential:
    if provider is None:
        raise SiteError(
            "credential_unavailable",
            "no credential provider configured; pass an explicit provider "
            "(Bitwarden/kkmail/env) instead of hard-coding credentials",
            details={"alias": alias},
        )
    credential = provider.get(alias)
    if credential is None:
        raise SiteError(
            "credential_unavailable",
            f"credential provider returned nothing for alias {alias!r}",
            details={"alias": alias},
        )
    return credential


# ---------------------------------------------------------------------------
# Non-profile site config (AC-0008): 0600 atomic, refuses profile keys
# ---------------------------------------------------------------------------

_FORBIDDEN_CONFIG_KEYS = {"profile", "profile_id"}


def _find_forbidden_key(value: Any, trail: str = "") -> str | None:
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in _FORBIDDEN_CONFIG_KEYS:
                return f"{trail}.{key}" if trail else str(key)
            found = _find_forbidden_key(item, f"{trail}.{key}" if trail else str(key))
            if found:
                return found
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found = _find_forbidden_key(item, f"{trail}[{index}]")
            if found:
                return found
    return None


def default_site_config_path() -> Path:
    cfg_root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return cfg_root / "cbrowser" / "sites.json"


class SiteConfigStore:
    """``~/.config/cbrowser/sites.json`` holder (non-identity prefs only)."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else default_site_config_path()

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, data: dict[str, Any]) -> None:
        forbidden = _find_forbidden_key(data)
        if forbidden:
            raise SiteError(
                "invalid_site_config",
                f"site config must never persist a profile key (found {forbidden!r})",
                details={"key": forbidden},
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            self.path,
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            mode=0o600,
        )

    def section(self, site: str) -> dict[str, Any]:
        raw = self.load().get(site)
        return dict(raw) if isinstance(raw, dict) else {}

    def set_value(self, site: str, key: str, value: Any) -> dict[str, Any]:
        if key.lower() in _FORBIDDEN_CONFIG_KEYS:
            raise SiteError(
                "invalid_site_config",
                "site config must never persist a profile key",
                details={"key": key},
            )
        data = self.load()
        section = data.get(site) if isinstance(data.get(site), dict) else {}
        section[key] = value
        data[site] = section
        self.save(data)
        return section

    def get_value(self, site: str, key: str, default: Any = None) -> Any:
        return self.section(site).get(key, default)


# ---------------------------------------------------------------------------
# Single-profile serial lock (AC-0007)
# ---------------------------------------------------------------------------


def default_lock_dir() -> Path:
    override = os.environ.get("CBROWSER_SITE_LOCK_DIR", "").strip()
    if override:
        return Path(override)
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return cache / "cbrowser" / "site-locks"


class ProfileLock:
    """Cross-process lock keyed by resolved profile id (and optional scope)."""

    def __init__(
        self,
        profile_id: str,
        lock_dir: Path | str | None = None,
        *,
        scope: str = "",
        shared: bool = False,
    ) -> None:
        self.profile_id = profile_id
        self.shared = shared
        lock_key = f"{profile_id}:{scope}" if scope else profile_id
        digest = hashlib.sha256(lock_key.encode("utf-8")).hexdigest()[:16]
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", profile_id)[:48]
        suffix = f"-{re.sub(r'[^A-Za-z0-9_.-]+', '_', scope)[:16]}" if scope else ""
        self.path = (Path(lock_dir) if lock_dir else default_lock_dir()) / f"{safe}{suffix}-{digest}.lock"
        self._fd: int | None = None

    def acquire(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as exc:
            raise SiteError(
                "profile_lock_failed",
                f"cannot create profile lock for {self.profile_id!r}: {exc}",
                details={"profile_id": self.profile_id},
            ) from None
        mode = fcntl.LOCK_SH if self.shared else fcntl.LOCK_EX
        try:
            fcntl.flock(fd, mode | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise SiteError(
                "profile_lock_conflict",
                f"another site execution is already running for profile {self.profile_id!r}",
                details={"profile_id": self.profile_id},
            ) from None
        self._fd = fd

    async def acquire_async(self, *, timeout: float = 45.0, poll_interval: float = 0.05) -> None:
        """Wait up to ``timeout`` seconds to acquire the lock across concurrent workers."""
        deadline = time.monotonic() + max(0.05, timeout)
        while True:
            try:
                self.acquire()
                return
            except SiteError as exc:
                if exc.code != "profile_lock_conflict" or time.monotonic() >= deadline:
                    raise
                await asyncio.sleep(poll_interval)

    def release(self) -> None:
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
                self._fd = None

    def __enter__(self) -> ProfileLock:
        self.acquire()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.release()


# ---------------------------------------------------------------------------
# Big-int safe same-origin fetch (AC-0005)
# ---------------------------------------------------------------------------

_BIG_INT_RE = re.compile(r"(:|,|\[)(\s*)(-?\d{16,})(\s*)(?=[,\]}])")


def stringify_big_int_ids(text: str) -> str:
    """Quote 16+ digit JSON integer literals so parsers keep them intact.

    Applied to JSON text *before* ``JSON.parse`` (JS twin below), so
    64-bit ids survive as strings instead of being truncated to float.
    String literals are skipped lexically (t0380 code review f0008):
    digits inside a JSON string value are never rewritten.
    """
    out: list[str] = []
    chunk_start = 0
    index = 0
    length = len(text)
    while index < length:
        if text[index] != '"':
            index += 1
            continue
        # Flush the outside-string chunk, then copy the string verbatim.
        out.append(_BIG_INT_RE.sub(r'\1\2"\3"\4', text[chunk_start:index]))
        cursor = index + 1
        while cursor < length:
            if text[cursor] == "\\":
                cursor += 2
                continue
            if text[cursor] == '"':
                cursor += 1
                break
            cursor += 1
        out.append(text[index:cursor])
        index = cursor
        chunk_start = cursor
    out.append(_BIG_INT_RE.sub(r'\1\2"\3"\4', text[chunk_start:]))
    return "".join(out)


# JS twin of stringify_big_int_ids (lexically skips string literals),
# embedded in every same-origin fetch.
_BIG_INT_GUARD_JS = (
    "function stringifyBigInts(s) {\n"
    "  var out = '', chunk = '', i = 0;\n"
    "  function flush() { out += chunk.replace(/(:|,|\\[)(\\s*)(-?\\d{16,})(\\s*)(?=[,\\]}])/g,"
    " '$1$2\"$3\"$4'); chunk = ''; }\n"
    "  while (i < s.length) {\n"
    "    if (s[i] !== '\"') { chunk += s[i]; i++; continue; }\n"
    "    flush();\n"
    "    var j = i + 1;\n"
    "    while (j < s.length) {\n"
    "      if (s[j] === '\\\\') { j += 2; continue; }\n"
    "      if (s[j] === '\"') { j++; break; }\n"
    "      j++;\n"
    "    }\n"
    "    out += s.slice(i, j); i = j;\n"
    "  }\n"
    "  flush();\n"
    "  return out;\n"
    "}\n"
    "var safeText = stringifyBigInts(text);"
)


def build_same_origin_fetch_js(
    url: str,
    *,
    method: str = "GET",
    body: Any = None,
    headers: dict[str, str] | None = None,
) -> str:
    """Build the page-side same-origin fetch expression.

    Returns a JSON *string* describing ``{status, ok, data}`` or a
    structured non-JSON/empty marker, so host code never crashes on
    HTML error pages or empty bodies.
    """
    payload = {
        "url": url,
        "method": method.upper(),
        "headers": {"Content-Type": "application/json", **(headers or {})},
    }
    if body is not None:
        payload["body"] = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    # IIFE form: Runtime.evaluate of a bare arrow function would return
    # the function itself (undefined by value) and never issue the fetch.
    return (
        "(async () => {\n"
        f"  const init = {json.dumps(payload, ensure_ascii=False)};\n"
        "  const opts = {method: init.method, credentials: 'include', headers: init.headers};\n"
        "  if (init.body !== undefined) opts.body = init.body;\n"
        "  const resp = await fetch(init.url, opts);\n"
        "  const text = await resp.text();\n"
        "  if (!text || !text.trim()) {\n"
        "    return JSON.stringify({status: resp.status, ok: resp.ok, empty: true, data: null});\n"
        "  }\n"
        f"  {_BIG_INT_GUARD_JS}\n"
        "  try {\n"
        "    const data = JSON.parse(safeText);\n"
        "    return JSON.stringify({status: resp.status, ok: resp.ok, empty: false, data: data});\n"
        "  } catch (e) {\n"
        "    return JSON.stringify({status: resp.status, ok: resp.ok, empty: false,"
        " non_json: true, body_preview: text.slice(0, 200)});\n"
        "  }\n"
        "})()"
    )


def parse_fetch_payload(raw: Any) -> dict[str, Any]:
    """Normalize a page-side fetch result; never raises on empty/non-JSON."""
    if raw is None:
        return {"status": 0, "ok": False, "empty": True, "data": None}
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return {"status": 0, "ok": False, "empty": True, "data": None}
        try:
            raw = json.loads(stringify_big_int_ids(stripped))
        except ValueError:
            return {
                "status": 0,
                "ok": False,
                "empty": False,
                "non_json": True,
                "data": None,
                "body_preview": stripped[:200],
            }
    if not isinstance(raw, dict):
        return {"status": 0, "ok": False, "empty": False, "data": raw}
    out = dict(raw)
    out.setdefault("empty", False)
    out.setdefault("data", None)
    if out.get("empty") and "data" not in out:
        out["data"] = None
    # A double-encoded payload (JS returned a JSON string of JSON) gets
    # one more decode; data ids were already stringified page-side.
    if isinstance(out.get("data"), str) and out.get("data", "").strip().startswith(("{", "[")):
        try:
            out["data"] = json.loads(stringify_big_int_ids(out["data"]))
        except ValueError:
            pass
    return out


# ---------------------------------------------------------------------------
# SiteContext: page helpers over ExecutorSession (AC-0005)
# ---------------------------------------------------------------------------


class _SessionLike(Protocol):
    profile_id: str
    runtime_instance_id: str
    active_target_id: str | None

    async def list_targets(self) -> list[dict]: ...
    async def new_page(self, url: str | None = None) -> dict: ...
    async def adopt(self, target_id: str) -> dict: ...
    async def navigate(self, target_id: str, url: str) -> dict: ...
    async def wait_for(self, target_id: str, expression: str, timeout_ms: int) -> dict: ...
    async def extract(self, target_id: str, expression: str) -> dict: ...


_IN_PROCESS_UI_LOCKS: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, dict[str, asyncio.Lock]
] = weakref.WeakKeyDictionary()


def _in_process_ui_lock(lock_key: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    per_loop = _IN_PROCESS_UI_LOCKS.get(loop)
    if per_loop is None:
        per_loop = {}
        _IN_PROCESS_UI_LOCKS[loop] = per_loop
    lock = per_loop.get(lock_key)
    if lock is None:
        lock = asyncio.Lock()
        per_loop[lock_key] = lock
    return lock


@dataclass
class SiteContext:
    session: Any
    adapter: SiteAdapter
    action: ActionDef
    profile_selector: str
    profile_id: str
    runtime_instance_id: str = ""
    base_url: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    confirm: bool = False
    publish: bool = False
    config: SiteConfigStore | None = None
    credential_provider: CredentialProvider | None = None
    control_client: Any = None
    target_id: str | None = None
    poll_interval: float = 0.25
    lock_dir: Path | str | None = None
    concurrent_sessions: bool = False
    pinned_target: bool = False
    on_ui_unlock: Callable[[], Awaitable[None]] | None = None
    _ui_lock_depth: int = 0
    _secrets: list[str] = field(default_factory=list)

    async def _acquire_ui_guards(self, timeout: float) -> tuple[asyncio.Lock, ProfileLock]:
        wait_limit = max(0.05, timeout)
        deadline = time.monotonic() + wait_limit
        lock_dir_key = str(Path(self.lock_dir).resolve()) if self.lock_dir else str(default_lock_dir())
        async_lock = _in_process_ui_lock(f"{self.profile_id}:{lock_dir_key}")
        try:
            await asyncio.wait_for(async_lock.acquire(), timeout=wait_limit)
        except asyncio.TimeoutError:
            raise SiteError(
                "profile_lock_conflict",
                f"timed out waiting for UI lock on profile {self.profile_id!r}",
                details={"profile_id": self.profile_id},
            ) from None
        file_lock = ProfileLock(self.profile_id, self.lock_dir, scope="ui")
        try:
            await file_lock.acquire_async(timeout=max(0.05, deadline - time.monotonic()))
        except BaseException:
            async_lock.release()
            raise
        return async_lock, file_lock

    @asynccontextmanager
    async def ui_lock(self, *, timeout: float = 45.0) -> AsyncIterator[None]:
        """Serialize only short focus/DOM-mutating steps across concurrent workers.

        Passive waits (e.g. LLM generation polling) run outside this guard so many
        tabs can execute in parallel without browser focus or menu collisions.
        """
        if not self.concurrent_sessions or self._ui_lock_depth > 0:
            self._ui_lock_depth += 1
            try:
                yield
            finally:
                self._ui_lock_depth -= 1
            return

        async_lock, file_lock = await self._acquire_ui_guards(timeout)
        invalidate = getattr(self.session, "invalidate_activation", None)
        if invalidate is not None:
            invalidate()
        self._ui_lock_depth += 1
        try:
            yield
        finally:
            self._ui_lock_depth -= 1
            if invalidate is not None:
                invalidate()
            if self.on_ui_unlock is not None:
                try:
                    await self.on_ui_unlock()
                except Exception:  # noqa: BLE001 - best-effort flush before releasing lock
                    pass
            file_lock.release()
            async_lock.release()

    # -- basics ------------------------------------------------------------

    @property
    def collaboration_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/session/{self.profile_id}"

    async def set_render_wait(self, enabled: bool, *, phase: str = "") -> bool:
        setter = getattr(self.session, "set_render_wait", None)
        if setter is None:
            return False
        return bool(await setter(enabled, phase=phase))

    @asynccontextmanager
    async def render_wait(self, phase: str = "") -> AsyncIterator[None]:
        entered = await self.set_render_wait(True, phase=phase)
        body_exc: BaseException | None = None
        try:
            yield
        except BaseException as exc:
            body_exc = exc
            raise
        finally:
            if entered:
                try:
                    await self.set_render_wait(False, phase=phase)
                except asyncio.CancelledError:
                    raise
                except BaseException:
                    if body_exc is None:
                        raise

    def register_secret(self, value: str) -> None:
        if value and value not in self._secrets:
            self._secrets.append(value)

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(self._secrets)

    def redact_text(self, text: str) -> str:
        return redact_sensitive_text(text, self.secrets)

    def scrub(self, value: Any) -> Any:
        return scrub_secrets(value, self.secrets)

    def credential(self, alias: str) -> Credential:
        credential = resolve_credential(alias, self.credential_provider)
        self.register_secret(credential.username)
        self.register_secret(credential.password)
        return credential

    def risk_error(self, signal: str, message: str | None = None) -> RiskBlockedError:
        return RiskBlockedError(
            signal,
            message or f"risk wall detected ({signal}); human collaboration required",
            collaboration_url=self.collaboration_url,
            details={"profile_id": self.profile_id, "site": self.adapter.name},
        )

    # -- page primitives ----------------------------------------------------

    async def _extract(self, expression: str) -> Any:
        await self.ensure_target()
        assert self.target_id is not None
        result = await self.session.extract(self.target_id, expression)
        if isinstance(result, dict):
            return result.get("value")
        return result

    async def ensure_target(self) -> str:
        if self.target_id:
            return self.target_id
        targets = await self.session.list_targets()
        live_ids = {str(item.get("target_id") or "") for item in (targets or []) if item.get("target_id")}
        active = getattr(self.session, "active_target_id", None)
        if active and (not live_ids or str(active) in live_ids):
            self.target_id = str(active)
            return self.target_id
        for item in targets or []:
            url = str(item.get("url", ""))
            if url and url != "about:blank":
                adopted = await self.session.adopt(str(item["target_id"]))
                self.target_id = str(adopted.get("target_id") or item["target_id"])
                return self.target_id
        created = await self.session.new_page()
        self.target_id = str(created.get("target_id", ""))
        if not self.target_id:
            raise SiteError("target_not_found", "no page target available")
        return self.target_id

    async def bind_target(self, target_id: str) -> str:
        """Adopt and pin ``target_id`` after verifying it is live on this profile."""
        tid = target_id.strip()
        if not tid:
            raise SiteError("invalid_params", "--target must not be empty")
        targets = await self.session.list_targets()
        live_ids = [str(item.get("target_id") or "") for item in (targets or []) if item.get("target_id")]
        if tid not in live_ids:
            raise SiteError(
                "target_not_found",
                f"target tab {tid!r} not found in live targets",
                details={"target_id": tid, "live_targets": live_ids},
            )
        adopted = await self.session.adopt(tid)
        self.target_id = str(adopted.get("target_id") or tid)
        self.pinned_target = True
        return self.target_id

    async def open_new_page(self, url: str | None = None) -> str:
        """Open a dedicated new tab (never reusing/overwriting an existing tab)."""
        created = await self.session.new_page(url)
        self.target_id = str(created.get("target_id", ""))
        if not self.target_id:
            raise SiteError("target_not_found", "new_page returned empty target_id")
        return self.target_id

    async def open_page(self, url: str | None = None) -> str:
        """Create/reuse the managed page, optionally navigating it."""
        if url:
            existing = await self.ensure_target() if (self.target_id or getattr(self.session, "active_target_id", None)) else None
            if existing:
                await self.session.navigate(existing, url)
            else:
                created = await self.session.new_page(url)
                self.target_id = str(created.get("target_id", ""))
        else:
            await self.ensure_target()
        return await self.ensure_target()

    async def wait_for_host(
        self,
        expected_host: str | None = None,
        *,
        timeout_ms: int = 15000,
        abort_hosts: dict[str, str] | None = None,
    ) -> str:
        """Wait until location is not ``about:blank`` (and host matches).

        ``abort_hosts`` maps a host to a risk signal: landing there is a
        terminal outcome for the action (e.g. ``passport.jd.com`` login wall),
        so it fails at once through the risk gate instead of waiting out the
        host timeout and reporting a misleading ``step_timeout``.
        """
        deadline = time.monotonic() + timeout_ms / 1000.0
        last_url = ""
        while True:
            last_url = str(await self._extract("location.href") or "")
            parts = urlsplit(last_url)
            host = parts.hostname or ""
            if parts.scheme in ("http", "https") and host:
                signal = (abort_hosts or {}).get(host)
                if signal:
                    raise self.risk_error(signal, f"landed on {host} wall")
                if expected_host is None or host == expected_host or host.endswith("." + expected_host):
                    return last_url
            if time.monotonic() >= deadline:
                raise SiteError(
                    "step_timeout",
                    f"page did not leave about:blank"
                    + (f" for host {expected_host!r}" if expected_host else "")
                    + f" within {timeout_ms}ms (last url={last_url!r})",
                    details={"url": last_url, "expected_host": expected_host},
                )
            await asyncio.sleep(self.poll_interval)

    async def page_snapshot_text(self) -> str:
        value = await self._extract(
            "location.href + '\\n' + document.title + '\\n' + "
            "(document.body ? document.body.innerText.slice(0, 2000) : '')"
        )
        return str(value or "")

    async def full_body_text(self) -> str:
        """Untruncated body text for post-submit occurrence counting."""
        value = await self._extract(
            "(document.body ? document.body.innerText : '')"
        )
        return str(value or "")

    async def assert_no_risk(self) -> None:
        signal = detect_risk_signal(await self.page_snapshot_text())
        if signal:
            raise self.risk_error(signal)

    async def wait_cloudflare_clear(self, *, timeout_ms: int = 30000) -> None:
        """Wait out a Cloudflare challenge; timeout becomes a risk block."""
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            title = str(await self._extract("document.title") or "")
            url = str(await self._extract("location.href") or "")
            body = str(
                await self._extract(
                    "(document.body ? document.body.innerText.slice(0, 500) : '')"
                )
                or ""
            )
            if not is_cloudflare_challenge(title, url, body):
                return
            if time.monotonic() >= deadline:
                raise self.risk_error(
                    "cloudflare_challenge",
                    "Cloudflare challenge did not clear within timeout",
                )
            await asyncio.sleep(self.poll_interval)

    async def warmup_then_navigate(
        self, home_url: str, target_url: str, *, dwell_seconds: float = 0.0
    ) -> str:
        """Open home, wait for its host, then navigate in-page to target."""
        await self.open_page(home_url)
        home_host = urlsplit(home_url).hostname
        await self.wait_for_host(home_host)
        await self.wait_cloudflare_clear()
        if dwell_seconds > 0:
            await asyncio.sleep(dwell_seconds)
        # In-page navigation (location.href), never a fresh deep-link page.
        await self._extract(f"location.href = {json.dumps(target_url)}")
        target_host = urlsplit(target_url).hostname
        landed = await self.wait_for_host(target_host)
        # Framework-level risk assertion at the warmup landing point, so
        # handlers cannot sail past a captcha/risk wall by forgetting the
        # manual assert_no_risk call (t0380 code review f0007).
        await self.assert_no_risk()
        return landed

    async def wait_for_expression(
        self, expression: str, *, timeout_ms: int = 15000
    ) -> Any:
        target = await self.ensure_target()
        return await self.session.wait_for(target, expression, timeout_ms)

    async def adopt_by_url_contains(self, needle: str) -> str | None:
        """Adopt the first live page whose URL contains ``needle``."""
        targets = await self.session.list_targets()
        for item in targets or []:
            if needle in str(item.get("url", "")):
                adopted = await self.session.adopt(str(item["target_id"]))
                self.target_id = str(adopted.get("target_id") or item["target_id"])
                return self.target_id
        return None

    async def adopt_by_url_matching(self, predicate: Any) -> str | None:
        """Adopt the unique live page whose URL satisfies ``predicate``.

        Returns None when zero or multiple pages match — callers must
        treat ambiguity as not-found rather than guessing (f0001).
        """
        targets = await self.session.list_targets()
        matches = [t for t in targets or [] if predicate(str(t.get("url", "")))]
        if len(matches) != 1:
            return None
        item = matches[0]
        adopted = await self.session.adopt(str(item["target_id"]))
        self.target_id = str(adopted.get("target_id") or item["target_id"])
        return self.target_id

    async def locate_unique_textbox(self, *, exclude_text: str | None = None) -> str:
        """Locate the single textbox node; raise when absent or ambiguous (f0008)."""
        nodes = await self.snapshot_nodes()
        boxes = [
            n
            for n in nodes
            if n.get("role") == "textbox"
            and not (exclude_text and exclude_text in str(n.get("name", "")))
        ]
        if len(boxes) != 1:
            raise SiteError(
                "target_not_found",
                f"expected exactly one textbox, found {len(boxes)}",
                details={"count": len(boxes)},
            )
        self._cached_nodes = nodes
        return str(boxes[0].get("ref", ""))

    async def wait_for_target_count(self, count: int, *, timeout_ms: int = 10000) -> dict:
        return await self.session.wait_for_target_count(count, timeout_ms)

    async def same_origin_fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        js = build_same_origin_fetch_js(url, method=method, body=body, headers=headers)
        raw = await self._extract(js)
        return parse_fetch_payload(raw)

    async def evaluate(self, expression: str) -> Any:
        return await self._extract(expression)

    async def evaluate_in_child_frames(self, expression: str) -> list[Any]:
        """Evaluate ``expression`` inside every child iframe of the page."""
        await self.ensure_target()
        assert self.target_id is not None
        return await self.session.extract_in_child_frames(self.target_id, expression)

    async def editors_cleared(self) -> bool:
        """True when every textarea/text-input/contenteditable is empty."""
        result = await self.evaluate(
            "Array.from(document.querySelectorAll('textarea,"
            "input:not([type=\"submit\"]):not([type=\"button\"]):not([type=\"hidden\"]),"
            "[contenteditable=\"true\"]'))"
            ".every(e => !(((e.value ?? e.innerText) || '')).trim())"
        )
        return bool(result)

    async def editor_node_cleared(self, editor_node: dict[str, Any] | None) -> bool:
        """True when the specific editor node (by id/placeholder anchor) is empty."""
        if not editor_node:
            return await self.editors_cleared()
        attrs = editor_node.get("attrs") or {}
        selector: str | None = None
        if attrs.get("id"):
            selector = "#" + re.sub(r"[^A-Za-z0-9_-]+", "-", str(attrs["id"]))
        elif attrs.get("placeholder"):
            selector = "[placeholder=" + json.dumps(str(attrs["placeholder"]), ensure_ascii=False) + "]"
        if not selector:
            return await self.editors_cleared()
        result = await self.evaluate(
            f"(() => {{ const e = document.querySelector({json.dumps(selector)});"
            " return e ? !(((e.value ?? e.innerText) || '')).trim() : true; })()"
        )
        # Selector miss means the editor unmounted after submit, which
        # is a cleared state for verification purposes (f0023).
        return bool(result)

    async def verify_text_submitted(
        self, text: str, pre_body: str, editor_node: dict[str, Any] | None = None
    ) -> bool:
        """Post-submit verification shared by comment/reply actions (f0016/f0020).

        Success requires BOTH: the text occurrence count grew versus
        the pre-submit body (a genuinely new comment node, not a
        pre-existing quote or the editor's own text), AND the target
        editor cleared.  Polled with a bounded wait because server
        rendering lags the click.
        """
        pre_count = pre_body.count(text) if text else 0
        deadline = time.monotonic() + 15.0
        polls = 0
        while True:
            # Full body text (not the 2000-char risk-scan window):
            # appended comments sit at the end of long pages (f0022).
            post_body = await self.full_body_text()
            if post_body.count(text) > pre_count and await self.editor_node_cleared(editor_node):
                return True
            polls += 1
            if polls >= 200 or time.monotonic() >= deadline:
                return False
            await asyncio.sleep(self.poll_interval)

    # -- snapshot/ref interaction (real CDP primitives only) -----------------

    async def snapshot_nodes(self) -> list[dict[str, Any]]:
        target = await self.ensure_target()
        result = await self.session.snapshot(target)
        if isinstance(result, dict):
            return list(result.get("nodes", []) or [])
        return []

    async def click_ref(self, ref: str) -> dict:
        target = await self.ensure_target()
        return await self.session.click(target, ref)

    async def input_ref(self, ref: str, text: str) -> dict:
        target = await self.ensure_target()
        return await self.session.input_text(target, ref, text)

    async def press_key(self, key: str, ref: str | None = None) -> dict:
        target = await self.ensure_target()
        return await self.session.press_key(target, key, ref)

    async def set_input_files(self, ref: str, files: list[str]) -> dict:
        target = await self.ensure_target()
        return await self.session.set_input_files(target, ref, list(files))

    async def set_file_input_by_selector(
        self, selector: str, files: list[str]
    ) -> dict:
        """Set files on a (possibly hidden) input matched by CSS selector."""
        target = await self.ensure_target()
        return await self.session.set_input_files_by_selector(
            target, selector, list(files)
        )

    async def upload_via_file_chooser(
        self,
        trigger: Callable[[], Awaitable[Any]],
        files: list[str],
        *,
        selector_fallback: str = 'input[type="file"]',
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        """Trigger a page upload button and feed sandbox file(s) via native CDP interception.

        Uses ``Page.setInterceptFileChooserDialog`` + ``Page.fileChooserOpened`` +
        ``DOM.setFileInputFiles(backendNodeId=...)`` so no native OS file dialog
        ever opens and zero page JS/DOM is mutated. Falls back to
        ``set_file_input_by_selector`` when running against minimal test fakes
        that do not implement file-chooser interception.
        """
        target = await self.ensure_target()
        file_list = list(files)
        if not file_list:
            return {"mode": "selectMultiple", "uploaded": [], "remaining": [], "via": "noop"}
        if not hasattr(self.session, "set_intercept_file_chooser"):
            await trigger()
            try:
                await self.wait_for_expression(
                    f"document.querySelectorAll({json.dumps(selector_fallback)}).length > 0",
                    timeout_ms=int(timeout * 1000),
                )
            except Exception:  # noqa: BLE001 - selector set below decides with clear error
                pass
            await self.set_file_input_by_selector(selector_fallback, file_list)
            return {
                "mode": "selectMultiple",
                "uploaded": file_list,
                "remaining": [],
                "via": "selector",
            }
        await self.session.set_intercept_file_chooser(target, True)
        try:
            await trigger()
            event = await self.session.wait_file_chooser(target, timeout=timeout)
            backend_id = event.get("backendNodeId")
            mode = str(event.get("mode") or "selectSingle")
            batch = (
                file_list
                if (mode == "selectMultiple" or len(file_list) == 1)
                else [file_list[0]]
            )
            if backend_id is not None:
                await self.session.set_input_files_by_backend_id(
                    target, int(backend_id), batch
                )
            else:
                await self.set_file_input_by_selector(selector_fallback, batch)
            return {
                "mode": mode,
                "uploaded": batch,
                "remaining": file_list[len(batch) :],
                "via": "file_chooser",
            }
        finally:
            try:
                await self.session.set_intercept_file_chooser(target, False)
            except Exception:  # noqa: BLE001 - best-effort restore
                pass

    def find_ref(
        self,
        *,
        testid: str | None = None,
        text: str | None = None,
        role: str | None = None,
        tag: str | None = None,
        attr_contains: tuple[str, str] | None = None,
        exclude_text: str | None = None,
    ) -> str | None:
        return find_ref_in(
            self._cached_nodes,
            testid=testid,
            text=text,
            role=role,
            tag=tag,
            attr_contains=attr_contains,
            exclude_text=exclude_text,
        )

    _cached_nodes: list[dict[str, Any]] = field(default_factory=list)

    async def locate_ref(self, **criteria: Any) -> str | None:
        self._cached_nodes = await self.snapshot_nodes()
        return self.find_ref(**criteria)

    async def locate_exact_name(self, name: str) -> str | None:
        self._cached_nodes = await self.snapshot_nodes()
        return find_ref_exact_name(self._cached_nodes, name)

    # -- /exchange file bridge ------------------------------------------------

    async def push_exchange_file(
        self, local_path: str, remote_name: str | None = None
    ) -> str:
        """Push a host file into the sandbox; returns its sandbox_path."""
        if self.control_client is None:
            raise SiteError(
                "connection_failed",
                "no control client wired for /exchange push",
                details={"profile_id": self.profile_id},
            )
        result = await self.control_client.push_artifact(
            self.profile_selector, Path(local_path), remote_name=remote_name
        )
        if isinstance(result, dict) and result.get("sandbox_path"):
            return str(result["sandbox_path"])
        name = remote_name or Path(local_path).name
        return f"/exchange/uploads/{name}"


_INTERACTIVE_ROLES = {"button", "link", "textbox", "searchbox"}
_INTERACTIVE_TAGS = {"button", "a", "input", "textarea"}


def find_ref_in(
    nodes: list[dict[str, Any]],
    *,
    testid: str | None = None,
    text: str | None = None,
    role: str | None = None,
    tag: str | None = None,
    attr_contains: tuple[str, str] | None = None,
    exclude_text: str | None = None,
) -> str | None:
    """Find a snapshot ref by testid / visible text / role / tag / attr.

    Text matching is two-pass (t0381 code review f0004): an exact name
    match always wins over an earlier substring hit (so a ``发布作品``
    link cannot shadow the ``发布`` button), and the substring fallback
    is restricted to interactive nodes unless the caller pinned a
    role/tag.  ``exclude_text`` drops nodes whose name contains it
    (e.g. the search box when locating a comment textbox).
    """
    def _matches(node: dict, *, exact_text: bool) -> bool:
        attrs = node.get("attrs") or {}
        if testid is not None and attrs.get("data-testid") != testid:
            return False
        if role is not None and node.get("role") != role:
            return False
        if tag is not None and str(node.get("tag", "")).lower() != tag.lower():
            return False
        name = str(node.get("name", ""))
        if exclude_text is not None and exclude_text in name:
            return False
        if text is not None:
            if exact_text:
                if name != text:
                    return False
            elif text not in name:
                return False
        if attr_contains is not None:
            attr_name, needle = attr_contains
            if needle not in str(attrs.get(attr_name, "")):
                return False
        return True

    texts_order = [True, False] if text is not None else [False]
    for exact in texts_order:
        for node in nodes or []:
            if not _matches(node, exact_text=exact):
                continue
            # Bare-text matching (exact or substring) without a pinned
            # role/tag only lands on interactive nodes (f0013): a static
            #「发布」label must never shadow the real button.
            if (
                text is not None
                and role is None
                and tag is None
                and node.get("role") not in _INTERACTIVE_ROLES
                and str(node.get("tag", "")).lower() not in _INTERACTIVE_TAGS
            ):
                continue
            ref = node.get("ref")
            if ref:
                return str(ref)
    return None


def node_identity(node: dict[str, Any]) -> tuple[Any, ...] | None:
    """Stable cross-snapshot identity for a snapshot node, if available.

    Snapshot refs are positional (renumbered every snapshot), so they
    must never be compared across snapshots.  ``backend_node_id`` (with
    frame) is stable while the node lives; ``signature`` is the fallback.
    """
    backend = node.get("backend_node_id")
    if backend is not None:
        return ("backend", str(node.get("frame_id", "")), backend)
    signature = node.get("signature")
    if signature:
        return ("signature", str(signature))
    return None


def find_ref_exact_name(nodes: list[dict[str, Any]], name: str) -> str | None:
    """Find a ref whose node name (or its first line) equals ``name`` exactly.

    Used for conversation-peer selection where a substring hit on a
    differently-named conversation would misdirect messages (f0013).
    """
    target = name.strip()
    for node in nodes or []:
        node_name = str(node.get("name", ""))
        first_line = node_name.splitlines()[0].strip() if node_name else ""
        if node_name.strip() == target or first_line == target:
            ref = node.get("ref")
            if ref:
                return str(ref)
    return None
