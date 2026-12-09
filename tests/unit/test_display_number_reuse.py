"""Profile display numbers are allocated as the smallest unused positive int.

Deleted profiles free their number for reuse; the persisted
``next_display_number`` high-water counter is kept only for checkpoint
compatibility and must not drive allocation.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cbrowser.next_core import AuthoritativeStateStore


class DisplayNumberReuseTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = AuthoritativeStateStore(self.root / "state")

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_sequential_allocation_without_gaps(self) -> None:
        a = self.store.create_profile(name="a")
        b = self.store.create_profile(name="b")
        c = self.store.create_profile(name="c")
        self.assertEqual(
            [a.display_number, b.display_number, c.display_number],
            [1, 2, 3],
        )

    def test_deleted_number_is_reused_as_smallest_unused(self) -> None:
        a = self.store.create_profile(name="a")
        b = self.store.create_profile(name="b")
        c = self.store.create_profile(name="c")

        self.store.remove_profile_record(b.profile_id)
        d = self.store.create_profile(name="d")
        self.assertEqual(d.display_number, 2)

        self.store.remove_profile_record(a.profile_id)
        e = self.store.create_profile(name="e")
        self.assertEqual(e.display_number, 1)

        # No gap left below the high-water mark: next allocation appends.
        f = self.store.create_profile(name="f")
        self.assertEqual(f.display_number, 4)
        self.assertEqual(c.display_number, 3)

    def test_reuse_survives_checkpoint_reload(self) -> None:
        self.store.create_profile(name="a")
        b = self.store.create_profile(name="b")
        self.store.create_profile(name="c")
        self.store.remove_profile_record(b.profile_id)
        self.store.close()

        reopened = AuthoritativeStateStore(self.root / "state")
        try:
            d = reopened.create_profile(name="d")
            self.assertEqual(d.display_number, 2)
        finally:
            reopened.close()

    def test_explicit_display_number_honored_and_gaps_still_filled(self) -> None:
        self.store.create_profile(name="a")
        explicit = self.store.create_profile(name="x", display_number=50)
        self.assertEqual(explicit.display_number, 50)

        nxt = self.store.create_profile(name="b")
        self.assertEqual(nxt.display_number, 2)


if __name__ == "__main__":
    unittest.main()
