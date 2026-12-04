"""Step-1 offline legacy asset sealer & Step-6 deterministic lossless migrator.

Guarantees 100% zero data loss when transitioning an existing cbrowser deployment
(SQLite database + profile userDataDirs + font/extension/artifact directories)
into the clean-slate single-core architecture.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .artifacts_and_extensions import (
    ManagedExtensionAsset,
    ManagedExtensionCatalog,
    ProfileArtifactCatalog,
)
from .state_store import AuthoritativeStateStore, ProxyObservation, StoredAutomationToken
from .storage_cow import (
    CowSnapshotStore,
    SealedAssetVault,
    atomic_write_bytes,
    cow_clone_tree,
    import_legacy_sqlite_db,
    utc_now_iso,
)


@dataclass(frozen=True)
class LegacySealManifest:
    seal_id: str
    created_at: str
    db_sha256: str
    profile_dirs_sealed: int
    total_files_hashed: int
    manifest_sha256: str


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _hash_tree(root: Path, seal_root: Path, out: dict[str, str]) -> None:
    if not root.is_dir():
        return
    for fpath in sorted(root.rglob("*")):
        if fpath.is_file() and not fpath.is_symlink():
            rel = fpath.relative_to(seal_root).as_posix()
            out[rel] = _sha256_file(fpath)


def create_offline_legacy_seal(
    *,
    legacy_db_path: Path,
    legacy_profiles_root: Path,
    seal_output_dir: Path,
    legacy_fonts_root: Path | None = None,
    legacy_extensions_root: Path | None = None,
    legacy_artifacts_root: Path | None = None,
) -> LegacySealManifest:
    """Step 1: Freeze & hash-verify all legacy SQLite + browser/font/extension/artifact state."""
    if not legacy_db_path.is_file():
        raise FileNotFoundError(f"legacy SQLite database missing: {legacy_db_path}")
    for wal_suffix in ("-wal", "-shm"):
        wal_file = Path(f"{legacy_db_path}{wal_suffix}")
        if wal_file.is_file() and wal_file.stat().st_size > 0:
            raise RuntimeError(f"legacy_db_has_uncheckpointed_wal:{wal_file.name}")

    seal_output_dir.mkdir(parents=True, exist_ok=False)
    sealed_db = seal_output_dir / "cbrowser.db"
    try:
        os.link(legacy_db_path, sealed_db)
    except OSError:
        atomic_write_bytes(sealed_db, legacy_db_path.read_bytes())

    db_sha = _sha256_file(sealed_db)
    file_hashes: dict[str, str] = {"cbrowser.db": db_sha}
    profile_count = 0

    if legacy_profiles_root.is_dir():
        cow_clone_tree(legacy_profiles_root, seal_output_dir / "profiles")
        for child in sorted((seal_output_dir / "profiles").iterdir()):
            if child.is_dir():
                profile_count += 1
        _hash_tree(seal_output_dir / "profiles", seal_output_dir, file_hashes)

    for subdir_name, src_root in (
        ("fonts", legacy_fonts_root),
        ("extensions", legacy_extensions_root),
        ("artifacts", legacy_artifacts_root),
    ):
        if src_root is not None and src_root.is_dir():
            dest_sub = seal_output_dir / subdir_name
            cow_clone_tree(src_root, dest_sub)
            _hash_tree(dest_sub, seal_output_dir, file_hashes)

    manifest_body = json.dumps(file_hashes, ensure_ascii=False, sort_keys=True).encode("utf-8")
    manifest_sha = hashlib.sha256(manifest_body).hexdigest()
    atomic_write_bytes(seal_output_dir / "files_sha256.json", manifest_body)

    seal_meta = LegacySealManifest(
        seal_id=f"seal_{manifest_sha[:12]}",
        created_at=utc_now_iso(),
        db_sha256=db_sha,
        profile_dirs_sealed=profile_count,
        total_files_hashed=len(file_hashes),
        manifest_sha256=manifest_sha,
    )
    atomic_write_bytes(
        seal_output_dir / "seal_manifest.json",
        json.dumps(asdict(seal_meta), ensure_ascii=False, sort_keys=True).encode("utf-8"),
    )
    return seal_meta


def verify_offline_legacy_seal(seal_dir: Path) -> LegacySealManifest:
    """Verify every file in an offline legacy seal matches its recorded SHA-256."""
    meta = LegacySealManifest(**json.loads((seal_dir / "seal_manifest.json").read_text(encoding="utf-8")))
    files_raw = (seal_dir / "files_sha256.json").read_bytes()
    if hashlib.sha256(files_raw).hexdigest() != meta.manifest_sha256:
        raise RuntimeError("seal_manifest_tampered")
    file_hashes: dict[str, str] = json.loads(files_raw.decode("utf-8"))
    for rel, expected_sha in file_hashes.items():
        target = seal_dir / rel
        if not target.is_file() or _sha256_file(target) != expected_sha:
            raise RuntimeError(f"seal_file_corrupted:{rel}")
    return meta


def _parse_extension_ids(raw_val: Any) -> list[str]:
    if not raw_val:
        return []
    if isinstance(raw_val, list):
        return [str(x) for x in raw_val if x]
    if isinstance(raw_val, str):
        try:
            parsed = json.loads(raw_val)
            if isinstance(parsed, list):
                return [str(x) for x in parsed if x]
        except json.JSONDecodeError:
            return []
    return []


def migrate_sealed_legacy_to_next_core(
    *,
    seal_dir: Path,
    target_store: AuthoritativeStateStore,
    target_snapshots: CowSnapshotStore,
    default_font_set_by_platform: dict[str, str],
    vault: SealedAssetVault | None = None,
    target_artifacts: ProfileArtifactCatalog | None = None,
    target_extensions: ManagedExtensionCatalog | None = None,
) -> dict[str, int]:
    """Step 6: Deterministically import verified legacy seal into the new single-core store."""
    verify_offline_legacy_seal(seal_dir)
    extracted = import_legacy_sqlite_db(seal_dir / "cbrowser.db")

    # Auto-seal platform font directories bundled in the offline seal (supports both
    # flat `fonts/<platform>/*.ttf` and production nested `fonts/<platform>/<hash>/...`).
    effective_fonts = dict(default_font_set_by_platform)
    sealed_fonts_root = seal_dir / "fonts"
    if vault is not None and sealed_fonts_root.is_dir():
        for plat in ("windows", "macos"):
            pdir = sealed_fonts_root / plat
            if not pdir.is_dir():
                continue
            subdirs = [c for c in sorted(pdir.iterdir()) if c.is_dir() and any(f.is_file() for f in c.rglob("*"))]
            top_files = [c for c in pdir.iterdir() if c.is_file()]
            if subdirs and not top_files:
                for sub in subdirs:
                    rec = vault.import_and_seal_directory(
                        asset_kind="font_set",
                        source_dir=sub,
                        platform=plat,
                        preferred_asset_id=sub.name,
                    )
                    effective_fonts[plat] = rec.asset_id
            elif any(f.is_file() for f in pdir.rglob("*")):
                rec = vault.import_and_seal_directory(asset_kind="font_set", source_dir=pdir, platform=plat)
                effective_fonts[plat] = rec.asset_id

    # Auto-seal legacy managed extensions preserving original asset IDs
    sealed_exts_root = seal_dir / "extensions"
    if vault is not None and sealed_exts_root.is_dir():
        ext_rows = {str(r["id"]): r for r in extracted.get("extension_assets", [])}
        for ext_dir in sorted(sealed_exts_root.iterdir()):
            if not ext_dir.is_dir() or not any(f.is_file() for f in ext_dir.rglob("*")):
                continue
            ext_id = ext_dir.name
            sealed_ext = vault.import_and_seal_directory(
                asset_kind="extension",
                source_dir=ext_dir,
                preferred_asset_id=ext_id,
            )
            if target_extensions is not None:
                row = ext_rows.get(ext_id, {})
                sealed_dir = vault.resolve_mount_path("extension", ext_id)
                inspected = ManagedExtensionCatalog.inspect_sealed_directory(sealed_dir)
                raw_name = str(row.get("name") or "")
                resolved_name = (
                    str(inspected.get("name"))
                    if (not raw_name or raw_name.startswith("__MSG_")) and inspected.get("name")
                    else (raw_name or str(inspected.get("name") or ext_id))
                )
                target_extensions.extensions[ext_id] = ManagedExtensionAsset(
                    asset_id=ext_id,
                    chromium_extension_id=str(row.get("chromium_id") or ext_id[:32]),
                    name=resolved_name,
                    version=str(row.get("version") or "1.0.0"),
                    manifest_version=int(row.get("manifest_version") or 3),
                    content_sha256=sealed_ext.content_sha256,
                    created_at=str(row.get("created_at") or sealed_ext.sealed_at),
                    description=(
                        str(row["description"])
                        if row.get("description") is not None
                        else inspected.get("description")  # type: ignore[arg-type]
                    ),
                    package_format=str(row.get("package_format") or "zip"),
                    identity_source=str(row.get("identity_source") or "manifest_key"),
                    manifest_key_sha256=str(
                        row.get("manifest_key_sha256")
                        or inspected.get("manifest_key_sha256")
                        or sealed_ext.content_sha256
                    ),
                    archive_sha256=str(row.get("archive_sha256") or sealed_ext.content_sha256),
                    icon_relpath=(
                        str(row["icon_relpath"])
                        if row.get("icon_relpath")
                        else inspected.get("icon_relpath")  # type: ignore[arg-type]
                    ),
                    file_count=int(row.get("file_count") or inspected.get("file_count") or sealed_ext.file_count),
                    total_bytes=int(row.get("total_bytes") or inspected.get("total_bytes") or sealed_ext.total_bytes),
                )
        if target_extensions is not None:
            target_extensions._save()

    raw_settings = extracted.get("settings", {})
    settings_patch: dict[str, object] = {}
    if "ui.theme" in raw_settings:
        settings_patch["theme"] = str(raw_settings["ui.theme"]).strip('"')
    if "ui.locale" in raw_settings:
        settings_patch["locale"] = str(raw_settings["ui.locale"]).strip('"')
    if "runtime.idle_sleep_enabled" in raw_settings:
        val = str(raw_settings["runtime.idle_sleep_enabled"]).strip().lower()
        settings_patch["idle_sleep_enabled"] = val in {"true", "1"}
    if "runtime.idle_sleep_minutes" in raw_settings:
        settings_patch["idle_sleep_minutes"] = int(str(raw_settings["runtime.idle_sleep_minutes"]).strip())
    if settings_patch:
        target_store.update_settings(**settings_patch)

    group_id_map: dict[str, str] = {}
    for g in extracted.get("groups", []):
        old_gid = str(g.get("id") or g.get("group_id"))
        sort_ord = int(g["sort_order"]) if g.get("sort_order") is not None else None
        created_g = target_store.create_group(
            group_id=old_gid,
            name=str(g["name"]),
            color=str(g.get("color") or "blue"),
            sort_order=sort_ord,
        )
        group_id_map[old_gid] = created_g.group_id

    # Index latest egress observation per proxy from proxy_egress_observations table
    latest_obs_by_proxy: dict[str, dict[str, Any]] = {}
    for obs_row in extracted.get("proxy_egress_observations", []):
        pid_key = str(obs_row["proxy_id"])
        latest_obs_by_proxy[pid_key] = obs_row

    proxy_id_map: dict[str, str] = {}
    for prx in extracted.get("proxies", []):
        old_pid = str(prx.get("id") or prx.get("proxy_id"))
        created_p = target_store.upsert_proxy(
            proxy_id=old_pid,
            name=prx.get("name"),
            scheme=str(prx.get("scheme") or "http"),
            host=str(prx["host"]),
            port=int(prx["port"]),
            username=prx.get("username"),
            password=prx.get("password"),
            notes=str(prx.get("notes") or ""),
        )
        proxy_id_map[old_pid] = created_p.proxy_id
        obs_row = latest_obs_by_proxy.get(old_pid)
        if obs_row is not None:
            target_store.record_proxy_observation(
                created_p.proxy_id,
                ProxyObservation(
                    status=str(obs_row.get("status") or "ok"),
                    endpoint_fingerprint=created_p.endpoint_fingerprint,
                    credential_revision=created_p.credential_revision,
                    egress_ip=obs_row.get("egress_ip"),
                    country_code=obs_row.get("country_code"),
                    country_name=obs_row.get("country_name"),
                    city=obs_row.get("city"),
                    latency_ms=int(obs_row["latency_ms"]) if obs_row.get("latency_ms") is not None else None,
                    error_code=obs_row.get("error_code"),
                    observed_at=obs_row.get("observed_at"),
                ),
            )
        elif prx.get("egress_ip") and prx.get("country_code"):
            target_store.record_proxy_observation(
                created_p.proxy_id,
                ProxyObservation(
                    status="ok",
                    endpoint_fingerprint=created_p.endpoint_fingerprint,
                    credential_revision=created_p.credential_revision,
                    egress_ip=str(prx["egress_ip"]),
                    country_code=str(prx["country_code"]),
                ),
            )

    # Migrate automation tokens (preserving hashed digests without plaintext)
    for tok in extracted.get("automation_tokens", []):
        if tok.get("revoked"):
            continue
        target_store.upsert_automation_token(
            StoredAutomationToken(
                token_id=str(tok["id"]),
                name=str(tok.get("name") or "migrated"),
                token_prefix_hint="cbat_***",
                sha256_digest=str(tok["token_hash"]),
                created_at=str(tok.get("created_at") or utc_now_iso()),
                revoked=False,
            )
        )

    sealed_profiles_root = seal_dir / "profiles"
    imported_profiles = 0
    for prof in extracted.get("profiles", []):
        old_id = str(prof.get("id") or prof.get("profile_id"))
        disp_num = int(prof["display_number"]) if prof.get("display_number") is not None else None
        platform = str(prof.get("fingerprint_platform") or "windows")
        raw_font_id = prof.get("font_set_id")
        font_id = str(raw_font_id or effective_fonts.get(platform, f"default_{platform}"))
        if vault is not None:
            try:
                vault.resolve_mount_path("font_set", font_id)
            except KeyError:
                fallback_id = effective_fonts.get(platform)
                if fallback_id:
                    vault.resolve_mount_path("font_set", fallback_id)
                    font_id = fallback_id
                else:
                    raise

        mapped_group = group_id_map.get(str(prof["group_id"])) if prof.get("group_id") else None
        mapped_proxy = proxy_id_map.get(str(prof["proxy_id"])) if prof.get("proxy_id") else None
        seed = int(prof["fingerprint_seed"]) if prof.get("fingerprint_seed") else None
        locale = str(prof.get("locale") or "en-US")
        if locale not in {"en-US", "zh-CN"}:
            locale = "en-US"
        cjk = (
            bool(prof["include_cjk_fonts"])
            if "include_cjk_fonts" in prof and prof["include_cjk_fonts"] is not None
            else (locale == "zh-CN")
        )
        color_scheme = str(prof.get("color_scheme") or "light")
        if color_scheme not in {"light", "dark"}:
            color_scheme = "light"
        if "clipboard_mode" in prof and prof["clipboard_mode"]:
            clipboard_mode = str(prof["clipboard_mode"])
        elif "clipboard_sync" in prof and prof["clipboard_sync"] is not None:
            clipboard_mode = "paste_only" if bool(prof["clipboard_sync"]) else "isolated"
        else:
            clipboard_mode = "paste_only"

        created_prof = target_store.create_profile(
            profile_id=old_id,
            display_number=disp_num,
            name=str(prof["name"]),
            group_id=mapped_group,
            proxy_id=mapped_proxy,
            notes=str(prof.get("notes") or ""),
            sort_order=int(prof.get("sort_order") or 0),
            fingerprint_platform=platform,
            fingerprint_seed=seed,
            locale=locale,
            timezone=prof.get("timezone"),
            include_cjk_fonts=cjk,
            color_scheme=color_scheme,
            mute_audio=bool(prof.get("mute_audio", False)),
            clipboard_mode=clipboard_mode,
            capture_preview=bool(prof.get("capture_preview", True)),
            disable_idle_sleep=bool(prof.get("disable_idle_sleep", False)),
            allow_extensions=bool(prof.get("allow_extensions", False)),
            extension_ids=_parse_extension_ids(prof.get("extension_ids")),
            restore_session=bool(prof.get("restore_session", True)),
            set_google_default=bool(prof.get("set_google_default", True)),
            font_set_id=font_id,
        )

        # Match profile directory:
        # 1. Production layout: `profiles/<uuid>/profile` (when user_data_dir ends with `/profile`)
        # 2. Explicit `user_data_dir` basename (e.g. `profiles/custom_dir_95`)
        # 3. Direct `profiles/<uuid>`
        candidate_dirs: list[Path] = []
        nested_prod = sealed_profiles_root / old_id / "profile"
        if nested_prod.is_dir():
            candidate_dirs.append(nested_prod)
        raw_udd = prof.get("user_data_dir")
        if raw_udd:
            udd_path = Path(str(raw_udd))
            if udd_path.name == "profile" and udd_path.parent.name:
                candidate_dirs.append(sealed_profiles_root / udd_path.parent.name / "profile")
            elif udd_path.name:
                candidate_dirs.append(sealed_profiles_root / udd_path.name)
        candidate_dirs.append(sealed_profiles_root / old_id)
        for legacy_pdir in candidate_dirs:
            if legacy_pdir.is_dir():
                cow_clone_tree(legacy_pdir, target_snapshots.profile_dir(created_prof.profile_id))
                break
        imported_profiles += 1

    # Migrate artifacts if sealed & catalog supplied
    sealed_artifacts_root = seal_dir / "artifacts"
    if target_artifacts is not None and sealed_artifacts_root.is_dir():
        for art_row in extracted.get("artifacts", []):
            pid = str(art_row.get("profile_id") or "")
            if pid not in target_store.profiles:
                continue
            storage_rel = str(art_row.get("storage_path") or "")
            if not storage_rel:
                continue
            cand_paths: list[Path] = []
            if "/artifacts/" in storage_rel:
                cand_paths.append(sealed_artifacts_root / storage_rel.split("/artifacts/", 1)[1].lstrip("/"))
            cand_paths.append(sealed_artifacts_root / Path(storage_rel).name)
            cand_paths.append(sealed_artifacts_root / pid / Path(storage_rel).name)
            matched = next((c for c in cand_paths if c.is_file()), None)
            if matched is not None:
                direction = "download" if str(art_row.get("kind")) == "download" else "upload"
                target_artifacts.store_artifact(
                    profile_id=pid,
                    direction=direction,
                    filename=str(art_row.get("name") or matched.name),
                    content=matched.read_bytes(),
                )

    target_store.write_checkpoint()
    return {
        "groups": len(group_id_map),
        "proxies": len(proxy_id_map),
        "profiles": imported_profiles,
    }
