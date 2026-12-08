"""Unit tests for t0352 read-only macOS Chrome host exporter, crypto, LevelDB & CLI."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import sqlite3
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import cbrowser.chrome_host_snapshot as snapshot_mod
from cbrowser.agent_executor.cli import amain as agent_amain
from cbrowser.chrome_exporter import (
    ExportOptions,
    ExporterError,
    build_cli_parser,
    build_import_bundle,
    handle_cli_args,
    run_export,
)
from cbrowser.chrome_host_crypto import (
    CHROME_AES_IV,
    KeychainDeniedError,
    MacosSecurityKeychainProvider,
    RecordDecryptError,
    _aes_cbc_decrypt_commoncrypto,
    _aes_cbc_decrypt_cryptography,
    decrypt_chrome_cookie_value,
    decrypt_chrome_password_value,
    derive_macos_chrome_key,
    wipe_bytearray,
)
from cbrowser.chrome_host_leveldb import (
    LevelDbParseError,
    decode_blink_v8_value,
    extract_indexed_db_root,
    extract_local_storage,
    origin_from_idb_dir_name,
    snappy_decompress,
)
from cbrowser.chrome_host_snapshot import (
    ChromeSnapshotError,
    SecureSnapshotWorkspace,
    discover_chrome_profiles,
    resolve_chrome_profile,
    snapshot_leveldb_dir,
    snapshot_sqlite_with_sidecars,
)
from cbrowser.next_core.chrome_import_bundle import (
    REASON_DB_LOCKED,
    REASON_DECRYPT_FAILED,
    REASON_INVALID_SOURCE,
    REASON_KEY_DENIED,
    REASON_SCHEMA_NEWER,
    REASON_SNAPSHOT_INCONSISTENT,
    REASON_UNSUPPORTED_TYPE,
)


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _encrypt_v10(plaintext: bytes, secret: bytes) -> bytes:
    key = derive_macos_chrome_key(secret)
    pad = 16 - (len(plaintext) % 16)
    padded = plaintext + bytes([pad]) * pad
    enc = Cipher(algorithms.AES(key), modes.CBC(CHROME_AES_IV)).encryptor()
    return b"v10" + enc.update(padded) + enc.finalize()


def _encrypt_v10_cookie(value: str, host_key: str, secret: bytes, *, include_digest: bool = True) -> bytes:
    digest = hashlib.sha256(host_key.encode("utf-8")).digest() if include_digest else b""
    return _encrypt_v10(digest + value.encode("utf-8"), secret)


class _FakeKeychainProvider:
    def __init__(self, secret: bytes = b"k_chain_s3cr3t", *, deny: bool = False) -> None:
        self.service = "Chrome Safe Storage"
        self._secret = secret
        self._deny = deny
        self.calls = 0

    def read_secret(self) -> bytearray:
        self.calls += 1
        if self._deny:
            raise KeychainDeniedError("denied in test", reason=REASON_KEY_DENIED)
        return bytearray(self._secret)


def _wal_batch(base_seq: int, ops: list[tuple[int, bytes, bytes]]) -> bytes:
    payload = bytearray(struct.pack("<QI", base_seq, len(ops)))
    for op, key, val in ops:
        payload.append(op)
        payload.extend(_varint(len(key)))
        payload.extend(key)
        if op == 1:
            payload.extend(_varint(len(val)))
            payload.extend(val)
    return bytes(payload)


def _make_wal_log(batches: list[bytes]) -> bytes:
    out = bytearray()
    for chunk in batches:
        out.extend(struct.pack("<IHB", 0, len(chunk), 1))
        out.extend(chunk)
    return bytes(out)


def _snappy_compress(data: bytes) -> bytes:
    out = bytearray(_varint(len(data)))
    if len(data) <= 60:
        out.append((len(data) - 1) << 2)
    else:
        lit = len(data) - 1
        extra = (lit.bit_length() + 7) // 8
        out.append((59 + extra) << 2)
        out.extend(lit.to_bytes(extra, "little"))
    out.extend(data)
    return bytes(out)


def _make_sstable(entries: list[tuple[bytes, int, int, bytes]], *, snappy: bool = False) -> bytes:
    sorted_items = sorted(entries, key=lambda e: (e[0], -e[1]))
    data_block = bytearray()
    for ukey, seq, vtype, val in sorted_items:
        ikey = ukey + struct.pack("<Q", (seq << 8) | vtype)
        data_block.extend(_varint(0))
        data_block.extend(_varint(len(ikey)))
        data_block.extend(_varint(len(val)))
        data_block.extend(ikey)
        data_block.extend(val)
    data_block.extend(struct.pack("<II", 0, 1))

    raw_data = _snappy_compress(bytes(data_block)) if snappy else bytes(data_block)
    buf = bytearray(raw_data)
    buf.append(1 if snappy else 0)
    buf.extend(struct.pack("<I", zlib.crc32(raw_data) & 0xFFFFFFFF))

    data_handle = _varint(0) + _varint(len(raw_data))
    last_ikey = sorted_items[-1][0] + struct.pack("<Q", (sorted_items[-1][1] << 8) | sorted_items[-1][2])
    idx_block = bytearray()
    idx_block.extend(_varint(0))
    idx_block.extend(_varint(len(last_ikey)))
    idx_block.extend(_varint(len(data_handle)))
    idx_block.extend(last_ikey)
    idx_block.extend(data_handle)
    idx_block.extend(struct.pack("<II", 0, 1))

    idx_off = len(buf)
    buf.extend(idx_block)
    buf.append(0)
    buf.extend(struct.pack("<I", zlib.crc32(bytes(idx_block)) & 0xFFFFFFFF))

    footer_handles = _varint(0) + _varint(0) + _varint(idx_off) + _varint(len(idx_block))
    buf.extend(footer_handles.ljust(40, b"\x00") + b"\x57\xfb\x80\x8b\x24\x75\x47\xdb")
    return bytes(buf)


def _create_chrome_profile(
    root: Path,
    *,
    profile_id: str = "Default",
    secret: bytes = b"k_chain_s3cr3t",
    cookies_version: int = 24,
    login_version: int = 43,
    history_version: int = 70,
    with_live_wal: list[sqlite3.Connection] | None = None,
) -> Path:
    """Create a synthetic macOS Chrome profile; if with_live_wal list is passed, keeps WAL active."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "Last Version").write_text("158.0.8127.108", encoding="utf-8")
    (root / "Local State").write_text(
        json.dumps(
            {
                "profile": {
                    "last_used": profile_id,
                    "info_cache": {
                        profile_id: {"name": "Work Account"},
                        "Profile 1": {"name": "Personal"},
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    (root / "Profile 1").mkdir(exist_ok=True)
    pdir = root / profile_id
    pdir.mkdir(exist_ok=True)

    c_conn = sqlite3.connect(str(pdir / "Cookies"))
    c_conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    c_conn.execute("INSERT INTO meta VALUES ('version', ?)", (str(cookies_version),))
    c_conn.execute(
        """
        CREATE TABLE cookies (
            host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB, path TEXT,
            expires_utc INTEGER, is_secure INTEGER, is_httponly INTEGER,
            samesite INTEGER, source_scheme INTEGER, source_port INTEGER
        )
        """
    )
    digest_mode = cookies_version >= 24
    c_conn.execute(
        "INSERT INTO cookies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "app.example.com",
            "sid",
            "",
            _encrypt_v10_cookie("cookie_s3cr3t_val", "app.example.com", secret, include_digest=digest_mode),
            "/",
            13400000000000000,
            1,
            1,
            1,
            2,
            443,
        ),
    )
    c_conn.commit()
    if with_live_wal is not None:
        # Hold open connection after disabling autocheckpoint so -wal and -shm remain uncheckpointed on disk
        c_conn.execute("PRAGMA journal_mode=WAL")
        c_conn.execute("PRAGMA wal_autocheckpoint=0")
        c_conn.execute(
            "INSERT INTO cookies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "wal.example.com",
                "wal_ck",
                "",
                _encrypt_v10_cookie("wal_cookie_val", "wal.example.com", secret, include_digest=digest_mode),
                "/",
                0,
                0,
                0,
                0,
                1,
                80,
            ),
        )
        c_conn.commit()
        with_live_wal.append(c_conn)
    else:
        c_conn.close()

    l_conn = sqlite3.connect(str(pdir / "Login Data"))
    l_conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    l_conn.execute("INSERT INTO meta VALUES ('version', ?)", (str(login_version),))
    l_conn.execute(
        """
        CREATE TABLE logins (
            origin_url TEXT, action_url TEXT, username_element TEXT,
            username_value TEXT, password_element TEXT, password_value BLOB,
            signon_realm TEXT, blacklisted_by_user INTEGER
        )
        """
    )
    l_conn.execute(
        "INSERT INTO logins VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "https://app.example.com/login",
            "https://app.example.com/auth",
            "user",
            "alice@example.com",
            "pass",
            _encrypt_v10(b"pw_s3cr3t_!99", secret),
            "https://app.example.com/",
            0,
        ),
    )
    l_conn.execute(
        "INSERT INTO logins VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "https://ignored.example",
            "https://ignored.example",
            "u",
            "skip",
            "p",
            _encrypt_v10(b"should_not_appear", secret),
            "https://ignored.example/",
            1,
        ),
    )
    l_conn.commit()
    l_conn.close()

    h_conn = sqlite3.connect(str(pdir / "History"))
    h_conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    h_conn.execute("INSERT INTO meta VALUES ('version', ?)", (str(history_version),))
    h_conn.execute("CREATE TABLE urls (url TEXT, title TEXT, visit_count INTEGER, last_visit_time INTEGER)")
    h_conn.execute(
        "INSERT INTO urls VALUES (?, ?, ?, ?)",
        ("https://app.example.com/dashboard", "Dashboard", 5, 13399999999000000),
    )
    h_conn.commit()
    h_conn.close()

    (pdir / "Bookmarks").write_text(
        json.dumps(
            {
                "version": 1,
                "roots": {
                    "bookmark_bar": {
                        "type": "folder",
                        "name": "Bookmarks Bar",
                        "children": [
                            {
                                "type": "folder",
                                "name": "Dev",
                                "children": [
                                    {"type": "url", "name": "Example App", "url": "https://app.example.com", "date_added": "1335"}
                                ],
                            }
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    (pdir / "Preferences").write_text(
        json.dumps(
            {
                "intl": {"accept_languages": "zh-CN,zh,en-US", "charset_default": "UTF-8"},
                "default_search_provider": {"search_url": "https://www.google.com/search?q={searchTerms}"},
                "sync": {"sensitive_token": "should_never_be_exported"},
            }
        ),
        encoding="utf-8",
    )

    # Local Storage (.ldb Snappy + .log WAL tombstone + extension/partitioned entries to filter)
    ls_dir = pdir / "Local Storage" / "leveldb"
    ls_dir.mkdir(parents=True)
    (ls_dir / "LOCK").write_bytes(b"")
    k_old = b"_https://app.example.com\x00\x01theme"
    k_utf16 = b"_https://app.example.com\x00\x00" + "标签".encode("utf-16-le")
    k_del = b"_https://app.example.com\x00\x01removed"
    k_ext = b"_chrome-extension://abcdefghijklmnop\x00\x01k"
    k_part = b"_https://app.example.com^0https://other.test\x00\x01p"
    ldb_bytes = _make_sstable(
        [
            (k_old, 1, 1, b"\x01light"),
            (k_del, 2, 1, b"\x01gone"),
        ],
        snappy=True,
    )
    (ls_dir / "000001.ldb").write_bytes(ldb_bytes)
    wal_bytes = _make_wal_log(
        [
            _wal_batch(
                3,
                [
                    (1, k_old, b"\x01dark"),
                    (0, k_del, b""),
                    (1, k_utf16, b"\x00" + "中文🚀".encode("utf-16-le")),
                    (1, k_ext, b"\x01extval"),
                    (1, k_part, b"\x01partval"),
                ],
            )
        ]
    )
    (ls_dir / "000002.log").write_bytes(wal_bytes)

    # IndexedDB (plus extension IndexedDB dir to skip cleanly)
    (pdir / "IndexedDB" / "chrome-extension_abcdef_0.indexeddb.leveldb").mkdir(parents=True)
    idb_dir = pdir / "IndexedDB" / "https_app.example.com_0.indexeddb.leveldb"
    idb_dir.mkdir(parents=True)
    (idb_dir / "LOCK").write_bytes(b"")
    orig_u16 = "https://app.example.com".encode("utf-16-be")
    db_name_u16 = "app_db".encode("utf-16-be")
    db_name_key = (
        bytes([0x00]) + b"\x00\x00\x00" + b"\xc9"
        + _varint(len("https://app.example.com")) + orig_u16
        + _varint(len("app_db")) + db_name_u16
    )
    hdr_db1 = bytes([(0 << 5) | (0 << 2) | 0]) + b"\x01\x00\x00"
    store_name_key = hdr_db1 + b"\x32\x01\x00"
    kp_u16 = "id".encode("utf-16-be")
    store_kp_key = hdr_db1 + b"\x32\x01\x01"
    store_kp_val = b"\x00\x00\x01" + _varint(2) + kp_u16
    rec_hdr = bytes([(0 << 5) | (0 << 2) | 0]) + b"\x01\x01\x01"
    rec_key = rec_hdr + b"k1"
    v8_val = (
        b"\x01"
        b"\xff\x15"
        b"\xfe" + (b"\x00" * 12) +
        b"\xff\x10"
        b"o"
        b'"\x02id"\x02k1'
        b'"\x04tagsA\x01"\x01a$\x00\x01'
        b'"\x01nI' + _varint(42 << 1) +
        b'"\x02okT'
        b"{\x04"
    )
    (idb_dir / "000003.log").write_bytes(
        _make_wal_log(
            [
                _wal_batch(
                    1,
                    [
                        (1, db_name_key, b"\x01"),
                        (1, store_name_key, "items".encode("utf-16-be")),
                        (1, store_kp_key, store_kp_val),
                        (1, rec_key, v8_val),
                    ],
                )
            ]
        )
    )
    return root


def _snapshot_tree_metadata(root: Path) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    for p in sorted(root.rglob("*")):
        st = p.lstat()
        snap[str(p.relative_to(root))] = (int(st.st_mtime_ns), int(st.st_size))
    return snap


def test_discovery_live_wal_readonly_chmod_full_7_types_and_permissions(tmp_path: Path) -> None:
    open_wal: list[sqlite3.Connection] = []
    udd = _create_chrome_profile(tmp_path / "ChromeUserData", with_live_wal=open_wal)
    wal_file = udd / "Default" / "Cookies-wal"
    shm_file = udd / "Default" / "Cookies-shm"
    assert wal_file.is_file() and wal_file.stat().st_size > 0
    assert shm_file.is_file()

    # Keep live WAL active while making tree read-only (chmod 0555/0444)
    for p in sorted(udd.rglob("*"), reverse=True):
        os.chmod(p, 0o555 if p.is_dir() else 0o444)
    os.chmod(udd, 0o555)
    before = _snapshot_tree_metadata(udd)
    try:
        profiles = discover_chrome_profiles(udd)
        assert [p.profile_identifier for p in profiles] == ["Default", "Profile 1"]
        assert profiles[0].display_name == "Work Account"
        assert profiles[0].chrome_version == "158.0.8127.108"
        assert profiles[0].last_used is True
        assert resolve_chrome_profile(udd, "Work Account").profile_identifier == "Default"

        with SecureSnapshotWorkspace(parent=tmp_path / "ws") as ws:
            bundle_path = ws.root / "bundle.ndjson"
            kc = _FakeKeychainProvider()
            summary = build_import_bundle(
                ExportOptions(
                    user_data_dir=udd,
                    profile_selector="Default",
                    selected_types=(
                        "cookies",
                        "local_storage",
                        "indexed_db",
                        "bookmarks",
                        "preferences",
                        "history",
                        "passwords",
                    ),
                    confirm_keychain=True,
                    confirm_passwords=True,
                ),
                workspace=ws,
                bundle_path=bundle_path,
                keychain_provider=kc,
            )
            assert kc.calls == 1
            assert summary.passwords_confirmed is True
            # Source -wal stays untouched while staging SQLite replayed WAL into Cookies (0600)
            assert wal_file.is_file() and wal_file.stat().st_size > 0
            assert (ws.root / "snapshot" / "Cookies").is_file()

            # Every workspace directory must be 0700 and every staged/bundle file 0600 (t0352_test_f0004)
            assert (ws.root.stat().st_mode & 0o777) == 0o700
            for item in ws.root.rglob("*"):
                if item.is_dir():
                    assert (item.stat().st_mode & 0o777) == 0o700, item
                else:
                    assert (item.stat().st_mode & 0o777) == 0o600, item

            lines = [json.loads(line) for line in bundle_path.read_text(encoding="utf-8").splitlines()]
            assert lines[0] == {
                "format": "cbrowser.chrome-import",
                "version": 1,
                "source": {
                    "browser": "chrome",
                    "profile_identifier": "Default",
                    "platform": "macos",
                    "chrome_version": "158.0.8127.108",
                },
            }
            by_type: dict[str, list[dict[str, Any]]] = {}
            for rec in lines[1:]:
                by_type.setdefault(rec["type"], []).append(rec["data"])

            assert {c["name"]: c["value"] for c in by_type["cookies"]} == {
                "sid": "cookie_s3cr3t_val",
                "wal_ck": "wal_cookie_val",
            }
            assert by_type["passwords"] == [
                {
                    "origin_url": "https://app.example.com/login",
                    "action_url": "https://app.example.com/auth",
                    "username_element": "user",
                    "username": "alice@example.com",
                    "password_element": "pass",
                    "password": "pw_s3cr3t_!99",
                    "signon_realm": "https://app.example.com/",
                }
            ]
            assert by_type["local_storage"] == [
                {"origin": "https://app.example.com", "key": "标签", "value": "中文🚀"},
                {"origin": "https://app.example.com", "key": "theme", "value": "dark"},
            ]
            assert by_type["indexed_db"] == [
                {
                    "origin": "https://app.example.com",
                    "name": "app_db",
                    "store": "items",
                    "key_path": "id",
                    "records": [{"id": "k1", "tags": ["a"], "n": 42, "ok": True}],
                }
            ]
            assert by_type["bookmarks"] == [
                {"url": "https://app.example.com", "title": "Example App", "date_added": "1335"}
            ]
            assert by_type["history"] == [
                {
                    "url": "https://app.example.com/dashboard",
                    "title": "Dashboard",
                    "visit_count": 5,
                    "last_visit_time": 13399999999000000,
                }
            ]
            assert {p["key"]: p["value"] for p in by_type["preferences"]} == {
                "intl.accept_languages": "zh-CN,zh,en-US",
                "intl.charset_default": "UTF-8",
                "default_search_provider": {"search_url": "https://www.google.com/search?q={searchTerms}"},
            }
            assert summary.outcomes["local_storage"].reasons == {}
            assert summary.outcomes["indexed_db"].reasons == {}

        assert not ws.root.exists()
        assert before == _snapshot_tree_metadata(udd)
    finally:
        for conn in open_wal:
            conn.close()
        os.chmod(udd, 0o755)
        for p in sorted(udd.rglob("*")):
            os.chmod(p, 0o755 if p.is_dir() else 0o644)


@pytest.mark.parametrize("lock_kind", ["lockf", "flock"])
def test_snapshot_detects_active_db_lock_without_modifying_source(tmp_path: Path, lock_kind: str) -> None:
    udd = _create_chrome_profile(tmp_path / "ChromeUserData")
    cookies_db = udd / "Default" / "Cookies"
    script = (
        "import fcntl, sys, time\n"
        "f = open(sys.argv[1], 'r+b')\n"
        + (
            "fcntl.lockf(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            if lock_kind == "lockf"
            else "fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        )
        + "print('LOCKED', flush=True)\n"
        "time.sleep(5)\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(cookies_db)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "LOCKED"
        with pytest.raises(ChromeSnapshotError) as exc_info:
            snapshot_sqlite_with_sidecars(cookies_db, tmp_path / "snap" / "Cookies", retries=2, retry_delay_sec=0.01)
        assert exc_info.value.reason == REASON_DB_LOCKED
        assert "close Chrome and retry" in str(exc_info.value)
    finally:
        child.terminate()
        child.wait(timeout=5)


def test_snapshot_inconsistent_on_concurrent_mutation_and_locked_leveldb(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    udd = _create_chrome_profile(tmp_path / "ChromeUserData")
    cookies_db = udd / "Default" / "Cookies"

    # Concurrent file mutation triggers snapshot_inconsistent across SQLite & LevelDB
    orig_copy = snapshot_mod._copy_file_0600

    def _mutating_copy(src: Path, dst: Path) -> None:
        orig_copy(src, dst)
        if src.name in {"Cookies", "000001.ldb"}:
            with src.open("ab") as fp:
                fp.write(b"\x00")

    monkeypatch.setattr(snapshot_mod, "_copy_file_0600", _mutating_copy)
    with pytest.raises(ChromeSnapshotError) as exc_sq:
        snapshot_sqlite_with_sidecars(cookies_db, tmp_path / "snap_mut" / "Cookies", retries=2, retry_delay_sec=0.0)
    assert exc_sq.value.reason == REASON_SNAPSHOT_INCONSISTENT

    ls_dir = udd / "Default" / "Local Storage" / "leveldb"
    with pytest.raises(ChromeSnapshotError) as exc_ldb:
        snapshot_leveldb_dir(ls_dir, tmp_path / "snap_ldb", retries=2, retry_delay_sec=0.0)
    assert exc_ldb.value.reason == REASON_SNAPSHOT_INCONSISTENT
    monkeypatch.undo()

    ls_lock = ls_dir / "LOCK"
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import fcntl, sys, time; f=open(sys.argv[1],'r+b'); fcntl.lockf(f.fileno(), fcntl.LOCK_EX|fcntl.LOCK_NB); print('OK', flush=True); time.sleep(5)",
            str(ls_lock),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None and child.stdout.readline().strip() == "OK"
        with pytest.raises(ChromeSnapshotError) as exc_info:
            snapshot_leveldb_dir(ls_lock.parent, tmp_path / "snap_ls", retries=2, retry_delay_sec=0.01)
        assert exc_info.value.reason == REASON_DB_LOCKED
    finally:
        child.terminate()
        child.wait(timeout=5)

    bad_db = tmp_path / "corrupt.sqlite"
    bad_db.write_bytes(b"not a valid sqlite database payload")
    with pytest.raises(ChromeSnapshotError) as exc_bad:
        snapshot_sqlite_with_sidecars(bad_db, tmp_path / "snap_bad", retries=1)
    assert exc_bad.value.reason == REASON_SNAPSHOT_INCONSISTENT


def test_keychain_zero_default_explicit_confirmation_interactive_and_subprocess_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    udd = _create_chrome_profile(tmp_path / "ChromeUserData")

    # 1) Non-encrypted types never touch Keychain
    kc_unenc = _FakeKeychainProvider()
    with SecureSnapshotWorkspace(parent=tmp_path / "w1") as ws:
        s1 = build_import_bundle(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("local_storage", "indexed_db", "bookmarks", "preferences"),
                confirm_keychain=True,
                confirm_passwords=True,
            ),
            workspace=ws,
            bundle_path=ws.root / "b.ndjson",
            keychain_provider=kc_unenc,
        )
        assert kc_unenc.calls == 0
        assert s1.keychain_accessed is False
        assert s1.key_denied is False

    # 2) Encrypted cookies requested WITHOUT confirm_keychain and non-interactive -> no silent read, non-encrypted still works
    kc_no_confirm = _FakeKeychainProvider()
    with SecureSnapshotWorkspace(parent=tmp_path / "w2") as ws:
        bpath = ws.root / "b.ndjson"
        s2 = build_import_bundle(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("cookies", "bookmarks", "local_storage"),
                confirm_keychain=False,
                interactive=False,
            ),
            workspace=ws,
            bundle_path=bpath,
            keychain_provider=kc_no_confirm,
        )
        assert kc_no_confirm.calls == 0
        assert s2.keychain_accessed is False
        assert s2.key_denied is True
        assert s2.outcomes["cookies"].reasons == {REASON_KEY_DENIED: 1}
        assert s2.outcomes["bookmarks"].imported == 1
        assert s2.outcomes["local_storage"].imported == 2
        lines = [json.loads(line) for line in bpath.read_text(encoding="utf-8").splitlines()[1:]]
        assert [r["data"] for r in lines if r["type"] == "bookmarks"] == [
            {"url": "https://app.example.com", "title": "Example App", "date_added": "1335"}
        ]

    # 3) Interactive dual prompts: separate password confirm before Keychain confirm
    prompts_seen: list[str] = []

    def _prompt_yes_yes(q: str) -> bool:
        prompts_seen.append(q)
        return True

    kc_inter = _FakeKeychainProvider()
    with SecureSnapshotWorkspace(parent=tmp_path / "w3") as ws:
        bpath = ws.root / "b.ndjson"
        s3 = build_import_bundle(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("cookies", "passwords"),
                interactive=True,
            ),
            workspace=ws,
            bundle_path=bpath,
            keychain_provider=kc_inter,
            prompt_confirm=_prompt_yes_yes,
        )
        assert len(prompts_seen) == 2
        assert kc_inter.calls == 1
        assert s3.passwords_confirmed is True
        assert s3.outcomes["cookies"].imported == 1
        assert s3.outcomes["passwords"].imported == 1

    # 3b) Non-interactive confirm_keychain=True + confirm_passwords=False exports cookies ONLY & rejects passwords as key_denied (t0352_test_f0006)
    kc_pw_off = _FakeKeychainProvider()
    with SecureSnapshotWorkspace(parent=tmp_path / "w3_pwoff") as ws:
        bpath_off = ws.root / "b.ndjson"
        s_off = build_import_bundle(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("cookies", "passwords"),
                confirm_keychain=True,
                confirm_passwords=False,
                interactive=False,
            ),
            workspace=ws,
            bundle_path=bpath_off,
            keychain_provider=kc_pw_off,
        )
        assert kc_pw_off.calls == 1
        assert s_off.passwords_confirmed is False
        assert s_off.outcomes["cookies"].imported == 1
        assert s_off.outcomes["passwords"].imported == 0
        assert s_off.outcomes["passwords"].reasons == {REASON_KEY_DENIED: 1}
        bundle_txt = bpath_off.read_text(encoding="utf-8")
        assert "cookie_s3cr3t_val" in bundle_txt
        assert "pw_s3cr3t_!99" not in bundle_txt

    # 3c) Passwords-only without confirm_passwords never touches Keychain
    kc_pw_only_deny = _FakeKeychainProvider()
    with SecureSnapshotWorkspace(parent=tmp_path / "w3_pwonly") as ws:
        s_pwonly = build_import_bundle(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("passwords",),
                confirm_keychain=True,
                confirm_passwords=False,
                interactive=False,
            ),
            workspace=ws,
            bundle_path=ws.root / "b.ndjson",
            keychain_provider=kc_pw_only_deny,
        )
        assert kc_pw_only_deny.calls == 0
        assert s_pwonly.keychain_accessed is False
        assert s_pwonly.outcomes["passwords"].reasons == {REASON_KEY_DENIED: 1}

    # 3d) Interactive password declined (False) + Keychain allowed (True) exports cookies ONLY
    kc_inter_partial = _FakeKeychainProvider()
    answers = iter([False, True])
    with SecureSnapshotWorkspace(parent=tmp_path / "w3_inter_partial") as ws:
        bpath_ip = ws.root / "b.ndjson"
        s_ip = build_import_bundle(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("cookies", "passwords"),
                interactive=True,
            ),
            workspace=ws,
            bundle_path=bpath_ip,
            keychain_provider=kc_inter_partial,
            prompt_confirm=lambda _q: next(answers),
        )
        assert kc_inter_partial.calls == 1
        assert s_ip.passwords_confirmed is False
        assert s_ip.outcomes["cookies"].imported == 1
        assert s_ip.outcomes["passwords"].reasons == {REASON_KEY_DENIED: 1}
        assert "pw_s3cr3t_!99" not in bpath_ip.read_text(encoding="utf-8")

    # 4) System Keychain refusal still yields key_denied while unencrypted continues
    kc_deny = _FakeKeychainProvider(deny=True)
    with SecureSnapshotWorkspace(parent=tmp_path / "w4") as ws:
        s4 = build_import_bundle(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("cookies", "bookmarks"),
                confirm_keychain=True,
            ),
            workspace=ws,
            bundle_path=ws.root / "b.ndjson",
            keychain_provider=kc_deny,
        )
        assert kc_deny.calls == 1
        assert s4.key_denied is True
        assert s4.outcomes["cookies"].reasons == {REASON_KEY_DENIED: 1}
        assert s4.outcomes["bookmarks"].imported == 1

    # 5) Subprocess-backed MacosSecurityKeychainProvider behavior
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, stdout=b"sec_secret\n", stderr=b""),
    )
    assert MacosSecurityKeychainProvider().read_secret() == bytearray(b"sec_secret")

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 1, stdout=b"", stderr=b"User canceled"),
    )
    with pytest.raises(KeychainDeniedError) as exc_den:
        MacosSecurityKeychainProvider().read_secret()
    assert exc_den.value.reason == REASON_KEY_DENIED


def test_crypto_edge_cases_mixed_failures_and_schema_newer_handling(tmp_path: Path) -> None:
    secret = b"test_secret_123"
    key = derive_macos_chrome_key(secret)
    blob = _encrypt_v10_cookie("hello_val", "example.com", secret, include_digest=True)
    assert decrypt_chrome_cookie_value(blob, host_key="example.com", key=key) == "hello_val"

    plain_cg = _aes_cbc_decrypt_cryptography(blob[3:], key, CHROME_AES_IV)
    assert plain_cg is not None
    if sys.platform == "darwin":
        plain_cc = _aes_cbc_decrypt_commoncrypto(blob[3:], key, CHROME_AES_IV)
        assert plain_cc == plain_cg

    with pytest.raises(RecordDecryptError) as exc_dig:
        decrypt_chrome_cookie_value(blob, host_key="other.example.com", key=key)
    assert exc_dig.value.reason == REASON_DECRYPT_FAILED

    wrong_key = derive_macos_chrome_key(b"wrong_secret")
    with pytest.raises(RecordDecryptError) as exc_wrong:
        decrypt_chrome_cookie_value(blob, host_key="example.com", key=wrong_key)
    assert exc_wrong.value.reason == REASON_DECRYPT_FAILED

    for pfx in (b"v11", b"v20"):
        with pytest.raises(RecordDecryptError) as exc_ck:
            decrypt_chrome_cookie_value(pfx + b"payload_bytes", host_key="example.com", key=key)
        assert exc_ck.value.reason == REASON_UNSUPPORTED_TYPE
        with pytest.raises(RecordDecryptError) as exc_pw:
            decrypt_chrome_password_value(pfx + b"payload_bytes", key=key)
        assert exc_pw.value.reason == REASON_UNSUPPORTED_TYPE

    buf = bytearray(b"sensitive_keychain_secret")
    wipe_bytearray(buf)
    assert buf == bytearray(len(buf))

    # Mixed valid v10 + corrupted v10 + v20 rows in Cookies DB
    udd_mix = _create_chrome_profile(tmp_path / "MixChrome", secret=secret)
    c_conn = sqlite3.connect(str(udd_mix / "Default" / "Cookies"))
    c_conn.execute(
        "INSERT INTO cookies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("bad.example", "corrupt", "", b"v10" + (b"\xaa" * 32), "/", 0, 1, 1, 1, 2, 443),
    )
    c_conn.execute(
        "INSERT INTO cookies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("v20.example", "bound", "", b"v20encrypted_data", "/", 0, 1, 1, 1, 2, 443),
    )
    c_conn.commit()
    c_conn.close()
    with SecureSnapshotWorkspace(parent=tmp_path / "ws_mix") as ws:
        s_mix = build_import_bundle(
            ExportOptions(
                user_data_dir=udd_mix,
                profile_selector="Default",
                selected_types=("cookies",),
                confirm_keychain=True,
            ),
            workspace=ws,
            bundle_path=ws.root / "mix.ndjson",
            keychain_provider=_FakeKeychainProvider(secret),
        )
        assert s_mix.outcomes["cookies"].imported == 1
        assert s_mix.outcomes["cookies"].reasons == {REASON_DECRYPT_FAILED: 1, REASON_UNSUPPORTED_TYPE: 1}

    # Schema newer rejection
    udd_new = _create_chrome_profile(
        tmp_path / "NewChrome",
        cookies_version=99,
        login_version=99,
        history_version=99,
    )
    with SecureSnapshotWorkspace(parent=tmp_path / "ws_new") as ws:
        s_new = build_import_bundle(
            ExportOptions(
                user_data_dir=udd_new,
                profile_selector="Default",
                selected_types=("cookies", "passwords", "history"),
                confirm_keychain=True,
                confirm_passwords=True,
            ),
            workspace=ws,
            bundle_path=ws.root / "b.ndjson",
            keychain_provider=_FakeKeychainProvider(secret),
        )
        assert s_new.outcomes["cookies"].reasons == {REASON_SCHEMA_NEWER: 1}
        assert s_new.outcomes["passwords"].reasons == {REASON_SCHEMA_NEWER: 1}
        assert s_new.outcomes["history"].reasons == {REASON_SCHEMA_NEWER: 1}


def test_snappy_v8_decoding_and_indexeddb_origin_helpers() -> None:
    assert origin_from_idb_dir_name("https_app.example.com_0.indexeddb.leveldb") == "https://app.example.com"
    assert origin_from_idb_dir_name("http_127.0.0.1_8080.indexeddb.leveldb") == "http://127.0.0.1:8080"
    assert origin_from_idb_dir_name("chrome-extension_abc_0.indexeddb.leveldb") is None

    snappy_stream = bytes([8, (3 << 2) | 0]) + b"abcd" + bytes([(0 << 2) | 1, 4])
    assert snappy_decompress(snappy_stream) == b"abcdabcd"

    raw_nan = b"\x01\xff\x15\xfe" + (b"\x00" * 12) + b"N" + struct.pack("<d", float("nan"))
    with pytest.raises(LevelDbParseError) as exc_nan:
        decode_blink_v8_value(raw_nan)
    assert exc_nan.value.reason == REASON_UNSUPPORTED_TYPE


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_workspace_nonempty_signal_cleanup_and_non_loopback_rejection(tmp_path: Path, sig: signal.Signals) -> None:
    udd = _create_chrome_profile(tmp_path / "ChromeUserData")
    with pytest.raises(ExporterError) as exc_url:
        run_export(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("bookmarks",),
                import_url="http://192.0.2.10:56662/api/v1/import-jobs",
                submit=True,
            ),
            workspace_parent=tmp_path / "ws_url",
        )
    assert exc_url.value.reason == REASON_INVALID_SOURCE
    assert list((tmp_path / "ws_url").iterdir()) == []

    # Verify populated bundle/snapshot workspace exits cleanly on SIGINT/SIGTERM with zero leftover files (f0002 + f0005)
    ws_parent = tmp_path / f"ws_{sig.name}"
    ws_parent.mkdir()
    child_code = (
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "from cbrowser.chrome_host_snapshot import SecureSnapshotWorkspace\n"
        "from cbrowser.chrome_exporter import build_import_bundle, ExportOptions\n"
        "with SecureSnapshotWorkspace(parent=Path(sys.argv[1])) as ws:\n"
        "    b = ws.root / 'import_bundle.ndjson'\n"
        "    build_import_bundle(ExportOptions(user_data_dir=Path(sys.argv[2]), profile_selector='Default', selected_types=('bookmarks', 'local_storage')), workspace=ws, bundle_path=b)\n"
        "    print(str(ws.root), flush=True)\n"
        "    time.sleep(10)\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src" / "backend")
    proc = subprocess.Popen(
        [sys.executable, "-c", child_code, str(ws_parent), str(udd)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )
    assert proc.stdout is not None
    ws_root = Path(proc.stdout.readline().strip())
    assert ws_root.is_dir()
    assert (ws_root / "import_bundle.ndjson").is_file()
    proc.send_signal(sig)
    _out, err = proc.communicate(timeout=5)
    assert not ws_root.exists()
    assert "FileNotFoundError" not in err


def test_all_failed_skip_empty_token_and_interactive_error_handling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    udd = _create_chrome_profile(tmp_path / "ChromeUserData")

    # All-failed cookies-only key_denied skips empty upload instead of consuming tokens/creating shell profile
    res_skip = run_export(
        ExportOptions(
            user_data_dir=udd,
            profile_selector="Default",
            selected_types=("cookies",),
            confirm_keychain=False,
            submit=True,
        ),
        workspace_parent=tmp_path / "ws_skip",
    )
    assert res_skip["submitted"] is False
    assert res_skip["submit_skipped_reason"] == "no_records_exported"

    # Empty --import-token-file fails explicitly (reason=key_denied)
    empty_tok = tmp_path / "empty_tok.txt"
    empty_tok.write_text("\n", encoding="utf-8")
    os.chmod(empty_tok, 0o600)
    with pytest.raises(ExporterError) as exc_tok:
        run_export(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("bookmarks",),
                import_token_file=empty_tok,
                submit=True,
            ),
            workspace_parent=tmp_path / "ws_tok",
        )
    assert exc_tok.value.reason == REASON_KEY_DENIED

    # Interactive discovery with missing dir returns JSON exit 2 cleanly instead of traceback
    class _FakeTty:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(sys, "stdin", _FakeTty())
    parser = build_cli_parser()
    args = parser.parse_args(
        ["export", "--chrome-user-data-dir", str(tmp_path / "MissingChromeDir"), "--interactive", "--no-submit"]
    )
    rc = handle_cli_args(args)
    assert rc == 2
    err_json = json.loads(capsys.readouterr().out)
    assert err_json["error"] == REASON_INVALID_SOURCE


@pytest.mark.asyncio
async def test_cli_and_cbrowser_agent_chrome_import_no_secret_leak(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cookie_secret = "CANARY_COOKIE_SECRET_ZZZ"
    pw_secret = "CANARY_PASSWORD_SECRET_ZZZ"
    kc_secret = b"CANARY_KEYCHAIN_SECRET_ZZZ"

    udd = _create_chrome_profile(tmp_path / "ChromeUserData", secret=kc_secret)
    conn_c = sqlite3.connect(str(udd / "Default" / "Cookies"))
    conn_c.execute(
        "UPDATE cookies SET encrypted_value = ?",
        (_encrypt_v10_cookie(cookie_secret, "app.example.com", kc_secret),),
    )
    conn_c.commit()
    conn_c.close()

    conn_l = sqlite3.connect(str(udd / "Default" / "Login Data"))
    conn_l.execute("UPDATE logins SET password_value = ?", (_encrypt_v10(pw_secret.encode(), kc_secret),))
    conn_l.commit()
    conn_l.close()

    rc_disc = await agent_amain(["chrome-import", "discover", "--chrome-user-data-dir", str(udd), "--json"])
    assert rc_disc == 0
    disc_out = capsys.readouterr().out
    assert "Work Account" in disc_out

    parser = build_cli_parser()
    args = parser.parse_args(
        [
            "export",
            "--chrome-user-data-dir",
            str(udd),
            "--profile",
            "Default",
            "--confirm-keychain",
            "--include-passwords",
            "--confirm-passwords",
            "--no-submit",
        ]
    )
    rc_exp = handle_cli_args(args, keychain_provider=_FakeKeychainProvider(kc_secret))
    assert rc_exp == 0
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    for canary in (cookie_secret, pw_secret, kc_secret.decode("ascii")):
        assert canary not in combined
    summary = json.loads(captured.out)["export"]
    assert summary["types"]["cookies"]["imported"] == 1
    assert summary["types"]["passwords"]["imported"] == 1
