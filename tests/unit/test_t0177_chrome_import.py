"""t0177 unit tests: Chrome ImportBundle validation, ImportJob engine, bindings, rollback."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest
from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    ImportJobRequest,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
)
from cbrowser.next_core.chrome_import import (
    ChromeImportEngine,
    TypeOutcome,
    encode_bundle,
)


class FakeInjector:
    def __init__(self, *, block: asyncio.Event | None = None, done: asyncio.Event | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.block = block
        self.done = done
        self.fail_with: Exception | None = None

    async def apply(self, profile_id: str, record_type: str, records):
        if self.done is not None:
            self.done.set()
        if self.block is not None:
            await self.block.wait()
        outcome = TypeOutcome()
        for record in records:
            if self.fail_with is not None:
                raise self.fail_with
            self.calls.append((record_type, record))
            outcome.ok()
        return outcome


def _make_env(tmp_path: Path):
    store = AuthoritativeStateStore(tmp_path / "state")
    snapshots = CowSnapshotStore(tmp_path / "storage")
    vault = SealedAssetVault(tmp_path / "vault")
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    (fonts / "Font.ttf").write_bytes(b"TTF" * 8)
    font_rec = vault.import_and_seal_directory(
        asset_kind="font_set", source_dir=fonts, platform="macos"
    )
    coordinator = ZygoteSandboxCoordinator(store, snapshots, vault, container_mode=True)
    injector = FakeInjector()
    engine = ChromeImportEngine(
        store,
        snapshots,
        coordinator,
        vault=vault,
        injector=injector,
        container_mode=True,
        random_seed_source=lambda low, high: 424242,
    )
    return store, snapshots, vault, font_rec, coordinator, injector, engine


HEADER = {
    "format": "cbrowser.chrome-import",
    "version": 1,
    "source": {
        "browser": "chrome",
        "profile_identifier": "Default",
        "platform": "macos",
        "chrome_version": "158.0.8127.108",
    },
}


def _write_bundle(tmp_path: Path, records, header: dict | None = None) -> Path:
    path = tmp_path / "bundle.ndjson"
    path.write_bytes(encode_bundle(header or HEADER, records))
    return path


def _records() -> list[dict]:
    return [
        {"type": "cookies", "data": {"host_key": ".example.test", "name": "sid", "value": "cookie-secret", "path": "/", "secure": True, "http_only": True}},
        {"type": "bookmarks", "data": {"url": "https://example.test/a", "title": "A"}},
        {"type": "history", "data": {"url": "https://example.test/h", "title": "H"}},
        {"type": "passwords", "data": {"origin_url": "https://example.test", "username": "u", "password": "password-secret", "signon_realm": "https://example.test/"}},
        {"type": "preferences", "data": {"key": "intl.accept_languages", "value": "zh-CN,zh"}},
        {"type": "preferences", "data": {"key": "profile.avatar_index", "value": 3}},
        {"type": "local_storage", "data": {"origin": "https://example.test", "key": "ls_key", "value": "ls_value"}},
        {"type": "indexed_db", "data": {"origin": "https://example.test", "name": "db1", "store": "store1", "records": [{"id": 1, "tag": "idb"}]}},
    ]


async def _new_request(**overrides) -> ImportJobRequest:
    body = {
        "target": "new",
        "direct_egress_confirmed": True,
        "include_history": True,
        "include_passwords": True,
        "include_preferences": True,
    }
    body.update(overrides)
    return ImportJobRequest.from_body(body)


def test_bundle_header_rejects_unsupported_version_without_side_effects(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, _font, _coord, _inj, engine = _make_env(tmp_path)
        try:
            header = {**HEADER, "version": 99}
            bundle = _write_bundle(tmp_path, _records(), header)
            with pytest.raises(Exception) as exc:
                await engine.create_job(await _new_request(), bundle)
            assert getattr(exc.value, "reason", "") == "unsupported_bundle_version"
            assert store.profiles == {}
            assert store.import_bindings == {}
            assert list(snapshots.snapshots_dir.iterdir()) == []
        finally:
            store.close()

    asyncio.run(_run())


def test_bundle_missing_format_is_rejected_without_side_effects(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, _font, _coord, _inj, engine = _make_env(tmp_path)
        try:
            header = {k: v for k, v in HEADER.items() if k != "format"}
            bundle = _write_bundle(tmp_path, _records(), header)
            with pytest.raises(Exception) as exc:
                await engine.create_job(await _new_request(), bundle)
            assert getattr(exc.value, "reason", "") == "invalid_bundle"
            assert store.profiles == {}
            assert list(snapshots.snapshots_dir.iterdir()) == []
        finally:
            store.close()

    asyncio.run(_run())


def test_new_import_generates_independent_seed_and_offline_data(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, font_rec, _coord, injector, engine = _make_env(tmp_path)
        try:
            bundle = _write_bundle(tmp_path, _records() + [
                {"type": "cookies", "data": {"host_key": ".example.test", "name": "sid", "value": "cookie-newer", "path": "/", "secure": True, "http_only": True}},
            ])
            job = await engine.create_job(await _new_request(), bundle)
            assert job.status == "complete", job.to_dict()
            pid = job.profile_id
            assert pid
            profile = store.profiles[pid]
            assert 100000 <= profile.fingerprint_seed <= 999999
            assert profile.fingerprint_seed == 424242
            assert profile.fingerprint_platform == "macos"
            assert profile.font_set_id == font_rec.asset_id
            assert profile.runtime.observed_state == "stopped"
            report = job.report.to_dict()
            assert report["types"]["cookies"]["imported"] == 1
            assert report["types"]["cookies"]["skipped"] == 1
            assert report["types"]["preferences"]["imported"] == 1
            assert report["types"]["preferences"]["skipped"] == 1
            assert report["types"]["preferences"]["reasons"]["unsupported_preference"] == 1
            assert "egress_change_may_invalidate_sessions" not in report["risk"]
            assert "direct_egress_confirmed_sessions_may_invalidate" in report["risk"]
            profile_dir = snapshots.profile_dir(pid)
            conn = sqlite3.connect(profile_dir / "Default" / "Cookies")
            row = conn.execute("SELECT value, is_httponly FROM cookies WHERE name='sid'").fetchone()
            conn.close()
            assert row == ("cookie-newer", 1)
            bookmarks = json.loads((profile_dir / "Default" / "Bookmarks").read_text(encoding="utf-8"))
            assert bookmarks["roots"]["bookmark_bar"]["children"][0]["url"] == "https://example.test/a"
            hist = sqlite3.connect(profile_dir / "Default" / "History")
            assert hist.execute("SELECT count(*) FROM urls").fetchone()[0] == 1
            hist.close()
            prefs = json.loads((profile_dir / "Default" / "Preferences").read_text(encoding="utf-8"))
            assert prefs["intl"]["accept_languages"] == "zh-CN,zh"
            assert {call[0] for call in injector.calls} == {"local_storage", "indexed_db"}
            binding = store.get_import_binding(pid)
            assert binding is not None and binding.profile_identifier == "Default"
        finally:
            store.close()

    asyncio.run(_run())


def test_new_import_requires_egress_choice_and_font_set(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, _inj, engine = _make_env(tmp_path)
        try:
            bundle = _write_bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}])
            request = ImportJobRequest.from_body({"target": "new"})
            job = await engine.create_job(request, bundle)
            assert job.status == "failed"
            assert job.error == "egress_choice_required"
            assert store.profiles == {}

            # Windows source with only a macOS font set sealed must not silently fall back.
            win_header = {
                **HEADER,
                "source": {**HEADER["source"], "platform": "windows"},
            }
            win_bundle = _write_bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}], win_header)
            job2 = await engine.create_job(
                ImportJobRequest.from_body({"target": "new", "direct_egress_confirmed": True}),
                win_bundle,
            )
            assert job2.status == "failed"
            assert job2.error == "font_set_unavailable"
            assert store.profiles == {}
        finally:
            store.close()

    asyncio.run(_run())


def test_existing_import_preserves_identity_and_type_semantics(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, vault, font_rec, _coord, injector, engine = _make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="Keep Me",
                fingerprint_platform="macos",
                fingerprint_seed=654321,
                font_set_id=font_rec.asset_id,
            )
            profile_dir = snapshots.profile_dir(profile.profile_id)
            (profile_dir / "Default").mkdir(parents=True)
            untouched = profile_dir / "Default" / "Top Sites"
            untouched.write_text("keep-me", encoding="utf-8")
            (profile_dir / "Default" / "Bookmarks").write_text(
                json.dumps(
                    {
                        "roots": {
                            "bookmark_bar": {
                                "children": [{"type": "url", "url": "https://example.test/a", "name": "old", "id": "7"}],
                                "id": "1",
                                "name": "Bookmarks Bar",
                                "type": "folder",
                            }
                        },
                        "version": 1,
                    }
                ),
                encoding="utf-8",
            )
            hist_conn = sqlite3.connect(profile_dir / "Default" / "History")
            hist_conn.executescript(
                "CREATE TABLE urls(id INTEGER PRIMARY KEY AUTOINCREMENT, url LONGVARCHAR,"
                " title LONGVARCHAR, visit_count INTEGER DEFAULT 0 NOT NULL,"
                " typed_count INTEGER DEFAULT 0 NOT NULL, last_visit_time INTEGER NOT NULL,"
                " hidden INTEGER DEFAULT 0 NOT NULL);"
            )
            hist_conn.execute(
                "INSERT INTO urls(url, title, visit_count, typed_count, last_visit_time, hidden)"
                " VALUES ('https://preexisting.test', 'old', 1, 0, 1, 0)"
            )
            hist_conn.commit()
            hist_conn.close()
            bundle = _write_bundle(tmp_path, _records())
            job = await engine.create_job(
                ImportJobRequest.from_body(
                    {
                        "target": "existing",
                        "profile_id": profile.profile_id,
                        "include_history": True,
                        "include_passwords": True,
                        "include_preferences": True,
                    }
                ),
                bundle,
            )
            assert job.status == "complete", job.to_dict()
            updated = store.profiles[profile.profile_id]
            assert updated.profile_id == profile.profile_id
            assert updated.name == "Keep Me"
            assert updated.fingerprint_seed == 654321
            assert updated.fingerprint_platform == "macos"
            assert job.report.restore_point_id is not None
            assert {call[0] for call in injector.calls} == {"cookies", "local_storage", "indexed_db"}
            bookmarks = json.loads((profile_dir / "Default" / "Bookmarks").read_text(encoding="utf-8"))
            urls = [c["url"] for c in bookmarks["roots"]["bookmark_bar"]["children"]]
            assert urls == ["https://example.test/a"]
            assert untouched.read_text(encoding="utf-8") == "keep-me"
            hist_conn = sqlite3.connect(profile_dir / "Default" / "History")
            history_urls = {row[0] for row in hist_conn.execute("SELECT url FROM urls").fetchall()}
            hist_conn.close()
            assert {"https://preexisting.test", "https://example.test/h"} <= history_urls
            login_conn = sqlite3.connect(profile_dir / "Default" / "Login Data")
            login_row = login_conn.execute(
                "SELECT username_value FROM logins WHERE origin_url='https://example.test'"
            ).fetchone()
            login_conn.close()
            assert login_row == ("u",)
        finally:
            store.close()

    asyncio.run(_run())


def test_schema_newer_does_not_block_other_types(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, _inj, engine = _make_env(tmp_path)
        try:
            records = [
                {"type": "cookies", "data": {"host_key": "a.test", "name": "n", "value": "v", "schema_version": 999}},
                {"type": "cookies", "data": {"host_key": "b.test", "name": "ok", "value": "v"}},
                {"type": "bookmarks", "data": {"url": "https://ok.test"}},
            ]
            job = await engine.create_job(await _new_request(), _write_bundle(tmp_path, records))
            report = job.report.to_dict()
            assert job.status == "partial"
            assert report["types"]["cookies"]["failed"] == 1
            assert report["types"]["cookies"]["imported"] == 1
            assert report["types"]["cookies"]["reasons"]["schema_newer"] == 1
            assert report["types"]["bookmarks"]["imported"] == 1
        finally:
            store.close()

    asyncio.run(_run())


def test_idempotency_returns_same_job_and_does_not_duplicate(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, _inj, engine = _make_env(tmp_path)
        try:
            bundle = _write_bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}])
            req = await _new_request(idempotency_key="idem-key-1")
            first = await engine.create_job(req, bundle)
            second = await engine.create_job(req, bundle)
            assert first.job_id == second.job_id
            assert len(store.profiles) == 1
            assert len(store.import_bindings) == 1
        finally:
            store.close()

    asyncio.run(_run())


def test_binding_conflict_rebind_and_unbind(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, font_rec, _coord, _inj, engine = _make_env(tmp_path)
        try:
            bundle = _write_bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}])
            first = await engine.create_job(await _new_request(), bundle)
            target = store.create_profile(name="Other", fingerprint_platform="macos", font_set_id=font_rec.asset_id)

            # Same source to a different existing profile is a conflict by default.
            conflict = await engine.create_job(
                ImportJobRequest.from_body({"target": "existing", "profile_id": target.profile_id}),
                bundle,
            )
            assert conflict.status == "failed"
            assert conflict.error == "binding_conflict"

            rebound = await engine.create_job(
                ImportJobRequest.from_body(
                    {"target": "existing", "profile_id": target.profile_id, "binding_policy": "rebind"}
                ),
                bundle,
            )
            assert rebound.status == "complete", rebound.to_dict()
            assert store.get_import_binding(target.profile_id) is not None
            assert store.get_import_binding(first.profile_id) is None

            store.delete_import_binding(target.profile_id)
            assert store.get_import_binding(target.profile_id) is None
            assert target.profile_id in store.profiles
        finally:
            store.close()

    asyncio.run(_run())


def test_failure_injection_rolls_back_existing_profile(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, font_rec, coord, injector, engine = _make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="Rollback Me",
                fingerprint_platform="macos",
                fingerprint_seed=654321,
                font_set_id=font_rec.asset_id,
            )
            profile_dir = snapshots.profile_dir(profile.profile_id)
            (profile_dir / "Default").mkdir(parents=True)
            sentinel = profile_dir / "Default" / "sentinel.txt"
            sentinel.write_text("before", encoding="utf-8")
            injector.fail_with = RuntimeError("injected cdp failure")

            job = await engine.create_job(
                ImportJobRequest.from_body(
                    {
                        "target": "existing",
                        "profile_id": profile.profile_id,
                        "include_history": True,
                        "include_passwords": True,
                        "include_preferences": True,
                    }
                ),
                _write_bundle(tmp_path, _records()),
            )
            assert job.status == "failed"
            assert job.error == "db_locked"
            assert store.profiles[profile.profile_id].fingerprint_seed == 654321
            assert sentinel.read_text(encoding="utf-8") == "before"
            assert not (profile_dir / "Default" / "Cookies").exists()
            assert store.get_import_binding(profile.profile_id) is None
            assert not coord.active_sandboxes
            bookmarks = profile_dir / "Default" / "Bookmarks"
            assert not bookmarks.exists() or "example.test" not in bookmarks.read_text(
                encoding="utf-8"
            )
        finally:
            store.close()

    asyncio.run(_run())


def test_concurrent_imports_are_fenced_per_environment(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, font_rec, _coord, _inj, engine = _make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="Fenced", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            bundle = _write_bundle(tmp_path, [{"type": "local_storage", "data": {"origin": "https://a.test", "key": "k", "value": "v"}}])
            block = asyncio.Event()
            started = asyncio.Event()
            slow = FakeInjector(block=block, done=started)
            engine.injector = slow
            req = ImportJobRequest.from_body({"target": "existing", "profile_id": profile.profile_id})
            first_task = asyncio.create_task(engine.create_job(req, bundle))
            await asyncio.wait_for(started.wait(), timeout=2)
            assert engine.is_fenced(profile.profile_id)
            second = await engine.create_job(req, bundle)
            assert second.status == "failed"
            assert second.error == "target_not_stopped"
            block.set()
            first = await asyncio.wait_for(first_task, timeout=5)
            assert first.status == "complete"
            assert not engine.is_fenced(profile.profile_id)
        finally:
            store.close()

    asyncio.run(_run())


def test_running_target_is_rejected(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, font_rec, _coord, _inj, engine = _make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="Running", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            store.transition_runtime(profile.profile_id, observed_state="running", runtime_instance_id="inst_1")
            with pytest.raises(Exception) as exc:
                await engine.create_job(
                    ImportJobRequest.from_body({"target": "existing", "profile_id": profile.profile_id}),
                    _write_bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}]),
                )
            assert getattr(exc.value, "reason", "") == "target_not_stopped"
            assert store.get_import_binding(profile.profile_id) is None
        finally:
            store.close()

    asyncio.run(_run())


def test_unsupported_target_platform_is_rejected(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, _inj, engine = _make_env(tmp_path)
        try:
            linux_header = {
                **HEADER,
                "source": {**HEADER["source"], "platform": "linux"},
            }
            job = await engine.create_job(
                await _new_request(),
                _write_bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}], linux_header),
            )
            assert job.status == "failed"
            assert job.error == "unsupported_platform"
            assert store.profiles == {}
        finally:
            store.close()

    asyncio.run(_run())


def test_all_types_failing_reports_failed_overall(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, _inj, engine = _make_env(tmp_path)
        try:
            job = await engine.create_job(
                await _new_request(),
                _write_bundle(
                    tmp_path,
                    [{"type": "cookies", "data": {"host_key": "a.test", "name": "n", "value": "v", "schema_version": 999}}],
                ),
            )
            assert job.status == "failed"
            assert job.report.to_dict()["overall"] == "failed"
            assert job.report.to_dict()["types"]["cookies"]["reasons"]["schema_newer"] == 1
            # A failed new import leaves no environment or binding residue.
            assert store.profiles == {}
            assert store.import_bindings == {}
        finally:
            store.close()

    asyncio.run(_run())


def test_repeat_import_same_source_into_same_profile_is_allowed(tmp_path: Path) -> None:
    async def _run() -> None:
        store, _snap, _vault, _font, _coord, _inj, engine = _make_env(tmp_path)
        try:
            bundle = _write_bundle(tmp_path, [{"type": "bookmarks", "data": {"url": "https://a.test"}}])
            first = await engine.create_job(await _new_request(), bundle)
            pid = first.profile_id
            second = await engine.create_job(
                ImportJobRequest.from_body({"target": "existing", "profile_id": pid}),
                bundle,
            )
            assert second.status == "complete", second.to_dict()
            assert len(store.import_bindings) == 1
        finally:
            store.close()

    asyncio.run(_run())


def test_cancel_during_injection_rolls_back_and_releases_fence(tmp_path: Path) -> None:
    async def _run() -> None:
        store, snapshots, _vault, font_rec, _coord, _inj, engine = _make_env(tmp_path)
        try:
            profile = store.create_profile(
                name="Cancel Me", fingerprint_platform="macos", font_set_id=font_rec.asset_id
            )
            profile_dir = snapshots.profile_dir(profile.profile_id)
            (profile_dir / "Default").mkdir(parents=True)
            sentinel = profile_dir / "Default" / "sentinel.txt"
            sentinel.write_text("before", encoding="utf-8")
            block = asyncio.Event()
            started = asyncio.Event()
            engine.injector = FakeInjector(block=block, done=started)
            bundle = _write_bundle(
                tmp_path,
                [
                    {"type": "cookies", "data": {"host_key": ".a.test", "name": "sid", "value": "v"}},
                    {"type": "bookmarks", "data": {"url": "https://cancel.test", "title": "C"}},
                ],
            )
            task = asyncio.create_task(
                engine.create_job(
                    ImportJobRequest.from_body({"target": "existing", "profile_id": profile.profile_id}),
                    bundle,
                )
            )
            await asyncio.wait_for(started.wait(), timeout=2)
            job_id = next(iter(engine._jobs))
            assert engine.cancel(job_id) is True
            block.set()
            job = await asyncio.wait_for(task, timeout=5)
            assert job.status == "cancelled"
            assert job.error == "cancelled"
            assert sentinel.read_text(encoding="utf-8") == "before"
            assert store.get_import_binding(profile.profile_id) is None
            assert not engine.is_fenced(profile.profile_id)
            assert list(engine.workspace_root.iterdir()) == []
            bookmarks = profile_dir / "Default" / "Bookmarks"
            assert not bookmarks.exists() or "cancel.test" not in bookmarks.read_text(
                encoding="utf-8"
            )
        finally:
            store.close()

    asyncio.run(_run())
