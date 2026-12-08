"""t0175 AC-0001 unit tests: macOS CloakBrowser 145 artifact pinning, Mach-O checks, and anti-bypass."""

from __future__ import annotations

import base64
import hashlib
import io
import os
import tarfile
from pathlib import Path
from unittest import mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from cbrowser import engine_artifacts as ea


def _make_macho64_bytes(cputype: int, body: bytes = b"cloakbrowser-macho-stub") -> bytes:
    header = (
        b"\xcf\xfa\xed\xfe"  # MH_MAGIC_64 little-endian
        + int(cputype).to_bytes(4, "little", signed=False)
        + b"\x00" * 24
    )
    return header + body


def _make_elf64_bytes(machine: int = 183) -> bytes:
    return b"\x7fELF\x02\x01\x01" + b"\x00" * 11 + machine.to_bytes(2, "little") + b"\x00" * 44


def _write_fake_macos_bundle(cache_dir: Path, build: str = "145.0.7632.109.2") -> tuple[Path, dict[str, str]]:
    build_dir = cache_dir / f"chromium-{build}"
    macos_dir = build_dir / "Chromium.app" / "Contents" / "MacOS"
    fw_ver = (
        build_dir
        / "Chromium.app"
        / "Contents"
        / "Frameworks"
        / "Chromium Framework.framework"
        / "Versions"
        / "145.0.7632.109"
    )
    res_dir = fw_ver / "Resources"
    helper_dir = fw_ver / "Helpers" / "Chromium Helper.app" / "Contents" / "MacOS"
    macos_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)
    helper_dir.mkdir(parents=True, exist_ok=True)

    # Executable shell script only when testing --version, or synthetic Mach-O bytes for header check
    main_bin = macos_dir / "Chromium"
    main_bytes = _make_macho64_bytes(0x0100000C)
    main_bin.write_bytes(main_bytes)
    main_bin.chmod(0o755)

    plist = build_dir / "Chromium.app" / "Contents" / "Info.plist"
    plist.write_bytes(b"<plist>145.0.7632.109</plist>")

    fw_bin = fw_ver / "Chromium Framework"
    fw_bin.write_bytes(b"framework-bytes")

    icu = res_dir / "icudtl.dat"
    icu.write_bytes(b"icu-bytes")

    v8 = res_dir / "v8_context_snapshot.arm64.bin"
    v8.write_bytes(b"v8-bytes")

    helper = helper_dir / "Chromium Helper"
    helper.write_bytes(_make_macho64_bytes(0x0100000C, b"helper"))
    helper.chmod(0o755)

    rel_paths = [
        "Chromium.app/Contents/MacOS/Chromium",
        "Chromium.app/Contents/Info.plist",
        "Chromium.app/Contents/Frameworks/Chromium Framework.framework/Versions/145.0.7632.109/Chromium Framework",
        "Chromium.app/Contents/Frameworks/Chromium Framework.framework/Versions/145.0.7632.109/Resources/icudtl.dat",
        "Chromium.app/Contents/Frameworks/Chromium Framework.framework/Versions/145.0.7632.109/Resources/v8_context_snapshot.arm64.bin",
        "Chromium.app/Contents/Frameworks/Chromium Framework.framework/Versions/145.0.7632.109/Helpers/Chromium Helper.app/Contents/MacOS/Chromium Helper",
    ]
    hashes = {rel: hashlib.sha256((build_dir / rel).read_bytes()).hexdigest() for rel in rel_paths}
    return build_dir, hashes


def test_macos_approved_artifacts_and_wrapper_pinning() -> None:
    assert ea.current_macos_platform_tag("arm64") == "darwin-arm64"
    assert ea.current_macos_platform_tag("x86_64") == "darwin-x64"
    assert ea.DEFAULT_APPROVED_BUILD_BY_PLATFORM["darwin-arm64"] == "145.0.7632.109.2"
    assert ea.DEFAULT_APPROVED_BUILD_BY_PLATFORM["darwin-x64"] == "145.0.7632.109.2"

    arm = ea.get_approved_artifact("darwin-arm64")
    x64 = ea.get_approved_artifact("darwin-x64")
    assert arm.chromium_version == "145.0.7632.109"
    assert arm.archive_name == "cloakbrowser-darwin-arm64.tar.gz"
    assert arm.archive_sha256 == "505582aa1bd3971c577f70e0cbbe016431702bdb693529abfd943b5bd9120c1c"
    assert arm.binary_relpath == "Chromium.app/Contents/MacOS/Chromium"
    assert arm.binary_format == "macho"
    assert arm.macho_cputype == 0x0100000C
    assert arm.binary_sha256 is not None
    assert len(arm.file_sha256s) == 6
    assert x64.archive_sha256 == "a0a061b1945db55b3bbe95986a82b67803311c0fedabb3946e7ab0172273daac"
    assert x64.binary_format == "macho"
    assert x64.macho_cputype == 0x01000007

    with pytest.raises(ea.EngineArtifactError) as bad_build:
        ea.get_approved_artifact("darwin-arm64", "148.0.0.0")
    assert bad_build.value.code == "unapproved_engine_build"

    wrapper_info = ea.verify_wrapper_package()
    assert wrapper_info["version"] == "0.6.4"


def test_intel_macos_release_pins_extracted_runtime_files() -> None:
    arm = ea.get_approved_artifact("darwin-arm64")
    intel = ea.get_approved_artifact("darwin-x64")

    assert intel.binary_sha256
    assert intel.file_sha256s[intel.binary_relpath] == intel.binary_sha256
    assert set(intel.file_sha256s) == {rel.replace("arm64", "x86_64") for rel in arm.file_sha256s}
    assert intel.integrity_mechanism == ea.INTEGRITY_MECHANISM_PINNED


def test_verify_macos_cache_macho_tamper_markers_and_bypass_guards(tmp_path: Path) -> None:
    cache_dir = tmp_path / "engine-cache"
    build_dir, hashes = _write_fake_macos_bundle(cache_dir)
    main_rel = "Chromium.app/Contents/MacOS/Chromium"

    registry = {
        ("darwin-arm64", "145.0.7632.109.2"): ea.ApprovedEngineArtifact(
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            chromium_version="145.0.7632.109",
            binary_relpath=main_rel,
            binary_format="macho",
            macho_cputype=0x0100000C,
            archive_name="cloakbrowser-darwin-arm64.tar.gz",
            archive_sha256="0" * 64,
            binary_sha256=hashes[main_rel],
            file_sha256s=hashes,
            integrity_mechanism=ea.INTEGRITY_MECHANISM_PINNED,
            trust_source=ea.TRUST_SOURCE_PINNED,
            signing_pubkeys=ea.UPSTREAM_SIGNING_PUBKEYS,
        )
    }

    res = ea.verify_extracted_engine_cache(
        cache_dir,
        platform_tag="darwin-arm64",
        engine_build="145.0.7632.109.2",
        run_version_probe=False,
        registry=registry,
    )
    assert res.to_dict()["approved"] is True
    assert res.verified_files_count == 6
    assert res.binary_path.endswith("Chromium.app/Contents/MacOS/Chromium")

    # Forbidden env bypass variables must fail closed
    for env_key, env_val in (
        ("CLOAKBROWSER_AUTO_UPDATE", "true"),
        ("CLOAKBROWSER_SKIP_CHECKSUM", "1"),
        ("CLOAKBROWSER_DOWNLOAD_URL", "https://evil.invalid"),
        ("CLOAKBROWSER_BINARY_PATH", "/tmp/evil-chrome"),
    ):
        with pytest.raises(ea.EngineArtifactError):
            ea.enforce_pinned_engine_env({env_key: env_val})

    # Empty cache and missing files must fail closed
    empty_cache = tmp_path / "empty-cache"
    empty_cache.mkdir()
    with pytest.raises(ea.EngineArtifactError) as empty_exc:
        ea.verify_extracted_engine_cache(
            empty_cache,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=False,
            registry=registry,
        )
    assert empty_exc.value.code == "missing_engine_binary"

    # Auto-update marker file fails closed
    marker = cache_dir / "latest_version_darwin-arm64"
    marker.write_text("148.0.0.0", encoding="utf-8")
    with pytest.raises(ea.EngineArtifactError) as mk_exc:
        ea.verify_extracted_engine_cache(
            cache_dir,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=False,
            registry=registry,
        )
    assert mk_exc.value.code == "auto_update_marker_present"
    marker.unlink()

    # Unapproved sibling chromium-* dir fails closed
    (cache_dir / "chromium-148.0.0.0").mkdir()
    with pytest.raises(ea.EngineArtifactError) as sib_exc:
        ea.verify_extracted_engine_cache(
            cache_dir,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=False,
            registry=registry,
        )
    assert sib_exc.value.code == "unapproved_engine_build"
    (cache_dir / "chromium-148.0.0.0").rmdir()

    # ELF binary masquerading as macOS Mach-O must fail closed
    main_bin = build_dir / main_rel
    orig_main = main_bin.read_bytes()
    main_bin.write_bytes(_make_elf64_bytes())
    with pytest.raises(ea.EngineArtifactError) as arch_exc:
        ea.verify_extracted_engine_cache(
            cache_dir,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=False,
            registry=registry,
        )
    assert arch_exc.value.code == "macho_architecture_mismatch"

    # Wrong Mach-O arch (x86_64 vs arm64) must fail closed
    main_bin.write_bytes(_make_macho64_bytes(0x01000007))
    with pytest.raises(ea.EngineArtifactError) as cpu_exc:
        ea.verify_extracted_engine_cache(
            cache_dir,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=False,
            registry=registry,
        )
    assert cpu_exc.value.code == "macho_architecture_mismatch"
    main_bin.write_bytes(orig_main)

    # Missing Chromium binary fails closed
    main_bin = build_dir / main_rel
    orig_main = main_bin.read_bytes()
    main_bin.unlink()
    with pytest.raises(ea.EngineArtifactError) as miss_bin_exc:
        ea.verify_extracted_engine_cache(
            cache_dir,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=False,
            registry=registry,
        )
    assert miss_bin_exc.value.code == "missing_engine_binary"
    main_bin.write_bytes(orig_main)
    main_bin.chmod(0o755)

    # run_version_probe=True enforces Chromium version output and detects mismatch
    with mock.patch(
        "cbrowser.engine_artifacts.subprocess.run",
        return_value=mock.MagicMock(stdout="Chromium 145.0.7632.109 CloakBrowser\n"),
    ):
        probed = ea.verify_extracted_engine_cache(
            cache_dir,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=True,
            registry=registry,
        )
        assert probed.verified_files_count == 6
    with mock.patch(
        "cbrowser.engine_artifacts.subprocess.run",
        return_value=mock.MagicMock(stdout="Chromium 120.0.0.1\n"),
    ):
        with pytest.raises(ea.EngineArtifactError) as probe_exc:
            ea.verify_extracted_engine_cache(
                cache_dir,
                platform_tag="darwin-arm64",
                engine_build="145.0.7632.109.2",
                run_version_probe=True,
                registry=registry,
            )
        assert probe_exc.value.code == "version_probe_mismatch"

    # Tampered and missing framework resource fails closed
    icu = build_dir / "Chromium.app/Contents/Frameworks/Chromium Framework.framework/Versions/145.0.7632.109/Resources/icudtl.dat"
    icu.write_bytes(b"tampered")
    with pytest.raises(ea.EngineArtifactError) as file_exc:
        ea.verify_extracted_engine_cache(
            cache_dir,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=False,
            registry=registry,
        )
    assert file_exc.value.code == "corrupted_engine_file"
    icu.unlink()
    with pytest.raises(ea.EngineArtifactError) as miss_file_exc:
        ea.verify_extracted_engine_cache(
            cache_dir,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=False,
            registry=registry,
        )
    assert miss_file_exc.value.code == "corrupted_engine_file"


def test_ed25519_signed_manifest_and_tarball_verification(tmp_path: Path) -> None:
    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes_raw()
    pub_b64 = base64.b64encode(pub_raw).decode("ascii")

    # Build a synthetic .tar.gz archive matching our synthetic macOS bundle
    src_cache = tmp_path / "src_build"
    build_dir, hashes = _write_fake_macos_bundle(src_cache)
    archive_path = tmp_path / "cloakbrowser-darwin-arm64.tar.gz"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for p in sorted((build_dir / "Chromium.app").rglob("*")):
            tf.add(p, arcname=p.relative_to(build_dir).as_posix())
    archive_bytes = buf.getvalue()
    archive_path.write_bytes(archive_bytes)
    archive_sha = hashlib.sha256(archive_bytes).hexdigest()

    manifest = f"version=145.0.7632.109.2\n{archive_sha}  cloakbrowser-darwin-arm64.tar.gz\n".encode("utf-8")
    sig_b64 = base64.b64encode(priv.sign(manifest))

    main_rel = "Chromium.app/Contents/MacOS/Chromium"
    registry = {
        ("darwin-arm64", "145.0.7632.109.2"): ea.ApprovedEngineArtifact(
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            chromium_version="145.0.7632.109",
            binary_relpath=main_rel,
            binary_format="macho",
            macho_cputype=0x0100000C,
            archive_name="cloakbrowser-darwin-arm64.tar.gz",
            archive_sha256=archive_sha,
            binary_sha256=hashes[main_rel],
            file_sha256s=hashes,
            integrity_mechanism=ea.INTEGRITY_MECHANISM_PINNED,
            trust_source=ea.TRUST_SOURCE_PINNED,
            signing_pubkeys=(pub_b64,),
        )
    }

    real_cache = tmp_path / "installed_cache"
    real_cache.mkdir()
    dst_cache = tmp_path / "cache_alias"
    dst_cache.symlink_to(real_cache, target_is_directory=True)
    res = ea.install_verified_engine_archive(
        archive_path=archive_path,
        manifest_bytes=manifest,
        sig_b64=sig_b64,
        cache_dir=dst_cache,
        platform_tag="darwin-arm64",
        engine_build="145.0.7632.109.2",
        pubkeys=(pub_b64,),
        run_version_probe=False,
        registry=registry,
    )
    assert res.to_dict()["approved"] is True
    assert res.archive_sha256 == archive_sha
    assert Path(res.binary_path).is_relative_to(real_cache.resolve())

    # Bad signature must fail closed without touching cache
    bad_cache = tmp_path / "bad_cache"
    with pytest.raises(ea.EngineArtifactError) as sig_exc:
        ea.install_verified_engine_archive(
            archive_path=archive_path,
            manifest_bytes=manifest,
            sig_b64=base64.b64encode(b"\x00" * 64),
            cache_dir=bad_cache,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            pubkeys=(pub_b64,),
            run_version_probe=False,
            registry=registry,
        )
    assert sig_exc.value.code == "signature_verification_failed"
    assert not bad_cache.exists()

    # ensure_verified_engine_cache fetches via mirror, verifies Ed25519 + hashes, and reuses cache once installed
    dl_calls: list[str] = []

    def _mock_fetch(url: str) -> bytes:
        dl_calls.append(url)
        if url.endswith("/SHA256SUMS"):
            return manifest
        if url.endswith("/SHA256SUMS.sig"):
            return sig_b64
        if url.endswith(f"/{registry[('darwin-arm64', '145.0.7632.109.2')].archive_name}"):
            return archive_bytes
        raise RuntimeError(f"unexpected URL {url}")

    auto_cache = tmp_path / "ensure_cache"
    res2 = ea.ensure_verified_engine_cache(
        auto_cache,
        platform_tag="darwin-arm64",
        engine_build="145.0.7632.109.2",
        run_version_probe=False,
        registry=registry,
        download_base_urls=("https://mirror.example.invalid",),
        fetcher=_mock_fetch,
    )
    assert res2.archive_sha256 == archive_sha
    assert len(dl_calls) == 3

    # Second call validates extracted cache directly without re-downloading
    dl_calls.clear()
    res3 = ea.ensure_verified_engine_cache(
        auto_cache,
        platform_tag="darwin-arm64",
        engine_build="145.0.7632.109.2",
        run_version_probe=False,
        registry=registry,
        download_base_urls=("https://mirror.example.invalid",),
        fetcher=_mock_fetch,
    )
    assert res3.binary_sha256 == hashes[main_rel]
    assert dl_calls == []

    # Tampered signature fails closed on first mirror without falling back to second mirror
    fallback_hits: list[str] = []

    def _tamper_fetch(url: str) -> bytes:
        fallback_hits.append(url)
        if "mirror2" in url:
            return _mock_fetch(url)
        if url.endswith("/SHA256SUMS"):
            return manifest
        if url.endswith("/SHA256SUMS.sig"):
            return base64.b64encode(b"\x01" * 64)
        return archive_bytes

    tamper_cache = tmp_path / "tamper_cache"
    with pytest.raises(ea.EngineArtifactError) as t_exc:
        ea.ensure_verified_engine_cache(
            tamper_cache,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            run_version_probe=False,
            registry=registry,
            download_base_urls=("https://mirror1.invalid", "https://mirror2.invalid"),
            fetcher=_tamper_fetch,
        )
    assert t_exc.value.code == "signature_verification_failed"
    assert not any("mirror2" in u for u in fallback_hits)

    # Atomic install preserves existing valid cache if replacement bundle fails extracted verification
    bad_rel_buf = io.BytesIO()
    with tarfile.open(fileobj=bad_rel_buf, mode="w:gz") as tf:
        for p in sorted((build_dir / "Chromium.app").rglob("*")):
            tf.add(p, arcname=p.relative_to(build_dir).as_posix())
    bad_tar = tmp_path / "tampered_extracted.tar.gz"
    # Build an archive containing a wrong binary digest vs registry while manifest/tarball signature matches
    corrupt_src = tmp_path / "corrupt_build"
    c_build_dir, _ = _write_fake_macos_bundle(corrupt_src)
    (c_build_dir / main_rel).write_bytes(_make_macho64_bytes(0x01000007, b"wrong-arch"))
    (c_build_dir / main_rel).chmod(0o755)
    c_buf = io.BytesIO()
    with tarfile.open(fileobj=c_buf, mode="w:gz") as tf:
        for p in sorted((c_build_dir / "Chromium.app").rglob("*")):
            tf.add(p, arcname=p.relative_to(c_build_dir).as_posix())
    c_bytes = c_buf.getvalue()
    bad_tar.write_bytes(c_bytes)
    c_sha = hashlib.sha256(c_bytes).hexdigest()
    c_manifest = f"version=145.0.7632.109.2\n{c_sha}  cloakbrowser-darwin-arm64.tar.gz\n".encode("utf-8")
    c_sig = base64.b64encode(priv.sign(c_manifest))
    bad_reg = {
        ("darwin-arm64", "145.0.7632.109.2"): ea.ApprovedEngineArtifact(
            **{
                **registry[("darwin-arm64", "145.0.7632.109.2")].__dict__,
                "archive_sha256": c_sha,
            }
        )
    }
    with pytest.raises(ea.EngineArtifactError) as atomic_exc:
        ea.install_verified_engine_archive(
            archive_path=bad_tar,
            manifest_bytes=c_manifest,
            sig_b64=c_sig,
            cache_dir=dst_cache,
            platform_tag="darwin-arm64",
            engine_build="145.0.7632.109.2",
            pubkeys=(pub_b64,),
            run_version_probe=False,
            registry=bad_reg,
        )
    assert atomic_exc.value.code == "macho_architecture_mismatch"
    # Existing installed cache in dst_cache MUST still pass verification untouched
    kept = ea.verify_extracted_engine_cache(
        dst_cache,
        platform_tag="darwin-arm64",
        engine_build="145.0.7632.109.2",
        run_version_probe=False,
        registry=registry,
    )
    assert kept.binary_sha256 == hashes[main_rel]

    # Tar traversal and escaping symlink inside archive must fail closed
    trav_tar = tmp_path / "trav.tar.gz"
    with tarfile.open(trav_tar, "w:gz") as tf:
        info = tarfile.TarInfo("../evil")
        payload = b"bad"
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    with pytest.raises(ea.EngineArtifactError) as trav_exc:
        ea._safe_extract_tar_gz(trav_tar, tmp_path / "trav_dst")
    assert trav_exc.value.code == "corrupted_engine_file"

    esc_sym_tar = tmp_path / "esc_sym.tar.gz"
    with tarfile.open(esc_sym_tar, "w:gz") as tf:
        sym = tarfile.TarInfo("Chromium.app/Contents/escape")
        sym.type = tarfile.SYMTYPE
        sym.linkname = "../../../../../etc/passwd"
        tf.addfile(sym)
    with pytest.raises(ea.EngineArtifactError) as esc_exc:
        ea._safe_extract_tar_gz(esc_sym_tar, tmp_path / "esc_dst")
    assert esc_exc.value.code == "corrupted_engine_file"

    # darwin-x64 tarball Ed25519 manifest + Mach-O 0x01000007 verification
    x64_src = tmp_path / "x64_build"
    x64_build_dir, x64_hashes = _write_fake_macos_bundle(x64_src)
    (x64_build_dir / main_rel).write_bytes(_make_macho64_bytes(0x01000007))
    (x64_build_dir / main_rel).chmod(0o755)
    x64_hashes[main_rel] = hashlib.sha256((x64_build_dir / main_rel).read_bytes()).hexdigest()
    x64_buf = io.BytesIO()
    with tarfile.open(fileobj=x64_buf, mode="w:gz") as tf:
        for p in sorted((x64_build_dir / "Chromium.app").rglob("*")):
            tf.add(p, arcname=p.relative_to(x64_build_dir).as_posix())
    x64_tar = tmp_path / "cloakbrowser-darwin-x64.tar.gz"
    x64_bytes = x64_buf.getvalue()
    x64_tar.write_bytes(x64_bytes)
    x64_sha = hashlib.sha256(x64_bytes).hexdigest()
    x64_manifest = f"version=145.0.7632.109.2\n{x64_sha}  cloakbrowser-darwin-x64.tar.gz\n".encode("utf-8")
    x64_sig = base64.b64encode(priv.sign(x64_manifest))
    x64_reg = {
        ("darwin-x64", "145.0.7632.109.2"): ea.ApprovedEngineArtifact(
            platform_tag="darwin-x64",
            engine_build="145.0.7632.109.2",
            chromium_version="145.0.7632.109",
            binary_relpath=main_rel,
            binary_format="macho",
            macho_cputype=0x01000007,
            archive_name="cloakbrowser-darwin-x64.tar.gz",
            archive_sha256=x64_sha,
            binary_sha256=x64_hashes[main_rel],
            file_sha256s=x64_hashes,
            integrity_mechanism=ea.INTEGRITY_MECHANISM_PINNED,
            trust_source=ea.TRUST_SOURCE_PINNED,
            signing_pubkeys=(pub_b64,),
        )
    }
    x64_res = ea.install_verified_engine_archive(
        archive_path=x64_tar,
        manifest_bytes=x64_manifest,
        sig_b64=x64_sig,
        cache_dir=tmp_path / "x64_cache",
        platform_tag="darwin-x64",
        engine_build="145.0.7632.109.2",
        pubkeys=(pub_b64,),
        run_version_probe=False,
        registry=x64_reg,
    )
    assert x64_res.platform_tag == "darwin-x64"
    assert x64_res.binary_sha256 == x64_hashes[main_rel]
