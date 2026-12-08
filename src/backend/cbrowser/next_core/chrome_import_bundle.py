"""Versioned Chrome ImportBundle models, schema validation, and stable report types."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator

from .storage_cow import utc_now_iso

BUNDLE_FORMAT = "cbrowser.chrome-import"
BUNDLE_VERSION = 1
SUPPORTED_BUNDLE_VERSIONS = frozenset({BUNDLE_VERSION})

TYPE_COOKIES = "cookies"
TYPE_LOCAL_STORAGE = "local_storage"
TYPE_INDEXED_DB = "indexed_db"
TYPE_BOOKMARKS = "bookmarks"
TYPE_HISTORY = "history"
TYPE_PASSWORDS = "passwords"
TYPE_PREFERENCES = "preferences"
KNOWN_RECORD_TYPES = frozenset(
    {
        TYPE_COOKIES,
        TYPE_LOCAL_STORAGE,
        TYPE_INDEXED_DB,
        TYPE_BOOKMARKS,
        TYPE_HISTORY,
        TYPE_PASSWORDS,
        TYPE_PREFERENCES,
    }
)
CDP_RECORD_TYPES = frozenset({TYPE_LOCAL_STORAGE, TYPE_INDEXED_DB})

COOKIES_SCHEMA_VERSION = 24
HISTORY_SCHEMA_VERSION = 70
LOGIN_DATA_SCHEMA_VERSION = 43
# Bespoke offline History/Login Data schemas are stamped version 0 so a real engine
# performs its own forward migration instead of trusting an incomplete hand-written DB.
MIGRATE_ON_FIRST_LAUNCH_VERSION = 0
SUPPORTED_TYPE_SCHEMA = {
    TYPE_COOKIES: COOKIES_SCHEMA_VERSION,
    TYPE_LOCAL_STORAGE: 1,
    TYPE_INDEXED_DB: 1,
    TYPE_BOOKMARKS: 1,
    TYPE_HISTORY: HISTORY_SCHEMA_VERSION,
    TYPE_PASSWORDS: LOGIN_DATA_SCHEMA_VERSION,
    TYPE_PREFERENCES: 1,
}

REASON_KEY_DENIED = "key_denied"
REASON_DECRYPT_FAILED = "decrypt_failed"
REASON_DB_LOCKED = "db_locked"
REASON_SNAPSHOT_INCONSISTENT = "snapshot_inconsistent"
REASON_SCHEMA_NEWER = "schema_newer"
REASON_UNSUPPORTED_TYPE = "unsupported_type"
REASON_INVALID_SOURCE = "invalid_source"
REASON_DISK_FULL = "disk_full"
REASON_CANCELLED = "cancelled"

REASON_INVALID_BUNDLE = "invalid_bundle"
REASON_UNSUPPORTED_BUNDLE_VERSION = "unsupported_bundle_version"
REASON_TARGET_NOT_FOUND = "target_not_found"
REASON_TARGET_NOT_STOPPED = "target_not_stopped"
REASON_BINDING_CONFLICT = "binding_conflict"
REASON_EGRESS_REQUIRED = "egress_choice_required"
REASON_FONT_SET_UNAVAILABLE = "font_set_unavailable"
REASON_UNSUPPORTED_PLATFORM = "unsupported_platform"
REASON_NOT_REQUESTED = "not_requested"
REASON_DUPLICATE = "duplicate"
REASON_UNSUPPORTED_PREFERENCE = "unsupported_preference"
REASON_INJECT_FAILED = "inject_failed"
REASON_IDEMPOTENCY_CONFLICT = "idempotency_key_conflict"
REASON_IMPORT_IN_PROGRESS = "import_in_progress"
REASON_JOB_INTERRUPTED = "job_interrupted"

SOURCE_PLATFORMS = frozenset({"windows", "macos", "linux"})
TARGET_PLATFORMS = frozenset({"windows", "macos"})
SAFE_PREFERENCE_KEYS = frozenset(
    {"intl.accept_languages", "intl.charset_default", "default_search_provider"}
)
BINDING_POLICY_REJECT = "reject"
BINDING_POLICY_CREATE = "create"
BINDING_POLICY_REBIND = "rebind"
BINDING_POLICIES = frozenset({BINDING_POLICY_REJECT, BINDING_POLICY_CREATE, BINDING_POLICY_REBIND})

DEFAULT_MAX_BUNDLE_BYTES = 2 * 1024 * 1024 * 1024
IMPORT_TOKEN_PREFIX = "cimp_"
DEFAULT_IMPORT_TOKEN_TTL_SECONDS = 300
IDEMPOTENCY_RETENTION = 200


class ChromeImportError(Exception):
    """Base error carrying a stable, value-free reason code."""

    reason = REASON_INVALID_SOURCE

    def __init__(self, message: str = "", *, reason: str | None = None) -> None:
        super().__init__(message or self.reason)
        if reason is not None:
            self.reason = reason


class BundleValidationError(ChromeImportError):
    reason = REASON_INVALID_BUNDLE


class ImportRequestError(ChromeImportError):
    reason = REASON_INVALID_SOURCE


class ImportAbort(ChromeImportError):
    """Fatal job error: aborts the whole import and triggers rollback."""


class RecordError(ChromeImportError):
    """A single record/type failure that must not abort other types."""

    reason = REASON_INVALID_SOURCE


class ImportCancelled(ImportAbort):
    reason = REASON_CANCELLED


@dataclass
class TypeOutcome:
    imported: int = 0
    skipped: int = 0
    failed: int = 0
    reasons: dict[str, int] = field(default_factory=dict)

    def fail(self, reason: str, count: int = 1) -> None:
        self.failed += count
        self.reasons[reason] = self.reasons.get(reason, 0) + count

    def skip(self, reason: str, count: int = 1) -> None:
        self.skipped += count
        self.reasons[reason] = self.reasons.get(reason, 0) + count

    def ok(self, count: int = 1) -> None:
        self.imported += count

    def merge(self, other: "TypeOutcome") -> None:
        self.imported += other.imported
        self.skipped += other.skipped
        self.failed += other.failed
        for reason, count in other.reasons.items():
            self.reasons[reason] = self.reasons.get(reason, 0) + count

    def to_dict(self) -> dict[str, Any]:
        return {
            "imported": self.imported,
            "skipped": self.skipped,
            "failed": self.failed,
            "reasons": dict(sorted(self.reasons.items())),
        }


@dataclass
class ImportReport:
    target_mode: str
    source: dict[str, Any]
    profile_id: str | None = None
    platform: str | None = None
    restore_point_id: str | None = None
    risk: list[str] = field(default_factory=list)
    types: dict[str, TypeOutcome] = field(default_factory=dict)
    overall: str = "failed"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_mode": self.target_mode,
            "source": dict(self.source),
            "profile_id": self.profile_id,
            "platform": self.platform,
            "restore_point_id": self.restore_point_id,
            "risk": list(self.risk),
            "overall": self.overall,
            "error": self.error,
            "types": {k: v.to_dict() for k, v in sorted(self.types.items())},
        }


class ImportJobStatus:
    ACCEPTED = "accepted"
    RUNNING = "running"
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TERMINAL = frozenset({COMPLETE, PARTIAL, FAILED, CANCELLED})


@dataclass
class ImportJob:
    job_id: str
    target_mode: str
    idempotency_key: str | None = None
    profile_id: str | None = None
    status: str = ImportJobStatus.ACCEPTED
    report: ImportReport | None = None
    error: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "target_mode": self.target_mode,
            "idempotency_key": self.idempotency_key,
            "profile_id": self.profile_id,
            "status": self.status,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "report": self.report.to_dict() if self.report is not None else None,
        }

    @classmethod
    def from_result_dict(cls, raw: dict[str, Any]) -> "ImportJob":
        report_raw = raw.get("report")
        report = None
        if isinstance(report_raw, dict):
            types = {
                str(kind): _outcome_from_dict(value)
                for kind, value in (report_raw.get("types") or {}).items()
                if isinstance(value, dict)
            }
            report = ImportReport(
                target_mode=str(report_raw.get("target_mode") or raw.get("target_mode") or ""),
                source=dict(report_raw.get("source") or {}),
                profile_id=report_raw.get("profile_id") or raw.get("profile_id"),
                platform=report_raw.get("platform"),
                restore_point_id=report_raw.get("restore_point_id"),
                risk=list(report_raw.get("risk") or []),
                types=types,
                overall=str(report_raw.get("overall") or raw.get("status") or "failed"),
                error=report_raw.get("error"),
            )
        return cls(
            job_id=str(raw.get("job_id") or ""),
            target_mode=str(raw.get("target_mode") or ""),
            idempotency_key=raw.get("idempotency_key"),
            profile_id=raw.get("profile_id"),
            status=str(raw.get("status") or ImportJobStatus.FAILED),
            report=report,
            error=raw.get("error"),
            created_at=str(raw.get("created_at") or utc_now_iso()),
            updated_at=str(raw.get("updated_at") or utc_now_iso()),
        )


def _outcome_from_dict(raw: dict[str, Any]) -> TypeOutcome:
    return TypeOutcome(
        imported=int(raw.get("imported") or 0),
        skipped=int(raw.get("skipped") or 0),
        failed=int(raw.get("failed") or 0),
        reasons={str(k): int(v) for k, v in (raw.get("reasons") or {}).items()},
    )


@dataclass(frozen=True)
class ImportSourceInfo:
    browser: str
    profile_identifier: str
    platform: str
    chrome_version: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "browser": self.browser,
            "profile_identifier": self.profile_identifier,
            "platform": self.platform,
            "chrome_version": self.chrome_version,
        }


@dataclass(frozen=True)
class ImportBundleHeader:
    format: str
    version: int
    source: ImportSourceInfo


def _parse_header_line(line: bytes) -> ImportBundleHeader:
    try:
        raw = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BundleValidationError("bundle header is not valid JSON") from exc
    if not isinstance(raw, dict):
        raise BundleValidationError("bundle header must be a JSON object")
    fmt = str(raw.get("format") or "")
    if fmt != BUNDLE_FORMAT:
        raise BundleValidationError(
            f"unsupported bundle format: {fmt!r}", reason=REASON_INVALID_BUNDLE
        )
    version_raw = raw.get("version")
    if isinstance(version_raw, bool) or not isinstance(version_raw, int):
        raise BundleValidationError(
            "bundle version is missing or not an integer",
            reason=REASON_UNSUPPORTED_BUNDLE_VERSION,
        )
    if version_raw not in SUPPORTED_BUNDLE_VERSIONS:
        raise BundleValidationError(
            f"unsupported bundle version: {version_raw}",
            reason=REASON_UNSUPPORTED_BUNDLE_VERSION,
        )
    src = raw.get("source")
    if not isinstance(src, dict):
        raise BundleValidationError("bundle source metadata is missing", reason=REASON_INVALID_SOURCE)
    browser = str(src.get("browser") or "").strip().lower()
    if browser != "chrome":
        raise BundleValidationError(
            f"unsupported import source browser: {browser!r}", reason=REASON_INVALID_SOURCE
        )
    identifier = str(src.get("profile_identifier") or src.get("profile_id") or "").strip()
    if not identifier:
        raise BundleValidationError(
            "bundle source profile identifier is missing", reason=REASON_INVALID_SOURCE
        )
    platform = str(src.get("platform") or "").strip().lower()
    if platform not in SOURCE_PLATFORMS:
        raise BundleValidationError(
            f"unsupported source platform: {platform!r}", reason=REASON_INVALID_SOURCE
        )
    return ImportBundleHeader(
        format=fmt,
        version=version_raw,
        source=ImportSourceInfo(
            browser=browser,
            profile_identifier=identifier,
            platform=platform,
            chrome_version=str(src.get("chrome_version") or ""),
        ),
    )


def read_bundle_header(path: Path) -> ImportBundleHeader:
    """Read and validate only the versioned header line, before any side effect."""
    with path.open("rb") as fp:
        for raw_line in fp:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(b"\xef\xbb\xbf"):
                line = line[3:]
            return _parse_header_line(line)
    raise BundleValidationError("bundle is empty", reason=REASON_INVALID_BUNDLE)


def encode_bundle(header: dict[str, Any], records: Iterable[dict[str, Any]]) -> bytes:
    """Test/exporter helper producing the canonical newline-delimited bundle bytes."""
    lines = [json.dumps(header, ensure_ascii=False, sort_keys=True)]
    for record in records:
        lines.append(json.dumps(record, ensure_ascii=False, sort_keys=True))
    return ("\n".join(lines) + "\n").encode("utf-8")


@dataclass(frozen=True)
class ImportJobRequest:
    target: str
    profile_id: str | None = None
    name: str | None = None
    group_id: str | None = None
    proxy_id: str | None = None
    direct_egress_confirmed: bool = False
    platform: str | None = None
    font_set_id: str | None = None
    include_history: bool = False
    include_passwords: bool = False
    include_preferences: bool = False
    binding_policy: str = BINDING_POLICY_REJECT
    idempotency_key: str | None = None

    @classmethod
    def from_body(cls, body: dict[str, Any]) -> "ImportJobRequest":
        target = str(body.get("target") or "").strip().lower()
        if target not in {"new", "existing"}:
            raise ImportRequestError(
                "target must be 'new' or 'existing'", reason=REASON_INVALID_SOURCE
            )
        policy = str(body.get("binding_policy") or BINDING_POLICY_REJECT).strip().lower()
        if policy not in BINDING_POLICIES:
            raise ImportRequestError(
                f"unsupported binding_policy: {policy!r}", reason=REASON_INVALID_SOURCE
            )
        platform = body.get("platform")
        if platform is not None:
            platform = str(platform).strip().lower()
        return cls(
            target=target,
            profile_id=body.get("profile_id"),
            name=body.get("name"),
            group_id=body.get("group_id"),
            proxy_id=body.get("proxy_id"),
            direct_egress_confirmed=bool(body.get("direct_egress_confirmed", False)),
            platform=platform,
            font_set_id=body.get("font_set_id"),
            include_history=bool(body.get("include_history", False)),
            include_passwords=bool(body.get("include_passwords", False)),
            include_preferences=bool(body.get("include_preferences", False)),
            binding_policy=policy,
            idempotency_key=body.get("idempotency_key"),
        )

    def fingerprint_payload(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "profile_id": self.profile_id,
            "name": self.name,
            "group_id": self.group_id,
            "proxy_id": self.proxy_id,
            "direct_egress_confirmed": self.direct_egress_confirmed,
            "platform": self.platform,
            "font_set_id": self.font_set_id,
            "include_history": self.include_history,
            "include_passwords": self.include_passwords,
            "include_preferences": self.include_preferences,
            "binding_policy": self.binding_policy,
        }


@dataclass
class SpoolResult:
    raw_counts: dict[str, int] = field(default_factory=dict)
    pre_failures: dict[str, TypeOutcome] = field(default_factory=dict)
    unsupported: TypeOutcome = field(default_factory=TypeOutcome)


def sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def request_fingerprint(request: ImportJobRequest, bundle_sha: str) -> str:
    import hashlib

    payload = json.dumps(
        {"request": request.fingerprint_payload(), "bundle_sha256": bundle_sha},
        ensure_ascii=False,
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def spool_bundle(bundle_path: Path, workspace: Path) -> SpoolResult:
    """Split a validated bundle into one NDJSON spool file per record type."""
    result = SpoolResult()
    spool_dir = workspace / "spool"
    spool_dir.mkdir(parents=True, exist_ok=True)
    handles: dict[str, Any] = {}
    header_seen = False
    try:
        with bundle_path.open("rb") as fp:
            for raw_line in fp:
                line = raw_line.strip()
                if not line:
                    continue
                if not header_seen:
                    header_seen = True
                    continue
                try:
                    obj = json.loads(line)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise BundleValidationError(
                        "bundle record is not valid JSON", reason=REASON_INVALID_BUNDLE
                    ) from exc
                if not isinstance(obj, dict):
                    raise BundleValidationError(
                        "bundle record must be a JSON object", reason=REASON_INVALID_BUNDLE
                    )
                rtype = str(obj.get("type") or "")
                data = obj.get("data")
                if rtype not in KNOWN_RECORD_TYPES:
                    result.unsupported.skip(REASON_UNSUPPORTED_TYPE)
                    continue
                if not isinstance(data, dict):
                    result.pre_failures.setdefault(rtype, TypeOutcome()).fail(REASON_INVALID_SOURCE)
                    continue
                schema_version = data.get("schema_version")
                if isinstance(schema_version, int) and not isinstance(schema_version, bool):
                    if schema_version > SUPPORTED_TYPE_SCHEMA.get(rtype, 1):
                        result.pre_failures.setdefault(rtype, TypeOutcome()).fail(
                            REASON_SCHEMA_NEWER
                        )
                        continue
                handle = handles.get(rtype)
                if handle is None:
                    handle = (spool_dir / f"{rtype}.ndjson").open("ab")
                    handles[rtype] = handle
                handle.write(json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n")
                result.raw_counts[rtype] = result.raw_counts.get(rtype, 0) + 1
    finally:
        for handle in handles.values():
            handle.close()
    if not header_seen:
        raise BundleValidationError("bundle is empty", reason=REASON_INVALID_BUNDLE)
    return result


def iter_spool(spool_path: Path) -> "Iterator[dict[str, Any]]":
    if not spool_path.is_file():
        return
    with spool_path.open("rb") as fp:
        for raw_line in fp:
            line = raw_line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(parsed, dict):
                yield parsed
