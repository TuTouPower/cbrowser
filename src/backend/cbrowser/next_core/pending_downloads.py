"""Pending browser-download staging and host-delivery state machine.

Completed files in ``/exchange/downloads`` are tracked as temporary pending
downloads instead of being copied into the persistent artifact catalog. An
authenticated management page claims one item, streams it through a same-origin
endpoint, and acknowledges after handing the bytes to the host browser. Only
then are the sandbox temporary file and pending record removed.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import stat
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Callable
from typing import Any

from .download_reconciler import is_download_dir_safe
from .download_sync import (
    check_settle_ready,
    is_safe_regular_file,
    is_temporary_download_filename,
    open_regular_nofollow,
    stat_sig,
)
from .serializers import format_error_response
from .storage_cow import atomic_write_bytes, utc_now_iso

DEFAULT_CLAIM_TTL_SECONDS = 600.0
_DOWNLOAD_ID_RE = re.compile(r"^dl_[0-9a-f]{12}$")


class PendingDownloadError(Exception):
    """Request-level pending-download failure rendered as canonical ErrorResponse."""

    def __init__(
        self,
        status_code: int,
        error: str,
        message: str,
        *,
        retryable: bool = False,
        details: Any = None,
        claim_released: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error = error
        self.message = message
        self.retryable = retryable
        self.details = details
        self.claim_released = claim_released

    def payload(self) -> dict[str, Any]:
        return format_error_response(
            self.error,
            self.message,
            retryable=self.retryable,
            details=self.details,
        )


@dataclass(frozen=True)
class PendingDownloadRecord:
    download_id: str
    profile_id: str
    source_name: str
    filename: str
    size_bytes: int
    created_at: str
    stat_sig: tuple[int, int, int, int, int]

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "download_id": self.download_id,
            "profile_id": self.profile_id,
            "source_name": self.source_name,
            "filename": self.filename,
            "size_bytes": self.size_bytes,
            "created_at": self.created_at,
            "stat_sig": list(self.stat_sig),
        }

    @classmethod
    def from_json_dict(cls, raw: Any) -> PendingDownloadRecord | None:
        if not isinstance(raw, dict):
            return None
        try:
            sig_raw = raw["stat_sig"]
            if not isinstance(sig_raw, list) or len(sig_raw) != 5:
                return None
            sig = tuple(int(v) for v in sig_raw)
            download_id = str(raw["download_id"])
            profile_id = str(raw["profile_id"])
            source_name = str(raw["source_name"])
            filename = str(raw["filename"])
            if not _DOWNLOAD_ID_RE.fullmatch(download_id) or not profile_id or not source_name or not filename:
                return None
            if "/" in source_name or "\\" in source_name or source_name in {".", ".."}:
                return None
            return cls(
                download_id=download_id,
                profile_id=profile_id,
                source_name=source_name,
                filename=filename,
                size_bytes=int(raw["size_bytes"]),
                created_at=str(raw["created_at"]),
                stat_sig=(sig[0], sig[1], sig[2], sig[3], sig[4]),
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass(frozen=True)
class PendingScanResult:
    pending_count: int
    active_count: int
    added_ids: tuple[str, ...] = ()
    removed_ids: tuple[str, ...] = ()
    claims_released: tuple[str, ...] = ()
    changed: bool = False


@dataclass
class _ActiveClaim:
    token: str
    expires_at: float


def pending_display_filename(name: str) -> str:
    """Preserve the browser-provided filename while removing control/path characters."""
    cleaned = "".join(
        ch if ord(ch) >= 32 and ord(ch) != 127 and ch not in {"/", "\\"} else "_"
        for ch in name
    ).strip(" .")
    return cleaned[:255] or "unnamed_download"


def _claim_expiry_iso(expires_at: float) -> str:
    return datetime.fromtimestamp(expires_at, tz=timezone.utc).isoformat()


def serialize_pending_download(record: PendingDownloadRecord, *, state: str) -> dict[str, Any]:
    return {
        "id": record.download_id,
        "download_id": record.download_id,
        "profile_id": record.profile_id,
        "name": record.filename,
        "filename": record.filename,
        "size": record.size_bytes,
        "size_bytes": record.size_bytes,
        "state": state,
        "created_at": record.created_at,
    }


class PendingDownloadManager:
    """Thread-safe pending download index with per-item claim leases."""

    def __init__(
        self,
        artifacts: Any,
        *,
        claim_ttl_seconds: float = DEFAULT_CLAIM_TTL_SECONDS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.artifacts = artifacts
        self.root: Path = artifacts.artifacts_root
        self._index_path = self.root / "pending_downloads.json"
        self.claim_ttl_seconds = float(claim_ttl_seconds)
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._records: dict[str, PendingDownloadRecord] = {}
        self._claims: dict[str, _ActiveClaim] = {}
        self._settling_candidates: dict[str, dict[str, tuple[tuple[int, int, int, int, int], float]]] = {}
        self._settling_deadlines: dict[str, float] = {}
        self._load()

    def _load(self) -> None:
        if not self._index_path.is_file():
            return
        try:
            raw = json.loads(self._index_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict) or raw.get("version") != 1:
            return
        items = raw.get("items")
        if not isinstance(items, list):
            return
        for item in items:
            record = PendingDownloadRecord.from_json_dict(item)
            if record is not None:
                self._records[record.download_id] = record

    def _save_unlocked(self) -> None:
        items = [
            record.to_json_dict()
            for record in sorted(self._records.values(), key=lambda r: (r.created_at, r.download_id))
        ]
        body = {"version": 1, "items": items}
        atomic_write_bytes(
            self._index_path,
            json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8"),
        )

    def _prune_expired_claims_unlocked(self, now: float) -> list[str]:
        expired = [download_id for download_id, claim in self._claims.items() if claim.expires_at <= now]
        for download_id in expired:
            self._claims.pop(download_id, None)
        return expired

    def _record_state_unlocked(self, download_id: str, now: float | None = None) -> str:
        claim = self._claims.get(download_id)
        if claim is None:
            return "pending"
        current = self._clock() if now is None else now
        return "claimed" if claim.expires_at > current else "pending"

    def _record_path(self, record: PendingDownloadRecord) -> Path | None:
        dl_dir = is_download_dir_safe(self.root, record.profile_id)
        if dl_dir is None:
            return None
        candidate = dl_dir / record.source_name
        if candidate.parent != dl_dir:
            return None
        return candidate

    def _remove_record_unlocked(self, download_id: str) -> PendingDownloadRecord | None:
        record = self._records.pop(download_id, None)
        self._claims.pop(download_id, None)
        return record

    def _drop_missing_records_unlocked(
        self,
        profile_id: str,
        seen_names: set[str],
        removed_ids: list[str],
    ) -> bool:
        records_changed = False
        for download_id, record in list(self._records.items()):
            if record.profile_id != profile_id:
                continue
            if record.source_name in seen_names:
                continue
            self._remove_record_unlocked(download_id)
            removed_ids.append(download_id)
            records_changed = True
        return records_changed

    def _quota_allows_unlocked(
        self,
        profile_id: str,
        size_bytes: int,
        *,
        replace_id: str | None = None,
    ) -> bool:
        quota = getattr(self.artifacts, "per_profile_quota_bytes", None)
        if quota is None:
            return True
        used = self.artifacts.profile_used_bytes(profile_id)
        used += sum(
            record.size_bytes
            for record in self._records.values()
            if record.profile_id == profile_id and record.download_id != replace_id
        )
        return used + size_bytes <= quota

    def _prune_settling_unlocked(
        self,
        profile_id: str,
        seen_names: set[str],
        next_deadline: float | None,
    ) -> None:
        settling_map = self._settling_candidates.get(profile_id)
        if settling_map is not None:
            for stale_name in [name for name in settling_map if name not in seen_names]:
                settling_map.pop(stale_name, None)
            if not settling_map:
                self._settling_candidates.pop(profile_id, None)
        if next_deadline is not None:
            self._settling_deadlines[profile_id] = next_deadline
        else:
            self._settling_deadlines.pop(profile_id, None)

    def _scan_entry_unlocked(
        self,
        *,
        profile_id: str,
        entry: os.DirEntry[str],
        st: os.stat_result,
        existing_by_source: dict[str, PendingDownloadRecord],
        settling_map: dict[str, tuple[tuple[int, int, int, int, int], float]],
        settle_seconds: float,
        mono_now: float,
        wall_now: float,
        added_ids: list[str],
        removed_ids: list[str],
        records_changed: list[bool],
    ) -> tuple[bool, float | None]:
        sig = stat_sig(st)
        existing = existing_by_source.get(entry.name)
        if existing is not None and existing.stat_sig == sig:
            return False, None

        if self.artifacts.is_historical_download_file(
            profile_id,
            entry.name,
            sig,
            st.st_size,
            source_path=Path(entry.path),
        ):
            if existing is not None:
                self._remove_record_unlocked(existing.download_id)
                removed_ids.append(existing.download_id)
                records_changed[0] = True
            return False, None

        pending_deadline = check_settle_ready(
            settling_map,
            entry.name,
            st,
            sig,
            settle_seconds=settle_seconds,
            mono_now=mono_now,
            wall_now=wall_now,
        )
        if pending_deadline is not None:
            return True, pending_deadline

        if not self._quota_allows_unlocked(
            profile_id,
            st.st_size,
            replace_id=existing.download_id if existing is not None else None,
        ):
            if existing is not None:
                self._remove_record_unlocked(existing.download_id)
                removed_ids.append(existing.download_id)
                records_changed[0] = True
            return False, None

        if existing is not None:
            self._remove_record_unlocked(existing.download_id)
            removed_ids.append(existing.download_id)
            records_changed[0] = True

        download_id = f"dl_{uuid.uuid4().hex[:12]}"
        record = PendingDownloadRecord(
            download_id=download_id,
            profile_id=profile_id,
            source_name=entry.name,
            filename=pending_display_filename(entry.name),
            size_bytes=st.st_size,
            created_at=utc_now_iso(),
            stat_sig=sig,
        )
        self._records[download_id] = record
        added_ids.append(download_id)
        records_changed[0] = True
        return False, None

    def _scan_entries_unlocked(
        self,
        *,
        profile_id: str,
        entries: list[os.DirEntry[str]],
        settle_seconds: float,
        mono_now: float,
        wall_now: float,
        added_ids: list[str],
        removed_ids: list[str],
        records_changed: list[bool],
    ) -> tuple[int, int, set[str], float | None]:
        temp_count = 0
        inflight_settling = 0
        seen_names: set[str] = set()
        next_deadline: float | None = None
        existing_by_source = {
            record.source_name: record
            for record in self._records.values()
            if record.profile_id == profile_id
        }
        settling_map = self._settling_candidates.setdefault(profile_id, {})
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                continue
            if is_temporary_download_filename(entry.name):
                temp_count += 1
                continue
            seen_names.add(entry.name)
            is_settling, deadline = self._scan_entry_unlocked(
                profile_id=profile_id,
                entry=entry,
                st=st,
                existing_by_source=existing_by_source,
                settling_map=settling_map,
                settle_seconds=settle_seconds,
                mono_now=mono_now,
                wall_now=wall_now,
                added_ids=added_ids,
                removed_ids=removed_ids,
                records_changed=records_changed,
            )
            inflight_settling += int(is_settling)
            if deadline is not None and (next_deadline is None or deadline < next_deadline):
                next_deadline = deadline
        return temp_count, inflight_settling, seen_names, next_deadline

    def scan_profile(
        self,
        profile_id: str,
        *,
        settle_seconds: float = 0.0,
    ) -> PendingScanResult:
        """Discover completed downloads and expire stale claims for one profile."""
        with self._lock:
            now = self._clock()
            claims_released = self._prune_expired_claims_unlocked(now)
            dl_dir = is_download_dir_safe(self.root, profile_id)
            if dl_dir is None:
                removed_ids: list[str] = []
                records_changed = self._drop_missing_records_unlocked(profile_id, set(), removed_ids)
                self._settling_candidates.pop(profile_id, None)
                self._settling_deadlines.pop(profile_id, None)
                if records_changed:
                    self._save_unlocked()
                return PendingScanResult(
                    pending_count=0,
                    active_count=0,
                    removed_ids=tuple(removed_ids),
                    claims_released=tuple(claims_released),
                    changed=bool(removed_ids or claims_released),
                )
            try:
                with os.scandir(dl_dir) as it:
                    entries = sorted(it, key=lambda e: e.name)
            except OSError:
                pending_count = sum(1 for r in self._records.values() if r.profile_id == profile_id)
                return PendingScanResult(
                    pending_count=pending_count,
                    active_count=pending_count,
                    claims_released=tuple(claims_released),
                    changed=bool(claims_released),
                )

            added_ids: list[str] = []
            removed_ids = []
            records_changed = [False]
            temp_count, inflight_settling, seen_names, next_deadline = self._scan_entries_unlocked(
                profile_id=profile_id,
                entries=entries,
                settle_seconds=settle_seconds,
                mono_now=time.monotonic(),
                wall_now=now,
                added_ids=added_ids,
                removed_ids=removed_ids,
                records_changed=records_changed,
            )
            if self._drop_missing_records_unlocked(profile_id, seen_names, removed_ids):
                records_changed[0] = True
            self._prune_settling_unlocked(profile_id, seen_names, next_deadline)
            if records_changed[0]:
                self._save_unlocked()
            pending_count = sum(1 for r in self._records.values() if r.profile_id == profile_id)
            return PendingScanResult(
                pending_count=pending_count,
                active_count=temp_count + inflight_settling + pending_count,
                added_ids=tuple(added_ids),
                removed_ids=tuple(removed_ids),
                claims_released=tuple(claims_released),
                changed=bool(records_changed[0] or claims_released),
            )

    def next_settling_deadline(self) -> tuple[list[str], float | None]:
        with self._lock:
            if not self._settling_deadlines:
                return [], None
            return list(self._settling_deadlines.keys()), min(self._settling_deadlines.values())

    def pending_count(self, profile_id: str) -> int:
        with self._lock:
            return sum(1 for r in self._records.values() if r.profile_id == profile_id)

    def list_pending(self, *, profile_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            now = self._clock()
            records = [
                record
                for record in self._records.values()
                if profile_id is None or record.profile_id == profile_id
            ]
            records.sort(key=lambda r: (r.created_at, r.download_id))
            return [
                serialize_pending_download(
                    record,
                    state=self._record_state_unlocked(record.download_id, now),
                )
                for record in records
            ]

    def item_status(self, download_id: str) -> tuple[str, str] | None:
        with self._lock:
            record = self._records.get(download_id)
            if record is None:
                return None
            return record.profile_id, self._record_state_unlocked(download_id)

    def _require_record_unlocked(self, download_id: str) -> PendingDownloadRecord:
        if not _DOWNLOAD_ID_RE.fullmatch(download_id):
            raise PendingDownloadError(404, "download_not_found", "未找到待投递下载")
        record = self._records.get(download_id)
        if record is None:
            raise PendingDownloadError(404, "download_not_found", "未找到待投递下载")
        return record

    def _require_claim_unlocked(self, download_id: str, token: str, now: float) -> _ActiveClaim:
        claim = self._claims.get(download_id)
        if claim is None or claim.expires_at <= now:
            released = claim is not None
            if claim is not None:
                self._claims.pop(download_id, None)
            raise PendingDownloadError(
                409,
                "claim_expired",
                "下载领取已过期，请重新领取",
                retryable=True,
                claim_released=released,
            )
        if not token or not hmac.compare_digest(claim.token, token):
            raise PendingDownloadError(409, "claim_invalid", "下载领取凭据无效", retryable=False)
        return claim

    def _require_safe_source_unlocked(self, record: PendingDownloadRecord) -> Path:
        path = self._record_path(record)
        if path is None or not is_safe_regular_file(path, record.stat_sig):
            raise PendingDownloadError(409, "download_unavailable", "待投递文件不可用", retryable=True)
        return path

    def claim(self, download_id: str) -> tuple[PendingDownloadRecord, str, str]:
        with self._lock:
            now = self._clock()
            self._prune_expired_claims_unlocked(now)
            record = self._require_record_unlocked(download_id)
            existing = self._claims.get(download_id)
            if existing is not None and existing.expires_at > now:
                raise PendingDownloadError(
                    409,
                    "download_already_claimed",
                    "该下载已被其他页面领取",
                    retryable=True,
                )
            self._require_safe_source_unlocked(record)
            token = secrets.token_urlsafe(24)
            expires_at = now + self.claim_ttl_seconds
            self._claims[download_id] = _ActiveClaim(token=token, expires_at=expires_at)
            return record, token, _claim_expiry_iso(expires_at)

    def release(self, download_id: str, token: str) -> PendingDownloadRecord:
        with self._lock:
            now = self._clock()
            record = self._require_record_unlocked(download_id)
            self._require_claim_unlocked(download_id, token, now)
            self._claims.pop(download_id, None)
            return record

    def renew(self, download_id: str, token: str) -> tuple[PendingDownloadRecord, str]:
        with self._lock:
            now = self._clock()
            record = self._require_record_unlocked(download_id)
            claim = self._require_claim_unlocked(download_id, token, now)
            claim.expires_at = now + self.claim_ttl_seconds
            return record, _claim_expiry_iso(claim.expires_at)

    def release_after_failure(self, download_id: str, token: str) -> PendingDownloadRecord | None:
        with self._lock:
            claim = self._claims.get(download_id)
            if claim is None or not token or not hmac.compare_digest(claim.token, token):
                return None
            self._claims.pop(download_id, None)
            return self._records.get(download_id)

    def ack(self, download_id: str, token: str) -> tuple[PendingDownloadRecord, int]:
        with self._lock:
            now = self._clock()
            record = self._require_record_unlocked(download_id)
            self._require_claim_unlocked(download_id, token, now)
            path = self._record_path(record)
            if path is None or not is_safe_regular_file(path, record.stat_sig):
                self._claims.pop(download_id, None)
                raise PendingDownloadError(
                    409,
                    "download_unavailable",
                    "待投递文件不可用",
                    retryable=True,
                    claim_released=True,
                )
            try:
                path.unlink()
            except OSError as exc:
                raise PendingDownloadError(
                    409,
                    "download_delete_failed",
                    "删除待投递临时文件失败",
                    retryable=True,
                ) from exc
            self._remove_record_unlocked(download_id)
            self._save_unlocked()
            remaining = sum(1 for r in self._records.values() if r.profile_id == record.profile_id)
            return record, remaining

    def open_content(self, download_id: str, token: str) -> tuple[PendingDownloadRecord, int]:
        with self._lock:
            now = self._clock()
            record = self._require_record_unlocked(download_id)
            self._require_claim_unlocked(download_id, token, now)
            path = self._record_path(record)
            if path is None:
                self._claims.pop(download_id, None)
                raise PendingDownloadError(
                    409,
                    "download_unavailable",
                    "待投递文件不可用",
                    retryable=True,
                    claim_released=True,
                )
            try:
                fd, _ = open_regular_nofollow(path, record.stat_sig)
            except OSError as exc:
                self._claims.pop(download_id, None)
                raise PendingDownloadError(
                    409,
                    "download_unavailable",
                    "待投递文件不可用",
                    retryable=True,
                    claim_released=True,
                ) from exc
            return record, fd

    def _purge_download_dir_unlocked(self, profile_id: str, dl_dir: Path) -> None:
        try:
            with os.scandir(dl_dir) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            return
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                st = entry.stat(follow_symlinks=False)
                if not stat.S_ISREG(st.st_mode):
                    continue
                if self.artifacts.is_historical_download_file(
                    profile_id,
                    entry.name,
                    stat_sig(st),
                    st.st_size,
                    source_path=Path(entry.path),
                ):
                    continue
                Path(entry.path).unlink(missing_ok=True)
            except OSError:
                continue

    def purge_profile(self, profile_id: str) -> PendingScanResult:
        with self._lock:
            removed_ids: list[str] = []
            for download_id, record in list(self._records.items()):
                if record.profile_id != profile_id:
                    continue
                self._remove_record_unlocked(download_id)
                removed_ids.append(download_id)
            dl_dir = is_download_dir_safe(self.root, profile_id)
            if dl_dir is not None:
                self._purge_download_dir_unlocked(profile_id, dl_dir)
            self._settling_candidates.pop(profile_id, None)
            self._settling_deadlines.pop(profile_id, None)
            if removed_ids:
                self._save_unlocked()
            return PendingScanResult(
                pending_count=0,
                active_count=0,
                removed_ids=tuple(removed_ids),
                changed=bool(removed_ids),
            )

    def purge_unknown_profiles(self, valid_profile_ids: set[str]) -> list[tuple[str, PendingScanResult]]:
        stale_pids: set[str] = set()
        with self._lock:
            stale_pids.update(
                r.profile_id for r in self._records.values() if r.profile_id not in valid_profile_ids
            )
            try:
                with os.scandir(self.root) as it:
                    for entry in it:
                        if entry.name in valid_profile_ids:
                            continue
                        try:
                            if entry.is_dir(follow_symlinks=False) and not entry.is_symlink():
                                stale_pids.add(entry.name)
                        except OSError:
                            continue
            except OSError:
                pass
        results: list[tuple[str, PendingScanResult]] = []
        for pid in sorted(stale_pids):
            results.append((pid, self.purge_profile(pid)))
        return results
