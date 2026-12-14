"""Unit tests for t0395 incremental download reconciliation, stat cache, quota, and delete safety."""

from __future__ import annotations

import builtins
import hashlib
import os
import threading
from pathlib import Path
from typing import Any

import pytest

from cbrowser.next_core import ProfileArtifactCatalog


def test_unchanged_downloads_zero_reads_across_reconcile_ticks_queries_disconnect_and_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cat = ProfileArtifactCatalog(tmp_path / "artifacts")
    _, dl_dir = cat.ensure_exchange_dirs("prf_hist")
    expected_files: dict[str, bytes] = {}
    for i in range(25):
        name = f"hist_{i:02d}.bin"
        payload = f"HIST_PAYLOAD_{i:02d}_".encode() * 64
        (dl_dir / name).write_bytes(payload)
        expected_files[name] = payload

    added, active = cat.reconcile_profile_downloads("prf_hist")
    assert len(added) == 25
    assert active == 0

    real_os_open = os.open
    real_builtin_open = builtins.open
    real_sha256 = hashlib.sha256
    opened_hist_paths: list[str] = []
    sha256_calls = 0

    def _spy_os_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        p_str = os.fspath(path)
        if "exchange/downloads" in p_str or "exchange\\downloads" in p_str:
            opened_hist_paths.append(p_str)
        return real_os_open(path, flags, *args, **kwargs)

    def _spy_builtin_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            p_str = os.fspath(file)
            if "exchange/downloads" in p_str or "exchange\\downloads" in p_str:
                opened_hist_paths.append(p_str)
        except TypeError:
            pass
        return real_builtin_open(file, *args, **kwargs)

    def _spy_sha256(*args: Any, **kwargs: Any) -> Any:
        nonlocal sha256_calls
        sha256_calls += 1
        return real_sha256(*args, **kwargs)

    monkeypatch.setattr(os, "open", _spy_os_open)
    monkeypatch.setattr(builtins, "open", _spy_builtin_open)
    monkeypatch.setattr(hashlib, "sha256", _spy_sha256)

    for _ in range(5):
        added_again, active_again = cat.reconcile_profile_downloads("prf_hist")
        assert added_again == []
        assert active_again == 0
    assert opened_hist_paths == []
    assert sha256_calls == 0

    cat_restarted = ProfileArtifactCatalog(tmp_path / "artifacts")
    added_restart, active_restart = cat_restarted.reconcile_profile_downloads("prf_hist")
    assert added_restart == []
    assert active_restart == 0
    assert opened_hist_paths == []
    assert sha256_calls == 0
    assert len(cat_restarted.list_for_profile("prf_hist")) == 25

    (dl_dir / "fresh_26.bin").write_bytes(b"BRAND_NEW_PAYLOAD")
    added_new, _ = cat_restarted.reconcile_profile_downloads("prf_hist")
    assert [m.filename for m in added_new] == ["fresh_26.bin"]
    assert len(opened_hist_paths) == 1
    assert opened_hist_paths[0].endswith("fresh_26.bin")
    assert sha256_calls == 1


def test_concurrent_delete_and_mid_hash_rewrite_do_not_resurrect_or_commit_stale_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cat = ProfileArtifactCatalog(tmp_path / "artifacts")
    _, dl_dir = cat.ensure_exchange_dirs("prf_race")

    # 1. Rewrite during hash verification must NOT commit stale partial bytes
    target = dl_dir / "mutating.bin"
    target.write_bytes(b"INITIAL_BYTES_123")
    orig_os_read = os.read
    mutated_once = False

    def _mutate_mid_read(fd: int, n: int) -> bytes:
        nonlocal mutated_once
        data = orig_os_read(fd, n)
        if not mutated_once and data == b"INITIAL_BYTES_123":
            mutated_once = True
            target.write_bytes(b"FINAL_REWRITTEN_BYTES_456")
        return data

    monkeypatch.setattr(os, "read", _mutate_mid_read)
    added_1, _ = cat.reconcile_profile_downloads("prf_race")
    assert added_1 == []
    assert cat.list_for_profile("prf_race") == []
    added_2, _ = cat.reconcile_profile_downloads("prf_race")
    assert len(added_2) == 1
    all_items = cat.list_for_profile("prf_race")
    assert len(all_items) == 1
    _, raw_final = cat.read_artifact_bytes("prf_race", all_items[0].artifact_id)
    assert raw_final == b"FINAL_REWRITTEN_BYTES_456"

    # 2. Concurrent delete during staging must NOT register deleted file
    target2 = dl_dir / "vanishing.bin"
    target2.write_bytes(b"TO_BE_DELETED_MID_SCAN")
    deleted_mid_scan = False
    orig_stage = cat._verify_or_stage_file

    def _delete_mid_stage(*args: Any, **kwargs: Any) -> Any:
        nonlocal deleted_mid_scan
        res = orig_stage(*args, **kwargs)
        if not deleted_mid_scan and target2.exists():
            deleted_mid_scan = True
            target2.unlink()
        return res

    monkeypatch.setattr(cat, "_verify_or_stage_file", _delete_mid_stage)
    added_3, _ = cat.reconcile_profile_downloads("prf_race")
    assert deleted_mid_scan is True
    assert all(m.filename != "vanishing.bin" for m in added_3)
    assert all(m.filename != "vanishing.bin" for m in cat.list_for_profile("prf_race"))

    # 3. Concurrent delete_artifact while reconciling an overwritten file must NOT resurrect
    target3 = dl_dir / "resurrect_check.bin"
    target3.write_bytes(b"V1_CONTENT")
    added_v1, _ = cat.reconcile_profile_downloads("prf_race")
    assert len(added_v1) == 1
    art_v1 = added_v1[0]

    target3.write_bytes(b"V2_SAME_NAME")
    orig_stage2 = cat._verify_or_stage_file
    deleted_concurrent = False

    def _concurrent_delete(*args: Any, **kwargs: Any) -> Any:
        nonlocal deleted_concurrent
        res = orig_stage2(*args, **kwargs)
        if not deleted_concurrent and kwargs.get("stage_dir") is not None:
            deleted_concurrent = True
            cat.delete_artifact("prf_race", art_v1.artifact_id)
            target3.unlink(missing_ok=True)
        return res

    monkeypatch.setattr(cat, "_verify_or_stage_file", _concurrent_delete)
    added_4, _ = cat.reconcile_profile_downloads("prf_race")
    assert deleted_concurrent is True
    assert all(m.filename != "resurrect_check.bin" for m in added_4)
    assert all(m.filename != "resurrect_check.bin" for m in cat.list_for_profile("prf_race"))


def test_cross_profile_isolation_and_symlink_safety(tmp_path: Path) -> None:
    cat = ProfileArtifactCatalog(tmp_path / "artifacts")
    _, dl_a = cat.ensure_exchange_dirs("prf_a")
    _, dl_b = cat.ensure_exchange_dirs("prf_b")

    (dl_a / "a_secret.txt").write_bytes(b"SECRET_A")
    (dl_b / "cross_link.txt").symlink_to(dl_a / "a_secret.txt")
    (dl_b / "b_ok.txt").write_bytes(b"OK_B")

    added_b, _ = cat.reconcile_profile_downloads("prf_b")
    assert [m.filename for m in added_b] == ["b_ok.txt"]
    assert all(m.filename != "cross_link.txt" for m in cat.list_for_profile("prf_b"))
    assert cat.list_for_profile("prf_a") == []


def test_quota_deferred_same_name_same_size_overwrite_zero_reads_until_space_freed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cat = ProfileArtifactCatalog(tmp_path / "artifacts", per_profile_quota_bytes=300)
    _, dl_dir = cat.ensure_exchange_dirs("prf_q")
    up = cat.store_artifact(
        profile_id="prf_q",
        direction="upload",
        filename="pad.bin",
        content=b"P" * 100,
    )
    target = dl_dir / "same.bin"
    payload_v1 = b"A" * 120
    target.write_bytes(payload_v1)
    added_v1, _ = cat.reconcile_profile_downloads("prf_q")
    assert len(added_v1) == 1
    assert cat.profile_used_bytes("prf_q") == 220

    payload_v2 = b"B" * 120
    target.write_bytes(payload_v2)
    added_v2_initial, _ = cat.reconcile_profile_downloads("prf_q")
    assert added_v2_initial == []

    real_open = os.open
    dl_opens: list[str] = []

    def _spy_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        p_str = os.fspath(path)
        if "exchange/downloads" in p_str or "exchange\\downloads" in p_str:
            dl_opens.append(p_str)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", _spy_open)
    for _ in range(5):
        added_again, _ = cat.reconcile_profile_downloads("prf_q")
        assert added_again == []
    assert dl_opens == []

    cat.delete_artifact("prf_q", up.artifact_id)
    added_v2_recovered, _ = cat.reconcile_profile_downloads("prf_q")
    assert len(added_v2_recovered) == 1
    _, raw_v2 = cat.read_artifact_bytes("prf_q", added_v2_recovered[0].artifact_id)
    assert raw_v2 == payload_v2


def test_transient_os_read_and_scandir_oserror_preserve_sync_state_and_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cat = ProfileArtifactCatalog(tmp_path / "cat_err")
    _, dl_dir = cat.ensure_exchange_dirs("prf_err")
    (dl_dir / "flaky.bin").write_bytes(b"TRANSIENT_RETRY_OK")

    orig_os_read = os.read
    fail_read_once = True

    def _fail_first_read(fd: int, n: int) -> bytes:
        nonlocal fail_read_once
        if fail_read_once:
            fail_read_once = False
            raise OSError("transient read error")
        return orig_os_read(fd, n)

    monkeypatch.setattr(os, "read", _fail_first_read)
    added_fail, _ = cat.reconcile_profile_downloads("prf_err")
    assert added_fail == []
    assert "flaky.bin" not in cat._sync_state.get("prf_err", {})
    added_ok, _ = cat.reconcile_profile_downloads("prf_err")
    assert [m.filename for m in added_ok] == ["flaky.bin"]

    # Transient os.scandir OSError after sync must NOT clear _sync_state or force re-reads
    orig_scandir = os.scandir
    fail_scandir_once = True

    def _fail_first_scandir(path: Any = ".") -> Any:
        nonlocal fail_scandir_once
        if fail_scandir_once and Path(path) == dl_dir:
            fail_scandir_once = False
            raise OSError("transient scandir I/O error")
        return orig_scandir(path)

    monkeypatch.setattr(os, "scandir", _fail_first_scandir)
    added_scan_err, _ = cat.reconcile_profile_downloads("prf_err")
    assert added_scan_err == []
    assert "flaky.bin" in cat._sync_state.get("prf_err", {})

    real_open = os.open
    opened: list[str] = []

    def _spy_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        p_str = os.fspath(path)
        if "flaky.bin" in p_str:
            opened.append(p_str)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", _spy_open)
    added_post_err, _ = cat.reconcile_profile_downloads("prf_err")
    assert added_post_err == []
    assert opened == []


def test_delete_artifact_does_not_hold_items_lock_while_hashing_disk_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    cat = ProfileArtifactCatalog(tmp_path / "artifacts_lock")
    _, dl_dir = cat.ensure_exchange_dirs("prf_del")
    f = dl_dir / "slow_del.bin"
    f.write_bytes(b"DELETE_OUTSIDE_ITEMS_LOCK")
    added, _ = cat.reconcile_profile_downloads("prf_del")
    assert len(added) == 1
    art = added[0]
    cat._sync_state.clear()

    orig_verify = cat._verify_or_stage_file
    entered = threading.Event()
    release = threading.Event()

    def _slow_verify(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        release.wait(timeout=2.0)
        return orig_verify(*args, **kwargs)

    monkeypatch.setattr(cat, "_verify_or_stage_file", _slow_verify)
    del_thread = threading.Thread(target=lambda: cat.delete_artifact("prf_del", art.artifact_id), daemon=True)
    del_thread.start()
    assert entered.wait(timeout=1.0)
    try:
        t0 = time.monotonic()
        listed = cat.list_for_profile("prf_del")
        assert listed == []
        assert (time.monotonic() - t0) < 0.2
    finally:
        release.set()
        del_thread.join(timeout=2.0)
    assert not f.exists()


def test_concurrent_delete_and_reconcile_gap_never_resurrects_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cat = ProfileArtifactCatalog(tmp_path / "artifacts_del_gap")
    _, dl_dir = cat.ensure_exchange_dirs("prf_del_gap")
    src = dl_dir / "no_resurrect.bin"
    src.write_bytes(b"NO_RESURRECT_CONTENT")
    added, _ = cat.reconcile_profile_downloads("prf_del_gap")
    assert len(added) == 1
    art = added[0]
    # Force outside-lock disk-hash path so src remains on disk between Lock 1 and Lock 2
    cat._sync_state.clear()

    orig_verify = cat._verify_or_stage_file
    in_delete_hash = threading.Event()
    release_delete = threading.Event()
    del_ident: list[int] = []

    def _pause_delete_verify(*args: Any, **kwargs: Any) -> Any:
        if kwargs.get("stage_dir") is None and threading.get_ident() in del_ident:
            in_delete_hash.set()
            release_delete.wait(timeout=3.0)
        return orig_verify(*args, **kwargs)

    monkeypatch.setattr(cat, "_verify_or_stage_file", _pause_delete_verify)

    def _run_delete() -> None:
        del_ident.append(threading.get_ident())
        cat.delete_artifact("prf_del_gap", art.artifact_id)

    t_del = threading.Thread(target=_run_delete, daemon=True)
    t_del.start()
    assert in_delete_hash.wait(timeout=1.5)
    try:
        # Lock 1 already popped _items while src still sits on disk -> concurrent reconcile must not resurrect
        assert cat.list_for_profile("prf_del_gap") == []
        assert src.exists()
        added_race, _ = cat.reconcile_profile_downloads("prf_del_gap")
        assert added_race == []
        assert cat.list_for_profile("prf_del_gap") == []
    finally:
        release_delete.set()
        t_del.join(timeout=3.0)

    assert not src.exists()
    added_after, _ = cat.reconcile_profile_downloads("prf_del_gap")
    assert added_after == []
    assert cat.list_for_profile("prf_del_gap") == []
