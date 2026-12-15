"""Integration tests for t0352: Chrome 158 snapshot/export -> real loopback ASGI import server."""

from __future__ import annotations

import asyncio
import http.server
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect as ws_connect

from cbrowser.chrome_exporter import ExportOptions, run_export
from cbrowser.next_core import create_asgi_app
from cbrowser.next_core.chrome_import import TypeOutcome
from cbrowser.next_core.chrome_import_bundle import ImportJobStatus
from tests.unit.test_t0352_chrome_host_exporter import (
    _FakeKeychainProvider,
    _create_chrome_profile,
    _snapshot_tree_metadata,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _RecordingInjector:
    def __init__(self) -> None:
        self.items: dict[str, list[dict[str, Any]]] = {}

    async def apply(self, profile_id: str, record_type: str, records):
        out = TypeOutcome()
        for rec in records:
            self.items.setdefault(record_type, []).append(dict(rec))
            out.ok()
        return out


class _LoopbackUvicornPair:
    """Runs one create_asgi_app on separate loopback control & import ports."""

    def __init__(self, app: Any, control_port: int, import_port: int) -> None:
        self._servers = [
            uvicorn.Server(
                uvicorn.Config(app, host="127.0.0.1", port=control_port, log_level="warning")
            ),
            uvicorn.Server(
                uvicorn.Config(app, host="127.0.0.1", port=import_port, log_level="warning")
            ),
        ]
        self._threads: list[threading.Thread] = []

    def __enter__(self) -> "_LoopbackUvicornPair":
        for srv in self._servers:
            t = threading.Thread(target=srv.run, daemon=True)
            t.start()
            self._threads.append(t)
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if all(s.started for s in self._servers):
                return self
            time.sleep(0.05)
        raise RuntimeError("uvicorn test servers did not start in time")

    def __exit__(self, *args: Any) -> None:
        for srv in self._servers:
            srv.should_exit = True
        for t in self._threads:
            t.join(timeout=5.0)


@pytest.mark.asyncio
async def test_exporter_submits_full_chrome158_bundle_to_live_import_port(tmp_path: Path) -> None:
    control_port = _free_port()
    import_port = _free_port()
    cred = "admin_pass_t0352_e2e"
    injector = _RecordingInjector()
    app = create_asgi_app(
        data_root=tmp_path / "cbrowser_data",
        admin_credential=cred,
        allowed_origin=f"http://127.0.0.1:{control_port}",
        container_mode=True,
        import_port=import_port,
        import_injector=injector,
    )
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    (fonts / "Mac.ttf").write_bytes(b"TTF" * 8)
    font = app.hub.vault.import_and_seal_directory(
        asset_kind="font_set", source_dir=fonts, platform="macos"
    )

    secret = b"kc_secret_t0352_canary"
    live_wal: list[sqlite3.Connection] = []
    udd = _create_chrome_profile(tmp_path / "ChromeProfile", secret=secret, with_live_wal=live_wal)
    assert (udd / "Default" / "Cookies-wal").stat().st_size > 0
    # Inject a cookie encrypted with v20 alongside v10 cookies while WAL remains active
    live_wal[0].execute(
        "INSERT INTO cookies VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("v20.example", "appbound", "", b"v20encrypted_payload_not_supported", "/", 0, 1, 1, 1, 2, 443),
    )
    live_wal[0].commit()

    for p in sorted(udd.rglob("*"), reverse=True):
        os.chmod(p, 0o555 if p.is_dir() else 0o444)
    os.chmod(udd, 0o555)
    before_udd = _snapshot_tree_metadata(udd)

    try:
        with _LoopbackUvicornPair(app, control_port, import_port):
            import httpx

            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{control_port}", trust_env=False
            ) as client:
                r_login = await client.post(
                    "/api/v1/auth/login",
                    json={"password": cred},
                    headers={"Origin": f"http://127.0.0.1:{control_port}"},
                )
                assert r_login.status_code == 200
                csrf = r_login.json()["csrf_token"]
                r_tok = await client.post(
                    "/api/v1/import-tokens",
                    json={"scope": "import", "ttl_seconds": 300},
                    headers={"X-CSRF-Token": csrf, "Origin": f"http://127.0.0.1:{control_port}"},
                )
                assert r_tok.status_code == 201, r_tok.text
                raw_token = r_tok.json()["token"]

            tok_file = tmp_path / "cimp_token.txt"
            tok_file.write_text(raw_token, encoding="utf-8")
            os.chmod(tok_file, 0o600)

            ws_parent = tmp_path / "ws_parent"
            res = await asyncio.to_thread(
                run_export,
                ExportOptions(
                    user_data_dir=udd,
                    profile_selector="Work Account",
                    selected_types=(
                        "cookies",
                        "local_storage",
                        "indexed_db",
                        "bookmarks",
                        "history",
                        "passwords",
                        "preferences",
                    ),
                    target="new",
                    name="Imported-Mac-Chrome",
                    platform="macos",
                    font_set_id=font.asset_id,
                    direct_egress_confirmed=True,
                    confirm_keychain=True,
                    confirm_passwords=True,
                    idempotency_key="idemp_t0352_001",
                    import_url=f"http://127.0.0.1:{import_port}/api/v1/import-jobs",
                    control_url=f"http://127.0.0.1:{control_port}",
                    import_token_file=tok_file,
                ),
                keychain_provider=_FakeKeychainProvider(secret),
                workspace_parent=ws_parent,
            )

            assert res["submitted"] is True, res
            assert res["http_status"] == 201
            assert res["export"]["types"]["cookies"] == {
                "imported": 2,
                "skipped": 0,
                "failed": 1,
                "reasons": {"unsupported_type": 1},
            }

            job_id = res["response"]["job_id"]
            final_job = app.hub.import_engine.get_job(job_id)
            assert final_job is not None
            assert final_job.status == ImportJobStatus.COMPLETE, final_job.to_dict()
            assert final_job.idempotency_key == "idemp_t0352_001"
            assert final_job.profile_id is not None

            # Verify exact landed contents (CDP + offline SQLite/JSON)
            assert injector.items["local_storage"] == [
                {"origin": "https://app.example.com", "key": "标签", "value": "中文🚀"},
                {"origin": "https://app.example.com", "key": "theme", "value": "dark"},
            ]
            assert injector.items["indexed_db"] == [
                {
                    "origin": "https://app.example.com",
                    "name": "app_db",
                    "store": "items",
                    "key_path": "id",
                    "records": [{"id": "k1", "tags": ["a"], "n": 42, "ok": True}],
                }
            ]

            dest_default = app.hub.snapshots.profile_dir(final_job.profile_id) / "Default"
            dest_cookies = sqlite3.connect(str(dest_default / "Cookies"))
            try:
                assert dict(dest_cookies.execute("SELECT name, value FROM cookies").fetchall()) == {
                    "sid": "cookie_s3cr3t_val",
                    "wal_ck": "wal_cookie_val",
                }
            finally:
                dest_cookies.close()

            dest_logins = sqlite3.connect(str(dest_default / "Login Data"))
            try:
                rows_pw = dest_logins.execute(
                    "SELECT origin_url, username_value FROM logins"
                ).fetchall()
                assert rows_pw == [("https://app.example.com/login", "alice@example.com")]
            finally:
                dest_logins.close()

            dest_hist = sqlite3.connect(str(dest_default / "History"))
            try:
                assert dest_hist.execute("SELECT url, title, visit_count FROM urls").fetchall() == [
                    ("https://app.example.com/dashboard", "Dashboard", 5)
                ]
            finally:
                dest_hist.close()

            bm_doc = json.loads((dest_default / "Bookmarks").read_text(encoding="utf-8"))
            assert bm_doc["roots"]["bookmark_bar"]["children"][0]["url"] == "https://app.example.com"
            pref_doc = json.loads((dest_default / "Preferences").read_text(encoding="utf-8"))
            assert pref_doc["intl"]["accept_languages"] == "zh-CN,zh,en-US"
            assert "sync" not in pref_doc

            # Secret hygiene on submission result & empty workspace
            res_json = json.dumps(res, ensure_ascii=False)
            for forbidden in ("cookie_s3cr3t_val", "wal_cookie_val", "pw_s3cr3t_!99", secret.decode(), raw_token):
                assert forbidden not in res_json
            assert list(ws_parent.iterdir()) == []

            # Interactive confirmation must propagate include_passwords=true over HTTP (--target existing)
            pw_file = tmp_path / "admin_pw.txt"
            pw_file.write_text(cred, encoding="utf-8")
            os.chmod(pw_file, 0o600)
            injector.items.clear()
            res_inter = await asyncio.to_thread(
                run_export,
                ExportOptions(
                    user_data_dir=udd,
                    profile_selector="Default",
                    selected_types=("cookies", "passwords"),
                    target="existing",
                    profile_id=final_job.profile_id,
                    interactive=True,
                    idempotency_key="idemp_t0352_inter_pw",
                    import_url=f"http://127.0.0.1:{import_port}/api/v1/import-jobs",
                    control_url=f"http://127.0.0.1:{control_port}",
                    password_file=pw_file,
                ),
                keychain_provider=_FakeKeychainProvider(secret),
                prompt_confirm=lambda _q: True,
                workspace_parent=ws_parent,
            )
            assert res_inter["submitted"] is True
            assert res_inter["response"]["status"] == ImportJobStatus.COMPLETE
            assert res_inter["response"]["report"]["types"]["passwords"]["imported"] == 1
            assert len(injector.items["cookies"]) == 2

            # Single-use import token replay with new idempotency key must be rejected (403) + no leak
            replay = await asyncio.to_thread(
                run_export,
                ExportOptions(
                    user_data_dir=udd,
                    profile_selector="Default",
                    selected_types=("bookmarks",),
                    target="new",
                    name="Replay-Attempt",
                    platform="macos",
                    font_set_id=font.asset_id,
                    direct_egress_confirmed=True,
                    idempotency_key="idemp_t0352_002",
                    import_url=f"http://127.0.0.1:{import_port}/api/v1/import-jobs",
                    control_url=f"http://127.0.0.1:{control_port}",
                    import_token_file=tok_file,
                ),
                workspace_parent=ws_parent,
            )
            assert replay["submitted"] is False
            assert replay["http_status"] == 403
            assert raw_token not in json.dumps(replay, ensure_ascii=False)

            # Subprocess CLI verification via cbrowser-agent chrome-import + idempotency replay check
            repo_src = str(Path(__file__).resolve().parents[2] / "src" / "backend")
            proc_env = {k: v for k, v in os.environ.items() if "SECRET" not in k and "COOKIE" not in k}
            proc_env["PYTHONPATH"] = repo_src
            cmd_sub = [
                sys.executable,
                "-m",
                "cbrowser.agent_executor.cli",
                "chrome-import",
                "export",
                "--chrome-user-data-dir",
                str(udd),
                "--profile",
                "Default",
                "--types",
                "local_storage",
                "indexed_db",
                "bookmarks",
                "--target",
                "new",
                "--name",
                "Subproc-Unenc",
                "--platform",
                "macos",
                "--font-set-id",
                font.asset_id,
                "--direct-egress-confirmed",
                "--binding-policy",
                "create",
                "--idempotency-key",
                "idemp_t0352_sub_1",
                "--import-url",
                f"http://127.0.0.1:{import_port}/api/v1/import-jobs",
                "--control-url",
                f"http://127.0.0.1:{control_port}",
                "--password-file",
                str(pw_file),
            ]
            proc = await asyncio.to_thread(
                subprocess.run, cmd_sub, capture_output=True, text=True, env=proc_env, timeout=30
            )
            assert proc.returncode == 0, proc.stdout + proc.stderr
            sub_res = json.loads(proc.stdout)
            assert sub_res["submitted"] is True
            assert sub_res["export"]["keychain_accessed"] is False
            assert cred not in (proc.stdout + proc.stderr)

            proc_dup = await asyncio.to_thread(
                subprocess.run, cmd_sub, capture_output=True, text=True, env=proc_env, timeout=30
            )
            assert proc_dup.returncode == 0
            assert json.loads(proc_dup.stdout)["response"]["job_id"] == sub_res["response"]["job_id"]
            assert before_udd == _snapshot_tree_metadata(udd)
    finally:
        app.hub.store.close()
        for conn in live_wal:
            conn.close()
        os.chmod(udd, 0o755)
        for p in sorted(udd.rglob("*")):
            os.chmod(p, 0o755 if p.is_dir() else 0o644)


def _gracefully_close_chrome(udd: Path, proc: subprocess.Popen[bytes]) -> None:
    """Close headless Chrome via CDP Browser.close so SQLite/LevelDB state flushes cleanly."""
    port_file = udd / "DevToolsActivePort"
    deadline = time.monotonic() + 5.0
    lines: list[str] = []
    while time.monotonic() < deadline:
        if port_file.is_file():
            raw = port_file.read_text(encoding="utf-8", errors="ignore").splitlines()
            if len(raw) >= 2 and raw[0].strip().isdigit() and raw[1].strip():
                lines = raw
                break
        time.sleep(0.1)
    assert len(lines) >= 2, f"DevToolsActivePort not written in {udd}"
    ws_url = f"ws://127.0.0.1:{lines[0].strip()}{lines[1].strip()}"
    try:
        with ws_connect(ws_url, open_timeout=5) as ws:
            ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
            try:
                ws.recv(timeout=5)
            except (TimeoutError, WebSocketException):
                pass
    except (OSError, WebSocketException):
        pass
    proc.wait(timeout=30)


@pytest.mark.skipif(
    not Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome").is_file(),
    reason="Google Chrome.app not installed on host",
)
def test_real_chrome158_isolated_profile_discovery_and_extraction(tmp_path: Path) -> None:
    """Exercise real Chrome 158 binary producing LevelDB LocalStorage, IndexedDB, Cookies, History."""
    chrome_bin = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    udd = tmp_path / "real_chrome_158"
    udd.mkdir(parents=True)

    html = """<!doctype html><html><head><title>Chrome158Page</title></head><body><script>
    document.cookie = 'real_ck=v158_cookie_ok; path=/; max-age=3600';
    localStorage.setItem('theme', 'obsidian');
    localStorage.setItem('zh', '真实测试🚀');
    const r = indexedDB.open('live_db', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('kv', {keyPath: 'id'});
    r.onsuccess = () => {
      const tx = r.result.transaction('kv', 'readwrite');
      tx.objectStore('kv').put({id: 'row1', label: 'Chrome158', nums: [1, 2]});
      tx.oncomplete = () => fetch('/done').catch(() => {});
    };
    </script></body></html>""".encode("utf-8")

    done = threading.Event()

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/done":
                self.send_response(204)
                self.end_headers()
                done.set()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *args: Any) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    proc = subprocess.Popen(
        [
            chrome_bin,
            f"--user-data-dir={udd}",
            "--headless=new",
            "--no-first-run",
            "--no-default-browser-check",
            "--use-mock-keychain",
            "--disable-features=KeychainKeyProviderUserDataDirProtection",
            "--remote-debugging-port=0",
            f"http://127.0.0.1:{port}/index.html",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert done.wait(timeout=15.0)
        time.sleep(0.5)
        _gracefully_close_chrome(udd, proc)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        srv.shutdown()
        srv.server_close()

    from cbrowser.chrome_exporter import build_import_bundle
    from cbrowser.chrome_host_snapshot import SecureSnapshotWorkspace

    ws_dir = tmp_path / "ws_real"
    with SecureSnapshotWorkspace(parent=ws_dir) as ws:
        bpath = ws.root / "real_bundle.ndjson"
        summary = build_import_bundle(
            ExportOptions(
                user_data_dir=udd,
                profile_selector="Default",
                selected_types=("cookies", "local_storage", "indexed_db", "history", "preferences"),
                confirm_keychain=True,
                submit=False,
            ),
            workspace=ws,
            bundle_path=bpath,
            keychain_provider=_FakeKeychainProvider(b"mock_password"),
        )
        # The exporter reports the profile's "Last Version" (rewritten by the
        # real Chrome this test launches), so compare against that file's
        # actual value instead of pinning a Chrome major version.
        expected_version = (udd / "Last Version").read_text(encoding="utf-8").strip()
        assert re.fullmatch(r"\d+\.\d+\.\d+\.\d+", expected_version)
        assert summary.source["chrome_version"] == expected_version
        recs = [json.loads(line) for line in bpath.read_text(encoding="utf-8").splitlines()[1:]]
        cookies = {r["data"]["name"]: r["data"]["value"] for r in recs if r["type"] == "cookies"}
        assert cookies == {"real_ck": "v158_cookie_ok"}
        ls = {r["data"]["key"]: r["data"]["value"] for r in recs if r["type"] == "local_storage"}
        assert ls == {"theme": "obsidian", "zh": "真实测试🚀"}
        idb = [r["data"] for r in recs if r["type"] == "indexed_db"]
        assert idb == [
            {
                "origin": f"http://127.0.0.1:{port}",
                "name": "live_db",
                "store": "kv",
                "key_path": "id",
                "records": [{"id": "row1", "label": "Chrome158", "nums": [1, 2]}],
            }
        ]
        hist_urls = [r["data"]["url"] for r in recs if r["type"] == "history"]
        assert hist_urls == [f"http://127.0.0.1:{port}/index.html"]
