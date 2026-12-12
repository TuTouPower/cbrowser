"""Evidence redaction CLI never persists secret values in JSON logs (t0370 migrated off gateway_probe)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_saved_evidence_redacts_secrets_and_payloads(tmp_path: Path) -> None:
    payload = json.dumps(
        {
            "token": "super-secret-token",
            "nested": {"password": "hunter2", "note": "visible"},
            "auth": "Bearer top.secret.jwt",
        },
        ensure_ascii=False,
    )
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "redact_evidence.py")],
        input=payload,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    out = tmp_path / "redaction.json"
    out.write_text(proc.stdout, encoding="utf-8")
    text = out.read_text(encoding="utf-8")
    assert "super-secret-token" not in text
    assert "hunter2" not in text
    assert "top.secret.jwt" not in text
    assert "<redacted>" in text
    assert "visible" in text
