"""Crash-safe persistent administrator session store for single-core cbrowser.

Persists only one-way SHA-256 digests (never raw session handles), paired CSRF
tokens, creation timestamps, and expiration timestamps in an owner-only (0o600)
atomic file completely isolated from state checkpoints, WAL, SSE, and Restore Points.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import time

from .storage_cow import atomic_write_bytes

DEFAULT_SESSION_TTL_SECONDS = 30 * 24 * 60 * 60  # 2,592,000 seconds (30 days)
SESSION_TTL_ENV_VAR = "CBROWSER_SESSION_TTL_SECONDS"


def _parse_positive_int(raw: object, *, source: str) -> int:
    if isinstance(raw, bool):
        raise ValueError(f"{source} must be a positive integer, got bool {raw!r}")
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            raise ValueError(f"{source} cannot be empty")
        digits = stripped[1:] if stripped[0] in {"+", "-"} else stripped
        if not digits.isdigit():
            raise ValueError(f"{source} must be an integer, got {raw!r}")
        val = int(stripped, 10)
    else:
        raise ValueError(f"{source} must be an integer, got {type(raw).__name__}")
    if val <= 0:
        raise ValueError(f"{source} must be > 0, got {val}")
    return val


def resolve_session_ttl_seconds(
    explicit: int | str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> int:
    """Resolve and strictly validate administrator session TTL in seconds."""
    if explicit is not None:
        return _parse_positive_int(explicit, source="session_ttl_seconds")
    environ = os.environ if env is None else env
    raw_env = environ.get(SESSION_TTL_ENV_VAR)
    if raw_env is not None:
        return _parse_positive_int(raw_env, source=SESSION_TTL_ENV_VAR)
    return DEFAULT_SESSION_TTL_SECONDS


def _urlsafe_random_32() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")


def _sha256_hex(raw_value: str) -> str:
    return hashlib.sha256(raw_value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AdminSessionRecord:
    digest_sha256: str
    csrf_token: str
    created_at: float
    expires_at: float


class AdminSessionStore:
    """Owner-only (0o600) atomic persistence for administrator login sessions."""

    def __init__(
        self,
        path: Path,
        *,
        ttl_seconds: int | str | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.path = path
        self.ttl_seconds = resolve_session_ttl_seconds(ttl_seconds)
        self._clock: Callable[[], float] = clock or time.time
        self._records: dict[str, AdminSessionRecord] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        raw_doc = json.loads(self.path.read_text(encoding="utf-8"))
        now = float(self._clock())
        pruned = False
        loaded: dict[str, AdminSessionRecord] = {}
        for item in raw_doc.get("sessions", ()):
            rec = AdminSessionRecord(
                digest_sha256=str(item["digest_sha256"]),
                csrf_token=str(item["csrf_token"]),
                created_at=float(item["created_at"]),
                expires_at=float(item["expires_at"]),
            )
            if rec.expires_at <= now:
                pruned = True
                continue
            loaded[rec.digest_sha256] = rec
        self._records = loaded
        current_mode = self.path.stat().st_mode & 0o777
        if pruned or current_mode != 0o600:
            self._persist()

    def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        ordered = sorted(self._records.values(), key=lambda r: (r.created_at, r.digest_sha256))
        payload = json.dumps(
            {
                "version": 1,
                "sessions": [asdict(r) for r in ordered],
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        atomic_write_bytes(self.path, payload, mode=0o600)

    def _prune_expired(self, now: float) -> bool:
        expired_keys = [k for k, rec in self._records.items() if rec.expires_at <= now]
        if not expired_keys:
            return False
        for k in expired_keys:
            self._records.pop(k, None)
        return True

    def create_session(self) -> tuple[str, AdminSessionRecord]:
        now = float(self._clock())
        self._prune_expired(now)
        raw_handle = _urlsafe_random_32()
        guard = _urlsafe_random_32()
        digest = _sha256_hex(raw_handle)
        record = AdminSessionRecord(
            digest_sha256=digest,
            csrf_token=guard,
            created_at=now,
            expires_at=now + float(self.ttl_seconds),
        )
        self._records[digest] = record
        self._persist()
        return raw_handle, record

    def verify_session(self, raw_handle: str | None) -> AdminSessionRecord | None:
        now = float(self._clock())
        if self._prune_expired(now):
            self._persist()
        if not raw_handle:
            return None
        digest = _sha256_hex(raw_handle)
        rec = self._records.get(digest)
        if rec is None or not hmac.compare_digest(rec.digest_sha256, digest):
            return None
        return rec

    def revoke_session(self, raw_handle: str | None) -> bool:
        now = float(self._clock())
        pruned = self._prune_expired(now)
        removed = False
        if raw_handle:
            digest = _sha256_hex(raw_handle)
            removed = self._records.pop(digest, None) is not None
        if removed or pruned:
            self._persist()
        return removed
