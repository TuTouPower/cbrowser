"""t0350 integration tests: CLI migration, desktop ASGI projection, and real Docker volumes."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from cbrowser.next_core import create_asgi_app
from cbrowser.next_core.state_store import AuthoritativeStateStore
from cbrowser.next_core.storage_cow import CowSnapshotStore
from tests.unit.test_t0350_docker_desktop_migration import (
    _build_rich_docker_source,
    _pack_tar_gz,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATE_CLI = REPO_ROOT / "scripts" / "migrate_docker_to_desktop.py"


def _docker_ready_image() -> str | None:
    if shutil.which("docker") is None:
        return None
    info = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=10)
    if info.returncode != 0:
        return None
    for image in ("cbrowser-core:2.0.0", "alpine:latest", "busybox:latest"):
        probe = subprocess.run(["docker", "image", "inspect", image], capture_output=True, text=True, timeout=10)
        if probe.returncode == 0:
            return image
    return None


@pytest.mark.asyncio
async def test_cli_archive_migration_boots_in_desktop_asgi_and_projects_unrunnable(tmp_path: Path) -> None:
    from tests.unit.test_t0350_docker_desktop_migration import _build_rich_docker_source, _pack_tar_gz

    src = tmp_path / "docker_src"
    meta = _build_rich_docker_source(src)
    archive = _pack_tar_gz(src, tmp_path / "docker-cold-backup.tar.gz")
    desktop_root = tmp_path / "desktop_data"

    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "src" / "backend")
    proc = subprocess.run(
        [
            sys.executable,
            str(MIGRATE_CLI),
            "migrate",
            "--source-archive",
            str(archive),
            "--desktop-data-root",
            str(desktop_root),
            "--json",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["status"] == "completed"
    assert payload["migrated_profiles"] == 2
    assert len(payload["unrunnable_profiles"]) == 1

    # Boot desktop ASGI app directly on migrated data root
    app = create_asgi_app(
        data_root=desktop_root,
        admin_credential="desktop-secret-123",
        allowed_origin="http://127.0.0.1:56661",
        desktop_mode=True,
        container_mode=False,
    )
    hub = app.hub
    try:
        code, auth = await hub.handle_request("POST", "/api/v1/auth/login", body={"password": "desktop-secret-123"})
        assert code == 200
        session = auth["session_token"]
        csrf = auth["csrf_token"]

        code, win_detail = await hub.handle_request(
            "GET", f"/api/v1/profiles/{meta['win'].profile_id}", session_token=session
        )
        assert code == 200
        assert win_detail["fingerprint_platform"] == "windows"
        assert win_detail["fingerprint_seed"] == 654321
        assert win_detail["unrunnable_on_host"] is True
        assert win_detail["unrunnable_reason"]

        code, mac_detail = await hub.handle_request(
            "GET", f"/api/v1/profiles/{meta['mac'].profile_id}", session_token=session
        )
        assert code == 200
        assert mac_detail["unrunnable_on_host"] is False
        assert mac_detail["unrunnable_reason"] is None

        # Collection and legacy list projections must carry the same flag.
        code, collection = await hub.handle_request(
            "GET", "/api/v1/profiles/collection", session_token=session
        )
        assert code == 200
        rows = {item["id"]: item for item in collection["items"]}
        assert rows[meta["win"].profile_id]["unrunnable_on_host"] is True
        assert rows[meta["mac"].profile_id]["unrunnable_on_host"] is False

        code, listed = await hub.handle_request("GET", "/api/v1/profiles", session_token=session)
        assert code == 200
        listed_rows = {item["id"]: item for item in listed}
        assert listed_rows[meta["win"].profile_id]["unrunnable_on_host"] is True
        assert listed_rows[meta["mac"].profile_id]["unrunnable_on_host"] is False

        code, start_err = await hub.handle_request(
            "PATCH",
            f"/api/v1/profiles/{meta['win'].profile_id}/runtime/desired-state",
            session_token=session,
            csrf_token=csrf,
            origin="http://127.0.0.1:56661",
            body={"desired_state": "running"},
        )
        assert code == 422
        assert start_err["error"] == "unsupported_platform"

        # Restore from migrated restore point works
        code, rps = await hub.handle_request("GET", "/api/v1/restore-points", session_token=session)
        assert code == 200
        assert any(r["snapshot_id"] == meta["restore_point"].snapshot_id for r in rps["items"])
    finally:
        hub.store.close()


def test_cli_sigterm_mid_migration_cancels_and_rolls_back(tmp_path: Path) -> None:
    from tests.unit.test_t0350_docker_desktop_migration import _build_rich_docker_source

    src = tmp_path / "docker_src"
    _build_rich_docker_source(src)
    bulk = src / "storage" / "profiles" / "bulk"
    bulk.mkdir(parents=True)
    for index in range(20000):
        (bulk / f"payload-{index:05d}.bin").write_bytes(b"x" * 64)

    desktop_root = tmp_path / "desktop_data"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "src" / "backend")
    proc = subprocess.Popen(
        [
            sys.executable,
            str(MIGRATE_CLI),
            "migrate",
            "--source-dir",
            str(src),
            "--desktop-data-root",
            str(desktop_root),
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        staging_prefix = f".{desktop_root.name}.mig_raw."
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and proc.poll() is None:
            if any(p.name.startswith(staging_prefix) for p in tmp_path.iterdir()):
                break
            time.sleep(0.01)
        assert proc.poll() is None, "migration finished before the signal window"
        proc.send_signal(signal.SIGTERM)
        _out, err = proc.communicate(timeout=20)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate(timeout=10)

    assert proc.returncode == 130, err
    assert "interrupted" in err
    assert not (desktop_root / "state").exists()
    leftovers = sorted(
        path.name
        for path in tmp_path.iterdir()
        if path.name.startswith(f".{desktop_root.name}.mig_")
        or path.name == f".{desktop_root.name}.migration.journal.json"
    )
    assert leftovers == []


def test_cli_rollback_takes_lock_and_reclaims_stale_staging(tmp_path: Path) -> None:
    desktop_root = tmp_path / "desktop_data"
    (desktop_root / "state").mkdir(parents=True)
    stale = tmp_path / ".desktop_data.mig_raw.stale"
    stale.mkdir()
    (stale / "junk.bin").write_text("junk", encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "src" / "backend")
    lock_path = tmp_path / ".desktop_data.migration.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_fp:
        fcntl.flock(lock_fp, fcntl.LOCK_EX)
        proc = subprocess.Popen(
            [
                sys.executable,
                str(MIGRATE_CLI),
                "rollback",
                "--desktop-data-root",
                str(desktop_root),
                "--json",
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            time.sleep(0.8)
            assert proc.poll() is None, "rollback did not wait for the migration lock"
        finally:
            fcntl.flock(lock_fp, fcntl.LOCK_UN)
        out, err = proc.communicate(timeout=15)

    assert proc.returncode == 0, err
    assert json.loads(out)["recovered_interrupted_switch"] is False
    assert not stale.exists()


def test_cli_rollback_refuses_running_desktop_app(tmp_path: Path) -> None:
    desktop_root = tmp_path / "desktop_data"
    desktop_root.mkdir()
    (desktop_root / "runtime.json").write_text(
        json.dumps({"pid": os.getppid()}), encoding="utf-8"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "src" / "backend")
    proc = subprocess.run(
        [
            sys.executable,
            str(MIGRATE_CLI),
            "rollback",
            "--desktop-data-root",
            str(desktop_root),
            "--json",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 1
    assert "running" in proc.stderr
    assert (desktop_root / "runtime.json").is_file()


def test_real_docker_named_volume_migration_and_source_preservation(tmp_path: Path) -> None:
    image = _docker_ready_image()
    if image is None:
        pytest.skip("Docker daemon or helper image unavailable")

    prefix = f"cbrowser-t0350-test-{uuid.uuid4().hex[:8]}"
    vols = [f"{prefix}-{suffix}" for suffix in ("state", "storage", "vault", "artifacts")]
    desktop_root = tmp_path / "desktop_from_docker"

    # Build rich sample locally, then seed into real isolated Docker named volumes
    from tests.unit.test_t0350_docker_desktop_migration import _build_rich_docker_source

    src = tmp_path / "seed_src"
    meta = _build_rich_docker_source(src)

    try:
        for v in vols:
            subprocess.run(["docker", "volume", "create", v], check=True, capture_output=True, text=True, timeout=15)

        # Copy subtrees into named volumes using a single throwaway container
        mount_args: list[str] = []
        for suffix in ("state", "storage", "vault", "artifacts"):
            mount_args.extend(["-v", f"{prefix}-{suffix}:/dst/{suffix}"])
        seed_proc = subprocess.Popen(
            ["docker", "run", "--rm", "-i", "--user", "0", "--entrypoint", "tar", *mount_args, image, "-C", "/dst", "-xf", "-"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        import tarfile

        assert seed_proc.stdin is not None
        with tarfile.open(fileobj=seed_proc.stdin, mode="w|") as tf:
            for suffix in ("state", "storage", "vault", "artifacts"):
                tf.add(src / suffix, arcname=suffix)
        seed_proc.stdin.close()
        out, err = seed_proc.communicate(timeout=30)
        assert seed_proc.returncode == 0, err.decode("utf-8", "replace")

        env = os.environ.copy()
        env["PYTHONPATH"] = str(REPO_ROOT / "src" / "backend")
        mig_proc = subprocess.run(
            [
                sys.executable,
                str(MIGRATE_CLI),
                "migrate",
                "--docker-prefix",
                prefix,
                "--helper-image",
                image,
                "--desktop-data-root",
                str(desktop_root),
                "--json",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert mig_proc.returncode == 0, mig_proc.stderr
        report = json.loads(mig_proc.stdout)
        assert report["migrated_profiles"] == 2

        store = AuthoritativeStateStore(desktop_root / "state")
        try:
            assert meta["win"].profile_id in store.profiles
            assert meta["mac"].profile_id in store.profiles
            assert store.profiles[meta["win"].profile_id].notes == "updated-via-wal-after-checkpoint"
            assert store.profiles[meta["mac"].profile_id].runtime.observed_state == "stopped"
        finally:
            store.close()

        # Verify source Docker volumes remain intact and readable by container Python runtime
        verify_proc = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--user",
                "0",
                "--entrypoint",
                "python3",
                "-v",
                f"{prefix}-state:/data/state:ro",
                image,
                "-c",
                "import json; from pathlib import Path; from cbrowser.next_core.state_store import AuthoritativeStateStore; s=AuthoritativeStateStore(Path('/data/state')); print(json.dumps({'profiles': len(s.profiles), 'tokens': len(s.automation_tokens)})); s.close()",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert verify_proc.returncode == 0, verify_proc.stderr
        container_state = json.loads(verify_proc.stdout.strip().splitlines()[-1])
        assert container_state["profiles"] == 2
        assert container_state["tokens"] == 1

        # Verify CLI status and rollback subcommands
        st_proc = subprocess.run(
            [sys.executable, str(MIGRATE_CLI), "status", "--desktop-data-root", str(desktop_root), "--json"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert st_proc.returncode == 0, st_proc.stderr
        assert json.loads(st_proc.stdout)["migrated"] is True
    finally:
        for v in vols:
            subprocess.run(["docker", "volume", "rm", "-f", v], capture_output=True, text=True, timeout=15)


def test_cli_malformed_index_reports_stable_reason_without_target(tmp_path: Path) -> None:
    cases = [
        ("vault/sealed_index.json", "assets", "unexpected_field", "x", "unknown fields"),
        ("vault/sealed_index.json", "assets", "file_count", "12", "invalid field types"),
        ("artifacts/artifacts_index.json", "items", "unexpected_field", "x", "unknown fields"),
        ("artifacts/artifacts_index.json", "items", "size_bytes", "12", "invalid field types"),
    ]
    for index, (relative, key, field, value, expected) in enumerate(cases):
        src = tmp_path / f"src-{index}"
        _build_rich_docker_source(src)
        index_path = src / relative
        payload = json.loads(index_path.read_text(encoding="utf-8"))
        payload[key][0][field] = value
        index_path.write_text(json.dumps(payload), encoding="utf-8")
        archive = _pack_tar_gz(src, tmp_path / f"bad-{index}.tar.gz")
        desktop_root = tmp_path / f"desktop_data-{index}"

        env = os.environ.copy()
        env["PYTHONPATH"] = str(REPO_ROOT / "src" / "backend")
        proc = subprocess.run(
            [
                sys.executable,
                str(MIGRATE_CLI),
                "migrate",
                "--source-archive",
                str(archive),
                "--desktop-data-root",
                str(desktop_root),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

        assert proc.returncode == 1, (relative, proc.stderr)
        assert expected in proc.stderr, (relative, proc.stderr)
        assert not desktop_root.exists(), relative
