"""Deterministic fault-injection & 100x benchmark verification suite for next_core.

Covers all 16 boundary loopholes, WAL crash-tail recovery, legacy SQLite lossless
import, and real measured latency benchmarks. Compatible with both unittest and pytest.
"""

from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from cbrowser.next_core import (
    AuthoritativeStateStore,
    ClipboardMode,
    CloneMode,
    CowSnapshotStore,
    DirtyRect,
    InputEventFrame,
    InputKind,
    InsufficientDiskHeadroomError,
    IntentAction,
    IntentEngine,
    IntentState,
    MemberState,
    ProxyFailureKind,
    ProxyObservation,
    SealedAssetVault,
    StreamMode,
    SurfaceSessionController,
    ZygoteSandboxCoordinator,
    check_identity_consistency,
    classify_proxy_failure,
    compute_pane_transform,
    derive_hardware_profile,
    import_legacy_sqlite_db,
)


class CleanSlateCoreTestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = AuthoritativeStateStore(self.root / "state", checkpoint_every=200)
        self.snapshots = CowSnapshotStore(self.root / "cow", min_free_headroom_bytes=1024 * 1024)
        self.vault = SealedAssetVault(self.root / "vault")

        font_src = self.root / "src_fonts"
        font_src.mkdir()
        (font_src / "SegoeUI.ttf").write_bytes(b"FAKE_TTF_DATA" * 256)
        self.win_font = self.vault.import_and_seal_directory(
            asset_kind="font_set",
            source_dir=font_src,
            platform="windows",
        )

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_loophole_01_stateful_vs_template_clone_and_collision_guard(self) -> None:
        p1 = self.store.create_profile(
            name="Shop-US-1",
            fingerprint_platform="windows",
            fingerprint_seed=543210,
            font_set_id=self.win_font.asset_id,
        )
        p1_dir = self.snapshots.profile_dir(p1.profile_id)
        p1_dir.mkdir(parents=True, exist_ok=True)
        (p1_dir / "Cookies").write_bytes(b"encrypted_session_token_abc")

        tmpl = self.store.clone_profile(
            p1.profile_id,
            mode=CloneMode.TEMPLATE_NEW_IDENTITY,
            new_name="Shop-US-Template",
            snapshot_store=self.snapshots,
        )
        self.assertNotEqual(tmpl.fingerprint_seed, p1.fingerprint_seed)
        self.assertFalse((self.snapshots.profile_dir(tmpl.profile_id) / "Cookies").exists())

        migrated = self.store.clone_profile(
            p1.profile_id,
            mode=CloneMode.STATEFUL_MIGRATION,
            new_name="Shop-US-Backup",
            snapshot_store=self.snapshots,
        )
        self.assertEqual(migrated.fingerprint_seed, p1.fingerprint_seed)
        self.assertEqual(
            (self.snapshots.profile_dir(migrated.profile_id) / "Cookies").read_bytes(),
            b"encrypted_session_token_abc",
        )

        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)

        async def _run() -> None:
            await coord.start_profile(p1.profile_id)
            with self.assertRaisesRegex(RuntimeError, "concurrent_identity_collision"):
                await coord.start_profile(migrated.profile_id)
            spec_tmpl = await coord.start_profile(tmpl.profile_id)
            self.assertEqual(spec_tmpl.profile_id, tmpl.profile_id)

        asyncio.run(_run())

    def test_loophole_02_identity_quadruple_consistency_guard(self) -> None:
        prx = self.store.upsert_proxy(scheme="socks5", host="us.proxy.example", port=1080)
        self.store.record_proxy_observation(
            prx.proxy_id,
            ProxyObservation(
                status="ok",
                endpoint_fingerprint=prx.endpoint_fingerprint,
                credential_revision=prx.credential_revision,
                egress_ip="198.51.100.7",
                country_code="US",
                country_name="United States",
                city="Seattle",
                latency_ms=42,
            ),
        )
        prof = self.store.create_profile(
            name="Chimera-Risk",
            proxy_id=prx.proxy_id,
            locale="zh-CN",
            timezone="Asia/Shanghai",
            include_cjk_fonts=True,
            font_set_id=self.win_font.asset_id,
        )
        report = self.store.check_profile_identity_guard(prof.profile_id)
        self.assertFalse(report.consistent)
        codes = {issue.code for issue in report.issues}
        self.assertIn("western_egress_exposes_cjk_fonts", codes)
        self.assertIn("western_egress_with_zh_locale", codes)
        self.assertIn("western_egress_with_chinese_timezone", codes)
        self.assertEqual(report.suggested_locale, "en-US")
        self.assertFalse(report.suggested_include_cjk_fonts)

        tofu = check_identity_consistency(
            egress_country_code="CN",
            timezone="Asia/Shanghai",
            locale="zh-CN",
            include_cjk_fonts=False,
        )
        self.assertFalse(tofu.consistent)
        self.assertEqual(tofu.issues[0].code, "zh_locale_missing_cjk_fonts")

    def test_loophole_03_and_05_seed_locked_hardware_and_viewport_isolation(self) -> None:
        tiers = {derive_hardware_profile(100_000 + i * 7919, "macos") for i in range(30)}
        self.assertGreaterEqual(len(tiers), 4)
        self.assertEqual(
            derive_hardware_profile(246810, "windows"),
            derive_hardware_profile(246810, "windows"),
        )
        tx = compute_pane_transform(remote_width=1920, remote_height=1080, pane_width=743, pane_height=619)
        self.assertEqual((tx.remote_width, tx.remote_height), (1920, 1080))
        self.assertAlmostEqual(tx.scale, 743 / 1920, places=5)
        self.assertGreater(tx.offset_y, 0.0)

    def test_loophole_04_11_12_surface_stream_focus_keyrelease_unicode_and_clipboard(self) -> None:
        ctrl = SurfaceSessionController(
            remote_width=1920,
            remote_height=1080,
            clipboard_mode=ClipboardMode.PASTE_ONLY,
        )
        ctrl.attach_viewer("tab_a")
        ctrl.attach_viewer("tab_b")
        self.assertEqual(ctrl.focused_viewer_id, "tab_a")

        self.assertIsNone(ctrl.compose_next_frame([]))

        pkt = ctrl.compose_next_frame([DirtyRect(10, 20, 40, 20, b"\xff" * (40 * 20 * 4))])
        self.assertIsNotNone(pkt)
        assert pkt is not None
        self.assertEqual(pkt.mode, StreamMode.LOSSLESS_DIRTY_TILES)

        self.assertFalse(ctrl.handle_input(InputEventFrame(viewer_id="tab_b", kind=InputKind.KEY_DOWN, code="KeyX")))

        self.assertTrue(ctrl.handle_input(InputEventFrame(viewer_id="tab_a", kind=InputKind.KEY_DOWN, code="MetaLeft")))
        self.assertTrue(ctrl.handle_input(InputEventFrame(viewer_id="tab_a", kind=InputKind.KEY_DOWN, code="ShiftLeft")))
        released = ctrl.focus_viewer("tab_b")
        self.assertEqual(
            [(e.kind, e.code) for e in released],
            [(InputKind.KEY_UP, "MetaLeft"), (InputKind.KEY_UP, "ShiftLeft")],
        )

        rare_payload = "𠀀𪚥👨‍👩‍👧‍👦繁體與简体混排🚀"
        self.assertTrue(ctrl.handle_input(InputEventFrame(viewer_id="tab_b", kind=InputKind.TEXT_COMMIT, text=rare_payload)))
        self.assertEqual(ctrl.committed_texts[-1], rare_payload)

        self.assertFalse(ctrl.sync_host_clipboard_on_focus("tab_b", "secret_invite_code"))
        self.assertEqual(ctrl.sandbox_clipboard_text, "")
        self.assertTrue(ctrl.explicit_paste_from_host("tab_b", "explicit_otp_8899"))
        self.assertEqual(ctrl.sandbox_clipboard_text, "explicit_otp_8899")
        self.assertIsNone(ctrl.read_sandbox_clipboard_to_host("tab_b"))

    def test_loophole_06_dynamic_proxy_dns_hot_refresh_and_four_way_diagnostics(self) -> None:
        current_ips = [("203.0.113.10",)]

        def resolver(_host: str) -> tuple[str, ...]:
            return current_ips[0]

        prx = self.store.upsert_proxy(scheme="http", host="rotating.resi.example", port=8080)
        prof = self.store.create_profile(name="Resi-1", proxy_id=prx.proxy_id, font_set_id=self.win_font.asset_id)
        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault, dns_resolver=resolver)

        async def _run() -> None:
            spec1 = await coord.start_profile(prof.profile_id)
            self.assertEqual(spec1.egress_rules.allowed_endpoints, (("203.0.113.10", 8080),))
            self.assertEqual(spec1.egress_rules.default_policy, "DROP")

            current_ips[0] = ("203.0.113.99", "203.0.113.100")
            refreshed = coord.refresh_dynamic_proxy_egress(prof.profile_id)
            self.assertEqual(refreshed.revision, 2)
            self.assertEqual(refreshed.allowed_endpoints, (("203.0.113.99", 8080), ("203.0.113.100", 8080)))

        asyncio.run(_run())

        self.assertEqual(classify_proxy_failure("geoip_db_missing").kind, ProxyFailureKind.LOCAL_GEOIP_MISSING)
        self.assertEqual(classify_proxy_failure(None, http_status=407).kind, ProxyFailureKind.PROXY_AUTH_REJECTED)
        self.assertEqual(classify_proxy_failure("proxy_connect_timeout").kind, ProxyFailureKind.PROXY_UNREACHABLE)
        self.assertEqual(classify_proxy_failure("echo_unreachable").kind, ProxyFailureKind.EGRESS_TARGET_BLOCKED)

    def test_loophole_07_wal_crash_tail_recovery_and_zero_lock_upgrade(self) -> None:
        grp = self.store.create_group(name="VIP", color="blue")
        prof = self.store.create_profile(name="Persistent-1", group_id=grp.group_id, font_set_id=self.win_font.asset_id)
        self.store.close()

        with (self.root / "state" / "state_wal.jsonl").open("ab") as fp:
            fp.write(b'{"crc32": 12345, "frame": {"seq": 999, "op": "upsert_group"')

        reopened = AuthoritativeStateStore(self.root / "state")
        try:
            self.assertIn(grp.group_id, reopened.groups)
            self.assertIn(prof.profile_id, reopened.profiles)
            self.assertEqual(reopened.profiles[prof.profile_id].name, "Persistent-1")
        finally:
            reopened.close()

    def test_loophole_08_and_10_atomic_restart_and_intent_coalescing(self) -> None:
        prof = self.store.create_profile(name="Rapid-Click", font_set_id=self.win_font.asset_id)
        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)

        async def _run() -> None:
            gate = asyncio.Event()

            async def _gated_executor(action: IntentAction, target_id: str, params: dict[str, object]) -> None:
                if action == IntentAction.START:
                    await gate.wait()
                await coord.make_intent_executor()(action, target_id, params)

            engine = IntentEngine(_gated_executor, concurrency=4)
            j_start = engine.submit(action=IntentAction.START, target_ids=[prof.profile_id])
            await asyncio.sleep(0.01)
            self.store.update_profile(prof.profile_id, mute_audio=True)
            j_stop = engine.submit(action=IntentAction.STOP, target_ids=[prof.profile_id])
            j_restart = engine.submit(action=IntentAction.APPLY_CONFIG_AND_RESTART, target_ids=[prof.profile_id])
            j_delete = engine.submit(action=IntentAction.DELETE_PROFILE, target_ids=[prof.profile_id])

            gate.set()
            await engine.wait_all()

            self.assertEqual(engine.get_job(j_start.job_id).members[0].state, MemberState.OK)
            self.assertEqual(engine.get_job(j_stop.job_id).members[0].state, MemberState.SUPERSEDED)
            self.assertEqual(engine.get_job(j_restart.job_id).members[0].state, MemberState.SUPERSEDED)
            self.assertEqual(engine.get_job(j_delete.job_id).state, IntentState.DONE)
            self.assertEqual(engine.get_job(j_delete.job_id).members[0].state, MemberState.OK)
            self.assertNotIn(prof.profile_id, self.store.profiles)

        asyncio.run(_run())

    def test_loophole_09_13_14_16_sleep_download_guard_wake_quiescence_and_single_bridge(self) -> None:
        self.store.update_settings(idle_sleep_enabled=True, idle_sleep_minutes=1)
        p1 = self.store.create_profile(name="Downloader", font_set_id=self.win_font.asset_id)
        p2 = self.store.create_profile(name="IdleReader", font_set_id=self.win_font.asset_id)
        coord = ZygoteSandboxCoordinator(
            self.store,
            self.snapshots,
            self.vault,
            quiescence_poll_sec=0.005,
        )

        async def _run() -> None:
            await coord.start_profile(p1.profile_id)
            await coord.start_profile(p2.profile_id)
            self.assertEqual(coord.active_bridge_count(), 1)

            coord.activities[p1.profile_id].active_downloads = 1
            await coord.evaluate_idle_sleep(100.0)
            slept = await coord.evaluate_idle_sleep(170.0)
            self.assertEqual(slept, [p2.profile_id])
            self.assertEqual(self.store.profiles[p1.profile_id].runtime.observed_state, "running")
            self.assertEqual(self.store.profiles[p1.profile_id].runtime.sleep_defer_reason, "active_download")
            self.assertEqual(self.store.profiles[p2.profile_id].runtime.observed_state, "sleeping")

            coord.activities[p1.profile_id].active_downloads = 0
            coord.observe_host_clocks(monotonic_now=200.0, wall_now=1_000_000.0)
            woke = coord.observe_host_clocks(monotonic_now=201.0, wall_now=1_003_600.0, stabilization_sec=30.0)
            self.assertTrue(woke)
            self.assertEqual(await coord.evaluate_idle_sleep(210.0), [])

            coord.activities[p1.profile_id].pending_disk_write_bytes = 512 * 1024

            async def _drain_writes() -> None:
                await asyncio.sleep(0.02)
                coord.activities[p1.profile_id].pending_disk_write_bytes = 0

            drain_task = asyncio.create_task(_drain_writes())
            await coord.stop_profile(p1.profile_id)
            await drain_task
            self.assertEqual(self.store.profiles[p1.profile_id].runtime.observed_state, "stopped")
            self.assertEqual(coord.active_bridge_count(), 0)

        asyncio.run(_run())

    def test_loophole_15_disk_headroom_preflight_and_legacy_sqlite_import(self) -> None:
        huge_store = CowSnapshotStore(self.root / "tight", min_free_headroom_bytes=1 << 60)
        with self.assertRaises(InsufficientDiskHeadroomError) as ctx:
            huge_store.preflight_disk_headroom(1024)
        self.assertGreater(ctx.exception.bytes_shortfall, 0)

        legacy_db = self.root / "legacy_cbrowser.db"
        conn = sqlite3.connect(str(legacy_db))
        try:
            conn.execute("CREATE TABLE profile_groups (id TEXT, name TEXT)")
            conn.execute("INSERT INTO profile_groups VALUES ('g1', 'LegacyGroup')")
            conn.execute("CREATE TABLE settings (key TEXT, value TEXT)")
            conn.execute("INSERT INTO settings VALUES ('ui.theme', 'dark')")
            conn.commit()
        finally:
            conn.close()

        extracted = import_legacy_sqlite_db(legacy_db)
        self.assertEqual(extracted["groups"][0]["name"], "LegacyGroup")
        self.assertEqual(extracted["settings"]["ui.theme"], "dark")

    def test_100x_performance_benchmarks(self) -> None:
        grp = self.store.create_group(name="PerfGroup", color="green")
        prx = self.store.upsert_proxy(scheme="http", host="127.0.0.1", port=7890)
        for i in range(1000):
            self.store.create_profile(
                name=f"Account-{i:04d}",
                group_id=grp.group_id if i % 2 == 0 else None,
                proxy_id=prx.proxy_id if i % 3 == 0 else None,
                fingerprint_platform="macos" if i % 2 == 0 else "windows",
                font_set_id=self.win_font.asset_id,
            )

        t0 = time.perf_counter()
        total, page = self.store.query_profiles(
            search="account-0",
            group_id=grp.group_id,
            platform="macos",
            page=1,
            page_size=50,
        )
        query_ms = (time.perf_counter() - t0) * 1000.0
        self.assertGreater(total, 0)
        self.assertEqual(len(page), 50)
        self.assertLess(query_ms, 10.0)

        sample_id = page[0]["profile_id"]
        sdir = self.snapshots.profile_dir(sample_id)
        sdir.mkdir(parents=True, exist_ok=True)
        for idx in range(10):
            (sdir / f"blob_{idx}.bin").write_bytes(b"X" * (2 * 1024 * 1024))

        rp = self.snapshots.create_restore_point(
            state_checkpoint_bytes=self.store.export_checkpoint_bytes(),
            checkpoint_seq=self.store.seq,
            profile_count=len(self.store.profiles),
        )
        self.assertGreaterEqual(rp.logical_bytes, 20 * 1024 * 1024)
        self.assertLess(rp.elapsed_ms, 200.0)
