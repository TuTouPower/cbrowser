"""Read-only Docker volume and cold-backup archive source handling for desktop migration."""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import posixpath
import shutil
import subprocess
import tarfile
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from .guest_daemon import _CHROMIUM_SINGLETON_FILES
from .storage_cow import atomic_write_bytes

VOLUME_SUFFIXES: tuple[str, ...] = ("state", "storage", "vault", "artifacts")
MIGRATED_SUBDIRS: frozenset[str] = frozenset(VOLUME_SUFFIXES)
IGNORED_SUBDIRS: frozenset[str] = frozenset({"auth", "engine-cache", "runtime"})
SINGLETON_NAMES: frozenset[str] = frozenset(_CHROMIUM_SINGLETON_FILES)
DEFAULT_HELPER_IMAGES: tuple[str, ...] = (
    "cbrowser-core:2.0.0",
    "cbrowser-core:latest",
    "alpine:latest",
    "busybox:latest",
)

DockerCmdRunner = Callable[[list[str]], tuple[int, bytes, str]]


def _read_captured_text(fp: Any) -> str:
    fp.flush()
    fp.seek(0)
    return fp.read().decode("utf-8", "replace")


class MigrationError(RuntimeError):
    """Base error for Docker-to-desktop migration failures."""


class MigrationIntegrityError(MigrationError):
    """Raised when source data, manifests, WAL CRC32, or symlinks fail validation."""


class DockerStackRunningError(MigrationError):
    """Raised when a running container mounts source volumes during migration."""


class MigrationCancelled(MigrationError):
    """Raised inside the migration worker when a termination signal arrives."""


def raise_if_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise MigrationCancelled("migration interrupted by signal")


@dataclass(frozen=True)
class SourceExtractionResult:
    cleaned_singleton_files: int
    bytes_transferred: int
    files_processed: int


def default_docker_runner(cmd: list[str]) -> tuple[int, bytes, str]:
    proc = subprocess.run(cmd, capture_output=True, timeout=120)
    return proc.returncode, proc.stdout, proc.stderr.decode("utf-8", "replace")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_relative_symlink(member_rel: str, linkname: str, volume_name: str) -> None:
    if os.path.isabs(linkname):
        raise MigrationIntegrityError(
            f"escaping symlink (absolute target) in {volume_name}: {member_rel} -> {linkname}"
        )
    parent = posixpath.dirname(member_rel)
    resolved = posixpath.normpath(posixpath.join(parent, linkname))
    if resolved == ".." or resolved.startswith("../"):
        raise MigrationIntegrityError(
            f"escaping symlink (outside {volume_name}) in archive: {member_rel} -> {linkname}"
        )


def _split_archive_member_path(raw_name: str) -> tuple[str, str] | None:
    cleaned = raw_name.strip()
    if not cleaned or cleaned in {".", "./"}:
        return None
    if cleaned.startswith("/"):
        raise MigrationIntegrityError(f"absolute archive member path rejected: {raw_name!r}")
    pure = PurePosixPath(cleaned.lstrip("./"))
    parts = pure.parts
    if not parts:
        return None
    if any(part == ".." for part in parts):
        raise MigrationIntegrityError(f"path traversal member rejected: {raw_name!r}")
    top = parts[0]
    if top in IGNORED_SUBDIRS:
        return top, "/".join(parts[1:])
    if top in {"archive_manifest.json", "files_sha256.json"} and len(parts) == 1:
        return "", top
    if top not in MIGRATED_SUBDIRS:
        raise MigrationIntegrityError(f"unexpected top-level archive entry rejected: {raw_name!r}")
    return top, "/".join(parts[1:])


def _extract_tar_stream(
    tf: tarfile.TarFile,
    dest_root: Path,
    *,
    progress_hook: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SourceExtractionResult:
    cleaned_singletons = 0
    bytes_transferred = 0
    files_processed = 0

    for member in tf:
        raise_if_cancelled(cancel_event)
        split = _split_archive_member_path(member.name)
        if split is None:
            continue
        top, sub_rel = split
        if top in IGNORED_SUBDIRS:
            continue

        rel_posix = f"{top}/{sub_rel}".strip("/") if top else sub_rel
        basename = PurePosixPath(rel_posix).name
        if basename in SINGLETON_NAMES:
            cleaned_singletons += 1
            continue

        target = (dest_root / rel_posix).resolve()
        if not target.is_relative_to(dest_root.resolve()):
            raise MigrationIntegrityError(f"archive member escapes staging: {member.name!r}")

        if member.isdir():
            target.mkdir(parents=True, exist_ok=True)
            continue

        if member.issym():
            _validate_relative_symlink(sub_rel, member.linkname, top or "root")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.unlink(missing_ok=True)
            os.symlink(member.linkname, target)
            files_processed += 1
            continue

        if member.islnk():
            link_split = _split_archive_member_path(member.linkname)
            if link_split is None or link_split[0] != top:
                raise MigrationIntegrityError(
                    f"cross-root hardlink rejected: {member.name} -> {member.linkname}"
                )
            link_target = (dest_root / f"{link_split[0]}/{link_split[1]}").resolve()
            if not link_target.is_relative_to((dest_root / top).resolve()):
                raise MigrationIntegrityError(f"escaping hardlink rejected: {member.linkname}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.unlink(missing_ok=True)
            if not link_target.exists():
                raise MigrationIntegrityError(
                    f"hardlink target missing before member: {member.name!r} -> {member.linkname!r}"
                )
            os.link(link_target, target)
            files_processed += 1
            continue

        if not member.isreg():
            raise MigrationIntegrityError(f"unsupported special file in archive: {member.name!r}")

        target.parent.mkdir(parents=True, exist_ok=True)
        src_fp = tf.extractfile(member)
        if src_fp is None:
            continue
        with src_fp, target.open("wb") as out_fp:
            while chunk := src_fp.read(1024 * 1024):
                raise_if_cancelled(cancel_event)
                out_fp.write(chunk)
                bytes_transferred += len(chunk)
        os.chmod(target, 0o600 if top == "state" else (member.mode & 0o700 or 0o600))
        files_processed += 1
        if progress_hook is not None and files_processed % 32 == 0:
            progress_hook(bytes_transferred, files_processed)

    if progress_hook is not None:
        progress_hook(bytes_transferred, files_processed)
    return SourceExtractionResult(
        cleaned_singleton_files=cleaned_singletons,
        bytes_transferred=bytes_transferred,
        files_processed=files_processed,
    )


def extract_archive_to_staging(
    archive_path: Path,
    dest_root: Path,
    *,
    progress_hook: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SourceExtractionResult:
    """Safely stream-extract a `.tar`/`.tar.gz` cold backup into staging."""
    if not archive_path.is_file():
        raise FileNotFoundError(f"migration source archive not found: {archive_path}")
    try:
        with tarfile.open(archive_path, "r:*") as tf:
            return _extract_tar_stream(tf, dest_root, progress_hook=progress_hook, cancel_event=cancel_event)
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise
        raise MigrationIntegrityError(f"corrupt or unreadable archive {archive_path}: {exc}") from exc
    except (tarfile.TarError, EOFError) as exc:
        raise MigrationIntegrityError(f"corrupt or unreadable archive {archive_path}: {exc}") from exc


def copy_source_dir_to_staging(
    source_dir: Path,
    dest_root: Path,
    *,
    progress_hook: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SourceExtractionResult:
    """Copy a cold-backup directory into staging, verifying containment & stripping Singletons."""
    if not source_dir.is_dir():
        raise FileNotFoundError(f"migration source directory not found: {source_dir}")

    cleaned_singletons = 0
    bytes_transferred = 0
    files_processed = 0

    for entry in sorted(source_dir.iterdir()):
        if entry.name in IGNORED_SUBDIRS:
            continue
        if entry.name in {"archive_manifest.json", "files_sha256.json"} and entry.is_file():
            shutil.copy2(entry, dest_root / entry.name)
            continue
        if entry.name not in MIGRATED_SUBDIRS:
            continue

        dest_vol = dest_root / entry.name
        dest_vol.mkdir(parents=True, exist_ok=True)
        for dirpath, dirnames, filenames in os.walk(entry, followlinks=False):
            raise_if_cancelled(cancel_event)
            cur = Path(dirpath)
            rel_dir = cur.relative_to(entry)
            # Check directory symlinks as well
            kept_dirs: list[str] = []
            for dname in sorted(dirnames):
                dpath = cur / dname
                if dname in SINGLETON_NAMES:
                    cleaned_singletons += 1
                    continue
                if dpath.is_symlink():
                    link_raw = os.readlink(dpath)
                    _validate_relative_symlink((rel_dir / dname).as_posix(), link_raw, entry.name)
                    out_link = dest_vol / rel_dir / dname
                    out_link.parent.mkdir(parents=True, exist_ok=True)
                    os.symlink(link_raw, out_link)
                    files_processed += 1
                    continue
                kept_dirs.append(dname)
                (dest_vol / rel_dir / dname).mkdir(parents=True, exist_ok=True)
            dirnames[:] = kept_dirs

            for fname in sorted(filenames):
                raise_if_cancelled(cancel_event)
                fpath = cur / fname
                if fname in SINGLETON_NAMES:
                    cleaned_singletons += 1
                    continue
                out_path = dest_vol / rel_dir / fname
                out_path.parent.mkdir(parents=True, exist_ok=True)
                if fpath.is_symlink():
                    link_raw = os.readlink(fpath)
                    _validate_relative_symlink((rel_dir / fname).as_posix(), link_raw, entry.name)
                    os.symlink(link_raw, out_path)
                    files_processed += 1
                    continue
                if not fpath.is_file():
                    raise MigrationIntegrityError(f"unsupported special file in source: {fpath}")
                shutil.copy2(fpath, out_path)
                bytes_transferred += out_path.stat().st_size
                files_processed += 1
                if progress_hook is not None and files_processed % 32 == 0:
                    progress_hook(bytes_transferred, files_processed)

    if progress_hook is not None:
        progress_hook(bytes_transferred, files_processed)
    return SourceExtractionResult(
        cleaned_singleton_files=cleaned_singletons,
        bytes_transferred=bytes_transferred,
        files_processed=files_processed,
    )


def verify_archive_manifest(staging_raw: Path) -> None:
    """Verify optional `archive_manifest.json` or `files_sha256.json` checksums."""
    manifest_path = staging_raw / "archive_manifest.json"
    hashes_path = staging_raw / "files_sha256.json"
    file_hashes: dict[str, str] | None = None

    if manifest_path.is_file():
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise MigrationIntegrityError(f"corrupt archive_manifest.json: {exc}") from exc
        raw_files = payload.get("files") if isinstance(payload, dict) else None
        if not isinstance(raw_files, dict):
            raise MigrationIntegrityError("archive_manifest.json missing 'files' dict")
        file_hashes = {str(k): str(v) for k, v in raw_files.items()}
    elif hashes_path.is_file():
        try:
            raw = json.loads(hashes_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise MigrationIntegrityError(f"corrupt files_sha256.json: {exc}") from exc
        if not isinstance(raw, dict):
            raise MigrationIntegrityError("files_sha256.json must be a dict")
        file_hashes = {str(k): str(v) for k, v in raw.items()}

    if not file_hashes:
        return

    for rel, expected in file_hashes.items():
        top = PurePosixPath(rel).parts[0] if PurePosixPath(rel).parts else ""
        if PurePosixPath(rel).name in SINGLETON_NAMES or top in IGNORED_SUBDIRS:
            continue
        target = (staging_raw / rel).resolve()
        if not target.is_relative_to(staging_raw.resolve()) or not target.is_file():
            raise MigrationIntegrityError(f"archive manifest missing file: {rel}")
        if _sha256_file(target) != expected:
            raise MigrationIntegrityError(f"archive manifest SHA-256 mismatch: {rel}")


def _resolve_helper_image(
    docker_runner: DockerCmdRunner,
    helper_image: str | None,
) -> str:
    candidates = (helper_image,) if helper_image else DEFAULT_HELPER_IMAGES
    for img in candidates:
        rc, _out, _err = docker_runner(["docker", "image", "inspect", img])
        if rc == 0:
            return img
    raise MigrationError(
        f"no local Docker helper image found (checked {', '.join(candidates)})"
    )


def estimate_archive_logical_bytes(archive_path: Path) -> int:
    """Return the uncompressed logical size of migrated archive members.

    The estimate deliberately excludes ignored subtrees and Chromium singleton
    links so the caller reserves space for what actually lands in staging.
    """
    if not archive_path.is_file():
        raise FileNotFoundError(f"migration source archive not found: {archive_path}")
    total = 0
    try:
        with tarfile.open(archive_path, "r:*") as tf:
            for member in tf:
                if not member.isfile():
                    continue
                split = _split_archive_member_path(member.name)
                if split is None:
                    continue
                top, _sub_rel = split
                if top in IGNORED_SUBDIRS:
                    continue
                if PurePosixPath(member.name).name in SINGLETON_NAMES:
                    continue
                total += member.size
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise MigrationIntegrityError(f"corrupt or unreadable archive {archive_path}: {exc}") from exc
    return total


def estimate_docker_volumes_logical_bytes(
    prefix: str,
    *,
    helper_image: str | None = None,
    docker_runner: DockerCmdRunner | None = None,
) -> int:
    """Measure uncompressed volume payload before extraction writes anything."""
    runner = docker_runner or default_docker_runner
    ensure_docker_volumes_quiescent(prefix, docker_runner=runner)
    image = _resolve_helper_image(runner, helper_image)
    mount_args: list[str] = []
    for suffix in VOLUME_SUFFIXES:
        mount_args.extend(["-v", f"{prefix}-{suffix}:/src/{suffix}:ro"])
    cmd = [
        "docker",
        "run",
        "--rm",
        "--user",
        "0",
        "--entrypoint",
        "du",
        *mount_args,
        image,
        "-sb",
        *[f"/src/{suffix}" for suffix in VOLUME_SUFFIXES],
    ]
    rc, stdout_bytes, stderr_text = runner(cmd)
    if rc != 0:
        raise MigrationError(
            "failed to measure Docker volume size before migration "
            f"(helper image needs GNU du): {stderr_text.strip()}"
        )
    total = 0
    for line in stdout_bytes.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if not parts:
            continue
        try:
            total += int(parts[0])
        except ValueError:
            continue
    return total


def ensure_docker_volumes_quiescent(
    prefix: str,
    *,
    docker_runner: DockerCmdRunner | None = None,
) -> list[str]:
    runner = docker_runner or default_docker_runner
    rc, _out, err = runner(["docker", "info"])
    if rc != 0:
        raise MigrationError(f"Docker daemon is unavailable: {err.strip()}")

    volumes = [f"{prefix}-{suffix}" for suffix in VOLUME_SUFFIXES]
    for vol in volumes:
        v_rc, _v_out, v_err = runner(["docker", "volume", "inspect", vol])
        if v_rc != 0:
            raise MigrationError(f"required Docker volume missing ({vol}): {v_err.strip()}")

    for vol in volumes:
        p_rc, p_out, p_err = runner(["docker", "ps", "-q", "--filter", f"volume={vol}"])
        if p_rc != 0:
            raise MigrationError(f"failed checking running containers for {vol}: {p_err.strip()}")
        running_ids = [line.strip() for line in p_out.decode("utf-8", "replace").splitlines() if line.strip()]
        if running_ids:
            raise DockerStackRunningError(
                f"Docker container(s) {', '.join(running_ids)} are actively using volume {vol}; "
                "stop the Docker stack (`docker compose -f compose.core.yaml stop`) before migrating"
            )
    return volumes


def stream_docker_volumes_to_staging(
    prefix: str,
    dest_root: Path,
    *,
    helper_image: str | None = None,
    docker_runner: DockerCmdRunner | None = None,
    progress_hook: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SourceExtractionResult:
    """Mount `<prefix>-{state,storage,vault,artifacts}` read-only and stream tar to staging."""
    runner = docker_runner or default_docker_runner
    ensure_docker_volumes_quiescent(prefix, docker_runner=runner)
    image = _resolve_helper_image(runner, helper_image)

    mount_args: list[str] = []
    for suffix in VOLUME_SUFFIXES:
        mount_args.extend(["-v", f"{prefix}-{suffix}:/src/{suffix}:ro"])
    cmd = [
        "docker",
        "run",
        "--rm",
        "--user",
        "0",
        "--entrypoint",
        "tar",
        *mount_args,
        image,
        "-C",
        "/src",
        "-cf",
        "-",
        *VOLUME_SUFFIXES,
    ]

    if docker_runner is not None:
        rc, stdout_bytes, stderr_text = docker_runner(cmd)
        if rc != 0:
            raise MigrationError(f"docker volume export failed: {stderr_text.strip()}")
        try:
            with tarfile.open(fileobj=io.BytesIO(stdout_bytes), mode="r:*") as tf:
                return _extract_tar_stream(tf, dest_root, progress_hook=progress_hook, cancel_event=cancel_event)
        except (tarfile.TarError, EOFError) as exc:
            raise MigrationError(f"invalid tar stream from docker volume export: {exc}") from exc

    stderr_file = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=stderr_file)
    assert proc.stdout is not None
    try:
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|*") as tf:
                result = _extract_tar_stream(tf, dest_root, progress_hook=progress_hook, cancel_event=cancel_event)
        except (tarfile.TarError, EOFError) as exc:
            stderr_text = _read_captured_text(stderr_file).strip()
            detail = f" (docker stderr: {stderr_text})" if stderr_text else ""
            raise MigrationError(f"invalid tar stream from docker volume export: {exc}{detail}") from exc
        stderr_data = _read_captured_text(stderr_file)
        rc = proc.wait(timeout=30)
        if rc != 0:
            raise MigrationError(f"docker volume export failed (rc={rc}): {stderr_data.strip()}")
        return result
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        raise
    finally:
        stderr_file.close()


def export_docker_volumes_to_archive(
    *,
    docker_prefix: str,
    output_archive: Path,
    helper_image: str | None = None,
    docker_runner: DockerCmdRunner | None = None,
    progress_hook: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Export `<prefix>-{state,storage,vault,artifacts}` into a verified `.tar.gz` cold archive."""
    output_archive = Path(output_archive)
    output_archive.parent.mkdir(parents=True, exist_ok=True)
    source_bytes = estimate_docker_volumes_logical_bytes(
        docker_prefix,
        helper_image=helper_image,
        docker_runner=docker_runner,
    )
    required = source_bytes * 2 + 64 * 1024 * 1024
    free = shutil.disk_usage(output_archive.parent).free
    if free < required:
        raise OSError(
            errno.ENOSPC,
            f"export staging needs about {required} bytes (2x volume size), only {free} available",
        )
    with tempfile.TemporaryDirectory(prefix=".cbrowser-export-", dir=output_archive.parent) as tmp_dir:
        tmp_path = Path(tmp_dir)
        staging = tmp_path / "tree"
        staging.mkdir()
        try:
            res = stream_docker_volumes_to_staging(
                docker_prefix,
                staging,
                helper_image=helper_image,
                docker_runner=docker_runner,
                progress_hook=progress_hook,
                cancel_event=cancel_event,
            )
        except OSError as exc:
            if exc.errno == errno.ENOSPC:
                raise OSError(
                    errno.ENOSPC,
                    f"no space left while exporting Docker volumes to {output_archive.parent}: {exc}",
                ) from exc
            raise
        file_hashes: dict[str, str] = {}
        for sub in VOLUME_SUFFIXES:
            sub_dir = staging / sub
            if not sub_dir.is_dir():
                continue
            for fpath in sorted(sub_dir.rglob("*")):
                if fpath.is_file() and not fpath.is_symlink():
                    rel = fpath.relative_to(staging).as_posix()
                    file_hashes[rel] = _sha256_file(fpath)
        manifest_bytes = json.dumps(
            {"docker_prefix": docker_prefix, "files": file_hashes},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        atomic_write_bytes(staging / "archive_manifest.json", manifest_bytes, mode=0o600)

        tmp_archive = output_archive.parent / f".{output_archive.name}.{os.getpid()}.tmp"
        mode = "w:gz" if output_archive.suffix in {".gz", ".tgz"} else "w"
        try:
            with tarfile.open(tmp_archive, mode) as tf:
                tf.add(staging / "archive_manifest.json", arcname="archive_manifest.json")
                for sub in VOLUME_SUFFIXES:
                    if (staging / sub).exists():
                        tf.add(staging / sub, arcname=sub)
            os.replace(tmp_archive, output_archive)
        except BaseException:
            tmp_archive.unlink(missing_ok=True)
            raise
    return {
        "archive": str(output_archive),
        "docker_prefix": docker_prefix,
        "files_hashed": len(file_hashes),
        "bytes_transferred": res.bytes_transferred,
        "cleaned_singleton_files": res.cleaned_singleton_files,
    }


def cleanup_migration_source(
    *,
    docker_prefix: str | None = None,
    source_archive: Path | None = None,
    confirm: bool = False,
    docker_runner: DockerCmdRunner | None = None,
) -> list[str]:
    """Explicitly remove migration source volumes or archive after confirmation."""
    if not confirm:
        raise ValueError("refusing to delete migration source without explicit confirm=True (--yes)")
    if (docker_prefix is None) == (source_archive is None):
        raise ValueError("specify exactly one of docker_prefix or source_archive")

    removed: list[str] = []
    if source_archive is not None:
        archive = Path(source_archive)
        if archive.exists():
            archive.unlink()
            removed.append(str(archive))
        return removed

    assert docker_prefix is not None
    runner = docker_runner or default_docker_runner
    volumes = ensure_docker_volumes_quiescent(docker_prefix, docker_runner=runner)
    for vol in volumes:
        rc, out, err = runner(["docker", "ps", "-a", "-q", "--filter", f"volume={vol}"])
        if rc != 0:
            raise MigrationError(f"failed checking containers referencing {vol}: {err.strip()}")
        stopped_ids = [line.strip() for line in out.decode("utf-8", "replace").splitlines() if line.strip()]
        if stopped_ids:
            raise MigrationError(
                f"Docker container(s) {', '.join(stopped_ids)} still reference volume {vol}; "
                "run `docker compose -f compose.core.yaml down` (named volumes are kept) "
                "before cleanup-source"
            )
    for vol in volumes:
        rc, _out, err = runner(["docker", "volume", "rm", vol])
        if rc != 0:
            raise MigrationError(f"failed removing Docker volume {vol}: {err.strip()}")
        removed.append(vol)
    return removed
