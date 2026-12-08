"""t0356: cross-platform migrated profile sanitization and one-time repair."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from cbrowser.next_core.desktop_runtime import bootstrap_desktop
from cbrowser.next_core.docker_desktop_migration import migrate_to_desktop
from cbrowser.next_core.migrated_profile_repair import (
    MIGRATION_PROFILE_MARKER,
    ProfileSanitizeError,
    repair_migrated_profiles,
    sanitize_migrated_profile_tree,
)
from cbrowser.next_core.storage_cow import CowSnapshotStore
from cbrowser.next_core.state_store import AuthoritativeStateStore


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_sha(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): _sha(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _seed_profile(profile_dir: Path, *, sync: bool = True) -> dict[str, str]:
    (profile_dir / "Default").mkdir(parents=True)
    (profile_dir / "Default" / "Cookies").write_bytes(b"linux-v10-cookie-db")
    (profile_dir / "Default" / "Bookmarks").write_text('{"roots":{}}', encoding="utf-8")
    (profile_dir / "Default" / "History").write_bytes(b"history-db")
    (profile_dir / "Default" / "Login Data").write_bytes(b"login-db")
    (profile_dir / "Default" / "Preferences").write_text(
        '{"profile":{"exit_type":"Crashed"}}', encoding="utf-8"
    )
    (profile_dir / "Default" / "Secure Preferences").write_text(
        '{"protection":{}}', encoding="utf-8"
    )
    (profile_dir / "Default" / "Local Storage").mkdir()
    (profile_dir / "Default" / "Local Storage" / "leveldb").mkdir()
    (profile_dir / "Default" / "Local Storage" / "leveldb" / "000001.log").write_bytes(
        b"ls"
    )
    (profile_dir / "Default" / "IndexedDB" / "origin.indexeddb.leveldb").mkdir(parents=True)
    (profile_dir / "Default" / "IndexedDB" / "origin.indexeddb.leveldb" / "000001.log").write_bytes(
        b"idb"
    )
    (profile_dir / "Default" / "Sessions").mkdir()
    (profile_dir / "Default" / "Sessions" / "Session_1").write_bytes(b"session")
    (profile_dir / "Local State").write_text('{"os_crypt":{}}', encoding="utf-8")
    if sync:
        (profile_dir / "Default" / "Sync Data").mkdir()
        (profile_dir / "Default" / "Sync Data" / "LevelDB").mkdir()
        (profile_dir / "Default" / "Sync Data" / "LevelDB" / "CURRENT").write_bytes(
            b"linux-sync"
        )
    return {
        rel: _sha(profile_dir / rel)
        for rel in (
            "Default/Cookies",
            "Default/Bookmarks",
            "Default/History",
            "Default/Login Data",
            "Default/Preferences",
            "Default/Secure Preferences",
            "Default/Local Storage/leveldb/000001.log",
            "Default/IndexedDB/origin.indexeddb.leveldb/000001.log",
            "Default/Sessions/Session_1",
            "Local State",
        )
        if (profile_dir / rel).is_file()
    }


def test_sanitize_removes_only_sync_data_and_marks_profile(tmp_path: Path) -> None:
    profile_dir = tmp_path / "storage" / "profiles" / "prf_migrated"
    retained = _seed_profile(profile_dir)

    removed = sanitize_migrated_profile_tree(profile_dir)

    assert removed == ["Default/Sync Data"]
    assert not (profile_dir / "Default" / "Sync Data").exists()
    for rel, digest in retained.items():
        assert _sha(profile_dir / rel) == digest
    marker = json.loads((profile_dir / MIGRATION_PROFILE_MARKER).read_text(encoding="utf-8"))
    assert marker["version"] == 1
    assert marker["removed"] == ["Default/Sync Data"]
    assert marker["sanitized_at"]


def test_sanitize_is_idempotent_and_records_empty_removal(tmp_path: Path) -> None:
    profile_dir = tmp_path / "profile"
    _seed_profile(profile_dir, sync=False)

    assert sanitize_migrated_profile_tree(profile_dir) == []
    marker = json.loads((profile_dir / MIGRATION_PROFILE_MARKER).read_text(encoding="utf-8"))
    assert marker["removed"] == []
    assert sanitize_migrated_profile_tree(profile_dir) == []


def test_repair_only_touches_unmarked_provenance_profiles(tmp_path: Path) -> None:
    root = tmp_path / "desktop"
    profiles = root / "storage" / "profiles"
    repaired_profile = profiles / "prf_repaired"
    marked_profile = profiles / "prf_marked"
    unlisted_profile = profiles / "prf_user"
    for profile_dir in (repaired_profile, marked_profile, unlisted_profile):
        _seed_profile(profile_dir)
    sanitize_migrated_profile_tree(marked_profile)
    # Simulate the macOS engine regenerating sync state after an earlier
    # sanitization: the marker must keep later repair runs away.
    (marked_profile / "Default" / "Sync Data" / "LevelDB").mkdir(parents=True)
    (marked_profile / "Default" / "Sync Data" / "LevelDB" / "CURRENT").write_bytes(
        b"mac-regenerated"
    )
    (root / "state").mkdir(parents=True)
    (root / "state" / "migration_provenance.json").write_text(
        json.dumps(
            {
                "migrated_profiles": {
                    "prf_repaired": {"migrated_at": "2026-12-08T00:00:00Z"},
                    "prf_marked": {"migrated_at": "2026-12-08T00:00:00Z"},
                }
            }
        ),
        encoding="utf-8",
    )

    marked_before = _tree_sha(marked_profile)
    unlisted_before = _tree_sha(unlisted_profile)
    report = repair_migrated_profiles(root)
    assert report.repaired == ("prf_repaired",)
    assert report.failed == ()
    assert not (repaired_profile / "Default" / "Sync Data").exists()
    assert (repaired_profile / MIGRATION_PROFILE_MARKER).is_file()
    assert (marked_profile / "Default" / "Sync Data").exists()
    assert (unlisted_profile / "Default" / "Sync Data").exists()
    assert _tree_sha(marked_profile) == marked_before
    assert _tree_sha(unlisted_profile) == unlisted_before
    assert not (unlisted_profile / MIGRATION_PROFILE_MARKER).exists()
    assert repair_migrated_profiles(root).repaired == ()


def test_repair_runs_during_desktop_bootstrap(tmp_path: Path) -> None:
    root = tmp_path / "desktop"
    profile_dir = root / "storage" / "profiles" / "prf_boot"
    _seed_profile(profile_dir)
    (root / "state").mkdir(parents=True)
    (root / "state" / "migration_provenance.json").write_text(
        json.dumps({"migrated_profiles": {"prf_boot": {}}}), encoding="utf-8"
    )
    password_file = tmp_path / "admin_password"
    password_file.write_text("test-password-123\n", encoding="utf-8")
    os.chmod(password_file, 0o600)

    bootstrap_desktop(root, password_file=password_file)

    assert not (profile_dir / "Default" / "Sync Data").exists()
    assert (profile_dir / MIGRATION_PROFILE_MARKER).is_file()


def test_migration_sanitizes_copied_profile_but_keeps_user_data(tmp_path: Path) -> None:
    source = tmp_path / "source"
    store = AuthoritativeStateStore(source / "state")
    try:
        profile = store.create_profile(name="Migrated Mac", fingerprint_platform="macos")
        store.write_checkpoint()
    finally:
        store.close()
    profile_dir = source / "storage" / "profiles" / profile.profile_id
    retained = _seed_profile(profile_dir)

    desktop_root = tmp_path / "desktop"
    migrate_to_desktop(source_dir=source, desktop_data_root=desktop_root)

    migrated = desktop_root / "storage" / "profiles" / profile.profile_id
    assert not (migrated / "Default" / "Sync Data").exists()
    assert (migrated / MIGRATION_PROFILE_MARKER).is_file()
    for rel, digest in retained.items():
        assert _sha(migrated / rel) == digest


def test_removal_failure_does_not_write_marker(tmp_path: Path) -> None:
    profile_dir = tmp_path / "profile"
    _seed_profile(profile_dir)
    sync_dir = profile_dir / "Default" / "Sync Data"
    os.chmod(sync_dir, 0o500)
    try:
        with pytest.raises(ProfileSanitizeError):
            sanitize_migrated_profile_tree(profile_dir)
        assert (profile_dir / "Default" / "Sync Data").exists()
        assert not (profile_dir / MIGRATION_PROFILE_MARKER).exists()
    finally:
        os.chmod(sync_dir, 0o700)


def test_repair_isolates_per_profile_failures(tmp_path: Path) -> None:
    root = tmp_path / "desktop"
    broken = root / "storage" / "profiles" / "prf_broken"
    healthy = root / "storage" / "profiles" / "prf_healthy"
    for profile_dir in (broken, healthy):
        _seed_profile(profile_dir)
    (root / "state").mkdir(parents=True)
    (root / "state" / "migration_provenance.json").write_text(
        json.dumps({"migrated_profiles": {"prf_broken": {}, "prf_healthy": {}}}),
        encoding="utf-8",
    )
    # Sync Data itself is removable, but the marker write fails because the
    # profile directory is read-only.
    os.chmod(broken, 0o500)
    try:
        report = repair_migrated_profiles(root)
    finally:
        os.chmod(broken, 0o700)
    assert report.repaired == ("prf_healthy",)
    assert [pid for pid, _reason in report.failed] == ["prf_broken"]
    assert (healthy / MIGRATION_PROFILE_MARKER).is_file()
    assert not (broken / MIGRATION_PROFILE_MARKER).exists()


def test_non_object_provenance_is_ignored(tmp_path: Path) -> None:
    root = tmp_path / "desktop"
    profile_dir = root / "storage" / "profiles" / "prf_x"
    _seed_profile(profile_dir)
    (root / "state").mkdir(parents=True)
    (root / "state" / "migration_provenance.json").write_text("[]", encoding="utf-8")

    report = repair_migrated_profiles(root)

    assert report.repaired == ()
    assert (profile_dir / "Default" / "Sync Data").exists()


def test_restore_point_repair_after_restore(tmp_path: Path) -> None:
    from cbrowser.next_core.storage_cow import RestorePointManifest

    desktop_root = tmp_path / "desktop"
    snaps = CowSnapshotStore(desktop_root / "storage")
    snapshot_id = "rp-migrated"
    snap = snaps.snapshots_dir / snapshot_id
    profile_dir = snap / "profiles" / "prf_restored"
    _seed_profile(profile_dir)
    manifest = RestorePointManifest(
        snapshot_id=snapshot_id,
        created_at="2026-12-08T00:00:00Z",
        mechanism="cow",
        profile_count=1,
        logical_bytes=0,
        checkpoint_seq=1,
        elapsed_ms=0.0,
    )
    (snap / "manifest.json").write_text(json.dumps(manifest.__dict__), encoding="utf-8")
    (snap / "state_checkpoint.json").write_bytes(b"{}")
    (desktop_root / "state").mkdir(parents=True)
    (desktop_root / "state" / "migration_provenance.json").write_text(
        json.dumps({"migrated_profiles": {"prf_restored": {}}}), encoding="utf-8"
    )

    _checkpoint, _manifest = snaps.restore_from_point(snapshot_id)
    assert (desktop_root / "storage" / "profiles" / "prf_restored" / "Default" / "Sync Data").exists()
    report = repair_migrated_profiles(desktop_root)

    assert report.repaired == ("prf_restored",)
    assert not (
        desktop_root / "storage" / "profiles" / "prf_restored" / "Default" / "Sync Data"
    ).exists()


def test_migration_marks_profile_without_source_directory(tmp_path: Path) -> None:
    source = tmp_path / "source"
    store = AuthoritativeStateStore(source / "state")
    try:
        profile = store.create_profile(name="Never Started", fingerprint_platform="macos")
        store.write_checkpoint()
    finally:
        store.close()

    desktop_root = tmp_path / "desktop"
    migrate_to_desktop(source_dir=source, desktop_data_root=desktop_root)

    profile_dir = desktop_root / "storage" / "profiles" / profile.profile_id
    marker = json.loads((profile_dir / MIGRATION_PROFILE_MARKER).read_text(encoding="utf-8"))
    assert marker["removed"] == []


def test_migration_sanitizes_existing_orphan_target_directory(tmp_path: Path) -> None:
    source = tmp_path / "source"
    store = AuthoritativeStateStore(source / "state")
    try:
        profile = store.create_profile(name="Orphan Target", fingerprint_platform="macos")
        store.write_checkpoint()
    finally:
        store.close()
    profile_dir = source / "storage" / "profiles" / profile.profile_id
    _seed_profile(profile_dir)

    desktop_root = tmp_path / "desktop"
    orphan = desktop_root / "storage" / "profiles" / profile.profile_id
    (orphan / "Default" / "Sync Data" / "LevelDB").mkdir(parents=True)
    (orphan / "Default" / "Sync Data" / "LevelDB" / "CURRENT").write_bytes(b"linux")
    (orphan / "Default" / "Cookies").write_bytes(b"orphan-cookie")

    migrate_to_desktop(source_dir=source, desktop_data_root=desktop_root)

    assert not (orphan / "Default" / "Sync Data").exists()
    assert (orphan / "Default" / "Cookies").read_bytes() == b"orphan-cookie"
    assert (orphan / MIGRATION_PROFILE_MARKER).is_file()


def test_restore_route_repairs_migrated_profile(tmp_path: Path) -> None:
    import asyncio

    from cbrowser.next_core.control_server import SingleCoreControlHub
    from cbrowser.next_core.sandbox_zygote import ZygoteSandboxCoordinator
    from cbrowser.next_core.storage_cow import CowSnapshotStore, SealedAssetVault

    async def _run() -> None:
        root = tmp_path / "desktop"
        store = AuthoritativeStateStore(root / "state")
        snaps = CowSnapshotStore(root / "storage")
        vault = SealedAssetVault(root / "vault")
        coordinator = ZygoteSandboxCoordinator(store, snaps, vault, container_mode=False)
        phrase = "t0356-hub-secret"
        hub = SingleCoreControlHub(
            store=store,
            snapshots=snaps,
            coordinator=coordinator,
            vault=vault,
            **{"admin_" + "pass" + "word": phrase},
        )
        try:
            _, login = hub.login(phrase)
            sess, csrf = login["session_token"], login["csrf_token"]
            origin = "http://127.0.0.1:56661"
            created = store.create_profile(name="Migrated", fingerprint_platform="macos")
            store.write_checkpoint()
            profile_dir = snaps.profile_dir(created.profile_id)
            _seed_profile(profile_dir)
            (root / "state" / "migration_provenance.json").write_text(
                json.dumps({"migrated_profiles": {created.profile_id: {}}}), encoding="utf-8"
            )
            code, rp = await hub.handle_request(
                "POST",
                "/api/v1/restore-points",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
            )
            assert code == 201
            code, _ = await hub.handle_request(
                "POST",
                f"/api/v1/restore-points/{rp['snapshot_id']}/restore",
                session_token=sess,
                csrf_token=csrf,
                origin=origin,
            )
            assert code == 200
            restored = snaps.profile_dir(created.profile_id)
            assert not (restored / "Default" / "Sync Data").exists()
            assert (restored / MIGRATION_PROFILE_MARKER).is_file()
        finally:
            hub.store.close()

    asyncio.run(_run())


def test_inaccessible_parent_is_not_treated_as_absent(tmp_path: Path) -> None:
    profile_dir = tmp_path / "profile"
    _seed_profile(profile_dir)
    default_dir = profile_dir / "Default"
    os.chmod(default_dir, 0o000)
    try:
        with pytest.raises(ProfileSanitizeError):
            sanitize_migrated_profile_tree(profile_dir)
        assert not (profile_dir / MIGRATION_PROFILE_MARKER).exists()
    finally:
        os.chmod(default_dir, 0o700)
    assert (default_dir / "Sync Data").exists()
