"""t0353: import binding changes must reach subscribed SSE clients."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cbrowser.next_core.control_server import SingleCoreControlHub
from cbrowser.next_core.sandbox_zygote import ZygoteSandboxCoordinator
from cbrowser.next_core.state_store import AuthoritativeStateStore, ViewDeltaEvent
from cbrowser.next_core.storage_cow import CowSnapshotStore, SealedAssetVault


class TestImportBindingSse(unittest.TestCase):
    def _make_hub(self, root: Path) -> SingleCoreControlHub:
        store = AuthoritativeStateStore(root / "state")
        snaps = CowSnapshotStore(root / "storage")
        vault = SealedAssetVault(root / "vault")
        coord = ZygoteSandboxCoordinator(store, snaps, vault, container_mode=False)
        secret = "t0353_hub_secret_phrase"
        return SingleCoreControlHub(
            store=store,
            snapshots=snaps,
            vault=vault,
            coordinator=coord,
            admin_password=secret,
        )

    def test_import_binding_delta_reaches_subscribed_client(self) -> None:
        import asyncio

        with tempfile.TemporaryDirectory() as tmp:
            hub = self._make_hub(Path(tmp))
            try:

                async def run() -> str:
                    _replay, queue = hub.subscribe_sse()
                    hub._on_view_delta(
                        ViewDeltaEvent(
                            seq=7,
                            entity_kind="import_binding",
                            entity_id="prf_abc",
                            change_type="binding_upsert",
                            payload=None,
                        )
                    )
                    while True:
                        frame = await asyncio.wait_for(queue.get(), timeout=1.0)
                        if "event: import_bindings_changed" in frame:
                            return frame

                frame = asyncio.run(run())
                self.assertIn("event: import_bindings_changed", frame)
                self.assertIn('"profile_id": "prf_abc"', frame)
                self.assertIn('"change_type": "binding_upsert"', frame)
                self.assertIn(":imp:7", frame)
            finally:
                hub.store.close()

    def test_other_delta_kinds_do_not_emit_import_binding_frames(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hub = self._make_hub(Path(tmp))
            try:
                hub._on_view_delta(
                    ViewDeltaEvent(
                        seq=8,
                        entity_kind="group",
                        entity_id="grp_1",
                        change_type="upsert",
                        payload=None,
                    )
                )
                self.assertFalse(
                    any("import_bindings_changed" in frame for frame in hub.sse_ring)
                )
            finally:
                hub.store.close()


if __name__ == "__main__":
    unittest.main()
