"""Cross-platform migrated profile sanitization and one-time desktop repair.

Docker/Linux Chromium writes ``Default/Sync Data`` LevelDB state that makes the
macOS engine abort with SIGTRAP when it tries to restore sync state.  The
directory is regenerable metadata, never user content, so migration and repair
remove exactly that path and keep every other profile file intact.

This module deliberately has no dependency on the desktop bootstrap or the
migration orchestrator; both directions import it instead of each other.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from .storage_cow import atomic_write_bytes, utc_now_iso

logger = logging.getLogger("cbrowser.next_core.migrated_profile_repair")

MIGRATION_PROFILE_MARKER = ".cbrowser_migration_profile.json"
MIGRATION_PROFILE_MARKER_VERSION = 1
INCOMPATIBLE_PROFILE_STATE: tuple[str, ...] = ("Default/Sync Data",)
_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_FILE_MODE = 0o600


class ProfileSanitizeError(RuntimeError):
    """A profile could not be cleaned; the caller must not claim success."""


@dataclass(frozen=True)
class ProfileRepairReport:
    repaired: tuple[str, ...] = ()
    failed: tuple[tuple[str, str], ...] = ()
    skipped: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.failed


def validate_profile_id(profile_id: str) -> str:
    if not isinstance(profile_id, str) or not _PROFILE_ID_RE.fullmatch(profile_id):
        raise ProfileSanitizeError(f"invalid migrated profile id: {profile_id!r}")
    return profile_id


def _path_exists(target: Path) -> bool:
    """Return existence without hiding permission errors.

    ``Path.exists()`` returns ``False`` for an unreadable parent directory,
    which would make a failed cleanup look like “nothing to remove”.
    """
    try:
        target.lstat()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise ProfileSanitizeError(f"cannot inspect {target}: {exc}") from exc
    return True


def _remove_path(target: Path) -> bool:
    """Remove one path and fail loudly if anything is left behind."""
    if not _path_exists(target):
        return False
    try:
        info = target.lstat()
        if stat.S_ISDIR(info.st_mode):
            shutil.rmtree(target)
        else:
            target.unlink()
    except OSError as exc:
        raise ProfileSanitizeError(f"cannot remove {target}: {exc}") from exc
    if _path_exists(target):
        raise ProfileSanitizeError(f"path still exists after removal: {target}")
    return True


def sanitize_migrated_profile_tree(profile_dir: Path) -> list[str]:
    """Remove incompatible state from one migrated profile and write a marker.

    The marker is written only after every removal succeeded, so a failed
    removal cannot make a later startup repair skip the profile.
    """
    removed: list[str] = []
    for rel in INCOMPATIBLE_PROFILE_STATE:
        if _remove_path(profile_dir / rel):
            removed.append(rel)
    marker = {
        "version": MIGRATION_PROFILE_MARKER_VERSION,
        "sanitized_at": utc_now_iso(),
        "removed": removed,
    }
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(
            profile_dir / MIGRATION_PROFILE_MARKER,
            (json.dumps(marker, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            mode=_FILE_MODE,
        )
    except OSError as exc:
        raise ProfileSanitizeError(
            f"cannot write migration marker in {profile_dir}: {exc}"
        ) from exc
    return removed


def _load_provenance(desktop_root: Path) -> dict[str, object] | None:
    provenance_path = desktop_root / "state" / "migration_provenance.json"
    if not provenance_path.is_file():
        return None
    try:
        provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("cannot read migration provenance %s: %s", provenance_path, exc)
        return None
    if not isinstance(provenance, dict):
        logger.warning("migration provenance is not an object: %s", provenance_path)
        return None
    migrated = provenance.get("migrated_profiles")
    if not isinstance(migrated, dict):
        return None
    return migrated


def repair_migrated_profiles(desktop_root: Path) -> ProfileRepairReport:
    """Repair profiles migrated before profile sanitization existed.

    Provenance is the only source of truth; user-created profiles are never
    touched.  Each profile is isolated: one failure is reported and the rest
    still get repaired.
    """
    migrated = _load_provenance(desktop_root)
    if migrated is None:
        return ProfileRepairReport()
    repaired: list[str] = []
    failed: list[tuple[str, str]] = []
    skipped: list[str] = []
    for profile_id in sorted(migrated):
        try:
            validate_profile_id(profile_id)
        except ProfileSanitizeError as exc:
            logger.warning("skipping invalid migrated profile id: %s", exc)
            failed.append((str(profile_id), str(exc)))
            continue
        profile_dir = desktop_root / "storage" / "profiles" / profile_id
        if not profile_dir.is_dir():
            skipped.append(profile_id)
            continue
        if (profile_dir / MIGRATION_PROFILE_MARKER).is_file():
            skipped.append(profile_id)
            continue
        try:
            removed = sanitize_migrated_profile_tree(profile_dir)
        except (OSError, ProfileSanitizeError) as exc:
            logger.warning("cannot repair migrated profile %s: %s", profile_id, exc)
            failed.append((profile_id, str(exc)))
            continue
        logger.info(
            "repaired migrated profile %s (removed %s)",
            profile_id,
            ", ".join(removed) or "nothing",
        )
        repaired.append(profile_id)
    return ProfileRepairReport(
        repaired=tuple(repaired),
        failed=tuple(failed),
        skipped=tuple(skipped),
    )
