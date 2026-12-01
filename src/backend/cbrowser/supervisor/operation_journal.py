"""Durable results for instance-fenced lifecycle commands; never uses SQLite.

A journal entry is replayable while it is retained: the same operation ID
and request returns the recorded result and the same ID with a different
request conflicts.  Internal stop commands are generated per runtime
generation, so they are bounded by explicit per-profile and global limits;
user-replayable operations are retained.  Pruning only removes internal
entries (t118 AC-005).
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from pathlib import Path
from typing import Any

from cbrowser.shared.atomic_write import atomic_write_text

logger = logging.getLogger("cbrowser.supervisor.operation_journal")

#: Prefixes of commands the Supervisor generates for its own reconciliation
#: and recovery passes.  They are replayable within the retention window but
#: must not accumulate one file per runtime generation forever.
INTERNAL_OPERATION_PREFIXES = (
    "reconcile_stop:",
    "reconcile_normal_exit:",
    "retry_cleanup:",
    "prestart_cleanup:",
)

#: Keep the current generation plus a few recent retries per Profile.
DEFAULT_INTERNAL_PER_PROFILE_LIMIT = 4
#: Global bound protects deployments with many Profiles.
DEFAULT_INTERNAL_GLOBAL_LIMIT = 256


def is_internal_operation_id(operation_id: str) -> bool:
    return operation_id.startswith(INTERNAL_OPERATION_PREFIXES)


class OperationJournal:
    def __init__(
        self,
        directory: Path,
        *,
        internal_per_profile_limit: int = DEFAULT_INTERNAL_PER_PROFILE_LIMIT,
        internal_global_limit: int = DEFAULT_INTERNAL_GLOBAL_LIMIT,
    ) -> None:
        self.directory = directory
        self.internal_per_profile_limit = max(1, internal_per_profile_limit)
        self.internal_global_limit = max(1, internal_global_limit)
        directory.mkdir(parents=True, exist_ok=True)
        self.prune_internal()

    def _path(self, operation_id: str) -> Path:
        return self.directory / (
            hashlib.sha256(operation_id.encode()).hexdigest() + ".json"
        )

    def _quarantine(self, path: Path) -> None:
        target = path.with_name(f"{path.name}.corrupt-{uuid.uuid4().hex}")
        try:
            path.replace(target)
        except OSError as exc:
            logger.warning(
                "Operation journal quarantine failed: error_type=%s",
                type(exc).__name__,
            )
            return
        logger.warning("Quarantined corrupt operation journal: %s", target.name)

    def lookup(self, operation_id: str, request: dict) -> dict[str, Any] | None:
        path = self._path(operation_id)
        if not path.exists():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            record_request = record["request"]
            result = record["result"]
        except (OSError, ValueError, KeyError, TypeError, UnicodeError) as exc:
            logger.warning(
                "Unreadable operation journal treated as missing: error_type=%s",
                type(exc).__name__,
            )
            self._quarantine(path)
            return None
        if record_request != request:
            raise ValueError("Operation ID was already used for a different request")
        return result

    def complete(
        self,
        operation_id: str,
        request: dict,
        result: dict,
        *,
        internal: bool | None = None,
    ) -> None:
        self.lookup(operation_id, request)
        self._write(operation_id, request, result, internal=internal)
        self.prune_internal()

    def begin(
        self,
        operation_id: str,
        request: dict,
        *,
        internal: bool | None = None,
    ) -> dict | None:
        previous = self.lookup(operation_id, request)
        if not self._path(operation_id).exists():
            self._write(operation_id, request, None, internal=internal)
            self.prune_internal()
        return previous

    def _write(
        self,
        operation_id: str,
        request: dict,
        result: dict | None,
        *,
        internal: bool | None,
    ) -> None:
        if internal is None:
            internal = is_internal_operation_id(operation_id)
        atomic_write_text(
            self._path(operation_id),
            json.dumps(
                {
                    "operation_id": operation_id,
                    "internal": internal,
                    "request": request,
                    "result": result,
                }
            ),
        )

    @staticmethod
    def _record_internal(record: dict[str, Any]) -> bool:
        internal = record.get("internal")
        if isinstance(internal, bool):
            return internal
        operation_id = record.get("operation_id")
        if isinstance(operation_id, str):
            return is_internal_operation_id(operation_id)
        # Legacy entries predate the stored identity.  In this deployment
        # only internal reconcile/retry stops wrote journals, so they join
        # the bounded set instead of accumulating forever.
        return True

    def prune_internal(self) -> int:
        """Drop internal entries beyond the per-profile and global bounds.

        User-replayable entries are never pruned.  Returns the number of
        removed files.  A missing/unreadable file is left for ``lookup`` to
        quarantine; pruning never rewrites a retained entry.
        """
        entries: list[tuple[Path, float, str, bool]] = []
        try:
            paths = list(self.directory.glob("*.json"))
        except OSError as exc:
            logger.warning(
                "Operation journal scan failed: error_type=%s",
                type(exc).__name__,
            )
            return 0
        for path in paths:
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(record, dict):
                    continue
                request = record.get("request")
                profile_id = (
                    request.get("profile_id")
                    if isinstance(request, dict)
                    else None
                )
                stat = path.stat()
            except (OSError, ValueError, TypeError, UnicodeError):
                continue
            entries.append(
                (
                    path,
                    stat.st_mtime_ns,
                    str(profile_id or ""),
                    self._record_internal(record),
                )
            )
        internal = [entry for entry in entries if entry[3]]
        if not internal:
            return 0
        internal.sort(key=lambda entry: (entry[1], entry[0].name), reverse=True)
        keep: set[Path] = set()
        per_profile: dict[str, int] = {}
        for path, _mtime, profile_id, _internal in internal:
            count = per_profile.get(profile_id, 0)
            if count >= self.internal_per_profile_limit:
                continue
            per_profile[profile_id] = count + 1
            keep.add(path)
        retained = [entry for entry in internal if entry[0] in keep]
        global_keep = {
            entry[0] for entry in retained[: self.internal_global_limit]
        }
        removed = 0
        for path, _mtime, _profile_id, _internal in internal:
            if path in global_keep:
                continue
            try:
                path.unlink(missing_ok=True)
                removed += 1
            except OSError as exc:
                logger.warning(
                    "Operation journal prune failed: error_type=%s",
                    type(exc).__name__,
                )
        return removed
