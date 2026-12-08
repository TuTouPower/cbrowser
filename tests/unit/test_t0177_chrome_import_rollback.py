"""t0177 Round-1 review regressions: rollback scope, staging inodes, idempotency, schemas."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import time
from contextlib import suppress
from pathlib import Path

import pytest
from cbrowser.next_core import ImportJobRequest, ImportSourceBinding, storage_cow
from cbrowser.next_core.chrome_import import ImportRequestError
from cbrowser.next_core.chrome_import_cdp import ImportTokenStore
from cbrowser.next_core.chrome_import_offline import (
    write_history_offline,
    write_passwords_offline,
)
from cbrowser.next_core.state_store import AuthoritativeStateStore

from tests.unit.t0177_helpers import (
    FakeInjector,
    bundle,
    dir_fingerprint,
    make_env,
    recording_injector,
)


def test_rollback_restores_only_target_and_preserves_unrelated_changes(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, font_rec, _coord, engine = make_env(tmp_path)
        try:
            target = store.create_profile(
                name="Target", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            unrelated = store.create_profile(name="Unrelated", fingerprint_platform="macos")
            target_dir = snapshots.profile_dir(target.profile_id)
            (target_dir / "Default").mkdir(parents=True)
            original_bookmarks = json.dumps({"roots": {"bookmark_bar": {"children": [], "id": "1"}}, "version": 1})
            (target_dir / "Default" / "Bookmarks").write_text(original_bookmarks, encoding="utf-8")
            (target_dir / "Default" / "sentinel.txt").write_text("keep", encoding="utf-8")
            before = dir_fingerprint(target_dir)
            created: dict[str, str] = {}

            class MutateThenFail:
                async def apply(self, profile_id, record_type, records):
                    store.update_profile(unrelated.profile_id, name="UnrelatedChanged")
                    created["pid"] = store.create_profile(
                        name="ConcurrentNew", fingerprint_platform="macos"
                    ).profile_id
                    store.update_settings(idle_sleep_minutes=45)
                    raise RuntimeError("injected failure")

            engine.injector = MutateThenFail()
            path = bundle(
                tmp_path,
                [
                    {"type": "bookmarks", "data": {"url": "https://new.test/bookmark"}},
                    {"type": "history", "data": {"url": "https://new.test/history"}},
                    {"type": "preferences", "data": {"key": "intl.accept_languages", "value": "zh-CN"}},
                    {"type": "passwords", "data": {"origin_url": "https://new.test", "username": "u", "password": "p", "signon_realm": "https://new.test/"}},
                    {"type": "local_storage", "data": {"origin": "https://new.test", "key": "k", "value": "v"}},
                ],
            )
            job = await engine.create_job(
                ImportJobRequest.from_body(
                    {
                        "target": "existing",
                        "profile_id": target.profile_id,
                        "include_history": True,
                        "include_passwords": True,
                        "include_preferences": True,
                    }
                ),
                path,
            )
            assert job.status == "failed"
            assert job.report.restore_point_id is not None
            assert before == dir_fingerprint(target_dir)
            assert store.profiles[unrelated.profile_id].name == "UnrelatedChanged"
            assert created["pid"] in store.profiles
            assert store.settings.idle_sleep_minutes == 45
            assert not (target_dir / "Default" / "History").exists()
            assert not (target_dir / "Default" / "Preferences").exists()
            assert not (target_dir / "Default" / "Login Data").exists()
        finally:
            store.close()

    asyncio.run(_run())


def test_staging_uses_fresh_inodes_even_without_clonefile(tmp_path: Path, monkeypatch) -> None:
    async def _run() -> None:
        store, snapshots, _vault, font_rec, _coord, engine = make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="Inode", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            target_dir = snapshots.profile_dir(profile.profile_id)
            (target_dir / "Default").mkdir(parents=True)
            history = target_dir / "Default" / "History"
            history.write_bytes(b"original-history-bytes")
            monkeypatch.setattr(storage_cow, "_DARWIN_CLONEFILE", None)
            workspace = engine.workspace_root / "inode-job"
            workspace.mkdir(parents=True)
            stage, _ = engine._prepare_stage(workspace, profile.profile_id)
            staged = stage / "Default" / "History"
            assert os.stat(staged).st_ino != os.stat(history).st_ino
            staged.write_bytes(b"mutated-in-stage")
            assert history.read_bytes() == b"original-history-bytes"
        finally:
            store.close()

    asyncio.run(_run())


def test_idempotency_survives_store_restart_and_rejects_fingerprint_mismatch(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, engine = make_env(tmp_path)
        path = bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}])
        request = ImportJobRequest.from_body(
            {"target": "new", "direct_egress_confirmed": True, "idempotency_key": "durable-key"}
        )
        try:
            first = await engine.create_job(request, path)
            assert first.status == "complete"
            profile_id = first.profile_id
            store.write_checkpoint()
        finally:
            store.close()

        store2, _snap2, _vault2, _font2, _coord2, engine2 = make_env(tmp_path)
        try:
            replay = await engine2.create_job(request, path)
            assert replay.job_id == first.job_id
            assert replay.profile_id == profile_id
            assert len(store2.profiles) == 1
            assert len(store2.import_bindings) == 1

            mismatch = ImportJobRequest.from_body(
                {
                    "target": "new",
                    "direct_egress_confirmed": True,
                    "binding_policy": "create",
                    "idempotency_key": "durable-key",
                }
            )
            with pytest.raises(ImportRequestError) as exc:
                await engine2.create_job(mismatch, path)
            assert exc.value.reason == "idempotency_key_conflict"
        finally:
            store2.close()

    asyncio.run(_run())


def test_event_loop_ticks_while_large_import_runs(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, engine = make_env(tmp_path)
        try:
            recording_injector(engine, [])
            records = [
                {"type": "history", "data": {"url": f"https://bulk.test/{i}", "visit_count": 1}}
                for i in range(12000)
            ]
            path = bundle(tmp_path, records)
            ticks = 0
            done = asyncio.Event()

            async def _ticker() -> None:
                nonlocal ticks
                while not done.is_set():
                    ticks += 1
                    await asyncio.sleep(0.001)

            ticker = asyncio.create_task(_ticker())
            job = await engine.create_job(
                ImportJobRequest.from_body(
                    {"target": "new", "direct_egress_confirmed": True, "include_history": True}
                ),
                path,
            )
            done.set()
            await ticker
            assert job.status == "complete"
            assert ticks > 8, ticks
        finally:
            store.close()

    asyncio.run(_run())


def test_fresh_history_and_login_db_are_migration_ready(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, _font, _coord, engine = make_env(tmp_path)
        try:
            recording_injector(engine, [])
            job = await engine.create_job(
                ImportJobRequest.from_body(
                    {
                        "target": "new",
                        "direct_egress_confirmed": True,
                        "include_history": True,
                        "include_passwords": True,
                    }
                ),
                bundle(
                    tmp_path,
                    [
                        {"type": "history", "data": {"url": "https://h.test", "visit_count": 2}},
                        {"type": "passwords", "data": {"origin_url": "https://h.test", "username": "u", "password": "p", "signon_realm": "https://h.test/"}},
                    ],
                ),
            )
            assert job.status == "complete", job.to_dict()
            profile_dir = snapshots.profile_dir(job.profile_id)
            conn = sqlite3.connect(profile_dir / "Default" / "History")
            try:
                assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                version = conn.execute("SELECT value FROM meta WHERE key='version'").fetchone()[0]
                # History is written as a complete v70 schema: the engine must not
                # run its destructive 0 -> 70 migration (review f0014).
                assert version == "70"
                tables = {
                    row[0]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                assert {"urls", "visits", "visit_source", "keyword_search_terms", "segments", "downloads"} <= tables
                assert conn.execute("SELECT COUNT(*) FROM urls").fetchone()[0] == 1
                assert conn.execute("SELECT COUNT(*) FROM visits").fetchone()[0] == 1
            finally:
                conn.close()
            conn = sqlite3.connect(profile_dir / "Default" / "Login Data")
            try:
                assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                version = conn.execute("SELECT value FROM meta WHERE key='version'").fetchone()[0]
                assert version == "0"
                tables = {
                    row[0]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                assert {"logins", "meta"} <= tables
                cols = {row[1] for row in conn.execute("PRAGMA table_info(logins)").fetchall()}
                assert {"origin_url", "username_value", "password_value", "signon_realm"} <= cols
            finally:
                conn.close()
        finally:
            store.close()

    asyncio.run(_run())


def test_type_coercion_failure_is_counted_not_whole_job_abort(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, engine = make_env(tmp_path)
        try:
            recording_injector(engine, [])
            job = await engine.create_job(
                ImportJobRequest.from_body(
                    {"target": "new", "direct_egress_confirmed": True, "include_history": True}
                ),
                bundle(
                    tmp_path,
                    [
                        {"type": "cookies", "data": {"host_key": "a.test", "name": "bad", "value": "v", "expires_utc": "not-a-number"}},
                        {"type": "bookmarks", "data": {"url": "https://good.test"}},
                        {"type": "history", "data": {"url": "https://bad.test", "visit_count": "abc"}},
                    ],
                ),
            )
            report = job.report.to_dict()
            assert job.status == "partial", report
            assert report["types"]["cookies"]["failed"] == 1
            assert report["types"]["history"]["failed"] == 1
            assert report["types"]["bookmarks"]["imported"] == 1
        finally:
            store.close()

    asyncio.run(_run())


def test_binding_create_policy_and_type_counts_after_import(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, engine = make_env(tmp_path)
        try:
            recording_injector(engine, [])
            path = bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}])
            first = await engine.create_job(
                ImportJobRequest.from_body({"target": "new", "direct_egress_confirmed": True}), path
            )
            second = await engine.create_job(
                ImportJobRequest.from_body(
                    {"target": "new", "direct_egress_confirmed": True, "binding_policy": "create"}
                ),
                path,
            )
            assert second.status == "complete"
            assert len(store.profiles) == 2
            binding = store.get_import_binding(first.profile_id)
            assert binding is not None
            assert binding.type_counts["bookmarks"] == {"imported": 1, "skipped": 0, "failed": 0}
            assert binding.last_imported_at
        finally:
            store.close()

    asyncio.run(_run())


def test_redaction_covers_logs_and_failure_reports(tmp_path: Path, caplog) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, engine = make_env(tmp_path)
        try:
            injector = FakeInjector()
            injector.fail_with = RuntimeError("boom")
            engine.injector = injector
            job = await engine.create_job(
                ImportJobRequest.from_body({"target": "new", "direct_egress_confirmed": True}),
                bundle(
                    tmp_path,
                    [
                        {"type": "cookies", "data": {"host_key": "a.test", "name": "c", "value": "COOKIE_SECRET_X"}},
                        {"type": "local_storage", "data": {"origin": "https://a.test", "key": "k", "value": "LS_SECRET_X"}},
                    ],
                ),
            )
            assert job.status == "failed"
            haystacks = [
                json.dumps(job.to_dict()),
                store.export_checkpoint_bytes().decode("utf-8"),
                (store.storage_dir / "state_wal.jsonl").read_text(encoding="utf-8"),
                caplog.text,
                repr(caplog.records),
            ]
            for haystack in haystacks:
                assert "COOKIE_SECRET_X" not in haystack
                assert "LS_SECRET_X" not in haystack
        finally:
            store.close()

    asyncio.run(_run())


def test_import_binding_checkpoint_roundtrip_and_backward_compat(tmp_path: Path) -> None:
    store = AuthoritativeStateStore(tmp_path / "state")
    try:
        profile = store.create_profile(name="Bound")
        store.upsert_import_binding(
            ImportSourceBinding(
                profile_id=profile.profile_id,
                browser="chrome",
                profile_identifier="Default",
                source_platform="macos",
                chrome_version="158",
                type_counts={"cookies": {"imported": 2, "skipped": 0, "failed": 0}},
            )
        )
        raw = store.export_checkpoint_bytes()
        assert b"import_bindings" in raw
        legacy = json.loads(raw.decode("utf-8"))
        legacy.pop("import_bindings")
        store.load_checkpoint_bytes_in_memory(json.dumps(legacy).encode("utf-8"))
        assert store.import_bindings == {}
    finally:
        store.close()

    reopened = AuthoritativeStateStore(tmp_path / "state2")
    try:
        profile2 = reopened.create_profile(name="Bound2")
        reopened.upsert_import_binding(
            ImportSourceBinding(
                profile_id=profile2.profile_id,
                browser="chrome",
                profile_identifier="Profile 1",
                source_platform="windows",
            )
        )
        reopened.write_checkpoint()
    finally:
        reopened.close()
    reloaded = AuthoritativeStateStore(tmp_path / "state2")
    try:
        binding = reloaded.get_import_binding(profile2.profile_id)
        assert binding is not None and binding.profile_identifier == "Profile 1"
        assert reloaded.find_binding_by_source("chrome", "Profile 1") is not None
    finally:
        reloaded.close()


def test_linux_password_v10_roundtrip(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    outcome = write_passwords_offline(
        tmp_path,
        iter([{"origin_url": "https://a.test", "username": "u", "password": "s3cret", "signon_realm": "https://a.test/"}]),
        target_os="linux",
    )
    assert outcome.imported == 1
    conn = sqlite3.connect(tmp_path / "Default" / "Login Data")
    blob = conn.execute("SELECT password_value FROM logins").fetchone()[0]
    conn.close()
    assert blob[:3] == b"v10"
    key = hashlib.pbkdf2_hmac("sha1", b"peanuts", b"saltysalt", 1, 16)
    decryptor = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).decryptor()
    padded = decryptor.update(blob[3:]) + decryptor.finalize()
    assert padded[:-padded[-1]].decode("utf-8") == "s3cret"


def test_token_store_single_use_and_expiry() -> None:
    now = [1000.0]
    store = ImportTokenStore(clock=lambda: now[0])
    token, _ = store.issue(ttl_seconds=10)
    assert store.is_valid(token)
    assert store.consume(token) is True
    assert store.consume(token) is False

    expired, _ = store.issue(ttl_seconds=1)
    now[0] += 2
    assert store.is_valid(expired) is False


def _find_chrome_binary() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if os.path.exists(mac):
        return mac
    return None


def _find_free_port() -> int:
    import socket

    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _devtools_ws_url(port: int, timeout: float = 30.0) -> str:
    """Poll the DevTools version endpoint until a real engine is actually up."""
    import urllib.request

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + timeout
    last: Exception | None = None
    while time.time() < deadline:
        try:
            with opener.open(f"http://127.0.0.1:{port}/json/version", timeout=2) as resp:
                return str(json.loads(resp.read().decode("utf-8"))["webSocketDebuggerUrl"])
        except Exception as exc:  # noqa: BLE001 - retry until deadline
            last = exc
        time.sleep(0.25)
    raise RuntimeError(f"chrome DevTools endpoint never became ready: {last!r}")


def _close_chrome_via_cdp(ws_url: str) -> None:
    """Ask the booted engine to exit cleanly over its DevTools endpoint."""

    async def _run() -> None:
        import websockets

        async with websockets.connect(ws_url, open_timeout=10, max_size=None) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
            with suppress(Exception):
                await asyncio.wait_for(ws.recv(), timeout=5)

    asyncio.run(asyncio.wait_for(_run(), timeout=20))


def test_generated_history_survives_real_chrome_startup(tmp_path: Path) -> None:
    """Environment gate: prove a real Chromium engine boots and keeps the rows.

    A no-op binary cannot expose a DevTools endpoint, so reaching the handshake
    proves a real engine booted; engine-created ``Local State``/``Preferences``
    are also asserted. After the engine exits, the writer-produced v70
    ``urls``/``visits`` rows must still be readable. This is a local Chrome 158
    regression guard, not t0353's CloakBrowser 145/146 engine evidence.
    """
    chrome = _find_chrome_binary()
    if not chrome:
        pytest.skip("chrome binary unavailable: cannot verify History engine readback")
    profile_dir = tmp_path / "udd"
    visit_time = int((time.time() + 11644473600) * 1_000_000)
    outcome = write_history_offline(
        profile_dir,
        iter(
            [
                {
                    "url": "https://history-survives.test/",
                    "title": "T",
                    "visit_count": 1,
                    "last_visit_time": visit_time,
                }
            ]
        ),
    )
    assert outcome.imported == 1 and outcome.failed == 0
    assert not (profile_dir / "Local State").exists()
    port = _find_free_port()
    proc = subprocess.Popen(
        [
            chrome,
            "--headless=new",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-gpu",
            "--disable-extensions",
            "--disable-sync",
            "--disable-background-networking",
            f"--remote-debugging-port={port}",
            "about:blank",
        ],
        # DEVNULL (not PIPE): Chrome helper processes inherit the fds, so a PIPE
        # would never hit EOF and communicate() would hang forever.
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ws_url = _devtools_ws_url(port)
    except Exception as exc:  # noqa: BLE001
        proc.kill()
        proc.wait(timeout=10)
        pytest.fail(f"chrome did not boot (no DevTools endpoint): {exc!r}")
    else:
        _close_chrome_via_cdp(ws_url)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
    # A no-op binary never exposes a DevTools endpoint, so reaching here proves a
    # real engine booted. macOS Chrome 158 may exit 2 on its teardown watchdog even
    # after a clean Browser.close, so we assert the handshake + side effects rather
    # than a strict return code.
    # Engine-created side effects prove the process really started.
    assert (profile_dir / "Local State").is_file()
    assert (profile_dir / "Default" / "Preferences").is_file()
    conn = sqlite3.connect(profile_dir / "Default" / "History")
    try:
        version = conn.execute("SELECT value FROM meta WHERE key='version'").fetchone()[0]
        assert version == "70"
        assert conn.execute("SELECT COUNT(*) FROM urls").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM visits").fetchone()[0] == 1
    finally:
        conn.close()
