"""Incremental download verification primitives, filename guards, and persisted sync state."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .storage_cow import atomic_write_bytes

DOWNLOAD_CHUNK_BYTES = 262_144
DEFAULT_DOWNLOAD_SETTLE_SEC = 0.2

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff ]+")
_TEMP_DOWNLOAD_SUFFIXES = (".crdownload", ".part", ".partial", ".download", ".tmp")
_CDP_GUID_NAME_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def is_temporary_download_filename(name: str) -> bool:
    """Return True for in-flight Chromium/GTK temporary download files or internal CDP GUIDs."""
    lowered = name.lower()
    if name.startswith(".") or lowered.endswith(_TEMP_DOWNLOAD_SUFFIXES):
        return True
    return bool(_CDP_GUID_NAME_RE.fullmatch(name))


def sanitize_filename(name: str) -> str:
    """Sanitize a download/upload filename while preserving readable basename characters."""
    base = Path(name).name.strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip(" .")
    if not cleaned or cleaned in {".", ".."}:
        return "unnamed_artifact"
    return cleaned[:180]


def stat_sig(st: os.stat_result) -> tuple[int, int, int, int, int]:
    """Return a compact file identity signature `(size, mtime_ns, ctime_ns, dev, ino)`."""
    return (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_dev, st.st_ino)


def is_safe_regular_dir(path: Path) -> bool:
    """Return True iff `path` exists as a real directory and is not a symlink."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return not stat.S_ISLNK(st.st_mode) and stat.S_ISDIR(st.st_mode)


def is_safe_regular_file(path: Path, expected_sig: tuple[int, int, int, int, int] | None = None) -> bool:
    """Return True iff `path` is a real regular file matching `expected_sig` when provided."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return False
    return expected_sig is None or stat_sig(st) == expected_sig


def open_regular_nofollow(
    path: Path,
    expected_sig: tuple[int, int, int, int, int] | None = None,
) -> tuple[int, os.stat_result]:
    """Open `path` with `O_NOFOLLOW` and verify it is a regular file matching `expected_sig`."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        fd_stat = os.fstat(fd)
        if not stat.S_ISREG(fd_stat.st_mode):
            raise OSError("not a regular file")
        if expected_sig is not None and stat_sig(fd_stat) != expected_sig:
            raise OSError("file changed before read")
        return fd, fd_stat
    except BaseException:
        os.close(fd)
        raise


def _write_all(fd_out: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd_out, view)
        if written <= 0:
            raise OSError("short write staging download")
        view = view[written:]


def _copy_and_digest_stream(fd_in: int, fd_out: int) -> tuple[str, int]:
    total = 0
    hasher = hashlib.sha256()
    while True:
        chunk = os.read(fd_in, DOWNLOAD_CHUNK_BYTES)
        if not chunk:
            break
        hasher.update(chunk)
        if fd_out >= 0:
            _write_all(fd_out, chunk)
        total += len(chunk)
    if fd_out >= 0:
        os.fsync(fd_out)
    return hasher.hexdigest(), total


def stream_verify_and_copy(
    entry_path: Path,
    expected_sig: tuple[int, int, int, int, int],
    *,
    stage_dir: Path | None = None,
    safe_name: str = "",
) -> tuple[str, Path | None, int] | None:
    """Stream-read `entry_path` once, computing SHA-256 and optionally writing a staging copy.

    Returns `(sha256_hex, staging_path_or_None, total_bytes)`, or `None` if the file
    disappeared, turned into a symlink, failed I/O, or changed during the read.
    """
    tmp_path: Path | None = None
    fd_out = -1
    try:
        fd_in, _ = open_regular_nofollow(entry_path, expected_sig)
    except OSError:
        return None

    try:
        if stage_dir is not None:
            stage_dir.mkdir(parents=True, exist_ok=True)
            tmp_path = stage_dir / f".stage_{uuid.uuid4().hex[:12]}_{safe_name}"
            fd_out = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        digest, total = _copy_and_digest_stream(fd_in, fd_out)
        fd_after = os.fstat(fd_in)
    except OSError:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        return None
    finally:
        os.close(fd_in)
        if fd_out >= 0:
            os.close(fd_out)

    if (
        not is_safe_regular_file(entry_path, expected_sig)
        or stat_sig(fd_after) != expected_sig
        or total != expected_sig[0]
    ):
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        return None
    return digest, tmp_path, total


@dataclass(frozen=True)
class DownloadFileState:
    """Persisted metadata fingerprint for one file observed in `/exchange/downloads`."""

    size: int
    mtime_ns: int
    ctime_ns: int
    dev: int
    ino: int
    sha256: str
    safe_name: str
    status: str = "synced"  # "synced" | "quota_deferred"

    @property
    def stat_sig(self) -> tuple[int, int, int, int, int]:
        return (self.size, self.mtime_ns, self.ctime_ns, self.dev, self.ino)

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "ctime_ns": self.ctime_ns,
            "dev": self.dev,
            "ino": self.ino,
            "sha256": self.sha256,
            "safe_name": self.safe_name,
            "status": self.status,
        }

    @classmethod
    def from_json_dict(cls, raw: dict[str, Any]) -> DownloadFileState | None:
        try:
            status = str(raw.get("status") or "synced")
            if status not in {"synced", "quota_deferred"}:
                return None
            return cls(
                size=int(raw["size"]),
                mtime_ns=int(raw["mtime_ns"]),
                ctime_ns=int(raw["ctime_ns"]),
                dev=int(raw["dev"]),
                ino=int(raw["ino"]),
                sha256=str(raw["sha256"]),
                safe_name=str(raw["safe_name"]),
                status=status,
            )
        except (KeyError, TypeError, ValueError):
            return None


def _parse_profile_sync_entries(entries_raw: Any) -> dict[str, DownloadFileState]:
    if not isinstance(entries_raw, dict):
        return {}
    parsed_entries: dict[str, DownloadFileState] = {}
    for fname, state_raw in entries_raw.items():
        if not isinstance(fname, str) or not isinstance(state_raw, dict):
            continue
        parsed = DownloadFileState.from_json_dict(state_raw)
        if parsed is not None and parsed.status == "synced":
            parsed_entries[fname] = parsed
    return parsed_entries


def load_download_sync_state(path: Path) -> dict[str, dict[str, DownloadFileState]]:
    """Load persisted `download_sync_state.json`, tolerating missing or corrupt payloads."""
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict) or raw.get("version") != 1:
        return {}
    profiles_raw = raw.get("profiles")
    if not isinstance(profiles_raw, dict):
        return {}
    out: dict[str, dict[str, DownloadFileState]] = {}
    for pid, entries_raw in profiles_raw.items():
        if not isinstance(pid, str):
            continue
        parsed = _parse_profile_sync_entries(entries_raw)
        if parsed:
            out[pid] = parsed
    return out


def save_download_sync_state(path: Path, sync_state: dict[str, dict[str, DownloadFileState]]) -> None:
    """Atomically persist all `synced` source-file fingerprints across restarts."""
    persisted_profiles: dict[str, dict[str, Any]] = {}
    for pid, entries in sync_state.items():
        synced = {fname: st.to_json_dict() for fname, st in entries.items() if st.status == "synced"}
        if synced:
            persisted_profiles[pid] = synced
    body = {"version": 1, "profiles": persisted_profiles}
    atomic_write_bytes(path, json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def check_settle_ready(
    settling_map: dict[str, tuple[tuple[int, int, int, int, int], float]],
    entry_name: str,
    st: os.stat_result,
    sig: tuple[int, int, int, int, int],
    *,
    settle_seconds: float,
    mono_now: float,
    wall_now: float,
) -> float | None:
    """Return `None` when `entry_name` is write-quiescent, or a monotonic retry deadline."""
    if settle_seconds <= 0.0:
        return None
    prev_settle = settling_map.get(entry_name)
    latest_fs_ns = max(st.st_mtime_ns, st.st_ctime_ns)
    fs_age = max(0.0, wall_now - (latest_fs_ns / 1_000_000_000.0))
    if prev_settle is None or prev_settle[0] != sig:
        if prev_settle is None and fs_age >= max(0.5, settle_seconds):
            return None
        settling_map[entry_name] = (sig, mono_now)
        return mono_now + settle_seconds
    first_seen = prev_settle[1]
    if (mono_now - first_seen) < settle_seconds:
        return first_seen + settle_seconds
    settling_map.pop(entry_name, None)
    return None
