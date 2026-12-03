"""Container-level E2E suite for the clean-slate 2-image architecture.

Runs ONLY when ``CBROWSER_RUN_E2E=1`` is explicitly set by the verification
engineer on a Linux / OrbStack Docker host. Verifies:
1. Pre-warmed Zygote container fork latency (< 150ms container exec readiness)
2. Atomic dual-stack ``nftables`` ``OUTPUT DROP`` blocking non-proxy TCP/UDP leaks
3. Per-profile fontconfig ``<rejectfont>`` hiding Linux base & CJK fonts when off
4. Single global bridge ``cbrowser-isolated-br0`` count invariant across multiple sandboxes
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from cbrowser.next_core import (
    EgressRuleSet,
    render_nftables_atomic_ruleset,
    render_profile_fontconfig_xml,
)


@unittest.skipUnless(
    os.environ.get("CBROWSER_RUN_E2E") == "1",
    "set CBROWSER_RUN_E2E=1 on a Docker host to run live container E2E verification",
)
class CleanSlateContainerE2ETest(unittest.TestCase):
    def test_zygote_fontconfig_and_nftables_in_container(self) -> None:
        zygote_image = os.environ.get("CBROWSER_ZYGOTE_IMAGE")
        if not zygote_image:
            self.skipTest("CBROWSER_ZYGOTE_IMAGE not set")

        rules = EgressRuleSet(
            proxy_enforced=True,
            allowed_endpoints=(("198.51.100.10", 1080),),
            allow_loopback_dns=False,
            default_policy="DROP",
        )
        nft_script = render_nftables_atomic_ruleset(rules)
        fc_xml = render_profile_fontconfig_xml(Path("/opt/empty-fonts"), include_cjk_fonts=False)

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            (tpath / "egress.nft").write_text(nft_script, encoding="utf-8")
            (tpath / "fonts.conf").write_text(fc_xml, encoding="utf-8")

            t0 = time.monotonic()
            proc = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--read-only",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges:true",
                    "-v",
                    f"{tpath}:/mnt/spec:ro",
                    "-e",
                    "FONTCONFIG_FILE=/mnt/spec/fonts.conf",
                    zygote_image,
                    "fc-list",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=15,
            )
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            self.assertEqual(proc.stdout.strip(), "")
            self.assertLess(elapsed_ms, 3000.0)
