"""t0350 unit tests: Docker-to-desktop lossless migration, validation, rollback, idempotency."""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import stat
import tarfile
import threading
import zlib
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest

from cbrowser.next_core import create_asgi_app
from cbrowser.next_core.artifacts_and_extensions import ManagedExtensionCatalog, ProfileArtifactCatalog
from cbrowser.next_core.docker_desktop_migration import (
    DockerStackRunningError,
    MigrationCancelled,
    MigrationConflictError,
    MigrationError,
    MigrationIntegrityError,
    MigrationProgress,
    cleanup_migration_source,
    export_docker_volumes_to_archive,
    migrate_to_desktop,
    rollback_interrupted_migration,
)
from cbrowser.next_core.state_store import (
    AuthoritativeStateStore,
    ImportSourceBinding,
    ProxyObservation,
    StoredAutomationToken,
)
from cbrowser.next_core.storage_cow import (
    CowSnapshotStore,
    InsufficientDiskHeadroomError,
    SealedAssetVault,
)


def _tree_sha256(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    if not root.exists():
        return hashes
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            hashes[path.relative_to(root).as_posix()] = f"symlink:{os.readlink(path)}"
        elif path.is_file():
            hashes[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _assert_no_migration_residue(desktop_root: Path) -> None:
    """Journal, backup, raw, target and scratch live next to the data root."""
    parent = desktop_root.parent
    leftovers = sorted(
        path.name
        for path in parent.iterdir()
        if path.name.startswith(f".{desktop_root.name}.mig_")
        or path.name == f".{desktop_root.name}.migration.journal.json"
    )
    assert leftovers == []


def _build_rich_docker_source(root: Path) -> dict[str, Any]:
    """Populate a realistic Docker-core 5-dir tree (with 0B sqlite, WAL + torn tail, auth, vault, artifacts, snapshots)."""
    state_dir = root / "state"
    auth_dir = root / "auth"
    storage_dir = root / "storage"
    vault_dir = root / "vault"
    artifacts_dir = root / "artifacts"
    engine_dir = root / "engine-cache"
    for d in (state_dir, auth_dir, storage_dir, vault_dir, artifacts_dir, engine_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 0-byte placeholder sqlite matching d0057 production observation
    (state_dir / "authoritative_state.sqlite3").write_bytes(b"")

    # Auth sessions (must NOT be migrated)
    (auth_dir / "admin_sessions.json").write_text(
        json.dumps({"sessions": [{"hash": "secret-session-hash", "csrf": "secret-csrf"}]}),
        encoding="utf-8",
    )
    # Docker Linux engine cache (must NOT be migrated)
    (engine_dir / "linux-x64" / "chrome").mkdir(parents=True)
    (engine_dir / "linux-x64" / "chrome" / "chrome").write_bytes(b"linux-elf")

    store = AuthoritativeStateStore(state_dir, checkpoint_every=100)
    snaps = CowSnapshotStore(storage_dir)
    vault = SealedAssetVault(vault_dir)
    exts = ManagedExtensionCatalog(vault_dir / "extensions", vault)
    arts = ProfileArtifactCatalog(artifacts_dir)

    # Seal font sets & extension
    win_font_src = root / "_tmp_win_font"
    win_font_src.mkdir()
    (win_font_src / "segoeui.ttf").write_bytes(b"WIN_FONT_TTF")
    win_font = vault.import_and_seal_directory(
        asset_kind="font_set", source_dir=win_font_src, platform="windows", preferred_asset_id="win_fonts_v1"
    )
    mac_font_src = root / "_tmp_mac_font"
    mac_font_src.mkdir()
    (mac_font_src / "SFPro.ttf").write_bytes(b"MAC_FONT_TTF")
    mac_font = vault.import_and_seal_directory(
        asset_kind="font_set", source_dir=mac_font_src, platform="macos", preferred_asset_id="mac_fonts_v1"
    )

    ext_src = root / "_tmp_ext"
    ext_src.mkdir()
    (ext_src / "manifest.json").write_text(
        json.dumps({"manifest_version": 3, "name": "Test Helper", "version": "1.2.0"}),
        encoding="utf-8",
    )
    (ext_src / "bg.js").write_text("console.log('ext');", encoding="utf-8")
    sealed_ext = vault.import_and_seal_directory(
        asset_kind="extension", source_dir=ext_src, preferred_asset_id="ext_sealed_01"
    )
    from cbrowser.next_core.artifacts_and_extensions import ManagedExtensionAsset

    exts.extensions[sealed_ext.asset_id] = ManagedExtensionAsset(
        asset_id=sealed_ext.asset_id,
        chromium_extension_id="a" * 32,
        name="Test Helper",
        version="1.2.0",
        manifest_version=3,
        content_sha256=sealed_ext.content_sha256,
        created_at="2026-12-01T00:00:00Z",
        file_count=sealed_ext.file_count,
        total_bytes=sealed_ext.total_bytes,
    )
    exts._save()

    grp = store.create_group(name="Accounts", color="blue")
    proxy = store.upsert_proxy(
        name="Residential US",
        scheme="http",
        host="203.0.113.10",
        port=8080,
        username="alice",
        password="super-secret-proxy-pass-999",
        notes="us exit",
    )
    store.record_proxy_observation(
        proxy.proxy_id,
        ProxyObservation(
            status="ok",
            endpoint_fingerprint=proxy.endpoint_fingerprint,
            credential_revision=proxy.credential_revision,
            egress_ip="203.0.113.10",
            country_code="US",
            country_name="United States",
            city="New York",
            latency_ms=42,
            observed_at="2026-12-08T10:00:00Z",
        ),
    )

    p_win = store.create_profile(
        name="Win Account",
        group_id=grp.group_id,
        proxy_id=proxy.proxy_id,
        notes="migrated win profile",
        fingerprint_seed=654321,
        fingerprint_platform="windows",
        font_set_id=win_font.asset_id,
        locale="zh-CN",
        timezone="America/New_York",
        allow_extensions=True,
        extension_ids=(sealed_ext.asset_id,),
    )
    p_mac = store.create_profile(
        name="Mac Account",
        group_id=grp.group_id,
        notes="native mac profile",
        fingerprint_seed=246810,
        fingerprint_platform="macos",
        font_set_id=mac_font.asset_id,
        locale="en-US",
    )
    # Mark p_mac running in Docker source to assert runtime normalization to stopped
    store.transition_runtime(
        p_mac.profile_id,
        desired_state="running",
        observed_state="running",
        bound_config_version=p_mac.current_config_version,
        bound_proxy_id=None,
        runtime_instance_id="ctr-linux-9999",
    )
    store.upsert_import_binding(
        ImportSourceBinding(
            profile_id=p_mac.profile_id,
            browser="chrome",
            profile_identifier="Profile 1",
            source_platform="macos",
            chrome_version="158.0.8127.108",
            last_imported_at="2026-12-08T11:00:00Z",
            type_counts={"cookies": {"imported": 12, "skipped": 0, "failed": 0}},
        )
    )
    store.update_settings(theme="light", locale="en", idle_sleep_enabled=False, idle_sleep_minutes=45)
    # Automation token (cbat_) must NOT migrate
    store.upsert_automation_token(
        StoredAutomationToken(
            token_id="tok_01",
            name="ci-token",
            token_prefix_hint="cbat_1234",
            sha256_digest="deadbeef" * 8,
            created_at="2026-12-01T00:00:00Z",
        )
    )

    # Flush checkpoint, then add WAL entry AFTER checkpoint so WAL replay is exercised!
    store.write_checkpoint()
    store.update_profile(p_win.profile_id, notes="updated-via-wal-after-checkpoint")

    # Populate profile directories + stale Singleton* symlinks
    for pid in (p_win.profile_id, p_mac.profile_id):
        pdir = snaps.profile_dir(pid)
        (pdir / "Default").mkdir(parents=True, exist_ok=True)
        (pdir / "Default" / "Cookies").write_bytes(f"cookie-db-{pid}".encode("utf-8"))
        (pdir / "Default" / "Preferences").write_text('{"intl":{"accept_languages":"en-US"}}', encoding="utf-8")
        (pdir / "SingletonLock").symlink_to("docker-core-container-12345")
        (pdir / "SingletonCookie").symlink_to("987654321")
        (pdir / "SingletonSocket").symlink_to("/tmp/.org.chromium.Chromium.abc/SingletonSocket")

    # Create a restore point
    rp = snaps.create_restore_point(
        state_checkpoint_bytes=store.export_checkpoint_bytes(),
        checkpoint_seq=store.seq,
        profile_count=len(store.profiles),
    )

    # Store artifact upload & download
    art_up = arts.store_artifact(
        profile_id=p_mac.profile_id,
        direction="upload",
        filename="id_card.txt",
        content=b"upload-bytes-payload",
    )
    art_dl = arts.store_artifact(
        profile_id=p_win.profile_id,
        direction="download",
        filename="receipt.pdf",
        content=b"download-bytes-payload",
    )

    store.close()

    # Append a torn/corrupt WAL trailing frame (partial power loss)
    with (state_dir / "state_wal.jsonl").open("ab") as fp:
        fp.write(b'{"crc32": 12345, "frame": {"seq": 999, "op": "broken_tail"')

    # Remove helper temp dirs used for sealing
    import shutil

    for tmp_dir in (win_font_src, mac_font_src, ext_src):
        shutil.rmtree(tmp_dir)

    return {
        "group": grp,
        "proxy": proxy,
        "win": p_win,
        "mac": p_mac,
        "restore_point": rp,
        "art_up": art_up,
        "art_dl": art_dl,
        "win_font": win_font,
        "mac_font": mac_font,
        "ext": sealed_ext,
    }


def _pack_tar_gz(source_root: Path, archive_path: Path) -> Path:
    """Pack every Docker-core subtree, including the ones migration must exclude."""
    with tarfile.open(archive_path, "w:gz") as tf:
        for sub in ("state", "storage", "vault", "artifacts", "auth", "engine-cache"):
            target = source_root / sub
            if target.exists():
                tf.add(target, arcname=sub)
    return archive_path


def test_lossless_migration_preserves_all_entities_and_excludes_secrets(tmp_path: Path) -> None:
    src = tmp_path / "docker_src"
    meta = _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "backup.tar.gz")
    with tarfile.open(archive, "r:*") as tf:
        archive_names = {member.name for member in tf}
    # Guard against vacuous exclusion assertions: the secrets must really be in
    # the archive we hand to the migration.
    assert "auth/admin_sessions.json" in archive_names
    assert "engine-cache/linux-x64/chrome/chrome" in archive_names
    source_before = _tree_sha256(src)
    archive_sha_before = hashlib.sha256(archive.read_bytes()).hexdigest()

    desktop_root = tmp_path / "desktop_root"
    progress_events: list[MigrationProgress] = []

    report = migrate_to_desktop(
        source_archive=archive,
        desktop_data_root=desktop_root,
        progress_callback=progress_events.append,
    )

    assert report.status == "completed"
    assert report.wal_tail_frames_discarded == 1
    assert report.cleaned_singleton_files >= 6
    assert len(progress_events) >= 3
    assert progress_events[-1].phase == "completed"

    # Source archive and tree strictly untouched
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == archive_sha_before
    assert _tree_sha256(src) == source_before

    # Minimum permissions on desktop directories and state files
    for subdir in (desktop_root, desktop_root / "state", desktop_root / "storage", desktop_root / "vault", desktop_root / "artifacts"):
        assert stat.S_IMODE(subdir.stat().st_mode) == 0o700
    assert stat.S_IMODE((desktop_root / "state" / "state_checkpoint.json").stat().st_mode) == 0o600

    # Auth sessions, cbat_ tokens, and Linux engine cache excluded. The desktop
    # layout still creates empty auth/engine-cache directories.
    assert list((desktop_root / "auth").iterdir()) == []
    assert not (desktop_root / "auth" / "admin_sessions.json").exists()
    assert list((desktop_root / "engine-cache").iterdir()) == []
    assert not (desktop_root / "engine-cache" / "linux-x64").exists()

    # Proxy password never leaked in report serialization
    report_json = json.dumps(report.to_dict(), ensure_ascii=False)
    assert "super-secret-proxy-pass-999" not in report_json

    store = AuthoritativeStateStore(desktop_root / "state")
    try:
        assert len(store.profiles) == 2
        assert len(store.automation_tokens) == 0
        assert store.settings.theme == "light"
        assert store.settings.locale == "en"
        assert store.settings.idle_sleep_enabled is False
        assert store.settings.idle_sleep_minutes == 45

        win = store.profiles[meta["win"].profile_id]
        mac = store.profiles[meta["mac"].profile_id]
        assert win.display_number == meta["win"].display_number
        assert win.name == "Win Account"
        assert mac.name == "Mac Account"
        assert win.group_id == meta["group"].group_id
        assert store.groups[meta["group"].group_id].name == "Accounts"
        assert store.groups[meta["group"].group_id].color == "blue"
        assert win.notes == "updated-via-wal-after-checkpoint"
        assert win.fingerprint_seed == 654321
        assert win.fingerprint_platform == "windows"
        assert win.font_set_id == meta["win_font"].asset_id
        assert win.extension_ids == (meta["ext"].asset_id,)
        assert win.locale == "zh-CN"
        assert win.timezone == "America/New_York"
        assert win.allow_extensions is True
        assert mac.locale == "en-US"
        assert win.runtime.observed_state == "stopped"
        assert win.runtime.desired_state == "stopped"
        assert win.runtime.runtime_instance_id is None
        assert win.runtime.bound_config_version is None

        assert mac.runtime.observed_state == "stopped"
        assert mac.runtime.desired_state == "stopped"
        assert mac.runtime.runtime_instance_id is None
        assert mac.runtime.bound_config_version is None
        assert mac.fingerprint_seed == 246810
        assert mac.fingerprint_platform == "macos"

        migrated_proxy = store.proxies[meta["proxy"].proxy_id]
        assert migrated_proxy.name == "Residential US"
        assert migrated_proxy.username == "alice"
        assert migrated_proxy.notes == "us exit"
        assert migrated_proxy.password_secret == "super-secret-proxy-pass-999"
        assert migrated_proxy.observation is not None
        assert migrated_proxy.observation.egress_ip == "203.0.113.10"

        assert meta["mac"].profile_id in store.import_bindings
        assert store.import_bindings[meta["mac"].profile_id].chrome_version == "158.0.8127.108"
    finally:
        store.close()

    # Verify profile files intact, Singleton* symlinks cleaned
    for pid in (meta["win"].profile_id, meta["mac"].profile_id):
        pdir = desktop_root / "storage" / "profiles" / pid
        assert (pdir / "Default" / "Cookies").read_bytes() == f"cookie-db-{pid}".encode("utf-8")
        for sname in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            assert not (pdir / sname).exists()
            assert not (pdir / sname).is_symlink()

    # Verify vault, extensions catalog, artifacts, and restore points
    vault = SealedAssetVault(desktop_root / "vault")
    assert vault.resolve_mount_path("font_set", meta["win_font"].asset_id).is_dir()
    assert vault.resolve_mount_path("extension", meta["ext"].asset_id).is_dir()
    exts = ManagedExtensionCatalog(desktop_root / "vault" / "extensions", vault)
    assert meta["ext"].asset_id in exts.extensions
    arts = ProfileArtifactCatalog(desktop_root / "artifacts")
    assert arts.read_artifact_bytes(meta["mac"].profile_id, meta["art_up"].artifact_id)[1] == b"upload-bytes-payload"
    assert arts.read_artifact_bytes(meta["win"].profile_id, meta["art_dl"].artifact_id)[1] == b"download-bytes-payload"
    snaps = CowSnapshotStore(desktop_root / "storage")
    rps = snaps.list_restore_points()
    assert [r.snapshot_id for r in rps] == [meta["restore_point"].snapshot_id]

    # AC-0004: windows profile marked unrunnable in report without altering seed/platform
    assert len(report.unrunnable_profiles) == 1
    assert report.unrunnable_profiles[0]["profile_id"] == meta["win"].profile_id
    assert report.unrunnable_profiles[0]["fingerprint_platform"] == "windows"
    assert "docker compose" in report.rollback_guidance


def test_pre_reset_safety_snapshot_is_migrated_opaquely(tmp_path: Path) -> None:
    """Product-created `pre-reset-*` trees have no restore-point schema and must not abort migration."""
    src = tmp_path / "src"
    meta = _build_rich_docker_source(src)
    safety_dir = src / "storage" / "snapshots" / "pre-reset-win-profile-abc12345"
    safety_profile = safety_dir / "profiles" / meta["win"].profile_id
    safety_profile.mkdir(parents=True)
    (safety_profile / "Cookies").write_text("safety-cookie", encoding="utf-8")
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")

    desktop_root = tmp_path / "desktop"
    report = migrate_to_desktop(source_archive=archive, desktop_data_root=desktop_root)

    migrated_safety = (
        desktop_root / "storage" / "snapshots" / safety_dir.name / "profiles" / meta["win"].profile_id
    )
    assert (migrated_safety / "Cookies").read_text(encoding="utf-8") == "safety-cookie"
    # Only the schema-versioned `rp-*` snapshot counts as a restore point.
    assert report.migrated_restore_points == 1


def test_source_dir_migration_excludes_auth_and_engine_cache(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    safety = src / "storage" / "snapshots" / "pre-reset-src-dir-1234"
    safety.mkdir(parents=True)
    (safety / "Cookies").write_text("safety-cookie", encoding="utf-8")
    desktop_root = tmp_path / "desktop"

    migrate_to_desktop(source_dir=src, desktop_data_root=desktop_root)

    assert list((desktop_root / "auth").iterdir()) == []
    assert list((desktop_root / "engine-cache").iterdir()) == []
    assert (desktop_root / "state" / "state_checkpoint.json").is_file()
    assert (
        desktop_root / "storage" / "snapshots" / safety.name / "Cookies"
    ).read_text(encoding="utf-8") == "safety-cookie"


def test_archive_hardlink_without_target_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "hardlink.tar"
    with tarfile.open(archive, "w") as tf:
        info = tarfile.TarInfo(name="storage/profiles/p1/link-before-target")
        info.type = tarfile.LNKTYPE
        info.linkname = "storage/profiles/p1/missing-target"
        tf.addfile(info)

    with pytest.raises(MigrationIntegrityError, match="hardlink target missing"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / "desktop")


def test_cancel_event_after_extract_rolls_back_target(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    desktop_root = tmp_path / "desktop"
    store = AuthoritativeStateStore(desktop_root / "state")
    store.create_profile(name="Existing Local", fingerprint_platform="macos")
    store.close()
    target_before = _tree_sha256(desktop_root)

    cancel_event = threading.Event()

    def _cancel(phase: str, _context: dict[str, Any]) -> None:
        if phase == "after_extract":
            cancel_event.set()

    with pytest.raises(MigrationCancelled):
        migrate_to_desktop(
            source_archive=archive,
            desktop_data_root=desktop_root,
            phase_hook=_cancel,
            cancel_event=cancel_event,
        )

    assert _tree_sha256(desktop_root) == target_before
    _assert_no_migration_residue(desktop_root)


def test_disk_preflight_uses_uncompressed_source_size(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    logical_bytes = sum(
        path.stat().st_size
        for sub in ("state", "storage", "vault", "artifacts")
        for path in (src / sub).rglob("*")
        if path.is_file() and not path.is_symlink()
    )

    def _low_disk(_path: Path) -> tuple[int, int, int]:
        return (100_000_000, 100_000_000, 1024)

    with pytest.raises(InsufficientDiskHeadroomError) as excinfo:
        migrate_to_desktop(
            source_archive=archive,
            desktop_data_root=tmp_path / "desktop",
            disk_usage_fn=_low_disk,
        )
    assert excinfo.value.required_bytes >= logical_bytes
    assert excinfo.value.required_bytes > archive.stat().st_size


def test_app_starting_before_switch_aborts_and_rolls_back(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    desktop_root = tmp_path / "desktop"
    store = AuthoritativeStateStore(desktop_root / "state")
    store.create_profile(name="Existing Local", fingerprint_platform="macos")
    store.close()
    target_before = _tree_sha256(desktop_root)

    def _start_desktop_app(phase: str, _context: dict[str, Any]) -> None:
        if phase == "before_switch":
            (desktop_root / "runtime.json").write_text(
                json.dumps({"pid": os.getppid()}), encoding="utf-8"
            )

    with pytest.raises(MigrationError, match="running"):
        migrate_to_desktop(
            source_archive=archive,
            desktop_data_root=desktop_root,
            phase_hook=_start_desktop_app,
        )

    (desktop_root / "runtime.json").unlink()
    assert _tree_sha256(desktop_root) == target_before
    _assert_no_migration_residue(desktop_root)


def test_cleanup_source_reports_stopped_container_references(tmp_path: Path) -> None:
    def _stopped_container_docker(cmd: list[str]) -> tuple[int, bytes, str]:
        if cmd[:2] == ["docker", "info"]:
            return (0, b"ok", "")
        if cmd[:3] == ["docker", "volume", "inspect"]:
            return (0, b"{}", "")
        if cmd[:2] == ["docker", "ps"] and "-a" in cmd:
            return (0, b"deadbeef\n", "")
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", "")
        raise AssertionError(f"unexpected docker command: {cmd}")

    with pytest.raises(MigrationError, match="compose.core.yaml down"):
        cleanup_migration_source(
            docker_prefix="cbrowser-core",
            confirm=True,
            docker_runner=_stopped_container_docker,
        )


def test_export_archive_preflights_two_x_volume_space(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for sub in ("state", "storage", "vault", "artifacts"):
            tf.add(src / sub, arcname=sub)
    tar_bytes = buf.getvalue()

    def _mock_docker(cmd: list[str]) -> tuple[int, bytes, str]:
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", "")
        if cmd[:3] in (["docker", "volume", "inspect"], ["docker", "image", "inspect"]):
            return (0, b"{}", "")
        if cmd[:2] == ["docker", "info"]:
            return (0, b"ok", "")
        if cmd[:2] == ["docker", "run"] and "du" in cmd:
            return (0, b"12294\t/src/state\n", "")
        raise AssertionError(f"unexpected docker command: {cmd}")

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(
        "cbrowser.next_core.docker_desktop_source.shutil.disk_usage",
        lambda _path: usage(10_000_000, 10_000_000, 1024),
    )
    with pytest.raises(OSError) as excinfo:
        export_docker_volumes_to_archive(
            docker_prefix="cbrowser-core",
            output_archive=tmp_path / "out.tar.gz",
            docker_runner=_mock_docker,
        )
    assert excinfo.value.errno == 28
    assert not (tmp_path / "out.tar.gz").exists()


def test_corrupt_checkpoint_or_middle_wal_fails_without_touching_target(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    desktop_root = tmp_path / "desktop"
    existing_store = AuthoritativeStateStore(desktop_root / "state")
    existing = existing_store.create_profile(name="Pre-existing Desktop", fingerprint_platform="macos")
    existing_store.close()
    snap_before = _tree_sha256(desktop_root)

    # Corrupt checkpoint
    (src / "state" / "state_checkpoint.json").write_text("{corrupt-json", encoding="utf-8")
    with pytest.raises(MigrationIntegrityError, match="checkpoint"):
        migrate_to_desktop(source_dir=src, desktop_data_root=desktop_root)
    assert _tree_sha256(desktop_root) == snap_before

    # Restore valid source, corrupt middle WAL line
    src2 = tmp_path / "src2"
    _build_rich_docker_source(src2)
    wal_path = src2 / "state" / "state_wal.jsonl"
    valid_lines = wal_path.read_text(encoding="utf-8").splitlines()[:-1]
    bad_first = json.dumps({"crc32": 9999999, "frame": {"seq": 10, "op": "tampered", "payload": {}}})
    wal_path.write_text("\n".join([bad_first, *valid_lines]) + "\n", encoding="utf-8")
    with pytest.raises(MigrationIntegrityError, match="wal"):
        migrate_to_desktop(source_dir=src2, desktop_data_root=desktop_root)
    assert _tree_sha256(desktop_root) == snap_before


def test_escaping_symlink_and_disk_full_fail_before_switching(tmp_path: Path) -> None:
    src = tmp_path / "src"
    meta = _build_rich_docker_source(src)
    archive_escape = tmp_path / "escape.tar"
    with tarfile.open(archive_escape, "w") as tf:
        for sub in ("state", "storage", "vault", "artifacts"):
            tf.add(src / sub, arcname=sub)
        info = tarfile.TarInfo(name=f"storage/profiles/{meta['mac'].profile_id}/escape_link")
        info.type = tarfile.SYMTYPE
        info.linkname = "../../../../etc/passwd"
        tf.addfile(info)

    desktop_root = tmp_path / "desktop"
    (desktop_root / "state").mkdir(parents=True)
    sentinel = desktop_root / "state" / "keep.txt"
    sentinel.write_text("alive", encoding="utf-8")

    with pytest.raises(MigrationIntegrityError, match="symlink"):
        migrate_to_desktop(source_archive=archive_escape, desktop_data_root=desktop_root)
    assert sentinel.read_text(encoding="utf-8") == "alive"

    # Disk full preflight before staging
    good_archive = _pack_tar_gz(src, tmp_path / "good.tar.gz")

    def _low_disk(_path: Path) -> tuple[int, int, int]:
        return (100_000_000, 100_000_000, 1024)

    with pytest.raises(InsufficientDiskHeadroomError):
        migrate_to_desktop(
            source_archive=good_archive,
            desktop_data_root=desktop_root,
            disk_usage_fn=_low_disk,
        )
    assert sentinel.read_text(encoding="utf-8") == "alive"


def test_mid_switch_failure_rolls_back_target_and_leaves_source_untouched(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    archive_sha = hashlib.sha256(archive.read_bytes()).hexdigest()

    desktop_root = tmp_path / "desktop"
    existing_store = AuthoritativeStateStore(desktop_root / "state")
    existing = existing_store.create_profile(name="Existing Local", fingerprint_platform="macos")
    existing_store.close()
    (desktop_root / "storage" / "profiles" / existing.profile_id).mkdir(parents=True)
    (desktop_root / "storage" / "profiles" / existing.profile_id / "local.txt").write_text("keep-me", encoding="utf-8")
    (desktop_root / "vault").mkdir(parents=True, exist_ok=True)
    (desktop_root / "vault" / "local_marker").write_text("v-keep", encoding="utf-8")
    (desktop_root / "artifacts").mkdir(parents=True, exist_ok=True)
    (desktop_root / "artifacts" / "local_art").write_text("a-keep", encoding="utf-8")
    target_before = _tree_sha256(desktop_root)

    def _crash_mid_switch(phase: str, _context: dict[str, Any]) -> None:
        if phase == "switch_after_storage":
            raise KeyboardInterrupt("simulated SIGINT mid-switch")

    with pytest.raises(KeyboardInterrupt):
        migrate_to_desktop(
            source_archive=archive,
            desktop_data_root=desktop_root,
            phase_hook=_crash_mid_switch,
        )

    assert _tree_sha256(desktop_root) == target_before
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == archive_sha
    _assert_no_migration_residue(desktop_root)
    assert rollback_interrupted_migration(desktop_root) is False


def test_idempotent_rerun_and_conflict_convergence(tmp_path: Path) -> None:
    src = tmp_path / "src"
    meta = _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    desktop_root = tmp_path / "desktop"

    # Pre-create a local desktop profile with display_number=1 and a group with the same name "Accounts"
    local_store = AuthoritativeStateStore(desktop_root / "state")
    local_grp = local_store.create_group(name="Accounts", color="green")
    local_prof = local_store.create_profile(
        name="Local Desktop Env",
        group_id=local_grp.group_id,
        fingerprint_platform="macos",
    )
    local_store.close()
    (desktop_root / "storage" / "profiles" / local_prof.profile_id).mkdir(parents=True)
    (desktop_root / "storage" / "profiles" / local_prof.profile_id / "keep.db").write_bytes(b"local-data")

    # fail policy refuses before touching live data
    with pytest.raises(MigrationConflictError):
        migrate_to_desktop(
            source_archive=archive,
            desktop_data_root=desktop_root,
            conflict_policy="fail",
        )
    assert (desktop_root / "storage" / "profiles" / local_prof.profile_id / "keep.db").read_bytes() == b"local-data"

    # converge policy remaps display_number and merges same-named group without touching local profile
    r1 = migrate_to_desktop(
        source_archive=archive,
        desktop_data_root=desktop_root,
        conflict_policy="converge",
    )
    assert r1.migrated_profiles == 2
    assert any(c["kind"] == "group_name_merged" for c in r1.conflicts)
    assert any(c["kind"] == "display_number_remapped" for c in r1.conflicts)

    store1 = AuthoritativeStateStore(desktop_root / "state")
    try:
        assert len(store1.profiles) == 3
        assert len(store1.groups) == 1
        assert store1.profiles[local_prof.profile_id].display_number == 1
        migrated_win = store1.profiles[meta["win"].profile_id]
        migrated_mac = store1.profiles[meta["mac"].profile_id]
        assert migrated_win.group_id == local_grp.group_id
        assert len({p.display_number for p in store1.profiles.values()}) == 3
        assert store1.next_display_number > max(p.display_number for p in store1.profiles.values())
    finally:
        store1.close()

    # Second run is idempotent: zero duplicates, local and migrated profiles preserved
    r2 = migrate_to_desktop(
        source_archive=archive,
        desktop_data_root=desktop_root,
        conflict_policy="converge",
    )
    assert r2.migrated_profiles == 0
    assert r2.skipped_profiles == 2
    store2 = AuthoritativeStateStore(desktop_root / "state")
    try:
        assert len(store2.profiles) == 3
        assert len(store2.groups) == 1
    finally:
        store2.close()


def test_docker_volume_exporter_uses_readonly_mounts_and_refuses_running_containers(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for sub in ("state", "storage", "vault", "artifacts"):
            tf.add(src / sub, arcname=sub)
    tar_bytes = buf.getvalue()

    commands_seen: list[list[str]] = []

    def _running_docker(cmd: list[str]) -> tuple[int, bytes, str]:
        commands_seen.append(cmd)
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"cbrowser-core\n", "")
        if cmd[:3] == ["docker", "volume", "inspect"]:
            return (0, b"{}", "")
        if cmd[:2] == ["docker", "info"]:
            return (0, b"ok", "")
        return (0, b"", "")

    with pytest.raises(DockerStackRunningError):
        migrate_to_desktop(
            docker_prefix="cbrowser-core",
            desktop_data_root=tmp_path / "desktop",
            docker_cmd_runner=_running_docker,
        )

    commands_seen.clear()

    def _stopped_docker(cmd: list[str]) -> tuple[int, bytes, str]:
        commands_seen.append(cmd)
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", "")
        if cmd[:3] == ["docker", "volume", "inspect"]:
            return (0, b"{}", "")
        if cmd[:2] == ["docker", "info"]:
            return (0, b"ok", "")
        if cmd[:3] == ["docker", "image", "inspect"]:
            return (0, b"{}", "")
        if cmd[:2] == ["docker", "run"]:
            if "du" in cmd:
                return (0, b"12294\t/src/state\n", "")
            return (0, tar_bytes, "")
        raise AssertionError(f"unexpected docker command: {cmd}")

    report = migrate_to_desktop(
        docker_prefix="cbrowser-core",
        desktop_data_root=tmp_path / "desktop",
        docker_cmd_runner=_stopped_docker,
    )
    assert report.migrated_profiles == 2
    run_cmd = next(c for c in commands_seen if c[:2] == ["docker", "run"])
    joined = " ".join(run_cmd)
    for vol in ("cbrowser-core-state:/src/state:ro", "cbrowser-core-storage:/src/storage:ro", "cbrowser-core-vault:/src/vault:ro", "cbrowser-core-artifacts:/src/artifacts:ro"):
        assert vol in joined
    assert "cbrowser-core-auth" not in joined
    assert "cbrowser-data" not in joined


def test_cleanup_source_requires_explicit_confirmation(tmp_path: Path) -> None:
    archive = tmp_path / "cold.tar.gz"
    archive.write_bytes(b"placeholder")
    with pytest.raises(ValueError, match="confirm"):
        cleanup_migration_source(source_archive=archive, confirm=False)
    assert archive.is_file()

    removed = cleanup_migration_source(source_archive=archive, confirm=True)
    assert removed == [str(archive)]
    assert not archive.exists()


def test_archive_manifest_tampering_and_interrupted_journal_rollback(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for sub in ("state", "storage", "vault", "artifacts"):
            tf.add(src / sub, arcname=sub)
    tar_bytes = buf.getvalue()

    def _mock_docker(cmd: list[str]) -> tuple[int, bytes, str]:
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", "")
        if cmd[:3] in (["docker", "volume", "inspect"], ["docker", "image", "inspect"]):
            return (0, b"{}", "")
        if cmd[:2] == ["docker", "info"]:
            return (0, b"ok", "")
        if cmd[:2] == ["docker", "run"]:
            if "du" in cmd:
                return (0, b"12294\t/src/state\n", "")
            return (0, tar_bytes, "")
        raise AssertionError(f"unexpected cmd: {cmd}")

    archive = tmp_path / "verified_export.tar.gz"
    exp = export_docker_volumes_to_archive(
        docker_prefix="cbrowser-core",
        output_archive=archive,
        docker_runner=_mock_docker,
    )
    assert exp["files_hashed"] > 0

    # Tamper one file inside exported archive -> archive_manifest.json SHA-256 check must catch it
    tampered = tmp_path / "tampered_export.tar.gz"
    with tarfile.open(archive, "r:gz") as zin, tarfile.open(tampered, "w:gz") as zout:
        for member in zin.getmembers():
            data = zin.extractfile(member).read() if member.isfile() else None
            if member.name == "state/state_checkpoint.json":
                data = b"{}"
                member.size = len(data)
            zout.addfile(member, io.BytesIO(data) if data is not None else None)

    desktop_root = tmp_path / "desktop"
    with pytest.raises(MigrationIntegrityError, match="SHA-256"):
        migrate_to_desktop(source_archive=tampered, desktop_data_root=desktop_root)

    # Simulate an interrupted atomic switch journal left behind by SIGKILL
    (desktop_root / "state").mkdir(parents=True)
    (desktop_root / "state" / "new_partial.txt").write_text("partial", encoding="utf-8")
    bak = tmp_path / ".desktop.mig_backup.crash1"
    (bak / "state").mkdir(parents=True)
    (bak / "state" / "original.txt").write_text("original", encoding="utf-8")
    staging = tmp_path / ".desktop.mig_target.crash1"
    (staging / "vault").mkdir(parents=True)
    (tmp_path / ".desktop.migration.journal.json").write_text(
        json.dumps(
            {
                "run_id": "crash1",
                "phase": "switching",
                "swapped": ["state"],
                "backup_dir": str(bak),
                "staging_dir": str(staging),
            }
        ),
        encoding="utf-8",
    )
    assert rollback_interrupted_migration(desktop_root) is True
    assert (desktop_root / "state" / "original.txt").read_text(encoding="utf-8") == "original"
    assert not (desktop_root / "state" / "new_partial.txt").exists()


def test_committed_journal_recovery_reclaims_leftovers(tmp_path: Path) -> None:
    desktop_root = tmp_path / "desktop"
    (desktop_root / "state").mkdir(parents=True)
    (desktop_root / "state" / "live.txt").write_text("live", encoding="utf-8")
    backup = tmp_path / ".desktop.mig_backup.c1"
    (backup / "state").mkdir(parents=True)
    (backup / "state" / "old.txt").write_text("old", encoding="utf-8")
    staging = tmp_path / ".desktop.mig_target.c1"
    (staging / "vault").mkdir(parents=True)
    journal = tmp_path / ".desktop.migration.journal.json"
    journal.write_text(
        json.dumps(
            {
                "run_id": "c1",
                "phase": "committed",
                "swapped": ["state", "storage", "vault", "artifacts"],
                "backup_dir": str(backup),
                "staging_dir": str(staging),
            }
        ),
        encoding="utf-8",
    )

    assert rollback_interrupted_migration(desktop_root) is False
    assert (desktop_root / "state" / "live.txt").read_text(encoding="utf-8") == "live"
    assert not backup.exists()
    assert not staging.exists()
    assert not journal.exists()


def test_archive_extractor_reraises_enospc_instead_of_integrity_error(tmp_path: Path) -> None:
    from cbrowser.next_core.docker_desktop_source import extract_archive_to_staging

    archive = tmp_path / "src.tar.gz"
    archive.write_bytes(b"placeholder")

    def _no_space(*_args: Any, **_kwargs: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("cbrowser.next_core.docker_desktop_source.tarfile.open", _no_space)
        with pytest.raises(OSError) as excinfo:
            extract_archive_to_staging(archive, tmp_path / "staging")
    assert excinfo.value.errno == errno.ENOSPC


def test_archive_enospc_during_extraction_maps_to_disk_headroom_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    real_open = Path.open

    def _open(self: Path, mode: str = "r", *args: Any, **kwargs: Any):
        if mode == "wb":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_open(self, mode, *args, **kwargs)

    archive_before = hashlib.sha256(archive.read_bytes()).hexdigest()
    monkeypatch.setattr(Path, "open", _open)
    with pytest.raises(InsufficientDiskHeadroomError, match="no space left"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / "desktop")

    assert hashlib.sha256(archive.read_bytes()).hexdigest() == archive_before
    assert not (tmp_path / "desktop" / "state").exists()
    _assert_no_migration_residue(tmp_path / "desktop")


def test_source_dir_enospc_maps_to_disk_headroom_error(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)

    def _no_space(*_args: Any, **_kwargs: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("cbrowser.next_core.docker_desktop_migration.copy_source_dir_to_staging", _no_space)
        with pytest.raises(InsufficientDiskHeadroomError, match="no space left"):
            migrate_to_desktop(source_dir=src, desktop_data_root=tmp_path / "desktop")


def test_malicious_sealed_index_cannot_escape_vault(tmp_path: Path) -> None:
    victim = tmp_path / "victim"
    precious = victim / "precious"
    precious.mkdir(parents=True)
    marker = precious / "important.txt"
    marker.write_text("keep-me", encoding="utf-8")

    src = tmp_path / "src"
    _build_rich_docker_source(src)
    index_path = src / "vault" / "sealed_index.json"
    data = json.loads(index_path.read_text(encoding="utf-8"))
    data["assets"].append(
        {
            "asset_kind": str(victim),
            "asset_id": "precious",
            "platform": None,
            "file_count": 1,
            "total_bytes": len("keep-me"),
            "content_sha256": "",
            "sealed_at": "2026-12-08T00:00:00Z",
        }
    )
    index_path.write_text(json.dumps(data), encoding="utf-8")
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")

    with pytest.raises(MigrationIntegrityError, match="sealed asset"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / "desktop")
    assert marker.read_text(encoding="utf-8") == "keep-me"


def test_sealed_index_incomplete_or_unhashed_entry_is_rejected(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    index_path = src / "vault" / "sealed_index.json"
    data = json.loads(index_path.read_text(encoding="utf-8"))
    data["assets"].append({"asset_kind": "font_set"})
    index_path.write_text(json.dumps(data), encoding="utf-8")
    archive = _pack_tar_gz(src, tmp_path / "missing-fields.tar.gz")
    with pytest.raises(MigrationIntegrityError, match="missing fields"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / "desktop-1")

    src2 = tmp_path / "src2"
    _build_rich_docker_source(src2)
    index_path = src2 / "vault" / "sealed_index.json"
    data = json.loads(index_path.read_text(encoding="utf-8"))
    data["assets"].append(
        {
            "asset_kind": "font_set",
            "asset_id": "unhashed",
            "platform": None,
            "file_count": 0,
            "total_bytes": 0,
            "content_sha256": "",
            "sealed_at": "2026-12-08T00:00:00Z",
        }
    )
    index_path.write_text(json.dumps(data), encoding="utf-8")
    archive = _pack_tar_gz(src2, tmp_path / "unhashed.tar.gz")
    with pytest.raises(MigrationIntegrityError, match="missing content_sha256"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / "desktop-2")


def test_sealed_asset_content_tampering_is_rejected(tmp_path: Path) -> None:
    src = tmp_path / "src"
    meta = _build_rich_docker_source(src)
    asset_dir = src / "vault" / "font_set" / meta["win_font"].asset_id
    target = next(path for path in asset_dir.rglob("*") if path.is_file())
    target.write_bytes(target.read_bytes() + b"tampered")
    archive = _pack_tar_gz(src, tmp_path / "tampered-vault.tar.gz")

    with pytest.raises(MigrationIntegrityError, match="hash mismatch"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / "desktop")


def test_docker_garbage_tar_stream_maps_to_migration_error(tmp_path: Path) -> None:
    def _garbage_docker(cmd: list[str]) -> tuple[int, bytes, str]:
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", "")
        if cmd[:3] in (["docker", "volume", "inspect"], ["docker", "image", "inspect"]):
            return (0, b"{}", "")
        if cmd[:2] == ["docker", "info"]:
            return (0, b"ok", "")
        if cmd[:2] == ["docker", "run"] and "du" in cmd:
            return (0, b"12294\t/src/state\n", "")
        if cmd[:2] == ["docker", "run"]:
            return (0, b"this is not a tar stream", "")
        raise AssertionError(f"unexpected docker command: {cmd}")

    with pytest.raises(MigrationError, match="invalid tar stream"):
        migrate_to_desktop(
            docker_prefix="cbrowser-core",
            desktop_data_root=tmp_path / "desktop",
            docker_cmd_runner=_garbage_docker,
        )


def test_streamed_docker_garbage_tar_includes_stderr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cbrowser.next_core import docker_desktop_source as source

    def _fake_runner(cmd: list[str]) -> tuple[int, bytes, str]:
        if cmd[:3] in (["docker", "volume", "inspect"], ["docker", "image", "inspect"]):
            return (0, b"{}", "")
        if cmd[:2] == ["docker", "info"]:
            return (0, b"ok", "")
        if cmd[:2] == ["docker", "ps"]:
            return (0, b"", "")
        raise AssertionError(f"unexpected docker command: {cmd}")

    class _FakeProc:
        returncode = 1

        def __init__(self) -> None:
            self.stdout = io.BytesIO(b"this is not a tar stream")

        def poll(self) -> int:
            return self.returncode

        def wait(self, timeout: float | None = None) -> int:
            return self.returncode

        def terminate(self) -> None:
            self.returncode = -15

    def _fake_popen(_cmd: list[str], stdout: Any = None, stderr: Any = None) -> _FakeProc:
        assert stdout is not None and stderr is not None
        stderr.write(b"docker stream exploded")
        return _FakeProc()

    monkeypatch.setattr(source, "default_docker_runner", _fake_runner)
    monkeypatch.setattr(source.subprocess, "Popen", _fake_popen)
    with pytest.raises(MigrationError, match="docker stream exploded"):
        source.stream_docker_volumes_to_staging("cbrowser-core", tmp_path / "staging")


def test_sealed_asset_ref_rejects_traversal_segments(tmp_path: Path) -> None:
    from cbrowser.next_core.docker_desktop_staging import validate_sealed_asset_ref

    for kind, asset_id in ((str(tmp_path), "id"), ("font_set", "../id"), ("font_set", "a/b"), ("extension", "")):
        with pytest.raises(MigrationIntegrityError, match="sealed asset"):
            validate_sealed_asset_ref(tmp_path / "vault", kind, asset_id)


def test_malicious_checkpoint_profile_id_is_rejected_without_escape(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    checkpoint_path = src / "state" / "state_checkpoint.json"
    data = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    escape_path = tmp_path / "escaped-profile"
    data["profiles"][0]["profile_id"] = str(escape_path)
    data["seq"] = 100000  # ignore WAL frames referencing the original ids
    checkpoint_path.write_text(json.dumps(data), encoding="utf-8")
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    desktop_root = tmp_path / "desktop"

    with pytest.raises(MigrationIntegrityError, match="profile_id"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=desktop_root)

    assert not escape_path.exists()
    assert not (desktop_root / "state").exists()
    _assert_no_migration_residue(desktop_root)


def test_existing_target_settings_conflict_is_reported(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    desktop_root = tmp_path / "desktop"
    store = AuthoritativeStateStore(desktop_root / "state")
    store.create_profile(name="Existing Local", fingerprint_platform="macos")
    local_settings = store.settings
    store.close()

    report = migrate_to_desktop(source_archive=archive, desktop_data_root=desktop_root)

    assert any(item["kind"] == "settings_preserved_target" for item in report.conflicts)
    store = AuthoritativeStateStore(desktop_root / "state")
    try:
        assert store.settings == local_settings
    finally:
        store.close()


def test_stale_migration_staging_dirs_are_reclaimed(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    desktop_root = tmp_path / "desktop"
    stale_dirs = []
    for suffix in ("mig_raw.dead", "mig_scratch.dead", "mig_target.dead", "mig_backup.dead"):
        stale = tmp_path / f".desktop.{suffix}"
        stale.mkdir()
        (stale / "junk.bin").write_text("junk", encoding="utf-8")
        stale_dirs.append(stale)

    migrate_to_desktop(source_archive=archive, desktop_data_root=desktop_root)

    for stale in stale_dirs:
        assert not stale.exists()
    _assert_no_migration_residue(desktop_root)


@pytest.mark.parametrize("relative_path", ["vault/sealed_index.json", "artifacts/artifacts_index.json"])
def test_non_object_migration_index_is_rejected(tmp_path: Path, relative_path: str) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    (src / relative_path).write_text("[]", encoding="utf-8")
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")

    with pytest.raises(MigrationIntegrityError, match="corrupt"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / "desktop")


def test_incomplete_extension_or_artifact_index_is_rejected(tmp_path: Path) -> None:
    cases = (
        ("vault/extensions/extensions_catalog.json", {"items": [{}]}),
        ("artifacts/artifacts_index.json", {"items": [{}]}),
    )
    for index, (relative_path, payload) in enumerate(cases):
        src = tmp_path / f"src-{index}"
        _build_rich_docker_source(src)
        (src / relative_path).write_text(json.dumps(payload), encoding="utf-8")
        archive = _pack_tar_gz(src, tmp_path / f"src-{index}.tar.gz")
        with pytest.raises(MigrationIntegrityError, match="missing fields"):
            migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / f"desktop-{index}")


@pytest.mark.parametrize(
    "relative_path,index_key",
    [
        ("vault/sealed_index.json", "assets"),
        ("artifacts/artifacts_index.json", "items"),
    ],
)
def test_migration_index_unknown_keys_are_rejected(
    tmp_path: Path, relative_path: str, index_key: str
) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    index_path = src / relative_path
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    payload[index_key][0]["unexpected_field"] = "x"
    index_path.write_text(json.dumps(payload), encoding="utf-8")
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    before = hashlib.sha256(archive.read_bytes()).hexdigest()

    with pytest.raises(MigrationIntegrityError, match="unknown fields"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / "desktop")
    assert not (tmp_path / "desktop").exists()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before


@pytest.mark.parametrize(
    "relative_path,index_key,field,bad_value",
    [
        ("vault/sealed_index.json", "assets", "file_count", "12"),
        ("vault/sealed_index.json", "assets", "file_count", True),
        ("vault/sealed_index.json", "assets", "file_count", -1),
        ("vault/sealed_index.json", "assets", "total_bytes", -1),
        ("vault/sealed_index.json", "assets", "total_bytes", True),
        ("vault/sealed_index.json", "assets", "content_sha256", 123),
        ("artifacts/artifacts_index.json", "items", "size_bytes", "12"),
        ("artifacts/artifacts_index.json", "items", "size_bytes", -1),
        ("artifacts/artifacts_index.json", "items", "size_bytes", True),
        ("artifacts/artifacts_index.json", "items", "direction", ["upload"]),
        ("artifacts/artifacts_index.json", "items", "direction", "sideways"),
        ("artifacts/artifacts_index.json", "items", "sha256", 123),
        ("artifacts/artifacts_index.json", "items", "created_at", 123),
        ("artifacts/artifacts_index.json", "items", "filename", 123),
    ],
)
def test_migration_index_field_type_errors_are_rejected(
    tmp_path: Path,
    relative_path: str,
    index_key: str,
    field: str,
    bad_value,
) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    index_path = src / relative_path
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    payload[index_key][0][field] = bad_value
    index_path.write_text(json.dumps(payload), encoding="utf-8")
    archive = _pack_tar_gz(src, tmp_path / "src.tar.gz")
    before = hashlib.sha256(archive.read_bytes()).hexdigest()

    with pytest.raises(MigrationIntegrityError, match="invalid field types"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=tmp_path / "desktop")
    assert not (tmp_path / "desktop").exists()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == before


def test_migration_refuses_when_desktop_app_pid_is_alive(tmp_path: Path) -> None:
    src = tmp_path / "src"
    _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "cold.tar.gz")
    desktop_root = tmp_path / "desktop"
    desktop_root.mkdir()
    # Parent process PID is guaranteed alive and != os.getpid()
    (desktop_root / "runtime.json").write_text(
        json.dumps({"pid": os.getppid()}), encoding="utf-8"
    )
    from cbrowser.next_core.docker_desktop_migration import MigrationError

    with pytest.raises(MigrationError, match="running"):
        migrate_to_desktop(source_archive=archive, desktop_data_root=desktop_root)
