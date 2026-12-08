"""t0348: single-core deployment must expose a configurable host bind
address that defaults to the LAN (0.0.0.0), while the default allowed
origin whitelist stays loopback-only until the operator adds the LAN origin.
"""

from __future__ import annotations

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


class TestT0348LanBindConfig(unittest.TestCase):
    def test_compose_defaults_to_lan_bind_and_documents_override(self) -> None:
        compose = (REPO_ROOT / "compose.core.yaml").read_text(encoding="utf-8")
        self.assertIn("${CBROWSER_BIND_ADDR:-0.0.0.0}", compose)
        self.assertIn(":8080", compose)

    def test_default_allowed_origin_remains_loopback(self) -> None:
        compose = (REPO_ROOT / "compose.core.yaml").read_text(encoding="utf-8")
        self.assertIn(
            'CBROWSER_ALLOWED_ORIGIN: "${CBROWSER_ALLOWED_ORIGIN:-http://127.0.0.1:56661,http://localhost:56661}"',
            compose,
        )


if __name__ == "__main__":
    unittest.main()
