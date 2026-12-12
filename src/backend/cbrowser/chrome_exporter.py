"""macOS host Chrome read-only exporter CLI and ImportBundle loopback submitter."""

from __future__ import annotations

import argparse
import getpass
import http.client
import json
import os
import secrets
import sqlite3
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .chrome_host_crypto import (
    KeychainDeniedError,
    KeychainSecretProvider,
    MacosSecurityKeychainProvider,
    RecordDecryptError,
    decrypt_chrome_cookie_value,
    decrypt_chrome_password_value,
    derive_macos_chrome_key,
    wipe_bytearray,
)
from .chrome_host_leveldb import (
    extract_indexed_db_root,
    extract_local_storage,
    origin_from_idb_dir_name,
)
from .chrome_host_snapshot import (
    ChromeProfileInfo,
    ChromeSnapshotError,
    SecureSnapshotWorkspace,
    discover_chrome_profiles,
    resolve_chrome_profile,
    snapshot_leveldb_dir,
    snapshot_optional_file,
    snapshot_sqlite_with_sidecars,
)
from .next_core.cdp_automation import DEFAULT_IMPORT_PORT
from .next_core.state_store import DEFAULT_HTTPS_PORT
from .next_core.chrome_import_bundle import (
    BINDING_POLICIES,
    BINDING_POLICY_REJECT,
    BUNDLE_FORMAT,
    BUNDLE_VERSION,
    COOKIES_SCHEMA_VERSION,
    HISTORY_SCHEMA_VERSION,
    LOGIN_DATA_SCHEMA_VERSION,
    REASON_INVALID_SOURCE,
    REASON_KEY_DENIED,
    REASON_SCHEMA_NEWER,
    REASON_UNSUPPORTED_TYPE,
    SAFE_PREFERENCE_KEYS,
    TYPE_BOOKMARKS,
    TYPE_COOKIES,
    TYPE_HISTORY,
    TYPE_INDEXED_DB,
    TYPE_LOCAL_STORAGE,
    TYPE_PASSWORDS,
    TYPE_PREFERENCES,
    TypeOutcome,
)

DEFAULT_SELECTED_TYPES: tuple[str, ...] = (
    TYPE_COOKIES,
    TYPE_LOCAL_STORAGE,
    TYPE_INDEXED_DB,
    TYPE_BOOKMARKS,
    TYPE_PREFERENCES,
)
EXPORTABLE_TYPES: tuple[str, ...] = (
    TYPE_COOKIES,
    TYPE_LOCAL_STORAGE,
    TYPE_INDEXED_DB,
    TYPE_BOOKMARKS,
    TYPE_HISTORY,
    TYPE_PASSWORDS,
    TYPE_PREFERENCES,
)
ENCRYPTED_TYPES = frozenset({TYPE_COOKIES, TYPE_PASSWORDS})
DEFAULT_IMPORT_URL = f"http://127.0.0.1:{DEFAULT_IMPORT_PORT}/api/v1/import-jobs"
DEFAULT_CONTROL_URL = f"http://127.0.0.1:{DEFAULT_HTTPS_PORT}"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class ExporterError(Exception):
    """Sanitized exporter error carrying a stable failure reason code."""

    def __init__(self, message: str, *, reason: str = REASON_INVALID_SOURCE) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass
class ExportOptions:
    user_data_dir: Path | None = None
    profile_selector: str | None = None
    selected_types: tuple[str, ...] = DEFAULT_SELECTED_TYPES
    target: str = "new"
    profile_id: str | None = None
    name: str | None = None
    group_id: str | None = None
    proxy_id: str | None = None
    direct_egress_confirmed: bool = False
    platform: str = "macos"
    font_set_id: str | None = None
    binding_policy: str = BINDING_POLICY_REJECT
    idempotency_key: str | None = None
    confirm_keychain: bool = False
    confirm_passwords: bool = False
    interactive: bool = False
    import_url: str = DEFAULT_IMPORT_URL
    control_url: str = DEFAULT_CONTROL_URL
    import_token_file: Path | None = None
    password_file: Path | None = None
    session_headers: tuple[str, str, str] | None = field(default=None, repr=False)
    submit: bool = True


@dataclass
class ExportBuildSummary:
    source: dict[str, Any]
    selected_types: list[str]
    outcomes: dict[str, TypeOutcome] = field(default_factory=dict)
    record_count: int = 0
    keychain_accessed: bool = False
    key_denied: bool = False
    passwords_confirmed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": dict(self.source),
            "selected_types": list(self.selected_types),
            "record_count": self.record_count,
            "keychain_accessed": self.keychain_accessed,
            "key_denied": self.key_denied,
            "types": {k: v.to_dict() for k, v in sorted(self.outcomes.items())},
        }


def _default_prompt(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    sys.stderr.write(f"{question} [y/N]: ")
    sys.stderr.flush()
    answer = sys.stdin.readline().strip().lower()
    return answer in {"y", "yes"}


def _read_sqlite_schema_version(conn: sqlite3.Connection) -> int | None:
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()
    except sqlite3.DatabaseError:
        return None
    if row is None or row[0] is None:
        return None
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return None


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _same_site_str(raw: Any) -> str:
    return {0: "none", 1: "lax", 2: "strict"}.get(int(raw) if raw is not None else -1, "unspecified")


def _cookie_row_to_record(
    row: tuple[Any, ...],
    *,
    aes_key: bytes,
    require_digest: bool,
) -> dict[str, Any]:
    (
        host_key,
        name,
        plain_val,
        enc_val,
        path,
        expires_utc,
        is_secure,
        is_httponly,
        samesite,
        source_scheme,
        source_port,
    ) = row
    value = decrypt_chrome_cookie_value(
        enc_val,
        host_key=str(host_key),
        key=aes_key,
        plaintext_value=str(plain_val or ""),
        require_domain_digest=require_digest,
    )
    raw_scheme = int(source_scheme or 0)
    if raw_scheme == 2:
        scheme_name = "https"
    elif raw_scheme == 0:
        scheme_name = "https" if bool(is_secure) else "http"
    else:
        scheme_name = "http"
    port_num = int(source_port) if source_port is not None else 0
    port_val = port_num if port_num > 0 else (443 if scheme_name == "https" else 80)
    return {
        "type": TYPE_COOKIES,
        "data": {
            "host_key": str(host_key),
            "name": str(name),
            "value": value,
            "path": str(path or "/"),
            "expires_utc": int(expires_utc or 0),
            "secure": bool(is_secure),
            "http_only": bool(is_httponly),
            "same_site": _same_site_str(samesite),
            "source_scheme": scheme_name,
            "source_port": port_val,
        },
    }


def _extract_cookies(
    src_db: Path,
    snap_db: Path,
    *,
    aes_key: bytes,
    emit: Callable[[dict[str, Any]], None],
) -> TypeOutcome:
    outcome = TypeOutcome()
    if not snapshot_sqlite_with_sidecars(src_db, snap_db):
        return outcome
    conn = sqlite3.connect(str(snap_db))
    try:
        version = _read_sqlite_schema_version(conn)
        if version is not None and version > COOKIES_SCHEMA_VERSION:
            outcome.fail(REASON_SCHEMA_NEWER)
            return outcome
        cols = _table_columns(conn, "cookies")
        if not {"host_key", "name", "value", "encrypted_value", "path"}.issubset(cols):
            outcome.fail(REASON_INVALID_SOURCE)
            return outcome
        optional_exprs = (
            ("expires_utc", "0 AS expires_utc"),
            ("is_secure", "1 AS is_secure"),
            ("is_httponly", "0 AS is_httponly"),
            ("samesite", "-1 AS samesite"),
            ("source_scheme", "2 AS source_scheme"),
            ("source_port", "443 AS source_port"),
        )
        select_cols = ["host_key", "name", "value", "encrypted_value", "path"] + [
            col if col in cols else fallback for col, fallback in optional_exprs
        ]
        require_digest = version is None or version >= COOKIES_SCHEMA_VERSION
        for row in conn.execute(f"SELECT {', '.join(select_cols)} FROM cookies").fetchall():
            try:
                emit(_cookie_row_to_record(row, aes_key=aes_key, require_digest=require_digest))
                outcome.ok()
            except RecordDecryptError as exc:
                outcome.fail(exc.reason)
    finally:
        conn.close()
    return outcome


def _password_row_to_record(row: tuple[Any, ...], *, aes_key: bytes) -> dict[str, Any]:
    origin_url, action_url, user_el, user_val, pass_el, enc_pw, signon = row
    password = decrypt_chrome_password_value(enc_pw, key=aes_key)
    return {
        "type": TYPE_PASSWORDS,
        "data": {
            "origin_url": str(origin_url or ""),
            "action_url": str(action_url or origin_url or ""),
            "username_element": str(user_el or ""),
            "username": str(user_val or ""),
            "password_element": str(pass_el or ""),
            "password": password,
            "signon_realm": str(signon or ""),
        },
    }


def _extract_passwords(
    src_db: Path,
    snap_db: Path,
    *,
    aes_key: bytes,
    emit: Callable[[dict[str, Any]], None],
) -> TypeOutcome:
    outcome = TypeOutcome()
    if not snapshot_sqlite_with_sidecars(src_db, snap_db):
        return outcome
    conn = sqlite3.connect(str(snap_db))
    try:
        version = _read_sqlite_schema_version(conn)
        if version is not None and version > LOGIN_DATA_SCHEMA_VERSION:
            outcome.fail(REASON_SCHEMA_NEWER)
            return outcome
        cols = _table_columns(conn, "logins")
        if not {"origin_url", "username_value", "password_value", "signon_realm"}.issubset(cols):
            outcome.fail(REASON_INVALID_SOURCE)
            return outcome
        where = "WHERE blacklisted_by_user = 0" if "blacklisted_by_user" in cols else ""
        optional_exprs = (
            ("action_url", "origin_url AS action_url"),
            ("username_element", "'' AS username_element"),
            ("password_element", "'' AS password_element"),
        )
        select_cols = [
            "origin_url",
            optional_exprs[0][0] if optional_exprs[0][0] in cols else optional_exprs[0][1],
            optional_exprs[1][0] if optional_exprs[1][0] in cols else optional_exprs[1][1],
            "username_value",
            optional_exprs[2][0] if optional_exprs[2][0] in cols else optional_exprs[2][1],
            "password_value",
            "signon_realm",
        ]
        for row in conn.execute(f"SELECT {', '.join(select_cols)} FROM logins {where}").fetchall():
            try:
                emit(_password_row_to_record(row, aes_key=aes_key))
                outcome.ok()
            except RecordDecryptError as exc:
                outcome.fail(exc.reason)
    finally:
        conn.close()
    return outcome


def _extract_history(
    src_db: Path,
    snap_db: Path,
    *,
    emit: Callable[[dict[str, Any]], None],
) -> TypeOutcome:
    outcome = TypeOutcome()
    if not snapshot_sqlite_with_sidecars(src_db, snap_db):
        return outcome
    conn = sqlite3.connect(str(snap_db))
    try:
        version = _read_sqlite_schema_version(conn)
        if version is not None and version > HISTORY_SCHEMA_VERSION:
            outcome.fail(REASON_SCHEMA_NEWER)
            return outcome
        cols = _table_columns(conn, "urls")
        if "url" not in cols:
            outcome.fail(REASON_INVALID_SOURCE)
            return outcome
        select_cols = [
            "url",
            "title" if "title" in cols else "'' AS title",
            "visit_count" if "visit_count" in cols else "1 AS visit_count",
            "last_visit_time" if "last_visit_time" in cols else "0 AS last_visit_time",
        ]
        for url, title, visits, last_visit in conn.execute(
            f"SELECT {', '.join(select_cols)} FROM urls"
        ).fetchall():
            url_str = str(url or "").strip()
            if not url_str:
                continue
            emit(
                {
                    "type": TYPE_HISTORY,
                    "data": {
                        "url": url_str,
                        "title": str(title or ""),
                        "visit_count": max(1, int(visits or 1)),
                        "last_visit_time": int(last_visit or 0),
                    },
                }
            )
            outcome.ok()
    finally:
        conn.close()
    return outcome


def _extract_bookmarks(
    src_file: Path,
    snap_file: Path,
    *,
    emit: Callable[[dict[str, Any]], None],
) -> TypeOutcome:
    outcome = TypeOutcome()
    if not snapshot_optional_file(src_file, snap_file):
        return outcome
    try:
        doc = json.loads(snap_file.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        outcome.fail(REASON_INVALID_SOURCE)
        return outcome
    roots = doc.get("roots") if isinstance(doc, dict) else None
    if not isinstance(roots, dict):
        outcome.fail(REASON_INVALID_SOURCE)
        return outcome

    def _walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if node.get("type") == "url":
            url = str(node.get("url") or "").strip()
            if url:
                emit(
                    {
                        "type": TYPE_BOOKMARKS,
                        "data": {
                            "url": url,
                            "title": str(node.get("name") or url),
                            "date_added": str(node.get("date_added") or "0"),
                        },
                    }
                )
                outcome.ok()
            return
        for child in node.get("children") or []:
            _walk(child)

    for root_node in roots.values():
        _walk(root_node)
    return outcome


def _extract_preferences(
    src_file: Path,
    snap_file: Path,
    *,
    emit: Callable[[dict[str, Any]], None],
) -> TypeOutcome:
    outcome = TypeOutcome()
    if not snapshot_optional_file(src_file, snap_file):
        return outcome
    try:
        doc = json.loads(snap_file.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        outcome.fail(REASON_INVALID_SOURCE)
        return outcome
    if not isinstance(doc, dict):
        outcome.fail(REASON_INVALID_SOURCE)
        return outcome
    intl = doc.get("intl") if isinstance(doc.get("intl"), dict) else {}
    for subkey in ("accept_languages", "charset_default"):
        full_key = f"intl.{subkey}"
        val = intl.get(subkey)
        if full_key in SAFE_PREFERENCE_KEYS and isinstance(val, (str, int, float, bool)) and val != "":
            emit({"type": TYPE_PREFERENCES, "data": {"key": full_key, "value": val}})
            outcome.ok()
    dsp = doc.get("default_search_provider")
    if isinstance(dsp, dict) and dsp.get("search_url"):
        emit({"type": TYPE_PREFERENCES, "data": {"key": "default_search_provider", "value": dsp}})
        outcome.ok()
    return outcome


def _extract_local_storage(
    src_dir: Path,
    snap_dir: Path,
    *,
    emit: Callable[[dict[str, Any]], None],
) -> TypeOutcome:
    outcome = TypeOutcome()
    if not snapshot_leveldb_dir(src_dir, snap_dir):
        return outcome
    items, failures = extract_local_storage(snap_dir)
    for item in items:
        emit({"type": TYPE_LOCAL_STORAGE, "data": item})
        outcome.ok()
    for reason in failures:
        outcome.fail(reason)
    return outcome


def _extract_indexed_db(
    src_root: Path,
    snap_root: Path,
    *,
    emit: Callable[[dict[str, Any]], None],
) -> TypeOutcome:
    outcome = TypeOutcome()
    if not src_root.is_dir():
        return outcome
    snap_root.mkdir(parents=True, exist_ok=True)
    os.chmod(snap_root, 0o700)
    for child in sorted(src_root.iterdir()):
        if not child.is_dir() or not child.name.endswith(".indexeddb.leveldb"):
            continue
        if origin_from_idb_dir_name(child.name) is None:
            continue
        snapshot_leveldb_dir(child, snap_root / child.name)
    items, failures = extract_indexed_db_root(snap_root)
    for item in items:
        emit({"type": TYPE_INDEXED_DB, "data": item})
        outcome.ok()
    for reason in failures:
        outcome.fail(reason)
    return outcome


def _read_single_keychain_aes(
    summary: ExportBuildSummary,
    provider: KeychainSecretProvider,
) -> bytes | None:
    summary.keychain_accessed = True
    secret_buf: bytearray | None = None
    try:
        secret_buf = provider.read_secret()
        return derive_macos_chrome_key(secret_buf)
    except KeychainDeniedError:
        summary.key_denied = True
        return None
    finally:
        if secret_buf is not None:
            wipe_bytearray(secret_buf)


def _authorize_encrypted_key(
    options: ExportOptions,
    selected: tuple[str, ...],
    summary: ExportBuildSummary,
    provider: KeychainSecretProvider,
    prompter: Callable[[str], bool],
) -> tuple[bytes | None, bool, bool]:
    confirmed_passwords = False
    if TYPE_PASSWORDS in selected:
        confirmed_passwords = bool(
            options.confirm_passwords
            or (
                options.interactive
                and prompter("Confirm reading & exporting saved passwords from Chrome Login Data (explicit second confirmation)?")
            )
        )
        if not confirmed_passwords:
            summary.outcomes[TYPE_PASSWORDS] = TypeOutcome(failed=1, reasons={REASON_KEY_DENIED: 1})
    summary.passwords_confirmed = confirmed_passwords

    want_cookies = TYPE_COOKIES in selected
    want_passwords = TYPE_PASSWORDS in selected and confirmed_passwords
    if not (want_cookies or want_passwords):
        return None, want_cookies, want_passwords

    svc = getattr(provider, "service", "Chrome Safe Storage")
    kc_confirmed = options.confirm_keychain or (
        options.interactive and prompter(f"Allow reading macOS Keychain item {svc} once?")
    )
    if not kc_confirmed:
        summary.key_denied = True
        aes_key: bytes | None = None
    else:
        aes_key = _read_single_keychain_aes(summary, provider)

    if aes_key is None:
        if want_cookies:
            summary.outcomes[TYPE_COOKIES] = TypeOutcome(failed=1, reasons={REASON_KEY_DENIED: 1})
        if want_passwords:
            summary.outcomes[TYPE_PASSWORDS] = TypeOutcome(failed=1, reasons={REASON_KEY_DENIED: 1})
    return aes_key, want_cookies, want_passwords


def _run_extractors(
    prof: ChromeProfileInfo,
    snap_dir: Path,
    selected: tuple[str, ...],
    summary: ExportBuildSummary,
    *,
    aes_key: bytes | None,
    want_cookies: bool,
    want_passwords: bool,
    emit: Callable[[dict[str, Any]], None],
) -> None:
    if want_cookies and aes_key is not None:
        summary.outcomes[TYPE_COOKIES] = _extract_cookies(
            prof.profile_dir / "Cookies", snap_dir / "Cookies", aes_key=aes_key, emit=emit
        )
    if want_passwords and aes_key is not None:
        summary.outcomes[TYPE_PASSWORDS] = _extract_passwords(
            prof.profile_dir / "Login Data", snap_dir / "Login Data", aes_key=aes_key, emit=emit
        )
    unencrypted_handlers: tuple[tuple[str, Callable[[Callable[[dict[str, Any]], None]], TypeOutcome]], ...] = (
        (
            TYPE_LOCAL_STORAGE,
            lambda fn: _extract_local_storage(
                prof.profile_dir / "Local Storage" / "leveldb", snap_dir / "local_storage_leveldb", emit=fn
            ),
        ),
        (
            TYPE_INDEXED_DB,
            lambda fn: _extract_indexed_db(
                prof.profile_dir / "IndexedDB", snap_dir / "indexed_db", emit=fn
            ),
        ),
        (
            TYPE_BOOKMARKS,
            lambda fn: _extract_bookmarks(prof.profile_dir / "Bookmarks", snap_dir / "Bookmarks", emit=fn),
        ),
        (
            TYPE_HISTORY,
            lambda fn: _extract_history(prof.profile_dir / "History", snap_dir / "History", emit=fn),
        ),
        (
            TYPE_PREFERENCES,
            lambda fn: _extract_preferences(prof.profile_dir / "Preferences", snap_dir / "Preferences", emit=fn),
        ),
    )
    for dtype, runner in unencrypted_handlers:
        if dtype in selected:
            summary.outcomes[dtype] = runner(emit)


def build_import_bundle(
    options: ExportOptions,
    *,
    workspace: SecureSnapshotWorkspace,
    bundle_path: Path,
    keychain_provider: KeychainSecretProvider | None = None,
    prompt_confirm: Callable[[str], bool] | None = None,
) -> ExportBuildSummary:
    """Snapshot a macOS Chrome profile read-only and write a 0600 ImportBundle NDJSON."""
    prof: ChromeProfileInfo = resolve_chrome_profile(options.user_data_dir, options.profile_selector)
    selected = tuple(dict.fromkeys(options.selected_types))
    for item in selected:
        if item not in EXPORTABLE_TYPES:
            raise ExporterError(f"unsupported export type: {item}", reason=REASON_UNSUPPORTED_TYPE)

    source_meta = {
        "browser": "chrome",
        "profile_identifier": prof.profile_identifier,
        "platform": "macos",
        "chrome_version": prof.chrome_version,
    }
    summary = ExportBuildSummary(source=source_meta, selected_types=list(selected))
    prompter = prompt_confirm or _default_prompt
    provider = keychain_provider or MacosSecurityKeychainProvider()
    aes_key, want_cookies, want_passwords = _authorize_encrypted_key(
        options, selected, summary, provider, prompter
    )

    snap_dir = workspace.subdir("snapshot")
    fd = workspace.open_private_file(bundle_path)
    try:
        header = {"format": BUNDLE_FORMAT, "version": BUNDLE_VERSION, "source": source_meta}
        os.write(fd, (json.dumps(header, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))

        def _emit(record: dict[str, Any]) -> None:
            line = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
            os.write(fd, line)
            summary.record_count += 1

        _run_extractors(
            prof,
            snap_dir,
            selected,
            summary,
            aes_key=aes_key,
            want_cookies=want_cookies,
            want_passwords=want_passwords,
            emit=_emit,
        )
    finally:
        try:
            os.close(fd)
        finally:
            if bundle_path.exists():
                try:
                    os.chmod(bundle_path, 0o600)
                except FileNotFoundError:
                    pass
    return summary


def _validate_loopback_url(url: str) -> urllib.parse.SplitResult:
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").strip().lower()
    if parsed.scheme not in {"http", "https"} or host not in _LOOPBACK_HOSTS or not parsed.port:
        raise ExporterError(
            "import URL must target loopback http(s)://<loopback>:<port>/...",
            reason=REASON_INVALID_SOURCE,
        )
    return parsed


def _read_secret_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ExporterError(f"cannot read credential file: {path}", reason=REASON_KEY_DENIED) from exc


def _resolve_import_token(options: ExportOptions) -> str | None:
    if options.import_token_file is None:
        return None
    tok = _read_secret_file(options.import_token_file)
    if not tok:
        raise ExporterError(
            f"import token file is empty: {options.import_token_file}",
            reason=REASON_KEY_DENIED,
        )
    return tok


def _admin_login(control_url: str, password_file: Path | None) -> tuple[str, str, str]:
    parsed = _validate_loopback_url(control_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if password_file is not None:
        password = _read_secret_file(password_file)
        if not password:
            raise ExporterError(
                f"admin password file is empty: {password_file}",
                reason=REASON_KEY_DENIED,
            )
    elif sys.stdin.isatty():
        password = getpass.getpass("cbrowser admin password: ").strip()
    else:
        raise ExporterError("missing --import-token-file or --password-file", reason=REASON_KEY_DENIED)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f"{origin}/api/v1/auth/login",
        data=json.dumps({"password": password}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Origin": origin},
        method="POST",
    )
    try:
        with opener.open(req, timeout=15.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            cookies = "; ".join(c.split(";", 1)[0] for c in (resp.headers.get_all("Set-Cookie") or []))
            return cookies, str(payload.get("csrf_token") or ""), origin
    except Exception as exc:
        raise ExporterError("control-plane login failed", reason=REASON_KEY_DENIED) from exc


def _build_import_query_params(
    options: ExportOptions,
    *,
    include_passwords: bool,
) -> dict[str, str]:
    query_params: dict[str, str] = {
        "target": options.target,
        "binding_policy": options.binding_policy,
        "idempotency_key": options.idempotency_key or f"exp_{secrets.token_hex(12)}",
    }
    optional_str = (
        ("profile_id", options.profile_id),
        ("name", options.name),
        ("group_id", options.group_id),
        ("proxy_id", options.proxy_id),
        ("platform", options.platform),
        ("font_set_id", options.font_set_id),
    )
    for k, v in optional_str:
        if v:
            query_params[k] = v
    if options.direct_egress_confirmed:
        query_params["direct_egress_confirmed"] = "true"
    if TYPE_HISTORY in options.selected_types:
        query_params["include_history"] = "true"
    if include_passwords:
        query_params["include_passwords"] = "true"
    if TYPE_PREFERENCES in options.selected_types:
        query_params["include_preferences"] = "true"
    return query_params


def submit_import_bundle(
    bundle_path: Path,
    options: ExportOptions,
    *,
    include_passwords: bool | None = None,
) -> tuple[int, dict[str, Any]]:
    """Stream an ImportBundle NDJSON file to the loopback import endpoint."""
    parsed = _validate_loopback_url(options.import_url)
    pw_flag = (
        include_passwords
        if include_passwords is not None
        else bool(TYPE_PASSWORDS in options.selected_types and options.confirm_passwords)
    )
    query_params = _build_import_query_params(options, include_passwords=pw_flag)
    headers: dict[str, str] = {
        "Host": parsed.netloc,
        "Content-Type": "application/x-ndjson",
        "Content-Length": str(bundle_path.stat().st_size),
    }
    import_token = _resolve_import_token(options)
    if import_token:
        headers["X-Import-Token"] = import_token
    elif options.session_headers is not None:
        cookie_hdr, csrf_tok, origin = options.session_headers
        headers["Cookie"] = cookie_hdr
        headers["X-CSRF-Token"] = csrf_tok
        headers["Origin"] = origin
    else:
        cookie_hdr, csrf_tok, origin = _admin_login(options.control_url, options.password_file)
        headers["Cookie"] = cookie_hdr
        headers["X-CSRF-Token"] = csrf_tok
        headers["Origin"] = origin

    path_with_query = f"{parsed.path or '/api/v1/import-jobs'}?{urllib.parse.urlencode(query_params)}"
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(parsed.hostname or "127.0.0.1", parsed.port, timeout=120.0)
    try:
        conn.putrequest("POST", path_with_query, skip_host=True)
        for h_key, h_val in headers.items():
            conn.putheader(h_key, h_val)
        conn.endheaders()
        with bundle_path.open("rb") as fp:
            while chunk := fp.read(65536):
                conn.send(chunk)
        resp = conn.getresponse()
        raw = resp.read()
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {"error": "invalid_response", "status": resp.status}
        return resp.status, body
    except (OSError, http.client.HTTPException) as exc:
        raise ExporterError(
            "failed to connect to cbrowser loopback import endpoint",
            reason=REASON_INVALID_SOURCE,
        ) from exc
    finally:
        conn.close()


def run_export(
    options: ExportOptions,
    *,
    keychain_provider: KeychainSecretProvider | None = None,
    prompt_confirm: Callable[[str], bool] | None = None,
    workspace_parent: Path | None = None,
) -> dict[str, Any]:
    """Run snapshot -> decrypt/extract -> loopback submit inside a clean 0700/0600 sandbox."""
    with SecureSnapshotWorkspace(parent=workspace_parent) as ws:
        bundle_path = ws.root / "import_bundle.ndjson"
        build_summary = build_import_bundle(
            options,
            workspace=ws,
            bundle_path=bundle_path,
            keychain_provider=keychain_provider,
            prompt_confirm=prompt_confirm,
        )
        result: dict[str, Any] = {
            "export": build_summary.to_dict(),
            "submitted": False,
        }
        all_failed = build_summary.record_count == 0 and any(
            o.failed > 0 for o in build_summary.outcomes.values()
        )
        if options.submit:
            if all_failed:
                result["submit_skipped_reason"] = "no_records_exported"
            else:
                status_code, response_body = submit_import_bundle(
                    bundle_path,
                    options,
                    include_passwords=build_summary.passwords_confirmed,
                )
                result["submitted"] = status_code in (200, 201, 202)
                result["http_status"] = status_code
                result["response"] = response_body
        return result


def build_cli_parser(prog: str = "python3 -m cbrowser.chrome_exporter") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Read-only macOS host Chrome profile discovery, decrypting exporter, and loopback submitter.",
    )
    add_chrome_exporter_subparsers(parser.add_subparsers(dest="command", required=True))
    return parser


def add_chrome_exporter_subparsers(sub: argparse._SubParsersAction[Any]) -> None:
    p_disc = sub.add_parser("discover", help="List macOS Google Chrome profiles without modifying them")
    p_disc.add_argument("--chrome-user-data-dir", type=Path, help="Override Google Chrome User Data path")
    p_disc.add_argument("--json", action="store_true", help="Emit JSON output")

    p_exp = sub.add_parser("export", help="Read-only snapshot, decrypt, and submit Chrome ImportBundle")
    p_exp.add_argument("--chrome-user-data-dir", type=Path, help="Override Google Chrome User Data path")
    p_exp.add_argument("--profile", dest="profile_selector", help="Chrome profile directory or display name")
    p_exp.add_argument(
        "--types",
        nargs="+",
        choices=EXPORTABLE_TYPES,
        help=f"Data types to export (default: {' '.join(DEFAULT_SELECTED_TYPES)})",
    )
    p_exp.add_argument("--include-history", action="store_true", help="Include Chrome history URLs")
    p_exp.add_argument(
        "--include-passwords",
        action="store_true",
        help="Include saved passwords (requires --confirm-passwords or separate confirmation)",
    )
    p_exp.add_argument("--no-cookies", action="store_true")
    p_exp.add_argument("--no-local-storage", action="store_true")
    p_exp.add_argument("--no-indexed-db", action="store_true")
    p_exp.add_argument("--no-bookmarks", action="store_true")
    p_exp.add_argument("--no-preferences", action="store_true")
    p_exp.add_argument("--confirm-keychain", action="store_true", help="Explicitly confirm Keychain read")
    p_exp.add_argument(
        "--confirm-passwords",
        action="store_true",
        help="Explicit separate confirmation to include saved passwords",
    )
    p_exp.add_argument("--interactive", action="store_true", help="Allow interactive prompts on TTY")
    p_exp.add_argument(
        "--target",
        choices=("existing", "new"),
        default=None,
        help="existing=write into one stopped environment; new=create one (auto-selected from --env/--profile-id)",
    )
    p_exp.add_argument(
        "--env",
        dest="env_selector",
        help="Target existing environment selector (prf_ id, #<display_number>, or unique name); implies --target existing",
    )
    p_exp.add_argument("--profile-id", help="Target cbrowser profile_id when --target existing")
    p_exp.add_argument("--name", help="New cbrowser profile name when --target new")
    p_exp.add_argument("--group-id")
    p_exp.add_argument("--proxy-id")
    p_exp.add_argument("--direct-egress-confirmed", action="store_true")
    p_exp.add_argument("--platform", choices=("windows", "macos"), default="macos")
    p_exp.add_argument("--font-set-id")
    p_exp.add_argument("--binding-policy", choices=sorted(BINDING_POLICIES), default=BINDING_POLICY_REJECT)
    p_exp.add_argument("--idempotency-key")
    p_exp.add_argument("--import-url", default=DEFAULT_IMPORT_URL)
    p_exp.add_argument("--control-url", default=None)
    p_exp.add_argument("--base-url", dest="base_url", default=None, help="Alias for --control-url")
    p_exp.add_argument(
        "--import-token-file",
        type=Path,
        help="Path to file (0600) containing single-use cimp_ import token",
    )
    p_exp.add_argument(
        "--password-file",
        type=Path,
        help="Path to file (0600) containing admin password when not using import token",
    )
    p_exp.add_argument("--no-submit", action="store_true", help="Extract & validate without uploading")
    p_exp.add_argument("--dry-run", action="store_true", help="Snapshot/extract/validate only; do not submit")
    p_exp.add_argument("--wait", dest="wait_for_job", action="store_true", default=None, help="Wait for job terminal state")
    p_exp.add_argument("--no-wait", dest="wait_for_job", action="store_false", help="Do not wait for job completion")
    p_exp.add_argument("--wait-timeout", type=float, default=600.0, help="Seconds to wait for job completion (default 600)")


def resolve_selected_types(args: argparse.Namespace) -> tuple[str, ...]:
    if getattr(args, "types", None):
        chosen = list(args.types)
    else:
        chosen = list(DEFAULT_SELECTED_TYPES)
    for flag, tname in (
        ("no_cookies", TYPE_COOKIES),
        ("no_local_storage", TYPE_LOCAL_STORAGE),
        ("no_indexed_db", TYPE_INDEXED_DB),
        ("no_bookmarks", TYPE_BOOKMARKS),
        ("no_preferences", TYPE_PREFERENCES),
    ):
        if getattr(args, flag, False) and tname in chosen:
            chosen.remove(tname)
    if getattr(args, "include_history", False) and TYPE_HISTORY not in chosen:
        chosen.append(TYPE_HISTORY)
    if getattr(args, "include_passwords", False) and TYPE_PASSWORDS not in chosen:
        chosen.append(TYPE_PASSWORDS)
    return tuple(chosen)


_resolve_selected_types = resolve_selected_types


def prompt_interactive_profile(profiles: list[ChromeProfileInfo]) -> str:
    sys.stderr.write("Available Chrome profiles:\n")
    for idx, prof in enumerate(profiles, start=1):
        marker = " (last used)" if prof.last_used else ""
        sys.stderr.write(f"  [{idx}] {prof.profile_identifier}: {prof.display_name}{marker}\n")
    sys.stderr.write("Select profile index or name [1]: ")
    sys.stderr.flush()
    raw = sys.stdin.readline().strip() or "1"
    if raw.isdigit():
        i = int(raw)
        if 1 <= i <= len(profiles):
            return profiles[i - 1].profile_identifier
    return raw


_prompt_interactive_profile = prompt_interactive_profile


def _handle_discover_cli(args: argparse.Namespace) -> int:
    try:
        profiles = discover_chrome_profiles(getattr(args, "chrome_user_data_dir", None))
    except ChromeSnapshotError as exc:
        sys.stdout.write(json.dumps({"error": exc.reason, "detail": str(exc)}, ensure_ascii=False) + "\n")
        return 2
    if getattr(args, "json", False):
        sys.stdout.write(json.dumps({"profiles": [p.to_dict() for p in profiles]}, ensure_ascii=False, indent=2) + "\n")
    else:
        for p in profiles:
            sys.stdout.write(f"{p.profile_identifier}\t{p.display_name}\t{p.chrome_version}\n")
    return 0


def _build_export_options_from_cli(args: argparse.Namespace) -> ExportOptions:
    selected_types = resolve_selected_types(args)
    selector = getattr(args, "profile_selector", None)
    if not selector and getattr(args, "interactive", False) and sys.stdin.isatty():
        profiles = discover_chrome_profiles(getattr(args, "chrome_user_data_dir", None))
        selector = prompt_interactive_profile(profiles)
    effective_target = getattr(args, "target", None) or (
        "existing" if (getattr(args, "env_selector", None) or getattr(args, "profile_id", None)) else "new"
    )
    effective_control_url = (
        getattr(args, "base_url", None)
        or getattr(args, "control_url", None)
        or os.environ.get("CBROWSER_BASE_URL")
        or DEFAULT_CONTROL_URL
    )
    do_submit = not (bool(getattr(args, "no_submit", False)) or bool(getattr(args, "dry_run", False)))
    return ExportOptions(
        user_data_dir=getattr(args, "chrome_user_data_dir", None),
        profile_selector=selector,
        selected_types=selected_types,
        target=effective_target,
        profile_id=getattr(args, "profile_id", None) or getattr(args, "env_selector", None),
        name=args.name,
        group_id=args.group_id,
        proxy_id=args.proxy_id,
        direct_egress_confirmed=bool(args.direct_egress_confirmed),
        platform=args.platform,
        font_set_id=args.font_set_id,
        binding_policy=args.binding_policy,
        idempotency_key=args.idempotency_key,
        confirm_keychain=bool(args.confirm_keychain),
        confirm_passwords=bool(args.confirm_passwords),
        interactive=bool(args.interactive),
        import_url=args.import_url,
        control_url=effective_control_url,
        import_token_file=args.import_token_file,
        password_file=args.password_file,
        submit=do_submit,
    )


def _handle_export_cli(
    args: argparse.Namespace,
    *,
    keychain_provider: KeychainSecretProvider | None = None,
    prompt_confirm: Callable[[str], bool] | None = None,
) -> int:
    try:
        options = _build_export_options_from_cli(args)
        res = run_export(
            options,
            keychain_provider=keychain_provider,
            prompt_confirm=prompt_confirm,
        )
    except (ChromeSnapshotError, ExporterError) as exc:
        sys.stdout.write(json.dumps({"error": exc.reason, "detail": str(exc)}, ensure_ascii=False) + "\n")
        return 2
    sys.stdout.write(json.dumps(res, ensure_ascii=False, indent=2) + "\n")
    return 1 if (options.submit and not res.get("submitted")) else 0


def handle_cli_args(
    args: argparse.Namespace,
    *,
    keychain_provider: KeychainSecretProvider | None = None,
    prompt_confirm: Callable[[str], bool] | None = None,
) -> int:
    cmd = getattr(args, "command", None)
    if cmd == "discover":
        return _handle_discover_cli(args)
    if cmd == "export":
        return _handle_export_cli(
            args,
            keychain_provider=keychain_provider,
            prompt_confirm=prompt_confirm,
        )
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = build_cli_parser()
    args = parser.parse_args(argv)
    return handle_cli_args(args)


if __name__ == "__main__":
    raise SystemExit(main())
