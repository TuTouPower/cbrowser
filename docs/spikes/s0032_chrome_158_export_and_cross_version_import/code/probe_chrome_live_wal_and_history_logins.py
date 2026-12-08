#!/usr/bin/env python3
"""Spike s0032 probe 2: Live-running Chrome 158 WAL snapshot + History/Login Data cross-version schema & transfer."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

CHROME_158 = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
CLOAK_145 = Path(".scratch/s0031/engine-cache/chromium-145.0.7632.109.2/Chromium.app/Contents/MacOS/Chromium").resolve()


def _encrypt_v10(plaintext: str, password: bytes = b"peanuts", *, prefix32: bytes = b"") -> bytes:
    key = hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", 1003, 16)
    iv = b" " * 16
    raw = prefix32 + plaintext.encode("utf-8")
    pad = 16 - (len(raw) % 16)
    padded = raw + bytes([pad]) * pad
    res = subprocess.run(
        ["/usr/bin/openssl", "enc", "-e", "-aes-128-cbc", "-K", key.hex(), "-iv", iv.hex(), "-nopad"],
        input=padded,
        capture_output=True,
        check=True,
    )
    return b"v10" + res.stdout


def _live_sqlite_backup(src_db: Path, dst_db: Path) -> dict[str, Any]:
    """Copy a SQLite DB cleanly while Chrome has it open using staging file+sidecar copy first (never block on Chrome locks)."""
    for ext in ("", "-journal", "-wal", "-shm"):
        p = Path(f"{dst_db}{ext}")
        if p.exists():
            p.unlink()
    copied = []
    shutil.copy2(src_db, dst_db)
    for ext in ("-journal", "-wal", "-shm"):
        side = Path(f"{src_db}{ext}")
        if side.exists():
            shutil.copy2(side, Path(f"{dst_db}{ext}"))
            copied.append(ext)
    conn = sqlite3.connect(str(dst_db))
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    conn.close()
    return {"ok": integrity == "ok", "method": f"stage_copy({','.join(copied) or 'none'})", "integrity": integrity}


def main() -> int:
    work = Path(".scratch/s0032/work_wal").resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)

    udd_live = work / "chrome158_live"
    # Launch Chrome 158 and KEEP IT RUNNING while taking WAL-safe snapshot
    proc = subprocess.Popen(
        [
            str(CHROME_158),
            "--headless=new",
            f"--user-data-dir={udd_live}",
            "--use-mock-keychain",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "data:text/html,<title>LiveChrome158Page</title>LIVE",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 12.0
        hist_db = udd_live / "Default" / "History"
        logins_db = udd_live / "Default" / "Login Data"
        cookies_db = udd_live / "Default" / "Cookies"
        while time.monotonic() < deadline:
            if hist_db.exists() and logins_db.exists() and cookies_db.exists():
                # Give Chrome ~1.5s to flush initial tables
                time.sleep(1.5)
                break
            time.sleep(0.2)

        snap_dir = work / "snap"
        snap_dir.mkdir(parents=True, exist_ok=True)
        hist_snap = _live_sqlite_backup(hist_db, snap_dir / "History")
        login_snap = _live_sqlite_backup(logins_db, snap_dir / "Login Data")
        cookie_snap = _live_sqlite_backup(cookies_db, snap_dir / "Cookies")

        # Inspect meta versions & schema on snapshots while Chrome 158 is STILL OPEN!
        schemas = {}
        for name in ("Cookies", "Login Data", "History"):
            c = sqlite3.connect(str(snap_dir / name))
            meta = dict(c.execute("SELECT key, value FROM meta").fetchall())
            tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()]
            schemas[name] = {"meta": meta, "tables": tables}
            if name == "History":
                schemas[name]["url_rows"] = c.execute("SELECT url, title FROM urls LIMIT 5").fetchall()
            c.close()

        wal_files = sorted([p.name for p in (udd_live / "Default").iterdir() if "-wal" in p.name or "-shm" in p.name or "LOCK" in p.name])
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)

    print(
        json.dumps(
            {
                "live_lock_files_observed": wal_files,
                "snapshot_results": {
                    "History": hist_snap,
                    "Login Data": login_snap,
                    "Cookies": cookie_snap,
                },
                "live_snapshot_schemas": schemas,
                "encrypted_v10_probe": len(_encrypt_v10("pass123")),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
