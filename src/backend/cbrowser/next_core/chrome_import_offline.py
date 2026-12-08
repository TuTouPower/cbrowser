"""Offline Chrome profile writers: Cookies, Bookmarks, History, Login Data, Preferences.

``Login Data`` is stamped ``meta.version = 0`` so a real Chromium engine runs its
own forward migration rather than trusting an incomplete hand-written schema
(see review f0009). ``History`` is the exception: Chromium's 0 -> 70 migration
drops every ``urls`` row, so the writer emits the complete v70 schema and
stamps ``meta.version = 70`` directly (review f0014).
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any, Iterator

from .chrome_import_bundle import (
    COOKIES_SCHEMA_VERSION,
    HISTORY_SCHEMA_VERSION,
    LOGIN_DATA_SCHEMA_VERSION,
    MIGRATE_ON_FIRST_LAUNCH_VERSION,
    REASON_DECRYPT_FAILED,
    REASON_DUPLICATE,
    REASON_INVALID_SOURCE,
    REASON_KEY_DENIED,
    REASON_UNSUPPORTED_PREFERENCE,
    REASON_UNSUPPORTED_TYPE,
    SAFE_PREFERENCE_KEYS,
    ImportAbort,
    RecordError,
    TypeOutcome,
)
from .storage_cow import atomic_write_bytes


def _chrome_time_us(moment: float | None = None) -> int:
    base = time.time() if moment is None else moment
    return int((base + 11644473600) * 1_000_000)


def _default_profile_dir(profile_dir: Path) -> Path:
    return profile_dir / "Default"


COOKIES_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta(key LONGVARCHAR NOT NULL UNIQUE PRIMARY KEY, value LONGVARCHAR);
INSERT OR REPLACE INTO meta(key, value) VALUES('version', '{COOKIES_SCHEMA_VERSION}');
INSERT OR REPLACE INTO meta(key, value) VALUES('last_compatible_version', '{COOKIES_SCHEMA_VERSION}');
CREATE TABLE IF NOT EXISTS cookies(
    creation_utc INTEGER NOT NULL,
    host_key TEXT NOT NULL,
    top_frame_site_key TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    value TEXT NOT NULL DEFAULT '',
    encrypted_value BLOB NOT NULL DEFAULT X'',
    path TEXT NOT NULL,
    expires_utc INTEGER NOT NULL DEFAULT 0,
    is_secure INTEGER NOT NULL DEFAULT 0,
    is_httponly INTEGER NOT NULL DEFAULT 0,
    last_access_utc INTEGER NOT NULL DEFAULT 0,
    has_expires INTEGER NOT NULL DEFAULT 1,
    is_persistent INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 1,
    samesite INTEGER NOT NULL DEFAULT -1,
    source_scheme INTEGER NOT NULL DEFAULT 0,
    source_port INTEGER NOT NULL DEFAULT -1,
    last_update_utc INTEGER NOT NULL DEFAULT 0,
    source_type INTEGER NOT NULL DEFAULT 0,
    has_cross_site_ancestor INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS cookies_unique_index
    ON cookies(host_key, top_frame_site_key, name, path);
CREATE INDEX IF NOT EXISTS is_secure ON cookies(is_secure);
CREATE INDEX IF NOT EXISTS domain ON cookies(host_key);
"""

# Complete Chromium History v70 schema captured empirically from a throwaway
# Chrome profile (``--user-data-dir`` under ``.scratch/``). Writing the full
# schema and stamping ``meta.version=70`` lets the target engine open the DB
# without running its 0 -> 70 migration, which would otherwise wipe ``urls``
# (review f0014). ``sqlite_sequence`` is intentionally omitted: SQLite creates
# it automatically for ``AUTOINCREMENT`` columns and rejects an explicit DDL.
HISTORY_LAST_COMPATIBLE_VERSION = 16
HISTORY_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta(key LONGVARCHAR NOT NULL UNIQUE PRIMARY KEY, value LONGVARCHAR);
INSERT OR REPLACE INTO meta(key, value) VALUES('version', '{HISTORY_SCHEMA_VERSION}');
INSERT OR REPLACE INTO meta(key, value) VALUES('last_compatible_version', '{HISTORY_LAST_COMPATIBLE_VERSION}');
CREATE TABLE IF NOT EXISTS urls(id INTEGER PRIMARY KEY AUTOINCREMENT,url LONGVARCHAR,title LONGVARCHAR,visit_count INTEGER DEFAULT 0 NOT NULL,typed_count INTEGER DEFAULT 0 NOT NULL,last_visit_time INTEGER NOT NULL,hidden INTEGER DEFAULT 0 NOT NULL);
CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY AUTOINCREMENT,url INTEGER NOT NULL,visit_time INTEGER NOT NULL,from_visit INTEGER,external_referrer_url TEXT,transition INTEGER DEFAULT 0 NOT NULL,segment_id INTEGER,visit_duration INTEGER DEFAULT 0 NOT NULL,incremented_omnibox_typed_score BOOLEAN DEFAULT FALSE NOT NULL,opener_visit INTEGER,originator_cache_guid TEXT,originator_visit_id INTEGER,originator_from_visit INTEGER,originator_opener_visit INTEGER,is_known_to_sync BOOLEAN DEFAULT FALSE NOT NULL,consider_for_ntp_most_visited BOOLEAN DEFAULT FALSE NOT NULL,visited_link_id INTEGER DEFAULT 0 NOT NULL,app_id TEXT);
CREATE TABLE IF NOT EXISTS visit_source(id INTEGER PRIMARY KEY,source INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS visits_url_index ON visits (url);
CREATE INDEX IF NOT EXISTS visits_from_index ON visits (from_visit);
CREATE INDEX IF NOT EXISTS visits_time_index ON visits (visit_time);
CREATE INDEX IF NOT EXISTS visits_originator_id_index ON visits (originator_visit_id);
CREATE TABLE IF NOT EXISTS keyword_search_terms (keyword_id INTEGER NOT NULL,url_id INTEGER NOT NULL,term LONGVARCHAR NOT NULL,normalized_term LONGVARCHAR NOT NULL);
CREATE INDEX IF NOT EXISTS keyword_search_terms_index1 ON keyword_search_terms (keyword_id, normalized_term);
CREATE INDEX IF NOT EXISTS keyword_search_terms_index2 ON keyword_search_terms (url_id);
CREATE INDEX IF NOT EXISTS keyword_search_terms_index3 ON keyword_search_terms (term);
CREATE TABLE IF NOT EXISTS downloads (id INTEGER PRIMARY KEY,guid VARCHAR NOT NULL,current_path LONGVARCHAR NOT NULL,target_path LONGVARCHAR NOT NULL,start_time INTEGER NOT NULL,received_bytes INTEGER NOT NULL,total_bytes INTEGER NOT NULL,state INTEGER NOT NULL,danger_type INTEGER NOT NULL,interrupt_reason INTEGER NOT NULL,hash BLOB NOT NULL,end_time INTEGER NOT NULL,opened INTEGER NOT NULL,last_access_time INTEGER NOT NULL,transient INTEGER NOT NULL,referrer VARCHAR NOT NULL,site_url VARCHAR NOT NULL,embedder_download_data VARCHAR NOT NULL,tab_url VARCHAR NOT NULL,tab_referrer_url VARCHAR NOT NULL,http_method VARCHAR NOT NULL,by_ext_id VARCHAR NOT NULL,by_ext_name VARCHAR NOT NULL,by_web_app_id VARCHAR NOT NULL,etag VARCHAR NOT NULL,last_modified VARCHAR NOT NULL,mime_type VARCHAR(255) NOT NULL,original_mime_type VARCHAR(255) NOT NULL);
CREATE TABLE IF NOT EXISTS downloads_url_chains (id INTEGER NOT NULL,chain_index INTEGER NOT NULL,url LONGVARCHAR NOT NULL, PRIMARY KEY (id, chain_index) );
CREATE TABLE IF NOT EXISTS downloads_slices (download_id INTEGER NOT NULL,offset INTEGER NOT NULL,received_bytes INTEGER NOT NULL,finished INTEGER NOT NULL DEFAULT 0,PRIMARY KEY (download_id, offset) );
CREATE TABLE IF NOT EXISTS segments (id INTEGER PRIMARY KEY,name VARCHAR,url_id INTEGER NON NULL);
CREATE INDEX IF NOT EXISTS segments_name ON segments(name);
CREATE INDEX IF NOT EXISTS segments_url_id ON segments(url_id);
CREATE TABLE IF NOT EXISTS segment_usage (id INTEGER PRIMARY KEY,segment_id INTEGER NOT NULL,time_slot INTEGER NOT NULL,visit_count INTEGER DEFAULT 0 NOT NULL);
CREATE INDEX IF NOT EXISTS segment_usage_time_slot_segment_id ON segment_usage(time_slot, segment_id);
CREATE INDEX IF NOT EXISTS segments_usage_seg_id ON segment_usage(segment_id);
CREATE TABLE IF NOT EXISTS content_annotations(visit_id INTEGER PRIMARY KEY,visibility_score NUMERIC,floc_protected_score NUMERIC,categories VARCHAR,page_topics_model_version INTEGER,annotation_flags INTEGER NOT NULL,entities VARCHAR,related_searches VARCHAR,search_normalized_url VARCHAR,search_terms LONGVARCHAR,alternative_title VARCHAR,page_language VARCHAR,password_state INTEGER DEFAULT 0 NOT NULL,has_url_keyed_image BOOLEAN NOT NULL);
CREATE TABLE IF NOT EXISTS context_annotations(visit_id INTEGER PRIMARY KEY,context_annotation_flags INTEGER NOT NULL,duration_since_last_visit INTEGER,page_end_reason INTEGER,total_foreground_duration INTEGER,browser_type INTEGER DEFAULT 0 NOT NULL,window_id INTEGER DEFAULT -1 NOT NULL,tab_id INTEGER DEFAULT -1 NOT NULL,task_id INTEGER DEFAULT -1 NOT NULL,root_task_id INTEGER DEFAULT -1 NOT NULL,parent_task_id INTEGER DEFAULT -1 NOT NULL,response_code INTEGER DEFAULT 0 NOT NULL);
CREATE TABLE IF NOT EXISTS clusters(cluster_id INTEGER PRIMARY KEY AUTOINCREMENT,should_show_on_prominent_ui_surfaces BOOLEAN NOT NULL,label VARCHAR NOT NULL,raw_label VARCHAR NOT NULL,triggerability_calculated BOOLEAN NOT NULL,originator_cache_guid TEXT NOT NULL,originator_cluster_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS clusters_and_visits(cluster_id INTEGER NOT NULL,visit_id INTEGER NOT NULL,score NUMERIC DEFAULT 0 NOT NULL,engagement_score NUMERIC DEFAULT 0 NOT NULL,url_for_deduping LONGVARCHAR NOT NULL,normalized_url LONGVARCHAR NOT NULL,url_for_display LONGVARCHAR NOT NULL,interaction_state INTEGER DEFAULT 0 NOT NULL,PRIMARY KEY(cluster_id,visit_id))WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS clusters_for_visit ON clusters_and_visits(visit_id);
CREATE TABLE IF NOT EXISTS cluster_keywords(cluster_id INTEGER NOT NULL,keyword VARCHAR NOT NULL,type INTEGER NOT NULL,score NUMERIC NOT NULL,collections VARCHAR NOT NULL);
CREATE INDEX IF NOT EXISTS cluster_keywords_cluster_id_index ON cluster_keywords(cluster_id);
CREATE TABLE IF NOT EXISTS cluster_visit_duplicates(visit_id INTEGER NOT NULL,duplicate_visit_id INTEGER NOT NULL,PRIMARY KEY(visit_id,duplicate_visit_id))WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS visited_links(id INTEGER PRIMARY KEY AUTOINCREMENT,link_url_id INTEGER NOT NULL,top_level_url LONGVARCHAR NOT NULL,frame_url LONGVARCHAR NOT NULL,visit_count INTEGER DEFAULT 0 NOT NULL);
CREATE INDEX IF NOT EXISTS visited_links_index ON visited_links (link_url_id, top_level_url, frame_url);
CREATE TABLE IF NOT EXISTS history_sync_metadata (storage_key INTEGER PRIMARY KEY NOT NULL, value BLOB);
CREATE TABLE IF NOT EXISTS journeys (journey_id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL, emoji TEXT, overview TEXT, short_overview TEXT, creation_time_micros INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS journeys_creation_time_idx ON journeys (creation_time_micros);
CREATE TABLE IF NOT EXISTS journey_history_entries (journey_id TEXT NOT NULL, visit_timestamp_micros INTEGER NOT NULL, PRIMARY KEY (journey_id, visit_timestamp_micros)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS journey_history_entries_timestamp_idx ON journey_history_entries (visit_timestamp_micros);
CREATE TABLE IF NOT EXISTS journey_continuation_queries (id INTEGER PRIMARY KEY, journey_id TEXT NOT NULL, title TEXT NOT NULL, prompt TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS journey_continuation_queries_journey_id_idx ON journey_continuation_queries (journey_id);
CREATE TABLE IF NOT EXISTS journey_collections (journey_id TEXT NOT NULL, position INTEGER NOT NULL, title TEXT NOT NULL, PRIMARY KEY (journey_id, position)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS journey_collection_items (journey_id TEXT NOT NULL, collection_position INTEGER NOT NULL, item_position INTEGER NOT NULL, visit_timestamp_micros INTEGER NOT NULL, PRIMARY KEY (journey_id, collection_position, item_position)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS journey_sync_metadata (storage_key TEXT PRIMARY KEY NOT NULL, value BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS urls_url_index ON urls (url);
"""

LOGIN_DATA_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta(key LONGVARCHAR NOT NULL UNIQUE PRIMARY KEY, value LONGVARCHAR);
INSERT OR REPLACE INTO meta(key, value) VALUES('version', '{MIGRATE_ON_FIRST_LAUNCH_VERSION}');
INSERT OR REPLACE INTO meta(key, value) VALUES('last_compatible_version', '{MIGRATE_ON_FIRST_LAUNCH_VERSION}');
CREATE TABLE IF NOT EXISTS logins(
    origin_url VARCHAR NOT NULL,
    action_url VARCHAR,
    username_element VARCHAR,
    username_value VARCHAR,
    password_element VARCHAR,
    password_value BLOB,
    submit_element VARCHAR,
    signon_realm VARCHAR NOT NULL,
    date_created INTEGER NOT NULL,
    blacklisted_by_user INTEGER NOT NULL,
    scheme INTEGER NOT NULL,
    password_type INTEGER,
    times_used INTEGER,
    form_data BLOB,
    display_name VARCHAR,
    icon_url VARCHAR,
    federation_url VARCHAR,
    skip_zero_click INTEGER,
    generation_upload_status INTEGER,
    possible_username_pairs BLOB,
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date_last_used INTEGER NOT NULL DEFAULT 0,
    moving_blocked_for BLOB,
    date_password_modified INTEGER NOT NULL DEFAULT 0,
    UNIQUE (origin_url, username_element, username_value, password_element, signon_realm)
);
"""

_BOOKMARK_FOLDER_TEMPLATE = {
    "bookmark_bar": {"children": [], "date_added": "0", "date_modified": "0", "id": "1", "name": "Bookmarks Bar", "type": "folder"},
    "other": {"children": [], "date_added": "0", "date_modified": "0", "id": "2", "name": "Other Bookmarks", "type": "folder"},
    "synced": {"children": [], "date_added": "0", "date_modified": "0", "id": "3", "name": "Mobile Bookmarks", "type": "folder"},
}


def _same_site_value(raw: Any) -> int:
    if isinstance(raw, bool):
        return -1
    if isinstance(raw, int):
        return int(raw)
    text = str(raw or "").strip().lower()
    return {"no_restriction": 0, "none": 0, "lax": 1, "strict": 2}.get(text, -1)


def _as_int(value: Any, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise RecordError("boolean where integer expected", reason=REASON_INVALID_SOURCE)
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RecordError("non-numeric numeric field", reason=REASON_INVALID_SOURCE) from exc


def _cookie_row(raw: dict[str, Any]) -> dict[str, Any]:
    host = str(raw.get("host_key") or raw.get("domain") or "").strip()
    if not host or "name" not in raw:
        raise RecordError("cookie is missing host_key/name", reason=REASON_INVALID_SOURCE)
    value_raw = raw.get("value")
    if value_raw is None:
        if raw.get("encrypted_value"):
            raise RecordError("cookie ciphertext requires decryption", reason=REASON_DECRYPT_FAILED)
        value_raw = ""
    scheme = str(raw.get("source_scheme") or ("https" if raw.get("secure", True) else "http")).lower()
    exp = raw.get("expires_utc")
    expires = _as_int(exp, 0) if exp is not None else 0
    has_expires = expires > 0
    # No expiry marks a session cookie: Chrome drops it on the next start, so
    # the report counts it as imported for the current session only (f0022).
    return {
        "host_key": host,
        "name": str(raw["name"]),
        "value": str(value_raw),
        "path": str(raw.get("path") or "/"),
        "expires_utc": expires,
        "has_expires": 1 if has_expires else 0,
        "is_persistent": 1 if has_expires else 0,
        "is_secure": 1 if raw.get("secure", raw.get("is_secure", True)) else 0,
        "is_httponly": 1 if raw.get("http_only", raw.get("is_httponly", False)) else 0,
        "samesite": _same_site_value(raw.get("same_site", raw.get("samesite"))),
        "source_scheme": 2 if scheme == "https" else 1,
        "source_port": _as_int(raw.get("source_port"), 443 if scheme == "https" else 80),
    }


def _open_existing_db(path: Path, required_table: str) -> sqlite3.Connection | None:
    if not path.is_file():
        return None
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (required_table,)
        ).fetchone()
    except sqlite3.DatabaseError:
        conn.close()
        return None
    if row is None:
        conn.close()
        return None
    return conn


def _create_db(path: Path, schema: str) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript(schema)
    return conn


def write_cookies_offline(profile_dir: Path, records: Iterator[dict[str, Any]]) -> TypeOutcome:
    outcome = TypeOutcome()
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    for raw in records:
        try:
            row = _cookie_row(raw)
        except (RecordError, ValueError, TypeError) as exc:
            outcome.fail(getattr(exc, "reason", REASON_INVALID_SOURCE))
            continue
        key = (row["host_key"], row["name"], row["path"])
        if key in rows:
            outcome.skip(REASON_DUPLICATE)
        rows[key] = row
    if not rows:
        return outcome
    db_path = _default_profile_dir(profile_dir) / "Cookies"
    conn = _open_existing_db(db_path, "cookies") or _create_db(db_path, COOKIES_SCHEMA)
    now = _chrome_time_us()
    try:
        for row in rows.values():
            conn.execute(
                """
                INSERT OR REPLACE INTO cookies(
                    creation_utc, host_key, top_frame_site_key, name, value, encrypted_value,
                    path, expires_utc, is_secure, is_httponly, last_access_utc, has_expires,
                    is_persistent, priority, samesite, source_scheme, source_port,
                    last_update_utc, source_type, has_cross_site_ancestor
                ) VALUES (?, ?, '', ?, ?, X'', ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 0, 0)
                """,
                (
                    now,
                    row["host_key"],
                    row["name"],
                    row["value"],
                    row["path"],
                    row["expires_utc"],
                    row["is_secure"],
                    row["is_httponly"],
                    now,
                    row["has_expires"],
                    row["is_persistent"],
                    row["samesite"],
                    row["source_scheme"],
                    row["source_port"],
                    now,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    outcome.ok(len(rows))
    return outcome


def _load_bookmark_roots(path: Path) -> dict[str, Any]:
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("roots"), dict):
                return raw
        except (OSError, json.JSONDecodeError):
            pass
    return {"checksum": "", "roots": json.loads(json.dumps(_BOOKMARK_FOLDER_TEMPLATE)), "version": 1}


def write_bookmarks_offline(profile_dir: Path, records: Iterator[dict[str, Any]]) -> TypeOutcome:
    outcome = TypeOutcome()
    target = _default_profile_dir(profile_dir) / "Bookmarks"
    document = _load_bookmark_roots(target)
    bar = document["roots"].setdefault(
        "bookmark_bar", json.loads(json.dumps(_BOOKMARK_FOLDER_TEMPLATE["bookmark_bar"]))
    )
    children = bar.setdefault("children", [])
    existing_urls: set[str] = set()

    def _collect(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if node.get("type") == "url" and node.get("url"):
            existing_urls.add(str(node["url"]))
        for child in node.get("children", []) or []:
            _collect(child)

    for root in document["roots"].values():
        _collect(root)
    next_id = max([int(c.get("id", 0)) for c in children if str(c.get("id", "")).isdigit()] + [100])
    for raw in records:
        try:
            url = str(raw.get("url") or "").strip()
            if not url:
                raise RecordError("bookmark is missing url", reason=REASON_INVALID_SOURCE)
        except (RecordError, ValueError, TypeError) as exc:
            outcome.fail(getattr(exc, "reason", REASON_INVALID_SOURCE))
            continue
        if url in existing_urls:
            outcome.skip(REASON_DUPLICATE)
            continue
        next_id += 1
        children.append(
            {
                "date_added": str(raw.get("date_added") or "0"),
                "date_last_used": "0",
                "guid": secrets.token_hex(8),
                "id": str(next_id),
                "name": str(raw.get("title") or url),
                "type": "url",
                "url": url,
            }
        )
        existing_urls.add(url)
        outcome.ok()
    if outcome.imported:
        atomic_write_bytes(
            target, json.dumps(document, ensure_ascii=False, sort_keys=True).encode("utf-8")
        )
    return outcome


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
        is not None
    )


def _insert_history_visit(conn: sqlite3.Connection, url_id: int, visit_time: int) -> None:
    """Mirror Chromium's own url/visit insert so the engine keeps the row on open."""
    if not _has_table(conn, "visits"):
        return
    try:
        cur = conn.execute(
            "INSERT INTO visits(url, visit_time, from_visit, transition, segment_id, visit_duration)"
            " VALUES (?, ?, 0, 0, 0, 0)",
            (url_id, visit_time),
        )
    except sqlite3.OperationalError:
        return
    if _has_table(conn, "visit_source"):
        try:
            conn.execute("INSERT INTO visit_source(id, source) VALUES (?, 0)", (int(cur.lastrowid),))
        except sqlite3.OperationalError:
            pass


def write_history_offline(profile_dir: Path, records: Iterator[dict[str, Any]]) -> TypeOutcome:
    outcome = TypeOutcome()
    pending: list[dict[str, Any]] = []
    for raw in records:
        try:
            url = str(raw.get("url") or "").strip()
            if not url:
                raise RecordError("history row is missing url", reason=REASON_INVALID_SOURCE)
            pending.append(
                {
                    "url": url,
                    "title": str(raw.get("title") or ""),
                    "visit_count": max(1, _as_int(raw.get("visit_count"), 1)),
                    "last_visit_time": _as_int(raw.get("last_visit_time"), _chrome_time_us()),
                }
            )
        except (RecordError, ValueError, TypeError) as exc:
            outcome.fail(getattr(exc, "reason", REASON_INVALID_SOURCE))
    if not pending:
        return outcome
    db_path = _default_profile_dir(profile_dir) / "History"
    conn = _open_existing_db(db_path, "urls")
    if conn is None:
        if db_path.is_file():
            outcome.fail(REASON_UNSUPPORTED_TYPE, len(pending))
            return outcome
        conn = _create_db(db_path, HISTORY_SCHEMA)
    try:
        for item in pending:
            row = conn.execute("SELECT id, visit_count FROM urls WHERE url = ?", (item["url"],)).fetchone()
            if row is None:
                cur = conn.execute(
                    "INSERT INTO urls(url, title, visit_count, typed_count, last_visit_time, hidden)"
                    " VALUES (?, ?, ?, 0, ?, 0)",
                    (item["url"], item["title"], item["visit_count"], item["last_visit_time"]),
                )
                url_id = int(cur.lastrowid)
            else:
                url_id = int(row[0])
                conn.execute(
                    "UPDATE urls SET visit_count = ?, last_visit_time = ?, title = COALESCE(NULLIF(?, ''), title)"
                    " WHERE id = ?",
                    (int(row[1]) + item["visit_count"], item["last_visit_time"], item["title"], url_id),
                )
            _insert_history_visit(conn, url_id, item["last_visit_time"])
            outcome.ok()
        conn.commit()
    finally:
        conn.close()
    return outcome


class LinuxV10Encryptor:
    """Deterministic Chromium ``v10`` AES-128-CBC encoder using the Linux ``peanuts`` key."""

    def encrypt(self, plaintext: str) -> bytes:
        key = hashlib.pbkdf2_hmac("sha1", b"peanuts", b"saltysalt", 1, 16)
        iv = b" " * 16
        proc = subprocess.run(
            ["openssl", "enc", "-aes-128-cbc", "-K", key.hex(), "-iv", iv.hex(), "-nosalt"],
            input=plaintext.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if proc.returncode != 0:
            raise ImportAbort("os_crypt encryption failed", reason=REASON_KEY_DENIED)
        return b"v10" + proc.stdout


def write_passwords_offline(
    profile_dir: Path,
    records: Iterator[dict[str, Any]],
    *,
    target_os: str,
    create_if_missing: bool = True,
) -> TypeOutcome:
    outcome = TypeOutcome()
    rows: list[dict[str, Any]] = []
    for raw in records:
        try:
            origin = str(raw.get("origin_url") or raw.get("url") or "").strip()
            username = str(raw.get("username_value") or raw.get("username") or "")
            password = raw.get("password_value", raw.get("password"))
            signon = str(raw.get("signon_realm") or (origin and f"{origin}/") or "").strip()
            if not origin or not signon or password is None:
                raise RecordError("login row is incomplete", reason=REASON_INVALID_SOURCE)
            rows.append(
                {
                    "origin_url": origin,
                    "action_url": str(raw.get("action_url") or origin),
                    "username_element": str(raw.get("username_element") or ""),
                    "username_value": username,
                    "password_element": str(raw.get("password_element") or ""),
                    "password": str(password),
                    "signon_realm": signon,
                }
            )
        except (RecordError, ValueError, TypeError) as exc:
            outcome.fail(getattr(exc, "reason", REASON_INVALID_SOURCE))
    if not rows:
        return outcome
    if target_os != "linux":
        outcome.fail(REASON_UNSUPPORTED_TYPE, len(rows))
        return outcome
    db_path = _default_profile_dir(profile_dir) / "Login Data"
    conn = _open_existing_db(db_path, "logins")
    if conn is None:
        if db_path.is_file() or not create_if_missing:
            outcome.fail(REASON_UNSUPPORTED_TYPE, len(rows))
            return outcome
        conn = _create_db(db_path, LOGIN_DATA_SCHEMA)
    encryptor = LinuxV10Encryptor()
    now = _chrome_time_us()
    try:
        for item in rows:
            encrypted = encryptor.encrypt(item["password"])
            existing = conn.execute(
                "SELECT id FROM logins WHERE origin_url = ? AND username_element = ?"
                " AND username_value = ? AND password_element = ? AND signon_realm = ?",
                (
                    item["origin_url"],
                    item["username_element"],
                    item["username_value"],
                    item["password_element"],
                    item["signon_realm"],
                ),
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO logins(origin_url, action_url, username_element, username_value,"
                    " password_element, password_value, submit_element, signon_realm, date_created,"
                    " blacklisted_by_user, scheme, password_type, times_used, date_last_used,"
                    " date_password_modified) VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, 0, 0, 0, 1, ?, ?)",
                    (
                        item["origin_url"],
                        item["action_url"],
                        item["username_element"],
                        item["username_value"],
                        item["password_element"],
                        encrypted,
                        item["signon_realm"],
                        now,
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE logins SET password_value = ?, date_last_used = ?, date_password_modified = ?"
                    " WHERE id = ?",
                    (encrypted, now, now, int(existing[0])),
                )
            outcome.ok()
        conn.commit()
    finally:
        conn.close()
    return outcome


def _preference_is_safe(key: str, value: Any) -> bool:
    if key not in SAFE_PREFERENCE_KEYS:
        return False
    if key == "default_search_provider":
        return isinstance(value, dict) and bool(value.get("search_url"))
    return isinstance(value, (str, int, float, bool))


def write_preferences_offline(profile_dir: Path, records: Iterator[dict[str, Any]]) -> TypeOutcome:
    outcome = TypeOutcome()
    target = _default_profile_dir(profile_dir) / "Preferences"
    document: dict[str, Any] = {}
    if target.is_file():
        try:
            raw_doc = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw_doc, dict):
                document = raw_doc
        except (OSError, json.JSONDecodeError):
            document = {}
    changed = False
    for raw in records:
        try:
            key = str(raw.get("key") or "").strip()
            if not key:
                raise RecordError("preference is missing key", reason=REASON_INVALID_SOURCE)
        except (RecordError, ValueError, TypeError) as exc:
            outcome.fail(getattr(exc, "reason", REASON_INVALID_SOURCE))
            continue
        value = raw.get("value")
        if not _preference_is_safe(key, value):
            outcome.skip(REASON_UNSUPPORTED_PREFERENCE)
            continue
        if key.startswith("intl."):
            node = document.setdefault("intl", {})
            if not isinstance(node, dict):
                node = {}
                document["intl"] = node
            node[key.split(".", 1)[1]] = value
        else:
            document[key] = value
        changed = True
        outcome.ok()
    if changed:
        atomic_write_bytes(
            target, json.dumps(document, ensure_ascii=False, sort_keys=True).encode("utf-8")
        )
    return outcome


__all__ = [
    "COOKIES_SCHEMA",
    "HISTORY_SCHEMA",
    "LOGIN_DATA_SCHEMA",
    "LinuxV10Encryptor",
    "write_bookmarks_offline",
    "write_cookies_offline",
    "write_history_offline",
    "write_passwords_offline",
    "write_preferences_offline",
    "LOGIN_DATA_SCHEMA_VERSION",
]
