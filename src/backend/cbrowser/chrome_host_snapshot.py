"""Strict read-only macOS Chrome profile discovery, consistent temp snapshots, and cleanup."""

from __future__ import annotations

import atexit
import errno
import fcntl
import json
import os
import shutil
import signal
import sqlite3
import struct
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .next_core.chrome_import_bundle import (
    REASON_DB_LOCKED,
    REASON_INVALID_SOURCE,
    REASON_SNAPSHOT_INCONSISTENT,
    ChromeImportError,
)

DEFAULT_MACOS_CHROME_USER_DATA_DIR = Path("~/Library/Application Support/Google/Chrome")
_SQLITE_SIDECARS = ("-wal", "-shm", "-journal")
_LEVELDB_SKIP_NAMES = frozenset({"LOCK"})


class ChromeSnapshotError(ChromeImportError):
    """Snapshot, discovery, lock, or consistency error (never touches source)."""

    reason = REASON_INVALID_SOURCE


@dataclass(frozen=True)
class ChromeProfileInfo:
    profile_identifier: str
    display_name: str
    profile_dir: Path
    chrome_version: str = ""
    last_used: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_identifier": self.profile_identifier,
            "display_name": self.display_name,
            "profile_dir": str(self.profile_dir),
            "chrome_version": self.chrome_version,
            "last_used": self.last_used,
        }


def default_chrome_user_data_dir() -> Path:
    return DEFAULT_MACOS_CHROME_USER_DATA_DIR.expanduser()


def _read_bytes_ro(path: Path) -> bytes:
    with path.open("rb") as fp:
        return fp.read()


def _read_local_state_ro(user_data_dir: Path) -> dict[str, Any]:
    path = user_data_dir / "Local State"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(_read_bytes_ro(path).decode("utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _detect_chrome_version(user_data_dir: Path, local_state: dict[str, Any]) -> str:
    last_version_file = user_data_dir / "Last Version"
    if last_version_file.is_file():
        try:
            ver = _read_bytes_ro(last_version_file).decode("utf-8").strip()
            if ver:
                return ver
        except (OSError, UnicodeDecodeError):
            pass
    for key in ("last_active_version", "browser"):
        val = local_state.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, dict):
            sub = str(val.get("last_version") or "").strip()
            if sub:
                return sub
    return ""


def _collect_profile_candidates(root: Path, info_cache: dict[str, Any]) -> list[str]:
    seen: set[str] = set()
    candidates: list[str] = []
    for key in info_cache:
        if (root / key).is_dir() and key not in seen:
            seen.add(key)
            candidates.append(key)
    try:
        children = sorted(root.iterdir())
    except OSError as exc:
        raise ChromeSnapshotError(
            f"Cannot read Chrome user data directory {root}: {exc}",
            reason=REASON_INVALID_SOURCE,
        ) from exc
    for child in children:
        is_prof = child.name == "Default" or child.name.startswith("Profile ")
        if child.is_dir() and is_prof and child.name not in seen:
            seen.add(child.name)
            candidates.append(child.name)
    return candidates


def discover_chrome_profiles(user_data_dir: Path | None = None) -> list[ChromeProfileInfo]:
    """List local Chrome profiles strictly read-only without modifying source directories."""
    root = (user_data_dir or default_chrome_user_data_dir()).expanduser()
    if not root.is_dir():
        raise ChromeSnapshotError(
            f"Chrome user data directory not found: {root}",
            reason=REASON_INVALID_SOURCE,
        )
    local_state = _read_local_state_ro(root)
    chrome_version = _detect_chrome_version(root, local_state)
    profile_section = local_state.get("profile") if isinstance(local_state.get("profile"), dict) else {}
    raw_cache = profile_section.get("info_cache")
    info_cache = raw_cache if isinstance(raw_cache, dict) else {}
    last_used_id = str(profile_section.get("last_used") or "").strip()

    candidates = _collect_profile_candidates(root, info_cache)
    if not candidates:
        raise ChromeSnapshotError(
            f"No Chrome profiles found under {root}",
            reason=REASON_INVALID_SOURCE,
        )

    profiles: list[ChromeProfileInfo] = []
    for ident in candidates:
        meta = info_cache.get(ident) if isinstance(info_cache.get(ident), dict) else {}
        display_name = str(meta.get("name") or ident).strip() or ident
        profiles.append(
            ChromeProfileInfo(
                profile_identifier=ident,
                display_name=display_name,
                profile_dir=root / ident,
                chrome_version=chrome_version,
                last_used=(ident == last_used_id),
            )
        )
    return profiles


def resolve_chrome_profile(
    user_data_dir: Path | None,
    selector: str | None = None,
) -> ChromeProfileInfo:
    """Resolve one Chrome profile by identifier (e.g. Default) or unique display name."""
    profiles = discover_chrome_profiles(user_data_dir)
    if not selector:
        for prof in profiles:
            if prof.last_used:
                return prof
        return profiles[0]
    token = selector.strip()
    for prof in profiles:
        if prof.profile_identifier == token:
            return prof
    by_name = [prof for prof in profiles if prof.display_name == token]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        raise ChromeSnapshotError(
            f"Ambiguous Chrome profile display name: {token!r}; pass exact profile_identifier",
            reason=REASON_INVALID_SOURCE,
        )
    raise ChromeSnapshotError(
        f"Chrome profile not found: {token!r}",
        reason=REASON_INVALID_SOURCE,
    )


class SecureSnapshotWorkspace:
    """Isolated 0700 temp directory with 0600 files, auto-cleaned on exit or signal."""

    def __init__(self, *, parent: Path | None = None) -> None:
        base = str(parent) if parent is not None else None
        if parent is not None:
            parent.mkdir(parents=True, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(prefix="cbrowser_chrome_export_", dir=base))
        os.chmod(self.root, 0o700)
        self._closed = False
        self._prev_sigint: Any = None
        self._prev_sigterm: Any = None
        self._signals_installed = False

    def cleanup(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            atexit.unregister(self.cleanup)
        except Exception:
            pass
        try:
            shutil.rmtree(self.root, ignore_errors=True)
        finally:
            self._restore_signals()

    def _on_signal(self, signum: int, _frame: Any) -> None:
        self.cleanup()
        if signum == signal.SIGINT:
            raise KeyboardInterrupt()
        raise SystemExit(128 + signum)

    def _restore_signals(self) -> None:
        if not self._signals_installed:
            return
        self._signals_installed = False
        try:
            signal.signal(signal.SIGINT, self._prev_sigint)
            signal.signal(signal.SIGTERM, self._prev_sigterm)
        except ValueError:
            pass

    def __enter__(self) -> "SecureSnapshotWorkspace":
        atexit.register(self.cleanup)
        try:
            self._prev_sigint = signal.getsignal(signal.SIGINT)
            self._prev_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGINT, self._on_signal)
            signal.signal(signal.SIGTERM, self._on_signal)
            self._signals_installed = True
        except ValueError:
            self._signals_installed = False
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.cleanup()

    def subdir(self, name: str) -> Path:
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, 0o700)
        return path

    def open_private_file(self, path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.chmod(path, 0o600)
        return fd


def _stat_signature(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return (int(st.st_mtime_ns), int(st.st_size))


def _fcntl_flock_struct() -> bytes:
    # Darwin struct flock vs Linux struct flock: on 64-bit Darwin:
    # (off_t l_start(8), off_t l_len(8), pid_t l_pid(4), short l_type(2), short l_whence(2)) = 24B.
    # On 64-bit Linux: (short l_type(2), short l_whence(2), pad(4), off_t l_start(8), off_t l_len(8), pid_t l_pid(4), pad(4)) = 32B.
    if sys.platform == "darwin":
        return struct.pack("qqihh", 0, 0, 0, fcntl.F_WRLCK, os.SEEK_SET)
    return struct.pack("hhqqi", fcntl.F_WRLCK, os.SEEK_SET, 0, 0, 0)


def _unpack_fcntl_flock_type(buf: bytes) -> int:
    if sys.platform == "darwin":
        return int(struct.unpack("qqihh", buf)[3])
    return int(struct.unpack("hhqqi", buf)[0])


def _has_active_write_lock(path: Path) -> bool:
    """Strictly read-only probe for flock(LOCK_EX) or POSIX fcntl F_WRLCK contention."""
    fd = os.open(str(path), os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
        except BlockingIOError:
            return True
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                return True
        try:
            res = fcntl.fcntl(fd, fcntl.F_GETLK, _fcntl_flock_struct())
            if _unpack_fcntl_flock_type(res) != fcntl.F_UNLCK:
                return True
        except (OSError, struct.error):
            pass
        return False
    finally:
        os.close(fd)


def _copy_file_0600(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(dst.parent, 0o700)
    with src.open("rb") as rfp:
        fd = os.open(str(dst), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            while chunk := rfp.read(1024 * 1024):
                os.write(fd, chunk)
        finally:
            os.close(fd)
    os.chmod(dst, 0o600)


def _sqlite_sidecar_paths(db_path: Path) -> list[Path]:
    return [db_path, *[Path(f"{db_path}{suffix}") for suffix in _SQLITE_SIDECARS]]


def _copy_sqlite_bundle_once(src_db: Path, dst_db: Path) -> bool:
    watched = _sqlite_sidecar_paths(src_db)
    pre = [_stat_signature(p) for p in watched]
    for s_path in watched:
        dst_part = dst_db if s_path == src_db else Path(f"{dst_db}{s_path.name[len(src_db.name):]}")
        if s_path.is_file():
            try:
                _copy_file_0600(s_path, dst_part)
            except OSError as exc:
                raise ChromeSnapshotError(
                    f"Failed reading Chrome database {s_path.name}: please close Chrome and retry",
                    reason=REASON_DB_LOCKED,
                ) from exc
        elif dst_part.exists():
            dst_part.unlink()
    post = [_stat_signature(p) for p in watched]
    return pre == post


def _verify_sqlite_integrity(dst_db: Path, src_name: str) -> None:
    try:
        conn = sqlite3.connect(str(dst_db))
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise ChromeSnapshotError(
            f"Chrome database {src_name} snapshot is inconsistent; please close Chrome and retry",
            reason=REASON_SNAPSHOT_INCONSISTENT,
        ) from exc
    if not row or str(row[0]).lower() != "ok":
        raise ChromeSnapshotError(
            f"Chrome database {src_name} integrity check failed; please close Chrome and retry",
            reason=REASON_SNAPSHOT_INCONSISTENT,
        )


def snapshot_sqlite_with_sidecars(
    src_db: Path,
    dst_db: Path,
    *,
    retries: int = 3,
    retry_delay_sec: float = 0.05,
) -> bool:
    """Copy a SQLite DB + -wal/-shm/-journal sidecars read-only and verify integrity.

    Returns False when ``src_db`` does not exist; raises ChromeSnapshotError with
    ``db_locked`` or ``snapshot_inconsistent`` on contention or torn snapshots.
    """
    if not src_db.is_file():
        return False

    for attempt in range(retries):
        if _has_active_write_lock(src_db):
            if attempt + 1 < retries:
                time.sleep(retry_delay_sec)
                continue
            raise ChromeSnapshotError(
                f"Chrome database {src_db.name} is locked; please close Chrome and retry",
                reason=REASON_DB_LOCKED,
            )
        if _copy_sqlite_bundle_once(src_db, dst_db):
            break
        if attempt + 1 >= retries:
            raise ChromeSnapshotError(
                f"Chrome database {src_db.name} changed during snapshot; please close Chrome and retry",
                reason=REASON_SNAPSHOT_INCONSISTENT,
            )
        time.sleep(retry_delay_sec)

    _verify_sqlite_integrity(dst_db, src_db.name)
    return True


def _copy_leveldb_files_once(src_dir: Path, dst_dir: Path) -> bool:
    files = [
        p
        for p in sorted(src_dir.iterdir())
        if p.is_file() and p.name not in _LEVELDB_SKIP_NAMES
    ]
    pre = [(p.name, _stat_signature(p)) for p in files]
    if dst_dir.exists():
        shutil.rmtree(dst_dir, ignore_errors=True)
    dst_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(dst_dir, 0o700)
    for item in files:
        try:
            _copy_file_0600(item, dst_dir / item.name)
        except OSError as exc:
            raise ChromeSnapshotError(
                f"Failed reading Chrome storage {item.name}: please close Chrome and retry",
                reason=REASON_DB_LOCKED,
            ) from exc
    post = [
        (p.name, _stat_signature(p))
        for p in sorted(src_dir.iterdir())
        if p.is_file() and p.name not in _LEVELDB_SKIP_NAMES
    ]
    return pre == post


def snapshot_leveldb_dir(
    src_dir: Path,
    dst_dir: Path,
    *,
    retries: int = 3,
    retry_delay_sec: float = 0.05,
) -> bool:
    """Copy a LevelDB directory (excluding LOCK) into a 0700/0600 staging dir."""
    if not src_dir.is_dir():
        return False

    lock_file = src_dir / "LOCK"
    for attempt in range(retries):
        if lock_file.is_file() and _has_active_write_lock(lock_file):
            if attempt + 1 < retries:
                time.sleep(retry_delay_sec)
                continue
            raise ChromeSnapshotError(
                f"Chrome storage {src_dir.name} is locked; please close Chrome and retry",
                reason=REASON_DB_LOCKED,
            )
        if _copy_leveldb_files_once(src_dir, dst_dir):
            return True
        if attempt + 1 >= retries:
            raise ChromeSnapshotError(
                f"Chrome storage {src_dir.name} changed during snapshot; please close Chrome and retry",
                reason=REASON_SNAPSHOT_INCONSISTENT,
            )
        time.sleep(retry_delay_sec)
    return True


def snapshot_optional_file(
    src_file: Path,
    dst_file: Path,
    *,
    retries: int = 2,
) -> bool:
    """Consistently copy a regular Chrome profile file (Bookmarks/Preferences) to 0600."""
    if not src_file.is_file():
        return False
    for attempt in range(retries):
        pre = _stat_signature(src_file)
        _copy_file_0600(src_file, dst_file)
        post = _stat_signature(src_file)
        if pre == post:
            return True
        if attempt + 1 >= retries:
            raise ChromeSnapshotError(
                f"Chrome file {src_file.name} changed during snapshot; please close Chrome and retry",
                reason=REASON_SNAPSHOT_INCONSISTENT,
            )
    return True
