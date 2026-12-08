"""t0346 regression tests: single-core launch argv must keep the three
explicit product flags that t086 / t114 / t113 added to the legacy Runner.

- ``--fingerprint-noise=false`` (t0086 AC-0001/0002)
- ``--close-window-with-last-tab=never`` (t0114 AC-0001/0002)
- ``--renderer-process-limit=<N>`` (t0113 AC-008)
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
    build_cloakbrowser_launch_argv,
)


class T0346LaunchFlagRegressionTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = AuthoritativeStateStore(self.root / "state")
        self.snapshots = CowSnapshotStore(self.root / "storage", min_free_headroom_bytes=1024)
        self.vault = SealedAssetVault(self.root / "vault")
        font_dir = self.root / "fonts"
        font_dir.mkdir()
        (font_dir / "SegoeUI.ttf").write_bytes(b"TTF" * 64)
        self.font_rec = self.vault.import_and_seal_directory(
            asset_kind="font_set",
            source_dir=font_dir,
            platform="windows",
        )
        self.prof = self.store.create_profile(
            name="t0346",
            fingerprint_platform="windows",
            font_set_id=self.font_rec.asset_id,
        )

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _argv(self) -> list[str]:
        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)
        spec = asyncio.run(coord.start_profile(self.prof.profile_id))
        return build_cloakbrowser_launch_argv(
            self.store.profiles[self.prof.profile_id],
            spec,
            chrome_binary=Path("/opt/chrome"),
        )

    def test_engine_fingerprint_noise_is_disabled(self) -> None:
        argv = self._argv()
        self.assertIn("--fingerprint-noise=false", argv)

    def test_last_tab_close_keeps_browser_window(self) -> None:
        argv = self._argv()
        self.assertIn("--close-window-with-last-tab=never", argv)

    def test_renderer_process_limit_defaults_to_two(self) -> None:
        argv = self._argv()
        limits = [a for a in argv if a.startswith("--renderer-process-limit=")]
        self.assertEqual(limits, ["--renderer-process-limit=2"])

    def test_renderer_process_limit_honors_env_override(self) -> None:
        with mock.patch.dict(os.environ, {"CBROWSER_RENDERER_PROCESS_LIMIT": "5"}):
            argv = self._argv()
        limits = [a for a in argv if a.startswith("--renderer-process-limit=")]
        self.assertEqual(limits, ["--renderer-process-limit=5"])

    def test_renderer_process_limit_zero_disables_the_flag(self) -> None:
        with mock.patch.dict(os.environ, {"CBROWSER_RENDERER_PROCESS_LIMIT": "0"}):
            argv = self._argv()
        self.assertFalse(any(a.startswith("--renderer-process-limit=") for a in argv))


if __name__ == "__main__":
    unittest.main()
