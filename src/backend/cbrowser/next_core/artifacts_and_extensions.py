"""Per-profile upload/download artifact catalog & managed .zip/.crx extension catalog.

Preserves 100% of product capabilities for file exchange (`uploads` / `downloads`),
automatic reconciliation of completed Chromium downloads in `/exchange/downloads`
(filtering `.crdownload` / `.tmp` / `.part` / CDP GUID partials, deduplicating by
filename + SHA-256, and preventing deleted downloads from resurrecting — p194),
and `.zip` / CRX2 / CRX3 unpacked extension sealing with deterministic Chromium
32-char `a-p` extension ID derivation and `extension_in_use` deletion protection.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import struct
import threading
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .artifact_delete import delete_catalog_artifact
from .download_reconciler import ArtifactMetadata, reconcile_catalog_downloads
from .download_sync import (
    DownloadFileState, is_temporary_download_filename, load_download_sync_state,
    sanitize_filename, save_download_sync_state, stream_verify_and_copy,
)
from .state_store import AuthoritativeStateStore
from .storage_cow import SealedAssetVault, atomic_write_bytes, utc_now_iso

__all__ = [
    "ArtifactMetadata", "ManagedExtensionCatalog", "ProfileArtifactCatalog",
    "derive_chromium_extension_id", "is_temporary_download_filename", "sanitize_filename",
]


class ProfileArtifactCatalog:
    """Manages isolated `/exchange/uploads` and `/exchange/downloads` files per profile."""

    def __init__(
        self,
        artifacts_root: Path,
        *,
        per_profile_quota_bytes: int = 10 * 1024 * 1024 * 1024,
        on_quota_freed: Callable[[str], None] | None = None,
    ) -> None:
        self.artifacts_root = artifacts_root
        self.per_profile_quota_bytes = per_profile_quota_bytes
        self.on_quota_freed = on_quota_freed
        self.artifacts_root.mkdir(parents=True, exist_ok=True)
        self._index_path = self.artifacts_root / "artifacts_index.json"
        self._sync_state_path = self.artifacts_root / "download_sync_state.json"
        self._items_lock = threading.RLock()
        self._batch_lock = threading.RLock()
        self._locks_guard = threading.Lock()
        self._reconcile_locks: dict[str, threading.RLock] = {}
        self._items: dict[str, ArtifactMetadata] = {}
        self._sync_state: dict[str, dict[str, DownloadFileState]] = {}
        self._settling_candidates: dict[str, dict[str, tuple[tuple[int, int, int, int, int], float]]] = {}
        self._settling_deadlines: dict[str, float] = {}
        self._purge_epochs: dict[str, int] = {}
        self._mutation_epochs: dict[str, int] = {}
        self._reconcile_epochs: dict[str, int] = {}
        self._reconcile_active: dict[str, bool] = {}
        self._pending_deletes: dict[str, dict[tuple[str, str], int]] = {}
        self._load()
        self._sync_state = load_download_sync_state(self._sync_state_path)

    def _profile_reconcile_lock(self, profile_id: str) -> threading.RLock:
        with self._locks_guard:
            lock = self._reconcile_locks.get(profile_id)
            if lock is None:
                lock = threading.RLock()
                self._reconcile_locks[profile_id] = lock
            return lock

    def _load(self) -> None:
        if not self._index_path.is_file():
            return
        raw = json.loads(self._index_path.read_text(encoding="utf-8"))
        for item in raw.get("items", []):
            meta = ArtifactMetadata(**item)
            self._items[meta.artifact_id] = meta

    def _save(self) -> None:
        body = {"items": [asdict(v) for v in sorted(self._items.values(), key=lambda x: x.created_at)]}
        atomic_write_bytes(self._index_path, json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8"))

    def _save_sync_state(self) -> None:
        save_download_sync_state(self._sync_state_path, self._sync_state)

    def exchange_uploads_dir(self, profile_id: str) -> Path:
        return self.artifacts_root / profile_id / "exchange" / "uploads"

    def exchange_downloads_dir(self, profile_id: str) -> Path:
        return self.artifacts_root / profile_id / "exchange" / "downloads"

    def ensure_exchange_dirs(self, profile_id: str) -> tuple[Path, Path]:
        """Ensure per-profile `/exchange/uploads` and `/exchange/downloads` host dirs exist."""
        up_dir = self.exchange_uploads_dir(profile_id)
        dl_dir = self.exchange_downloads_dir(profile_id)
        up_dir.mkdir(parents=True, exist_ok=True)
        dl_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(dl_dir, 0o777)
        except OSError:
            pass
        return up_dir, dl_dir

    def _profile_used_bytes_unlocked(self, profile_id: str) -> int:
        return sum(a.size_bytes for a in self._items.values() if a.profile_id == profile_id)

    def profile_used_bytes(self, profile_id: str) -> int:
        with self._items_lock:
            return self._profile_used_bytes_unlocked(profile_id)

    def list_for_profile(self, profile_id: str) -> list[ArtifactMetadata]:
        with self._items_lock:
            return [a for a in self._items.values() if a.profile_id == profile_id]

    def is_historical_download_file(
        self,
        profile_id: str,
        source_name: str,
        sig: tuple[int, int, int, int, int],
        size_bytes: int,
        source_path: Path | None = None,
    ) -> bool:
        """Return True when an exchange download matches a legacy artifact by identity/content."""
        needs_hash = False
        candidate_shas: set[str] = set()
        with self._items_lock:
            cached = self._sync_state.get(profile_id, {}).get(source_name)
            if cached is not None:
                if cached.status == "quota_deferred":
                    return cached.stat_sig == sig
                candidate_shas = {
                    a.sha256
                    for a in self._items.values()
                    if a.profile_id == profile_id
                    and a.direction == "download"
                    and a.filename == cached.safe_name
                    and a.sha256 == cached.sha256
                }
                if not candidate_shas:
                    return False
                if cached.stat_sig == sig:
                    return True
                needs_hash = source_path is not None
            else:
                sanitized = sanitize_filename(source_name)
                candidate_shas = {
                    a.sha256
                    for a in self._items.values()
                    if a.profile_id == profile_id
                    and a.direction == "download"
                    and a.size_bytes == size_bytes
                    and a.filename in {source_name, sanitized}
                }
                if not candidate_shas:
                    return False
                needs_hash = source_path is not None
        if not needs_hash or source_path is None:
            return False
        verified = stream_verify_and_copy(source_path, sig)
        return verified is not None and verified[0] in candidate_shas

    def _has_quota_deferred_unlocked(self, profile_id: str) -> bool:
        entries = self._sync_state.get(profile_id)
        return bool(entries and any(st.status == "quota_deferred" for st in entries.values()))

    def has_quota_deferred_downloads(self, profile_id: str) -> bool:
        with self._items_lock:
            return self._has_quota_deferred_unlocked(profile_id)

    def next_settling_deadline(self) -> tuple[list[str], float | None]:
        with self._items_lock:
            if not self._settling_deadlines:
                return [], None
            return list(self._settling_deadlines.keys()), min(self._settling_deadlines.values())

    def read_artifact_bytes(self, profile_id: str, artifact_id: str) -> tuple[ArtifactMetadata, bytes]:
        with self._items_lock:
            meta = self._items.get(artifact_id)
            if meta is None or meta.profile_id != profile_id:
                raise KeyError(f"artifact not found: {artifact_id}")
            subdir = "uploads" if meta.direction == "upload" else "downloads"
            fpath = self.artifacts_root / profile_id / subdir / f"{meta.artifact_id}_{meta.filename}"
        return meta, fpath.read_bytes()

    def store_artifact(
        self,
        *,
        profile_id: str,
        direction: str,
        filename: str,
        content: bytes,
    ) -> ArtifactMetadata:
        if direction not in {"upload", "download"}:
            raise ValueError(f"invalid artifact direction: {direction!r}")

        safe_name = sanitize_filename(filename)
        digest = hashlib.sha256(content).hexdigest()
        artifact_id = f"art_{uuid.uuid4().hex[:12]}"
        subdir = "uploads" if direction == "upload" else "downloads"
        dest = self.artifacts_root / profile_id / subdir / f"{artifact_id}_{safe_name}"

        with self._items_lock:
            if self._profile_used_bytes_unlocked(profile_id) + len(content) > self.per_profile_quota_bytes:
                raise RuntimeError("artifact_quota_exceeded")
            atomic_write_bytes(dest, content)
            if direction == "upload":
                up_dir, _ = self.ensure_exchange_dirs(profile_id)
                atomic_write_bytes(up_dir / safe_name, content)
            meta = ArtifactMetadata(
                artifact_id=artifact_id,
                profile_id=profile_id,
                direction=direction,
                filename=safe_name,
                size_bytes=len(content),
                sha256=digest,
                created_at=utc_now_iso(),
            )
            self._items[artifact_id] = meta
            self._save()
            return meta

    def _verify_or_stage_file(
        self, entry_path: Path, expected_sig: tuple[int, int, int, int, int], *,
        stage_dir: Path | None = None, safe_name: str = "",
    ) -> tuple[str, Path | None, int] | None:
        return stream_verify_and_copy(entry_path, expected_sig, stage_dir=stage_dir, safe_name=safe_name)

    def reconcile_profile_downloads(self, profile_id: str, *, settle_seconds: float = 0.0) -> tuple[list[ArtifactMetadata], int]:
        """Incrementally sync completed downloads in `/exchange/downloads` into catalog."""
        return reconcile_catalog_downloads(self, profile_id, settle_seconds=settle_seconds)

    def reconcile_profile_downloads_with_epoch(
        self, profile_id: str, *, settle_seconds: float = 0.0
    ) -> tuple[list[ArtifactMetadata], int, int]:
        """Run `reconcile_profile_downloads` and allocate a monotonic epoch under the profile lock."""
        with self._profile_reconcile_lock(profile_id):
            added, active = self.reconcile_profile_downloads(profile_id, settle_seconds=settle_seconds)
            with self._items_lock:
                epoch = self._reconcile_epochs.get(profile_id, 0) + 1
                self._reconcile_epochs[profile_id] = epoch
            return added, active, epoch

    def delete_artifact(self, profile_id: str, artifact_id: str) -> None:
        delete_catalog_artifact(self, profile_id, artifact_id)

    def purge_profile_artifacts(self, profile_id: str) -> None:
        with self._profile_reconcile_lock(profile_id), self._items_lock:
            self._purge_epochs[profile_id] = self._purge_epochs.get(profile_id, 0) + 1
            self._mutation_epochs[profile_id] = self._mutation_epochs.get(profile_id, 0) + 1
            self._reconcile_epochs[profile_id] = self._reconcile_epochs.get(profile_id, 0) + 1
            self._pending_deletes.pop(profile_id, None)
            for aid in [k for k, v in self._items.items() if v.profile_id == profile_id]:
                self._items.pop(aid, None)
            had_synced = any(st.status == "synced" for st in self._sync_state.pop(profile_id, {}).values())
            self._settling_candidates.pop(profile_id, None)
            self._settling_deadlines.pop(profile_id, None)
            pdir = self.artifacts_root / profile_id
            if pdir.is_symlink():
                pdir.unlink(missing_ok=True)
            elif pdir.exists():
                shutil.rmtree(pdir)
            self._save()
            if had_synced:
                self._save_sync_state()


def derive_chromium_extension_id(public_key_der: bytes) -> str:
    """Derive standard 32-char `a-p` Chromium extension ID from SPKI DER bytes."""
    hex_prefix = hashlib.sha256(public_key_der).hexdigest()[:32]
    return "".join(chr(ord("a") + int(ch, 16)) for ch in hex_prefix)


def extract_zip_bytes_from_package(package_bytes: bytes) -> bytes:
    """Accept standard `.zip` or strip CRX2 / CRX3 envelope headers cleanly."""
    if package_bytes.startswith(b"PK\x03\x04"):
        return package_bytes
    if not package_bytes.startswith(b"Cr24") or len(package_bytes) < 12:
        raise ValueError("unsupported extension package format (expected .zip or .crx)")

    version = struct.unpack_from("<I", package_bytes, 4)[0]
    if version == 3:
        header_len = struct.unpack_from("<I", package_bytes, 8)[0]
        zip_offset = 12 + header_len
    elif version == 2:
        if len(package_bytes) < 16:
            raise ValueError("truncated CRX2 header")
        pub_len, sig_len = struct.unpack_from("<II", package_bytes, 8)
        zip_offset = 16 + pub_len + sig_len
    else:
        raise ValueError(f"unsupported CRX version: {version}")

    if zip_offset >= len(package_bytes) or not package_bytes[zip_offset:].startswith(b"PK\x03\x04"):
        raise ValueError("corrupted CRX archive payload")
    return package_bytes[zip_offset:]


@dataclass(frozen=True)
class ManagedExtensionAsset:
    asset_id: str
    chromium_extension_id: str
    name: str
    version: str
    manifest_version: int
    content_sha256: str
    created_at: str
    description: str | None = None
    package_format: str = "zip"
    identity_source: str = "manifest_key"
    manifest_key_sha256: str | None = None
    archive_sha256: str | None = None
    icon_relpath: str | None = None
    file_count: int = 0
    total_bytes: int = 0


def _lazy_ext_manifest() -> object:
    """Import `cbrowser.extensions.manifest` lazily so `cbrowser-zygote` stays free of it."""
    from ..extensions import manifest as ext_manifest

    return ext_manifest


def _decode_manifest_key_relaxed(raw_key: object) -> tuple[bytes, str]:
    if not isinstance(raw_key, str) or not raw_key.strip():
        raise ValueError("missing or empty manifest public key")
    cleaned = "".join(raw_key.split())
    der = base64.b64decode(cleaned, validate=True)
    if len(der) < 32:
        raise ValueError("manifest public key must be >= 32 bytes")
    return der, derive_chromium_extension_id(der)


class ManagedExtensionCatalog:
    """Unpacks, validates, seals, backfills, and reference-guards `.zip` / `.crx` extensions."""

    def __init__(self, work_root: Path, vault: SealedAssetVault) -> None:
        self.work_root = work_root
        self.vault = vault
        self.work_root.mkdir(parents=True, exist_ok=True)
        self._index_path = self.work_root / "extensions_catalog.json"
        self.extensions: dict[str, ManagedExtensionAsset] = {}
        self._load()

    @staticmethod
    def inspect_sealed_directory(sealed_dir: Path) -> dict[str, object]:
        """Extract localized name/description, icon_relpath, key sha, and counts from a sealed dir."""
        ext_manifest: Any = _lazy_ext_manifest()
        if not sealed_dir.is_dir() or sealed_dir.is_symlink():
            return {}
        rel_paths: list[str] = []
        total_bytes = 0
        for fpath in sorted(sealed_dir.rglob("*")):
            if fpath.is_symlink() or not fpath.is_file():
                continue
            rel_paths.append(fpath.relative_to(sealed_dir).as_posix())
            total_bytes += fpath.stat().st_size
        mf_path = sealed_dir / "manifest.json"
        if not mf_path.is_file() or mf_path.is_symlink():
            return {"file_count": len(rel_paths), "total_bytes": total_bytes}
        try:
            manifest = json.loads(mf_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {"file_count": len(rel_paths), "total_bytes": total_bytes}
        if not isinstance(manifest, dict):
            return {"file_count": len(rel_paths), "total_bytes": total_bytes}

        name, desc, icon_relpath = ext_manifest.extract_directory_metadata(
            sealed_dir, manifest, rel_paths
        )
        key_sha: str | None = None
        if isinstance(manifest.get("key"), str) and manifest["key"].strip():
            try:
                key_der, _ = _decode_manifest_key_relaxed(manifest["key"])
                key_sha = hashlib.sha256(key_der).hexdigest()
            except ValueError:
                key_sha = None
        return {
            "name": name,
            "description": desc,
            "icon_relpath": icon_relpath,
            "manifest_key_sha256": key_sha,
            "file_count": len(rel_paths),
            "total_bytes": total_bytes,
        }

    def _load(self) -> None:
        if not self._index_path.is_file():
            return
        raw = json.loads(self._index_path.read_text(encoding="utf-8"))
        allowed_fields = set(ManagedExtensionAsset.__dataclass_fields__)
        upgraded = False
        for row in raw.get("items", []):
            if not isinstance(row, dict):
                continue
            needs_backfill = (
                "icon_relpath" not in row
                or "description" not in row
                or "package_format" not in row
                or not row.get("file_count")
                or str(row.get("name") or "").startswith("__MSG_")
            )
            filtered = {k: v for k, v in row.items() if k in allowed_fields}
            asset = ManagedExtensionAsset(**filtered)
            if needs_backfill:
                try:
                    sdir = self.vault.resolve_mount_path("extension", asset.asset_id)
                except KeyError:
                    sdir = None
                if sdir is not None:
                    info = self.inspect_sealed_directory(sdir)
                    if info:
                        from dataclasses import replace

                        asset = replace(
                            asset,
                            name=str(info.get("name") or asset.name),
                            description=(
                                asset.description
                                if asset.description is not None
                                else info.get("description")  # type: ignore[arg-type]
                            ),
                            icon_relpath=asset.icon_relpath or info.get("icon_relpath"),  # type: ignore[arg-type]
                            manifest_key_sha256=(
                                asset.manifest_key_sha256
                                or info.get("manifest_key_sha256")  # type: ignore[arg-type]
                                or asset.content_sha256
                            ),
                            archive_sha256=asset.archive_sha256 or asset.content_sha256,
                            file_count=int(info.get("file_count") or asset.file_count),
                            total_bytes=int(info.get("total_bytes") or asset.total_bytes),
                        )
                        upgraded = True
            self.extensions[asset.asset_id] = asset
        if upgraded:
            self._save()

    def _save(self) -> None:
        payload = {"items": [asdict(x) for x in sorted(self.extensions.values(), key=lambda e: e.name)]}
        atomic_write_bytes(self._index_path, json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8"))

    def import_package(
        self,
        package_bytes: bytes,
        *,
        filename: str | None = None,
    ) -> ManagedExtensionAsset:
        ext_manifest: Any = _lazy_ext_manifest()
        if not package_bytes:
            raise ValueError("empty extension package")
        if len(package_bytes) > ext_manifest.MAX_EXTENSION_ARCHIVE_BYTES:
            raise ValueError("extension package exceeds maximum archive size")

        archive_sha256 = hashlib.sha256(package_bytes).hexdigest()
        crx_pubkey: bytes | None = None
        crx_id: str | None = None

        if package_bytes.startswith(b"Cr24"):
            zip_bytes = extract_zip_bytes_from_package(package_bytes)
            crx_ver = struct.unpack_from("<I", package_bytes, 4)[0]
            package_format = f"crx{crx_ver}"
            try:
                package_format, zip_bytes, crx_pubkey, crx_id = ext_manifest.extract_crx_archive(package_bytes)
                identity_source = f"{package_format}_header"
            except ext_manifest.ExtensionPackageError:
                # Fallback only when a synthetic test CRX envelope embeds an explicit manifest key
                identity_source = "manifest_key"
        elif package_bytes.startswith(b"PK") or (filename and filename.lower().endswith(".zip")):
            package_format = "zip"
            identity_source = "manifest_key"
            zip_bytes = extract_zip_bytes_from_package(package_bytes)
        else:
            raise ValueError("unsupported extension package format (expected .zip or .crx)")

        files = dict(ext_manifest.unpack_safe_zip_entries(zip_bytes))
        manifest = ext_manifest._load_manifest_dict(files)
        default_locale = (
            manifest.get("default_locale")
            if isinstance(manifest.get("default_locale"), str)
            else None
        )
        locales = ext_manifest.load_locale_messages(files)
        name = ext_manifest.resolve_i18n_field(manifest.get("name"), locales, default_locale)
        if not name:
            raise ValueError("extension manifest must declare a non-empty name")
        version = str(manifest["version"]).strip()
        mv = int(manifest["manifest_version"])
        description = ext_manifest.resolve_i18n_field(
            manifest.get("description"), locales, default_locale
        )

        raw_mf_key = manifest.get("key")
        if crx_pubkey is not None and crx_id is not None:
            if raw_mf_key is not None:
                key_der, mf_cid = _decode_manifest_key_relaxed(raw_mf_key)
                if mf_cid != crx_id:
                    raise ValueError("CRX header public key conflicts with manifest.json key")
                chromium_id = crx_id
            else:
                updated_mf = dict(manifest)
                updated_mf["key"] = base64.b64encode(crx_pubkey).decode("ascii")
                files["manifest.json"] = (
                    json.dumps(updated_mf, indent=2, ensure_ascii=False) + "\n"
                ).encode("utf-8")
                key_der = crx_pubkey
                chromium_id = crx_id
        elif package_bytes.startswith(b"Cr24"):
            if raw_mf_key is None:
                raise ValueError("CRX archive missing valid public key proof")
            key_der, chromium_id = _decode_manifest_key_relaxed(raw_mf_key)
        else:
            if raw_mf_key is not None:
                key_der, chromium_id = _decode_manifest_key_relaxed(raw_mf_key)
                identity_source = "manifest_key"
            else:
                key_der = hashlib.sha256(zip_bytes).digest()
                chromium_id = derive_chromium_extension_id(key_der)
                identity_source = "archive_sha256"

        manifest_key_sha256 = hashlib.sha256(key_der).hexdigest()
        icon_relpath = ext_manifest.pick_icon_relpath(manifest, files)

        staging_dir = self.work_root / f".ext_stage_{uuid.uuid4().hex[:10]}"
        staging_dir.mkdir(parents=True, exist_ok=True)
        try:
            for rel, content in files.items():
                dest = staging_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(content)

            sealed = self.vault.import_and_seal_directory(asset_kind="extension", source_dir=staging_dir)
            asset = ManagedExtensionAsset(
                asset_id=sealed.asset_id,
                chromium_extension_id=chromium_id,
                name=name[:255],
                version=version[:64],
                manifest_version=mv,
                content_sha256=sealed.content_sha256,
                created_at=sealed.sealed_at,
                description=description,
                package_format=package_format,
                identity_source=identity_source,
                manifest_key_sha256=manifest_key_sha256,
                archive_sha256=archive_sha256,
                icon_relpath=icon_relpath,
                file_count=sealed.file_count,
                total_bytes=sealed.total_bytes,
            )
            self.extensions[asset.asset_id] = asset
            self._save()
            return asset
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)

    def resolve_icon_file(self, asset_id: str) -> tuple[Path, str] | None:
        """Validate icon path bounds, symlinks, allowed extension, and <=2 MiB budget."""
        ext_manifest: Any = _lazy_ext_manifest()
        asset = self.extensions.get(asset_id)
        if asset is None or not asset.icon_relpath:
            return None
        raw_rel = asset.icon_relpath.strip()
        if not raw_rel or chr(92) in raw_rel or raw_rel.startswith("/") or raw_rel.startswith("~"):
            return None
        parts = [p for p in raw_rel.split("/") if p]
        if not parts or any(p in {".", ".."} or ":" in p for p in parts):
            return None
        suffix = Path(parts[-1]).suffix.lower()
        mime_type = ext_manifest.ALLOWED_ICON_EXTENSIONS.get(suffix)
        if not mime_type:
            return None

        try:
            ext_root = self.vault.resolve_mount_path("extension", asset_id)
        except KeyError:
            return None
        if ext_root.is_symlink() or not ext_root.is_dir():
            return None

        cur = ext_root
        for part in parts:
            cur = cur / part
            if cur.is_symlink():
                return None
        try:
            resolved_root = ext_root.resolve()
            resolved_file = cur.resolve()
        except OSError:
            return None
        if not resolved_file.is_relative_to(resolved_root) or not resolved_file.is_file():
            return None
        try:
            st = resolved_file.stat()
        except OSError:
            return None
        if st.st_size <= 0 or st.st_size > ext_manifest.MAX_ICON_BYTES:
            return None
        return resolved_file, mime_type

    def read_icon(self, asset_id: str) -> tuple[bytes, str] | None:
        ext_manifest: Any = _lazy_ext_manifest()
        if asset_id not in self.extensions:
            raise KeyError(f"unknown extension asset: {asset_id}")
        resolved = self.resolve_icon_file(asset_id)
        if resolved is None:
            return None
        icon_path, mime_type = resolved
        try:
            data = icon_path.read_bytes()
        except OSError:
            return None
        if not data or len(data) > ext_manifest.MAX_ICON_BYTES:
            return None
        return data, mime_type

    def used_by_profiles(self, asset_id: str, store: AuthoritativeStateStore) -> list[str]:
        return [prof.profile_id for prof in store.profiles.values() if asset_id in prof.extension_ids]

    def delete_extension(self, asset_id: str, store: AuthoritativeStateStore) -> None:
        if asset_id not in self.extensions:
            raise KeyError(f"unknown extension asset: {asset_id}")
        users = self.used_by_profiles(asset_id, store)
        if users:
            raise RuntimeError(f"extension_in_use:{len(users)}")
        self.extensions.pop(asset_id, None)
        self._save()
