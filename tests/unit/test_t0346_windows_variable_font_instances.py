"""t0346 regression tests: Windows font sets must expose the Segoe UI
Variable Text/Display/Small optical named instances that t087 added to the
legacy fontconfig generator.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from cbrowser.next_core import render_profile_fontconfig_xml


class T0347WindowsVariableFontInstancesTest(unittest.TestCase):
    def test_windows_platform_emits_variable_named_instance_rules(self) -> None:
        xml = render_profile_fontconfig_xml(
            Path("/mnt/fonts"),
            include_cjk_fonts=True,
            platform="windows",
        )
        self.assertIn('target="scan"', xml)
        self.assertIn("Segoe UI Variable", xml)
        self.assertIn("SegoeUIVariable", xml)
        for instance in ("Segoe UI Variable Text", "Segoe UI Variable Display", "Segoe UI Variable Small"):
            self.assertIn(instance, xml)

    def test_macos_platform_does_not_expose_segoe_instances(self) -> None:
        xml = render_profile_fontconfig_xml(
            Path("/mnt/fonts"),
            include_cjk_fonts=True,
            platform="macos",
        )
        self.assertNotIn("Segoe UI Variable", xml)

    def test_windows_cjk_filter_is_still_applied(self) -> None:
        xml = render_profile_fontconfig_xml(
            Path("/mnt/fonts"),
            include_cjk_fonts=False,
            platform="windows",
        )
        self.assertIn("<rejectfont>", xml)
        self.assertIn("zh-cn", xml)


if __name__ == "__main__":
    unittest.main()
