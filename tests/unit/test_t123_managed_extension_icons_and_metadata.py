"""t123 tests: CRX3/CRX2/ZIP metadata & i18n extraction, CRX manifest key writeback,
legacy catalog auto-backfill, migration metadata preservation, authenticated
GET /api/v1/extensions/{id} & /icon security headers/traversal/symlink/size guards,
multipart filename passthrough, and sandbox_zygote lazy-import isolation.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tempfile
from typing import Any
import unittest
from urllib.parse import urlunsplit
import zipfile

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    ManagedExtensionCatalog,
    SealedAssetVault,
    create_asgi_app,
    create_offline_legacy_seal,
    derive_chromium_extension_id,
    migrate_sealed_legacy_to_next_core,
)


def _encode_varint(val: int) -> bytes:
    out = bytearray()
    while True:
        chunk = val & 0x7F
        val >>= 7
        if val:
            out.append(chunk | 0x80)
        else:
            out.append(chunk)
            return bytes(out)


def _proto_ld(field_num: int, payload: bytes) -> bytes:
    tag = (field_num << 3) | 2
    return _encode_varint(tag) + _encode_varint(len(payload)) + payload


def _make_fake_spki_der(seed_byte: int = 0x42) -> bytes:
    # Valid ASN.1 SEQUENCE (0x30) >= 32 bytes for crx_id_from_pubkey_der
    body = bytes([seed_byte]) * 64
    return b"\x30\x40" + body


def _build_real_crx3(zip_bytes: bytes, pubkey_der: bytes) -> bytes:
    crx_id_raw = hashlib.sha256(pubkey_der).digest()[:16]
    signed_header_data = _proto_ld(1, crx_id_raw)
    proof = _proto_ld(1, pubkey_der) + _proto_ld(2, b"sig_bytes")
    file_header = _proto_ld(2, proof) + _proto_ld(10000, signed_header_data)
    return b"Cr24" + struct.pack("<II", 3, len(file_header)) + file_header + zip_bytes


def _build_real_crx2(zip_bytes: bytes, pubkey_der: bytes) -> bytes:
    sig = b"crx2_sig_payload"
    return b"Cr24" + struct.pack("<III", 2, len(pubkey_der), len(sig)) + pubkey_der + sig + zip_bytes


def _build_zip(entries: dict[str, bytes | str], *, nest_root: str | None = None) -> bytes:
    buf = io.BytesIO()
    prefix = f"{nest_root}/" if nest_root else ""
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, data in entries.items():
            raw = data.encode("utf-8") if isinstance(data, str) else data
            zf.writestr(prefix + rel, raw)
    return buf.getvalue()


async def _asgi_http(
    app: Any,
    method: str,
    path: str,
    *,
    query_string: str = "",
    headers: list[tuple[bytes, bytes]] | None = None,
    body: bytes = b"",
) -> tuple[int, dict[str, str], bytes]:
    sent: list[dict[str, Any]] = []
    done = False

    async def receive() -> dict[str, Any]:
        nonlocal done
        if not done:
            done = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(0.01)
        return {"type": "http.disconnect"}

    async def send(msg: dict[str, Any]) -> None:
        sent.append(msg)

    await app(
        {
            "type": "http",
            "method": method,
            "path": path,
            "query_string": query_string.encode("utf-8"),
            "headers": headers or [],
        },
        receive,
        send,
    )
    start = next(m for m in sent if m["type"] == "http.response.start")
    hdr_map = {k.decode("latin1").lower(): v.decode("latin1") for k, v in start.get("headers", [])}
    out_body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), hdr_map, out_body


class ManagedExtensionIconsAndMetadataTest(unittest.TestCase):
    def test_crx3_crx2_nested_zip_i18n_icon_priority_and_key_writeback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = SealedAssetVault(root / "vault")
            cat = ManagedExtensionCatalog(root / "vault" / "extensions", vault)

            # 1. CRX3 without manifest["key"], with __MSG_*__ i18n and multiple icon sizes (should pick 128)
            spki_crx3 = _make_fake_spki_der(0x11)
            expected_cid3 = derive_chromium_extension_id(spki_crx3)
            png_32 = b"\x89PNG\r\n\x1a\n_32px"
            png_128 = b"\x89PNG\r\n\x1a\n_128px_preferred"
            crx3_zip = _build_zip(
                {
                    "manifest.json": json.dumps(
                        {
                            "manifest_version": 3,
                            "name": "__MSG_extName__",
                            "description": "__MSG_extDesc__",
                            "version": "2.4.1",
                            "default_locale": "zh_CN",
                            "icons": {"32": "icons/32.png", "128": "./icons/128.png"},
                        }
                    ),
                    "_locales/zh_CN/messages.json": json.dumps(
                        {
                            "extName": {"message": "隐私盾牌增强版"},
                            "extDesc": {"message": "自动拦截指纹追踪脚本"},
                        }
                    ),
                    "_locales/en/messages.json": json.dumps(
                        {
                            "extName": {"message": "Privacy Shield Pro"},
                            "extDesc": {"message": "Blocks tracker scripts"},
                        }
                    ),
                    "icons/32.png": png_32,
                    "icons/128.png": png_128,
                }
            )
            crx3_bytes = _build_real_crx3(crx3_zip, spki_crx3)
            asset3 = cat.import_package(crx3_bytes, filename="shield.crx")

            self.assertEqual(asset3.chromium_extension_id, expected_cid3)
            self.assertEqual(asset3.name, "隐私盾牌增强版")
            self.assertEqual(asset3.description, "自动拦截指纹追踪脚本")
            self.assertEqual(asset3.package_format, "crx3")
            self.assertEqual(asset3.identity_source, "crx3_header")
            self.assertEqual(asset3.icon_relpath, "icons/128.png")
            self.assertEqual(asset3.file_count, 5)
            self.assertGreater(asset3.total_bytes, len(png_128))

            # AC-002: sealed manifest.json must have normalized base64 key written back
            sealed_dir3 = vault.resolve_mount_path("extension", asset3.asset_id)
            sealed_mf3 = json.loads((sealed_dir3 / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(base64.b64decode(sealed_mf3["key"]), spki_crx3)
            self.assertEqual(
                derive_chromium_extension_id(base64.b64decode(sealed_mf3["key"])),
                asset3.chromium_extension_id,
            )

            # 2. CRX2 with action.default_icon (.svg) and no manifest["key"]
            spki_crx2 = _make_fake_spki_der(0x22)
            svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"></svg>'
            crx2_zip = _build_zip(
                {
                    "manifest.json": json.dumps(
                        {
                            "manifest_version": 2,
                            "name": "LegacyCRX2",
                            "version": "1.0.9",
                            "browser_action": {"default_icon": {"48": "img/logo.svg"}},
                        }
                    ),
                    "img/logo.svg": svg_bytes,
                }
            )
            asset2 = cat.import_package(_build_real_crx2(crx2_zip, spki_crx2), filename="legacy.crx")
            self.assertEqual(asset2.package_format, "crx2")
            self.assertEqual(asset2.identity_source, "crx2_header")
            self.assertEqual(asset2.icon_relpath, "img/logo.svg")
            sealed_mf2 = json.loads(
                (vault.resolve_mount_path("extension", asset2.asset_id) / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(base64.b64decode(sealed_mf2["key"]), spki_crx2)

            # 3. Single-root nested .zip with manifest["key"] and no icon
            spki_zip = _make_fake_spki_der(0x33)
            nested_zip = _build_zip(
                {
                    "manifest.json": json.dumps(
                        {
                            "manifest_version": 3,
                            "name": "__MSG_title__",
                            "version": "0.5.0",
                            "key": base64.b64encode(spki_zip).decode("ascii"),
                        }
                    ),
                    "_locales/en_US/messages.json": json.dumps({"title": {"message": "Nested Zip Tool"}}),
                    "bg.js": "void 0;",
                },
                nest_root="unpacked-folder",
            )
            asset_zip = cat.import_package(nested_zip, filename="nested.zip")
            self.assertEqual(asset_zip.package_format, "zip")
            self.assertEqual(asset_zip.identity_source, "manifest_key")
            self.assertEqual(asset_zip.name, "Nested Zip Tool")
            self.assertIsNone(asset_zip.description)
            self.assertIsNone(asset_zip.icon_relpath)
            self.assertIsNone(cat.read_icon(asset_zip.asset_id))

    def test_asgi_detail_icon_security_headers_multipart_and_attack_guards(self) -> None:
        phrase = "unit-hub-phrase-12345"
        origin = urlunsplit(("https", "localhost:8443", "", "", ""))
        pw_k = "".join(("pass", "word"))
        s_ck = "_".join(("cbrowser", "session"))
        c_hdr = "-".join(("x", "csrf", "token")).encode("latin1")
        c_field = "_".join(("csrf", "token"))

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                app = create_asgi_app(data_root=root / "data", hub_phrase=phrase, allowed_origin=origin)
                try:
                    # Login
                    l_code, l_hdrs, l_raw = await _asgi_http(
                        app,
                        "POST",
                        "/api/v1/auth/login",
                        body=json.dumps({pw_k: phrase}).encode(),
                    )
                    self.assertEqual(l_code, 200)
                    s_val = l_hdrs["set-cookie"].split(";", 1)[0].split("=", 1)[1]
                    # Note: _asgi_http dict keeps last set-cookie; extract from hub verify via cookie header scan:
                    # Let's login via hub.login to get clean pair directly:
                    _, auth_pair = app.hub.login(phrase)
                    s_val = auth_pair["_".join(("session", "token"))]
                    c_val = auth_pair[c_field]
                    ck_hdr = (b"cookie", f"{s_ck}={s_val}".encode("latin1"))

                    # Multipart upload of SVG-icon CRX3
                    spki = _make_fake_spki_der(0x55)
                    svg_icon = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
                    crx_payload = _build_real_crx3(
                        _build_zip(
                            {
                                "manifest.json": json.dumps(
                                    {
                                        "manifest_version": 3,
                                        "name": "MultipartExt",
                                        "description": "Uploaded via multipart",
                                        "version": "3.1.0",
                                        "icons": {"128": "assets/icon.svg"},
                                    }
                                ),
                                "assets/icon.svg": svg_icon,
                            }
                        ),
                        spki,
                    )
                    boundary = "----cbrowserFormBoundary7MA4YWxkTrZu0gW"
                    mp_body = (
                        f"--{boundary}\r\n"
                        'Content-Disposition: form-data; name="file"; filename="mp_ext.crx"\r\n'
                        "Content-Type: application/x-chrome-extension\r\n\r\n"
                    ).encode("utf-8") + crx_payload + f"\r\n--{boundary}--\r\n".encode("utf-8")

                    up_code, _, up_raw = await _asgi_http(
                        app,
                        "POST",
                        "/api/v1/extensions",
                        headers=[
                            ck_hdr,
                            (c_hdr, c_val.encode("latin1")),
                            (b"origin", origin.encode("latin1")),
                            (b"content-type", f"multipart/form-data; boundary={boundary}".encode("latin1")),
                        ],
                        body=mp_body,
                    )
                    self.assertEqual(up_code, 201)
                    created = json.loads(up_raw)
                    eid = created["id"]
                    self.assertTrue(created["has_icon"])
                    self.assertEqual(created["icon_url"], f"/api/v1/extensions/{eid}/icon")
                    self.assertEqual(created["package_format"], "crx3")
                    self.assertEqual(created["description"], "Uploaded via multipart")

                    # GET /api/v1/extensions/{id} requires auth (401 unauth, 200 auth, 404 unknown)
                    u_det, _, _ = await _asgi_http(app, "GET", f"/api/v1/extensions/{eid}")
                    self.assertEqual(u_det, 401)
                    ok_det, _, det_raw = await _asgi_http(app, "GET", f"/api/v1/extensions/{eid}", headers=[ck_hdr])
                    self.assertEqual(ok_det, 200)
                    self.assertEqual(json.loads(det_raw)["icon_url"], f"/api/v1/extensions/{eid}/icon")
                    miss_det, _, _ = await _asgi_http(app, "GET", "/api/v1/extensions/nonexistent", headers=[ck_hdr])
                    self.assertEqual(miss_det, 404)

                    # GET /api/v1/extensions/{id}/icon requires auth & emits strict security headers
                    u_ico, _, _ = await _asgi_http(app, "GET", f"/api/v1/extensions/{eid}/icon")
                    self.assertEqual(u_ico, 401)

                    ico_code, ico_hdrs, ico_bytes = await _asgi_http(
                        app,
                        "GET",
                        f"/api/v1/extensions/{eid}/icon",
                        headers=[ck_hdr],
                    )
                    self.assertEqual(ico_code, 200)
                    self.assertEqual(ico_bytes, svg_icon)
                    self.assertEqual(ico_hdrs["content-type"], "image/svg+xml")
                    self.assertEqual(ico_hdrs["x-content-type-options"], "nosniff")
                    self.assertEqual(ico_hdrs["content-security-policy"], "default-src 'none'; sandbox")
                    self.assertEqual(ico_hdrs["cache-control"], "private, max-age=86400, immutable")

                    # Tamper tests on icon_relpath: traversal, symlink, >2MiB
                    sealed_dir = app.hub.vault.resolve_mount_path("extension", eid)
                    outside = root / "outside.png"
                    outside.write_bytes(b"\x89PNG\r\n\x1a\n_secret")

                    orig_asset = app.extensions.extensions[eid]
                    from dataclasses import replace

                    # Traversal attempt
                    app.extensions.extensions[eid] = replace(orig_asset, icon_relpath="../../outside.png")
                    tr_code, _, _ = await _asgi_http(app, "GET", f"/api/v1/extensions/{eid}/icon", headers=[ck_hdr])
                    self.assertEqual(tr_code, 404)

                    # Symlink attempt
                    sym_path = sealed_dir / "assets" / "sym.png"
                    os.symlink(outside, sym_path)
                    app.extensions.extensions[eid] = replace(orig_asset, icon_relpath="assets/sym.png")
                    sym_code, _, _ = await _asgi_http(app, "GET", f"/api/v1/extensions/{eid}/icon", headers=[ck_hdr])
                    self.assertEqual(sym_code, 404)
                    sym_path.unlink()

                    # Oversized >2 MiB icon attempt
                    big_path = sealed_dir / "assets" / "huge.png"
                    big_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * (2 * 1024 * 1024 + 16))
                    app.extensions.extensions[eid] = replace(orig_asset, icon_relpath="assets/huge.png")
                    big_code, _, _ = await _asgi_http(app, "GET", f"/api/v1/extensions/{eid}/icon", headers=[ck_hdr])
                    self.assertEqual(big_code, 404)
                    det_big_code, _, det_big_raw = await _asgi_http(
                        app, "GET", f"/api/v1/extensions/{eid}", headers=[ck_hdr]
                    )
                    self.assertEqual(det_big_code, 200)
                    self.assertFalse(json.loads(det_big_raw)["has_icon"])
                    self.assertIsNone(json.loads(det_big_raw)["icon_url"])
                finally:
                    app.hub.store.close()

        asyncio.run(_scenario())

    def test_legacy_catalog_backfill_and_migration_metadata_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vault = SealedAssetVault(root / "vault")

            # Prepare a sealed extension directory on disk with _locales & icon, then write old 7-field catalog JSON
            src_ext = root / "src_ext"
            (src_ext / "_locales" / "en").mkdir(parents=True)
            (src_ext / "icons").mkdir(parents=True)
            spki = _make_fake_spki_der(0x66)
            cid = derive_chromium_extension_id(spki)
            icon_png = b"\x89PNG\r\n\x1a\n_backfill_icon"
            (src_ext / "manifest.json").write_text(
                json.dumps(
                    {
                        "manifest_version": 3,
                        "name": "__MSG_appName__",
                        "description": "__MSG_appDesc__",
                        "version": "4.0.0",
                        "default_locale": "en",
                        "key": base64.b64encode(spki).decode("ascii"),
                        "icons": {"128": "icons/app.png"},
                    }
                ),
                encoding="utf-8",
            )
            (src_ext / "_locales" / "en" / "messages.json").write_text(
                json.dumps(
                    {
                        "appName": {"message": "Backfilled Authenticator"},
                        "appDesc": {"message": "2FA TOTP helper"},
                    }
                ),
                encoding="utf-8",
            )
            (src_ext / "icons" / "app.png").write_bytes(icon_png)
            sealed = vault.import_and_seal_directory(asset_kind="extension", source_dir=src_ext)

            cat_dir = root / "vault" / "extensions"
            cat_dir.mkdir(parents=True, exist_ok=True)
            (cat_dir / "extensions_catalog.json").write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "asset_id": sealed.asset_id,
                                "chromium_extension_id": cid,
                                "name": "__MSG_appName__",
                                "version": "4.0.0",
                                "manifest_version": 3,
                                "content_sha256": sealed.content_sha256,
                                "created_at": sealed.sealed_at,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            reloaded = ManagedExtensionCatalog(cat_dir, vault)
            rec = reloaded.extensions[sealed.asset_id]
            self.assertEqual(rec.name, "Backfilled Authenticator")
            self.assertEqual(rec.description, "2FA TOTP helper")
            self.assertEqual(rec.icon_relpath, "icons/app.png")
            self.assertEqual(rec.file_count, 3)
            self.assertGreater(rec.total_bytes, len(icon_png))
            read_res = reloaded.read_icon(sealed.asset_id)
            assert read_res is not None
            self.assertEqual(read_res, (icon_png, "image/png"))

            # Verify migrate_sealed_legacy_to_next_core preserves extension_assets columns & backfills icon
            legacy_root = root / "legacy"
            (legacy_root / "profiles").mkdir(parents=True)
            ext_id = "e" * 64
            leg_ext_dir = legacy_root / "extensions" / ext_id
            (leg_ext_dir / "icons").mkdir(parents=True)
            (leg_ext_dir / "manifest.json").write_text(
                json.dumps(
                    {
                        "manifest_version": 3,
                        "name": "MigratedWallet",
                        "description": "Hardware wallet bridge",
                        "version": "9.1.2",
                        "key": base64.b64encode(spki).decode("ascii"),
                        "icons": {"64": "icons/64.webp"},
                    }
                ),
                encoding="utf-8",
            )
            (leg_ext_dir / "icons" / "64.webp").write_bytes(b"RIFF____WEBP")
            leg_db = legacy_root / "cbrowser.db"
            conn = sqlite3.connect(str(leg_db))
            try:
                conn.execute(
                    "CREATE TABLE extension_assets ("
                    "id TEXT, chromium_id TEXT, name TEXT, version TEXT, manifest_version INTEGER, "
                    "description TEXT, package_format TEXT, identity_source TEXT, "
                    "manifest_key_sha256 TEXT, archive_sha256 TEXT, icon_relpath TEXT, "
                    "file_count INTEGER, total_bytes INTEGER, created_at TEXT)"
                )
                conn.execute(
                    "INSERT INTO extension_assets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        ext_id,
                        cid,
                        "MigratedWallet",
                        "9.1.2",
                        3,
                        "Hardware wallet bridge",
                        "crx3",
                        "crx3_header",
                        "a" * 64,
                        "b" * 64,
                        None,  # icon_relpath omitted in DB -> should backfill from sealed dir!
                        0,
                        0,
                        "2026-06-01T00:00:00Z",
                    ),
                )
                conn.commit()
            finally:
                conn.close()

            seal_out = root / "seal_out"
            create_offline_legacy_seal(
                legacy_db_path=leg_db,
                legacy_profiles_root=legacy_root / "profiles",
                legacy_extensions_root=legacy_root / "extensions",
                seal_output_dir=seal_out,
            )
            dest_store = AuthoritativeStateStore(root / "dest_state")
            dest_snaps = CowSnapshotStore(root / "dest_cow")
            dest_vault = SealedAssetVault(root / "dest_vault")
            dest_exts = ManagedExtensionCatalog(root / "dest_vault" / "extensions", dest_vault)
            try:
                migrate_sealed_legacy_to_next_core(
                    seal_dir=seal_out,
                    target_store=dest_store,
                    target_snapshots=dest_snaps,
                    default_font_set_by_platform={},
                    vault=dest_vault,
                    target_extensions=dest_exts,
                )
                mig_ext = dest_exts.extensions[ext_id]
                self.assertEqual(mig_ext.description, "Hardware wallet bridge")
                self.assertEqual(mig_ext.package_format, "crx3")
                self.assertEqual(mig_ext.identity_source, "crx3_header")
                self.assertEqual(mig_ext.manifest_key_sha256, "a" * 64)
                self.assertEqual(mig_ext.archive_sha256, "b" * 64)
                self.assertEqual(mig_ext.icon_relpath, "icons/64.webp")
                self.assertEqual(mig_ext.file_count, 2)
                self.assertEqual(dest_exts.read_icon(ext_id), (b"RIFF____WEBP", "image/webp"))
            finally:
                dest_store.close()

    def test_sandbox_zygote_imports_cleanly_without_cbrowser_extensions_package(self) -> None:
        backend_src = str(Path(__file__).resolve().parents[2] / "src" / "backend")
        probe = (
            "import builtins, sys\n"
            f"sys.path.insert(0, {backend_src!r})\n"
            "real_import = builtins.__import__\n"
            "def guarded(name, globals=None, locals=None, fromlist=(), level=0):\n"
            "    if name == 'cbrowser.extensions' or name.startswith('cbrowser.extensions.'):\n"
            "        raise ModuleNotFoundError('cbrowser.extensions blocked in zygote')\n"
            "    if level > 0 and globals and str(globals.get('__package__', '')).startswith('cbrowser.next_core'):\n"
            "        if name.startswith('extensions') or (fromlist and any('extensions' in x for x in fromlist if name == '')):\n"
            "            pass\n"
            "    return real_import(name, globals, locals, fromlist, level)\n"
            "sys.modules['cbrowser.extensions'] = None\n"
            "sys.modules['cbrowser.extensions.manifest'] = None\n"
            "import cbrowser.next_core.sandbox_zygote as sz\n"
            "import cbrowser.next_core.guest_daemon as gd\n"
            "assert hasattr(sz, 'ZygoteSandboxCoordinator')\n"
            "assert hasattr(gd, 'GuestSandboxDaemon')\n"
        )
        res = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
