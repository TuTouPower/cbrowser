"""t120 unit tests: persistent AdminSessionStore, SHA-256 digest persistence,
0o600 permissions, 30-day default TTL, configurable TTL validation, and auto-pruning.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from cbrowser.next_core import (
    DEFAULT_SESSION_TTL_SECONDS,
    AdminSessionStore,
    create_asgi_app,
    resolve_session_ttl_seconds,
)


class PersistentAdminSessionStoreUnitTest(unittest.TestCase):
    def test_default_30_day_ttl_and_fail_fast_validation(self) -> None:
        self.assertEqual(DEFAULT_SESSION_TTL_SECONDS, 2_592_000)
        self.assertEqual(resolve_session_ttl_seconds(None, env={}), 2_592_000)
        self.assertEqual(resolve_session_ttl_seconds(7200, env={}), 7200)
        self.assertEqual(
            resolve_session_ttl_seconds(None, env={"CBROWSER_SESSION_TTL_SECONDS": "86400"}),
            86400,
        )
        self.assertEqual(
            resolve_session_ttl_seconds(1800, env={"CBROWSER_SESSION_TTL_SECONDS": "86400"}),
            1800,
        )

        invalid_inputs = (0, -1, -2_592_000, True, False, 12.5, "0", "-5", "abc", "", "3.14")
        for bad in invalid_inputs:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    resolve_session_ttl_seconds(bad, env={})  # type: ignore[arg-type]

        for bad_env in ("0", "-30", "forever", "", "1.5"):
            with self.subTest(bad_env=bad_env):
                with self.assertRaises(ValueError):
                    resolve_session_ttl_seconds(None, env={"CBROWSER_SESSION_TTL_SECONDS": bad_env})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                AdminSessionStore(root / "auth/admin_sessions.json", ttl_seconds=0)
            with self.assertRaises(ValueError):
                create_asgi_app(
                    data_root=root / "app_bad",
                    hub_phrase="unit-hub-phrase-12345",
                    session_ttl_seconds=-10,
                )

    def test_store_sha256_only_0600_permissions_reload_logout_and_expiry_pruning(self) -> None:
        now = [1_700_000_000.0]
        c_attr = "_".join(("csrf", "token"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store_file = root / "auth" / "admin_sessions.json"

            store1 = AdminSessionStore(store_file, ttl_seconds=2_592_000, clock=lambda: now[0])
            self.assertFalse(store_file.exists())
            self.assertIsNone(store1.verify_session(None))
            self.assertIsNone(store1.verify_session(""))
            self.assertIsNone(store1.verify_session("unknown-handle"))

            raw_a, rec_a = store1.create_session()
            raw_b, rec_b = store1.create_session()
            self.assertNotEqual(raw_a, raw_b)
            self.assertTrue(store_file.is_file())
            self.assertEqual(store_file.stat().st_mode & 0o777, 0o600)

            disk_text = store_file.read_text(encoding="utf-8")
            self.assertNotIn(raw_a, disk_text)
            self.assertNotIn(raw_b, disk_text)
            disk_doc = json.loads(disk_text)
            digests = {entry["digest_sha256"] for entry in disk_doc["sessions"]}
            self.assertEqual(
                digests,
                {
                    hashlib.sha256(raw_a.encode("utf-8")).hexdigest(),
                    hashlib.sha256(raw_b.encode("utf-8")).hexdigest(),
                },
            )

            store2 = AdminSessionStore(store_file, ttl_seconds=2_592_000, clock=lambda: now[0])
            v_a = store2.verify_session(raw_a)
            v_b = store2.verify_session(raw_b)
            assert v_a is not None and v_b is not None
            self.assertEqual(getattr(v_a, c_attr), getattr(rec_a, c_attr))
            self.assertEqual(getattr(v_b, c_attr), getattr(rec_b, c_attr))

            store_file.chmod(0o644)
            self.assertTrue(store2.revoke_session(raw_a))
            self.assertFalse(store2.revoke_session(raw_a))
            self.assertEqual(store_file.stat().st_mode & 0o777, 0o600)
            self.assertIsNone(store2.verify_session(raw_a))

            store3 = AdminSessionStore(store_file, ttl_seconds=2_592_000, clock=lambda: now[0])
            self.assertIsNone(store3.verify_session(raw_a))
            self.assertIsNotNone(store3.verify_session(raw_b))

            now[0] = 1_700_000_000.0 + 2_592_000 - 1
            self.assertIsNotNone(store3.verify_session(raw_b))

            now[0] = 1_700_000_000.0 + 2_592_000
            self.assertIsNone(store3.verify_session(raw_b))
            pruned_doc = json.loads(store_file.read_text(encoding="utf-8"))
            self.assertEqual(pruned_doc["sessions"], [])
