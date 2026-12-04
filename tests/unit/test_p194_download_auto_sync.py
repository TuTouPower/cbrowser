"""Unit & ASGI integration tests for p194:
Automatic reconciliation of browser downloads from `/exchange/downloads` into
`ProfileArtifactCatalog` and frontend `/api/v1/profiles/{id}/artifacts`,
including `.crdownload`/`.tmp`/CDP-GUID filtering, SHA-256 deduplication,
delete tombstoning (no resurrection), `/exchange/{uploads,downloads}` Docker
volume/bind mounts, and active-download idle-sleep deferral (#09).
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    DockerSandboxBackend,
    ProfileArtifactCatalog,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
    create_asgi_app,
)


class P194DownloadAutoSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_reconciler_filters_partials_deduplicates_mirrors_uploads_and_deletes_cleanly(self) -> None:
        cat = ProfileArtifactCatalog(self.root / "artifacts")
        up_dir, dl_dir = cat.ensure_exchange_dirs("prf_dl1")
        self.assertTrue(up_dir.is_dir())
        self.assertTrue(dl_dir.is_dir())

        # Uploading an artifact also stages a clean filename in /exchange/uploads for GTK file picker
        up_meta = cat.store_artifact(
            profile_id="prf_dl1",
            direction="upload",
            filename="invoice_2026.pdf",
            content=b"%PDF-1.7-UPLOAD",
        )
        self.assertEqual((up_dir / "invoice_2026.pdf").read_bytes(), b"%PDF-1.7-UPLOAD")

        # Simulate in-flight Chromium download (.crdownload, .tmp, symlink, CDP GUID) + 1 completed file
        (dl_dir / "report.csv.crdownload").write_bytes(b"half_written")
        (dl_dir / ".tmp-partial").write_bytes(b"hidden_tmp")
        (dl_dir / "123e4567-e89b-12d3-a456-426614174000").write_bytes(b"cdp_guid_temp")
        outside = self.root / "outside_secret.txt"
        outside.write_bytes(b"DO_NOT_READ")
        (dl_dir / "escape_link.txt").symlink_to(outside)
        (dl_dir / "statement_q4.xlsx").write_bytes(b"XLSX_COMPLETE_BYTES")

        added_1, active_count_1 = cat.reconcile_profile_downloads("prf_dl1")
        # 2 active temp files (.crdownload and .tmp-partial; CDP GUID also treated as in-flight/ignored)
        self.assertGreaterEqual(active_count_1, 2)
        self.assertEqual(len(added_1), 1)
        self.assertEqual(added_1[0].filename, "statement_q4.xlsx")
        self.assertEqual(added_1[0].direction, "download")

        # Second reconcile on unchanged directory is strictly idempotent (0 duplicates)
        added_2, _ = cat.reconcile_profile_downloads("prf_dl1")
        self.assertEqual(added_2, [])

        # Finish the .crdownload via atomic rename -> next reconcile picks up report.csv and active_count drops to 0
        (dl_dir / ".tmp-partial").unlink()
        (dl_dir / "123e4567-e89b-12d3-a456-426614174000").unlink()
        (dl_dir / "report.csv.crdownload").write_bytes(b"id,amount\n1,99.5\n")
        (dl_dir / "report.csv.crdownload").rename(dl_dir / "report.csv")

        added_3, active_count_3 = cat.reconcile_profile_downloads("prf_dl1")
        self.assertEqual(active_count_3, 0)
        self.assertEqual([m.filename for m in added_3], ["report.csv"])

        # Deleting a downloaded artifact removes it from /exchange/downloads so reconcile does not resurrect it
        cat.delete_artifact("prf_dl1", added_3[0].artifact_id)
        self.assertFalse((dl_dir / "report.csv").exists())
        added_4, _ = cat.reconcile_profile_downloads("prf_dl1")
        self.assertEqual(added_4, [])

        # Deleting the upload artifact removes its staged file from /exchange/uploads
        cat.delete_artifact("prf_dl1", up_meta.artifact_id)
        self.assertFalse((up_dir / "invoice_2026.pdf").exists())

    def test_docker_backend_mounts_exchange_uploads_and_downloads_in_both_modes(self) -> None:
        store = AuthoritativeStateStore(self.root / "state")
        snaps = CowSnapshotStore(self.root / "storage", min_free_headroom_bytes=1024)
        vault = SealedAssetVault(self.root / "vault")
        fdir = self.root / "fonts"
        fdir.mkdir()
        (fdir / "Arial.ttf").write_bytes(b"TTF" * 32)
        f_rec = vault.import_and_seal_directory(asset_kind="font_set", source_dir=fdir, platform="windows")
        try:
            prof = store.create_profile(name="ExchangeMountTest", font_set_id=f_rec.asset_id)
            coord = ZygoteSandboxCoordinator(store, snaps, vault)
            spec = asyncio.run(coord.start_profile(prof.profile_id))

            # 1. Host CLI mode mounts host artifacts_root/{pid}/exchange/{uploads,downloads}
            cli_backend = DockerSandboxBackend(
                zygote_image="cbrowser-zygote:clean-slate",
                artifacts_root=self.root / "artifacts",
            )
            run_args = cli_backend.build_docker_run_args(
                prof,
                spec,
                container_name="cb-dl-cli",
                spec_dir=self.root / "spec",
                sock_dir=self.root / "sock",
            )
            joined = " ".join(run_args)
            self.assertIn(f"{prof.profile_id}/exchange/uploads:/exchange/uploads:ro", joined)
            self.assertIn(f"{prof.profile_id}/exchange/downloads:/exchange/downloads:rw", joined)

            # 2. Engine UDS API mode mounts named volume subpaths for /exchange/uploads (ro) and /exchange/downloads (rw)
            uds_backend = DockerSandboxBackend(
                zygote_image="cbrowser-zygote:clean-slate",
                storage_volume="cb-storage",
                vault_volume="cb-vault",
                runtime_volume="cb-runtime",
                artifacts_volume="cb-artifacts",
            )
            payload = uds_backend._build_engine_container_payload(prof, spec)
            mounts_by_target = {m["Target"]: m for m in payload["HostConfig"]["Mounts"]}
            self.assertIn("/exchange/uploads", mounts_by_target)
            self.assertTrue(mounts_by_target["/exchange/uploads"]["ReadOnly"])
            self.assertEqual(
                mounts_by_target["/exchange/uploads"]["VolumeOptions"]["Subpath"],
                f"{prof.profile_id}/exchange/uploads",
            )
            self.assertIn("/exchange/downloads", mounts_by_target)
            self.assertFalse(mounts_by_target["/exchange/downloads"]["ReadOnly"])
            self.assertEqual(
                mounts_by_target["/exchange/downloads"]["VolumeOptions"]["Subpath"],
                f"{prof.profile_id}/exchange/downloads",
            )
        finally:
            store.close()

    def test_asgi_artifacts_endpoint_auto_syncs_browser_downloads_and_updates_sleep_guard(self) -> None:
        app = create_asgi_app(
            data_root=self.root / "asgi_dl",
            admin_credential="admin-secret-999",
            allowed_origin="https://127.0.0.1:56661",
            supervisor_tick_sec=0.05,
        )
        try:
            fdir = self.root / "fonts2"
            fdir.mkdir()
            (fdir / "Segoe.ttf").write_bytes(b"TTF" * 32)
            f_rec = app.hub.vault.import_and_seal_directory(asset_kind="font_set", source_dir=fdir, platform="windows")
            prof = app.hub.store.create_profile(name="AutoSyncBrowser", font_set_id=f_rec.asset_id)

            async def _call_http(method: str, path: str, cookie: str = "", body: bytes = b"") -> tuple[int, Any]:
                resp_status = 500
                resp_chunks: list[bytes] = []
                sent_req = False

                async def receive() -> dict[str, Any]:
                    nonlocal sent_req
                    if not sent_req:
                        sent_req = True
                        return {"type": "http.request", "body": body, "more_body": False}
                    return {"type": "http.disconnect"}

                async def send(msg: dict[str, Any]) -> None:
                    nonlocal resp_status
                    if msg["type"] == "http.response.start":
                        resp_status = int(msg["status"])
                    elif msg["type"] == "http.response.body":
                        resp_chunks.append(msg.get("body", b""))

                headers = [(b"origin", b"https://127.0.0.1:56661")]
                if cookie:
                    headers.append((b"cookie", cookie.encode("latin1")))
                if body:
                    headers.append((b"content-type", b"application/json"))
                await app(
                    {
                        "type": "http",
                        "method": method,
                        "path": path,
                        "query_string": b"",
                        "headers": headers,
                    },
                    receive,
                    send,
                )
                raw = b"".join(resp_chunks)
                try:
                    return resp_status, json.loads(raw.decode("utf-8"))
                except Exception:
                    return resp_status, raw

            async def _flow() -> None:
                await app.hub.coordinator.start_profile(prof.profile_id)
                _, dl_dir = app.artifacts.ensure_exchange_dirs(prof.profile_id)

                code, auth = await app.hub.handle_request(
                    "POST", "/api/v1/auth/login", body={"password": "admin-secret-999"}
                )
                self.assertEqual(code, 200)
                cookie = f"cbrowser_session={auth['session_token']}"

                # Drop a partial .crdownload file -> supervisor reconcile marks active_downloads = 1
                (dl_dir / "archive.zip.crdownload").write_bytes(b"partial...")
                st, items = await _call_http("GET", f"/api/v1/profiles/{prof.profile_id}/artifacts", cookie=cookie)
                self.assertEqual(st, 200)
                self.assertEqual(items, [])
                self.assertEqual(app.hub.coordinator.activities[prof.profile_id].active_downloads, 1)

                # Complete download -> GET /artifacts immediately returns synced download & binary bytes match
                (dl_dir / "archive.zip.crdownload").write_bytes(b"PK_FINAL_ZIP_PAYLOAD")
                (dl_dir / "archive.zip.crdownload").rename(dl_dir / "archive.zip")

                st2, items2 = await _call_http("GET", f"/api/v1/profiles/{prof.profile_id}/artifacts", cookie=cookie)
                self.assertEqual(st2, 200)
                self.assertEqual(len(items2), 1)
                self.assertEqual(items2[0]["name"], "archive.zip")
                self.assertEqual(items2[0]["kind"], "download")
                self.assertEqual(items2[0]["container_path"], "/exchange/downloads/archive.zip")
                self.assertEqual(app.hub.coordinator.activities[prof.profile_id].active_downloads, 0)

                aid = items2[0]["id"]
                st3, dl_bytes = await _call_http(
                    "GET", f"/api/v1/profiles/{prof.profile_id}/artifacts/{aid}/download", cookie=cookie
                )
                self.assertEqual(st3, 200)
                self.assertEqual(dl_bytes, b"PK_FINAL_ZIP_PAYLOAD")

            asyncio.run(_flow())
        finally:
            app.hub.store.close()
