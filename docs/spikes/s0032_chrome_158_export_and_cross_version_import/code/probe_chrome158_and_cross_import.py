#!/usr/bin/env python3
"""Spike s0032 probe: Chrome 158 schema/decryption and cross-version migration into CloakBrowser 145 (macOS) & 146 (Linux)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

CHROME_158 = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
CLOAK_145 = Path(".scratch/s0031/engine-cache/chromium-145.0.7632.109.2/Chromium.app/Contents/MacOS/Chromium").resolve()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _TestSiteHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/empty":
            html = b"<!doctype html><html><head><title>Empty</title></head><body>EMPTY</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if self.path == "/seed":
            html = (
                "<!doctype html><html><head><title>CB158 Seed Page</title></head><body>"
                "<script>"
                "localStorage.setItem('ls_k1', 'ls_v158');"
                "localStorage.setItem('ls_json', JSON.stringify({ver: 158, keep: true}));"
                "window.__SEED_DONE = false;"
                "const req = indexedDB.open('cb_idb', 1);"
                "req.onupgradeneeded = (e) => { e.target.result.createObjectStore('items'); };"
                "req.onsuccess = (e) => {"
                "  const db = e.target.result;"
                "  const tx = db.transaction('items', 'readwrite');"
                "  tx.objectStore('items').put({id: 1, tag: 'idb_v158'}, 'k1');"
                "  tx.oncomplete = () => { window.__SEED_DONE = true; };"
                "};"
                "</script>SEEDED</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Set-Cookie", "cb_norm=val158; Path=/; Max-Age=3600")
            self.send_header("Set-Cookie", "cb_httponly=secret158; Path=/; HttpOnly; Max-Age=3600")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        cookie_hdr = self.headers.get("Cookie", "")
        html = (
            "<!doctype html><html><head><title>Inspect Page</title></head><body>"
            "<script>"
            f"window.__HTTP_COOKIE = {json.dumps(cookie_hdr)};"
            "window.__CHECK_DONE = false;"
            "window.__RESULT = null;"
            "async function runCheck() {"
            "  let idbVal = null;"
            "  try {"
            "    idbVal = await new Promise((resolve) => {"
            "      const req = indexedDB.open('cb_idb', 1);"
            "      req.onupgradeneeded = () => resolve({err: 'missing_store'});"
            "      req.onerror = () => resolve({err: 'open_err'});"
            "      req.onsuccess = (e) => {"
            "        const db = e.target.result;"
            "        if (!db.objectStoreNames.contains('items')) { resolve({err: 'no_items_store'}); return; }"
            "        const tx = db.transaction('items', 'readonly');"
            "        const getReq = tx.objectStore('items').get('k1');"
            "        getReq.onsuccess = () => resolve(getReq.result || null);"
            "        getReq.onerror = () => resolve({err: 'get_err'});"
            "      };"
            "    });"
            "  } catch (err) { idbVal = {err: String(err)}; }"
            "  window.__RESULT = {"
            "    httpCookie: window.__HTTP_COOKIE,"
            "    docCookie: document.cookie,"
            "    lsK1: localStorage.getItem('ls_k1'),"
            "    lsJson: localStorage.getItem('ls_json'),"
            "    idbVal: idbVal"
            "  };"
            "  window.__CHECK_DONE = true;"
            "}"
            "runCheck();"
            "</script>INSPECT</body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


async def _cdp_call(ws: Any, req_id: int, method: str, params: dict[str, Any] | None = None) -> Any:
    await ws.send(json.dumps({"id": req_id, "method": method, "params": params or {}}))
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
        msg = json.loads(raw)
        if msg.get("id") == req_id:
            if "error" in msg:
                raise RuntimeError(f"CDP {method} error: {msg['error']}")
            return msg.get("result")


async def _cdp_wait_and_eval(cdp_port: int, expr: str, ready_expr: str | None = None) -> Any:
    import websockets

    deadline = time.monotonic() + 12.0
    ws_url = None
    while time.monotonic() < deadline:
        try:
            raw = urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=1.0).read()
            pages = json.loads(raw.decode("utf-8"))
            page = next((p for p in pages if p.get("type") == "page" and p.get("webSocketDebuggerUrl")), None)
            if page:
                ws_url = page["webSocketDebuggerUrl"]
                break
        except Exception:
            pass
        await asyncio.sleep(0.15)
    if not ws_url:
        raise TimeoutError(f"CDP page not ready on port {cdp_port}")

    async with websockets.connect(ws_url, open_timeout=5.0) as ws:
        req_id = 1
        if ready_expr:
            while time.monotonic() < deadline:
                res = await _cdp_call(
                    ws,
                    req_id,
                    "Runtime.evaluate",
                    {"expression": ready_expr, "returnByValue": True},
                )
                req_id += 1
                if res.get("result", {}).get("value") is True:
                    break
                await asyncio.sleep(0.1)
        res = await _cdp_call(
            ws,
            req_id,
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
        )
        req_id += 1
        try:
            await asyncio.wait_for(ws.send(json.dumps({"id": req_id, "method": "Browser.close", "params": {}})), timeout=2.0)
        except Exception:
            pass
        return res.get("result", {}).get("value")


async def _cdp_inject(cdp_port: int, cookies: list[dict[str, Any]], origin_url: str, ls_items: dict[str, str], idb_record: dict[str, Any]) -> dict[str, Any]:
    import websockets

    deadline = time.monotonic() + 12.0
    ws_url = None
    while time.monotonic() < deadline:
        try:
            raw = urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=1.0).read()
            pages = json.loads(raw.decode("utf-8"))
            page = next((p for p in pages if p.get("type") == "page" and p.get("webSocketDebuggerUrl")), None)
            if page:
                ws_url = page["webSocketDebuggerUrl"]
                break
        except Exception:
            pass
        await asyncio.sleep(0.15)
    if not ws_url:
        raise TimeoutError("CDP ws not ready for inject")

    async with websockets.connect(ws_url, open_timeout=5.0) as ws:
        req_id = 1
        await _cdp_call(ws, req_id, "Network.enable", {})
        req_id += 1
        for ck in cookies:
            r = await _cdp_call(ws, req_id, "Network.setCookie", ck)
            req_id += 1
            if not r.get("success"):
                raise RuntimeError(f"Network.setCookie failed: {r}")

        js = f"""
        (async () => {{
            const items = {json.dumps(ls_items)};
            for (const [k, v] of Object.entries(items)) {{
                localStorage.setItem(k, v);
            }}
            await new Promise((resolve, reject) => {{
                const req = indexedDB.open('cb_idb', 1);
                req.onupgradeneeded = (e) => {{
                    if (!e.target.result.objectStoreNames.contains('items')) {{
                        e.target.result.createObjectStore('items');
                    }}
                }};
                req.onsuccess = (e) => {{
                    const db = e.target.result;
                    const tx = db.transaction('items', 'readwrite');
                    tx.objectStore('items').put({json.dumps(idb_record)}, 'k1');
                    tx.oncomplete = () => resolve(true);
                    tx.onerror = (err) => reject(err);
                }};
                req.onerror = (err) => reject(err);
            }});
            return true;
        }})()
        """
        ok = await _cdp_call(
            ws,
            req_id,
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
        )
        req_id += 1
        try:
            await asyncio.wait_for(ws.send(json.dumps({"id": req_id, "method": "Browser.close", "params": {}})), timeout=2.0)
        except Exception:
            pass
        return {"cookies_injected": len(cookies), "storage_ok": ok.get("result", {}).get("value")}


def _run_local_browser(
    binary: Path,
    udd: Path,
    url: str,
    *,
    extra_args: list[str] | None = None,
    ready_expr: str | None = None,
    eval_expr: str = "window.__RESULT",
    inject_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cdp_port = _free_port()
    cmd = [
        str(binary),
        "--headless=new",
        f"--user-data-dir={udd}",
        f"--remote-debugging-port={cdp_port}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        *(extra_args or []),
        url,
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        if inject_payload is not None:
            val = asyncio.run(
                _cdp_inject(
                    cdp_port,
                    inject_payload["cookies"],
                    inject_payload["origin_url"],
                    inject_payload["ls"],
                    inject_payload["idb"],
                )
            )
            time.sleep(0.5)
        else:
            val = asyncio.run(_cdp_wait_and_eval(cdp_port, eval_expr, ready_expr))
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        return {"ok": True, "value": val}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)


def _run_linux146_in_container(
    udd: Path,
    host_port: int,
    path_and_mode: str,
    *,
    extra_args: list[str] | None = None,
    eval_expr: str = "window.__RESULT",
    ready_expr: str | None = "window.__CHECK_DONE === true",
    inject_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    container_script = r'''
import asyncio, json, os, socket, subprocess, sys, threading, time, urllib.request

host_port = int(sys.argv[1])
mode = sys.argv[2]
path_str = sys.argv[3]
extra = json.loads(sys.argv[4])
ready_expr = json.loads(sys.argv[5])
eval_expr = json.loads(sys.argv[6])
inject_payload = json.loads(sys.argv[7])

# Loopback TCP forwarder so Linux container sees exact http://127.0.0.1:<host_port> origin
def relay(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except Exception:
        pass
    finally:
        src.close()
        dst.close()

srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", host_port))
srv.listen(32)

def accept_loop():
    while True:
        try:
            c, _ = srv.accept()
            up = socket.create_connection(("host.docker.internal", host_port), timeout=5)
            threading.Thread(target=relay, args=(c, up), daemon=True).start()
            threading.Thread(target=relay, args=(up, c), daemon=True).start()
        except Exception:
            break

threading.Thread(target=accept_loop, daemon=True).start()

with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
    s.bind(("127.0.0.1", 0))
    cdp_port = s.getsockname()[1]

cmd = [
    "/mnt_data/engine-cache/chromium-146.0.7680.177.3/chrome",
    "--headless=new",
    "--no-sandbox",
    "--user-data-dir=/work_udd",
    f"--remote-debugging-port={cdp_port}",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-networking",
    *extra,
    f"http://127.0.0.1:{host_port}{path_str}",
]
proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

import websockets

async def cdp_call(ws, rid, method, params=None):
    await ws.send(json.dumps({"id": rid, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=10.0))
        if msg.get("id") == rid:
            if "error" in msg:
                raise RuntimeError(msg["error"])
            return msg.get("result")

async def run():
    deadline = time.monotonic() + 12.0
    ws_url = None
    while time.monotonic() < deadline:
        try:
            pages = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=1.0).read())
            p = next((x for x in pages if x.get("type") == "page" and x.get("webSocketDebuggerUrl")), None)
            if p:
                ws_url = p["webSocketDebuggerUrl"]
                break
        except Exception:
            pass
        await asyncio.sleep(0.15)
    if not ws_url:
        raise TimeoutError("no CDP page")
    async with websockets.connect(ws_url, open_timeout=5.0) as ws:
        rid = 1
        if mode == "inject":
            await cdp_call(ws, rid, "Network.enable", {}); rid += 1
            for ck in inject_payload["cookies"]:
                r = await cdp_call(ws, rid, "Network.setCookie", ck); rid += 1
                if not r.get("success"):
                    raise RuntimeError(f"setCookie failed: {r}")
            js = f"""(async () => {{
                const items = {json.dumps(inject_payload["ls"])};
                for (const [k, v] of Object.entries(items)) localStorage.setItem(k, v);
                await new Promise((resolve, reject) => {{
                    const req = indexedDB.open('cb_idb', 1);
                    req.onupgradeneeded = (e) => {{ if (!e.target.result.objectStoreNames.contains('items')) e.target.result.createObjectStore('items'); }};
                    req.onsuccess = (e) => {{
                        const tx = e.target.result.transaction('items', 'readwrite');
                        tx.objectStore('items').put({json.dumps(inject_payload["idb"])}, 'k1');
                        tx.oncomplete = () => resolve(true);
                        tx.onerror = (err) => reject(err);
                    }};
                    req.onerror = (err) => reject(err);
                }});
                return true;
            }})()"""
            r = await cdp_call(ws, rid, "Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": True})
            rid += 1
            try:
                await asyncio.wait_for(ws.send(json.dumps({"id": rid, "method": "Browser.close", "params": {}})), timeout=2.0)
            except Exception:
                pass
            return {"ok": True, "value": r.get("result", {}).get("value")}
        if ready_expr:
            while time.monotonic() < deadline:
                r = await cdp_call(ws, rid, "Runtime.evaluate", {"expression": ready_expr, "returnByValue": True}); rid += 1
                if r.get("result", {}).get("value") is True:
                    break
                await asyncio.sleep(0.1)
        r = await cdp_call(ws, rid, "Runtime.evaluate", {"expression": eval_expr, "returnByValue": True, "awaitPromise": True})
        rid += 1
        try:
            await asyncio.wait_for(ws.send(json.dumps({"id": rid, "method": "Browser.close", "params": {}})), timeout=2.0)
        except Exception:
            pass
        return {"ok": True, "value": r.get("result", {}).get("value")}

try:
    res = asyncio.run(run())
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        pass
    print(json.dumps(res))
except Exception as exc:
    print(json.dumps({"ok": False, "error": str(exc)}))
finally:
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    srv.close()
'''
    mode = "inject" if inject_payload is not None else "eval"
    res = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--add-host=host.docker.internal:host-gateway",
            "--entrypoint",
            "python3",
            "-v",
            "cbrowser-data:/mnt_data:ro",
            "-v",
            f"{udd}:/work_udd",
            "cbrowser-zygote:2.0.0",
            "-c",
            container_script,
            str(host_port),
            mode,
            path_and_mode,
            json.dumps(extra_args or []),
            json.dumps(ready_expr),
            json.dumps(eval_expr),
            json.dumps(inject_payload),
        ],
        capture_output=True,
        text=True,
        timeout=45,
    )
    if res.returncode != 0:
        return {"ok": False, "rc": res.returncode, "stderr": res.stderr[-400:], "stdout": res.stdout[-400:]}
    lines = [l for l in res.stdout.strip().splitlines() if l.strip()]
    return json.loads(lines[-1]) if lines else {"ok": False, "empty_stdout": True}


def _decrypt_v10(blob: bytes, password: bytes) -> dict[str, Any]:
    if not blob.startswith((b"v10", b"v11")):
        return {"ok": False, "prefix": blob[:4].decode("latin-1", "replace")}
    ct = blob[3:]
    key = hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", 1003, 16)
    iv = b" " * 16
    res = subprocess.run(
        ["/usr/bin/openssl", "enc", "-d", "-aes-128-cbc", "-K", key.hex(), "-iv", iv.hex(), "-nopad"],
        input=ct,
        capture_output=True,
    )
    if res.returncode != 0:
        return {"ok": False, "stderr": res.stderr.decode("utf-8", "replace")}
    raw = res.stdout
    pad = raw[-1]
    if not (1 <= pad <= 16 and raw.endswith(bytes([pad]) * pad)):
        return {"ok": False, "reason": "bad_pkcs7_padding", "last_byte": pad}
    unpadded = raw[:-pad]
    return {
        "ok": True,
        "len": len(unpadded),
        "prefix32_hex": unpadded[:32].hex(),
        "plaintext_after_32": unpadded[32:].decode("utf-8", "replace") if len(unpadded) > 32 else unpadded.decode("utf-8", "replace"),
        "has_32b_domain_digest": len(unpadded) > 32,
    }


def _inspect_profile_schema(udd: Path) -> dict[str, Any]:
    default_dir = udd / "Default"
    ls_path = udd / "Local State"
    out: dict[str, Any] = {
        "local_state_os_crypt": json.loads(ls_path.read_text()).get("os_crypt") if ls_path.exists() else None,
        "sqlite_dbs": {},
        "storage_dirs": {
            "local_storage_files": sorted([p.name for p in (default_dir / "Local Storage" / "leveldb").iterdir()])
            if (default_dir / "Local Storage" / "leveldb").exists()
            else [],
            "indexeddb_entries": sorted([p.name for p in (default_dir / "IndexedDB").iterdir()])
            if (default_dir / "IndexedDB").exists()
            else [],
            "bookmarks_exists": (default_dir / "Bookmarks").exists(),
        },
    }
    for db_name, table in [("Cookies", "cookies"), ("Login Data", "logins"), ("History", "urls")]:
        db_p = default_dir / db_name
        if not db_p.exists():
            out["sqlite_dbs"][db_name] = {"exists": False}
            continue
        conn = sqlite3.connect(f"file:{db_p}?mode=ro", uri=True)
        try:
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
            cnt = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            info: dict[str, Any] = {"meta": meta, "columns": cols, "rows": cnt}
            if db_name == "Cookies" and cnt > 0:
                rows = conn.execute(
                    "SELECT host_key, name, value, hex(substr(encrypted_value,1,3)), length(encrypted_value) FROM cookies"
                ).fetchall()
                info["cookie_samples"] = rows
            out["sqlite_dbs"][db_name] = info
        finally:
            conn.close()
    return out


def _clean_singleton(udd: Path) -> None:
    for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        p = udd / name
        if p.is_symlink() or p.exists():
            p.unlink()


def _init_bookmarks_json(path: Path, title: str, url: str) -> None:
    payload = {
        "checksum": "",
        "roots": {
            "bookmark_bar": {
                "children": [
                    {
                        "date_added": "13380000000000000",
                        "date_last_used": "0",
                        "guid": "00000000-0000-4000-8000-000000000001",
                        "id": "2",
                        "name": title,
                        "type": "url",
                        "url": url,
                    }
                ],
                "date_added": "13380000000000000",
                "date_last_used": "0",
                "date_modified": "13380000000000000",
                "guid": "00000000-0000-4000-8000-000000000002",
                "id": "1",
                "name": "Bookmarks Bar",
                "type": "folder",
            },
            "other": {
                "children": [],
                "date_added": "13380000000000000",
                "date_last_used": "0",
                "date_modified": "0",
                "guid": "00000000-0000-4000-8000-000000000003",
                "id": "3",
                "name": "Other Bookmarks",
                "type": "folder",
            },
            "synced": {
                "children": [],
                "date_added": "13380000000000000",
                "date_last_used": "0",
                "date_modified": "0",
                "guid": "00000000-0000-4000-8000-000000000004",
                "id": "4",
                "name": "Mobile Bookmarks",
                "type": "folder",
            },
        },
        "version": 1,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def main() -> int:
    work = Path(".scratch/s0032/work").resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _TestSiteHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        # 1. Seed source Chrome 158 (isolated --user-data-dir + --use-mock-keychain)
        # Note: With KeychainKeyProviderUserDataDirProtection active on custom --user-data-dir, Chrome 158 switches to v11.
        # Record both default custom-UDD v11 behavior and v10 (--disable-features=KeychainKeyProviderUserDataDirProtection).
        udd_158_v11 = work / "udd_chrome158_v11"
        _run_local_browser(
            CHROME_158,
            udd_158_v11,
            f"http://127.0.0.1:{port}/seed",
            extra_args=["--use-mock-keychain"],
            ready_expr="window.__SEED_DONE === true",
            eval_expr="document.title",
        )
        c158_v11 = sqlite3.connect(f"file:{udd_158_v11 / 'Default' / 'Cookies'}?mode=ro", uri=True)
        v11_sample_pfx = c158_v11.execute("SELECT name, hex(substr(encrypted_value,1,3)), length(encrypted_value) FROM cookies").fetchall()
        c158_v11.close()

        udd_158 = work / "udd_chrome158"
        seed_158 = _run_local_browser(
            CHROME_158,
            udd_158,
            f"http://127.0.0.1:{port}/seed",
            extra_args=["--use-mock-keychain", "--disable-features=KeychainKeyProviderUserDataDirProtection"],
            ready_expr="window.__SEED_DONE === true",
            eval_expr="({title: document.title, ls: localStorage.getItem('ls_k1')})",
        )
        # Add real Bookmark file (Chrome writes Bookmarks JSON when bookmark created)
        _init_bookmarks_json(udd_158 / "Default" / "Bookmarks", "CB158 Bookmark", f"http://127.0.0.1:{port}/seed")

        schema_158 = _inspect_profile_schema(udd_158)
        # Decrypt Chrome 158 cookies using b"mock_password" (Chromium macOS --use-mock-keychain v10 password)
        conn_158 = sqlite3.connect(f"file:{udd_158 / 'Default' / 'Cookies'}?mode=ro", uri=True)
        raw_cookies_158 = conn_158.execute(
            "SELECT host_key, name, encrypted_value, path, expires_utc, is_secure, is_httponly, samesite FROM cookies"
        ).fetchall()
        conn_158.close()
        decrypted_158 = []
        for host_key, name, enc, path_v, exp, sec, ho, ss in raw_cookies_158:
            dec = _decrypt_v10(enc, b"mock_password")
            expected_digest = hashlib.sha256(host_key.encode("utf-8")).hexdigest()
            decrypted_158.append(
                {
                    "host_key": host_key,
                    "name": name,
                    "path": path_v,
                    "is_httponly": bool(ho),
                    "decrypt": dec,
                    "domain_digest_match": dec.get("prefix32_hex") == expected_digest if dec.get("ok") else False,
                }
            )

        # Also verify Chrome 158 + Linux 146 + macOS 145 schemas cleanly
        udd_145_base = work / "udd_145_base"
        _run_local_browser(
            CLOAK_145,
            udd_145_base,
            f"http://127.0.0.1:{port}/seed",
            extra_args=["--use-mock-keychain"],
            ready_expr="window.__SEED_DONE === true",
            eval_expr="document.title",
        )
        schema_145 = _inspect_profile_schema(udd_145_base)

        udd_146_base = work / "udd_146_base"
        udd_146_base.mkdir(parents=True, exist_ok=True)
        _run_linux146_in_container(
            udd_146_base,
            port,
            "/seed",
            ready_expr="window.__SEED_DONE === true",
            eval_expr="document.title",
        )
        schema_146 = _inspect_profile_schema(udd_146_base)

        # 2. Test Path A1: Naive raw copy of Chrome 158 {Cookies, Local Storage, IndexedDB, Bookmarks, History} into 145 & 146
        def prep_naive(target_udd: Path) -> None:
            if target_udd.exists():
                shutil.rmtree(target_udd)
            (target_udd / "Default").mkdir(parents=True, exist_ok=True)
            for item in ("Cookies", "Bookmarks", "History"):
                src = udd_158 / "Default" / item
                if src.exists():
                    shutil.copy2(src, target_udd / "Default" / item)
            for d in ("Local Storage", "IndexedDB"):
                src_d = udd_158 / "Default" / d
                if src_d.exists():
                    shutil.copytree(src_d, target_udd / "Default" / d)

        udd_145_naive = work / "udd_145_naive"
        prep_naive(udd_145_naive)
        res_145_naive = _run_local_browser(
            CLOAK_145,
            udd_145_naive,
            f"http://127.0.0.1:{port}/inspect",
            extra_args=["--use-mock-keychain"],
            ready_expr="window.__CHECK_DONE === true",
        )
        res_145_naive["bookmarks_after"] = (udd_145_naive / "Default" / "Bookmarks").exists()

        udd_146_naive = work / "udd_146_naive"
        prep_naive(udd_146_naive)
        res_146_naive = _run_linux146_in_container(
            udd_146_naive,
            port,
            "/inspect",
            ready_expr="window.__CHECK_DONE === true",
        )
        res_146_naive["bookmarks_after"] = (udd_146_naive / "Default" / "Bookmarks").exists()

        # 3. Test Path A2: Schema-aware offline migration (plaintext value + target DB initialized at 24 + LevelDB + IndexedDB + Bookmarks, NO mock keychain flag on target!)
        def prep_offline_converted(target_udd: Path, init_cookies_db: Path) -> None:
            if target_udd.exists():
                shutil.rmtree(target_udd)
            (target_udd / "Default").mkdir(parents=True, exist_ok=True)
            # Copy initialized empty-table target Cookies DB schema (version 24), clear rows, insert decrypted plaintext value with empty encrypted_value
            shutil.copy2(init_cookies_db, target_udd / "Default" / "Cookies")
            c_dst = sqlite3.connect(str(target_udd / "Default" / "Cookies"))
            c_dst.execute("DELETE FROM cookies")
            now_us = int((time.time() + 11644473600) * 1_000_000)
            exp_us = now_us + 3600 * 1_000_000
            for item in decrypted_158:
                val = item["decrypt"]["plaintext_after_32"]
                c_dst.execute(
                    """
                    INSERT INTO cookies(
                        creation_utc, host_key, top_frame_site_key, name, value, encrypted_value,
                        path, expires_utc, is_secure, is_httponly, last_access_utc, has_expires,
                        is_persistent, priority, samesite, source_scheme, source_port,
                        last_update_utc, source_type, has_cross_site_ancestor
                    ) VALUES (?, ?, '', ?, ?, X'', ?, ?, 0, ?, ?, 1, 1, 1, -1, 1, ?, ?, 0, 0)
                    """,
                    (
                        now_us,
                        item["host_key"],
                        item["name"],
                        val,
                        item["path"],
                        exp_us,
                        1 if item["is_httponly"] else 0,
                        now_us,
                        port,
                        now_us,
                    ),
                )
            c_dst.commit()
            c_dst.close()
            shutil.copy2(udd_158 / "Default" / "Bookmarks", target_udd / "Default" / "Bookmarks")
            if (udd_158 / "Default" / "History").exists():
                shutil.copy2(udd_158 / "Default" / "History", target_udd / "Default" / "History")
            for d in ("Local Storage", "IndexedDB"):
                src_d = udd_158 / "Default" / d
                if src_d.exists():
                    shutil.copytree(src_d, target_udd / "Default" / d)

        udd_145_off = work / "udd_145_offline_plain"
        prep_offline_converted(udd_145_off, udd_145_base / "Default" / "Cookies")
        res_145_off = _run_local_browser(
            CLOAK_145,
            udd_145_off,
            f"http://127.0.0.1:{port}/inspect",
            extra_args=[],
            ready_expr="window.__CHECK_DONE === true",
        )
        res_145_off["bookmarks_after"] = (udd_145_off / "Default" / "Bookmarks").exists()
        if (udd_145_off / "Default" / "History").exists():
            ch = sqlite3.connect(str(udd_145_off / "Default" / "History"))
            res_145_off["history_urls_after"] = ch.execute("SELECT count(*) FROM urls WHERE url LIKE '%/seed'").fetchone()[0]
            ch.close()

        udd_146_off = work / "udd_146_offline_plain"
        prep_offline_converted(udd_146_off, udd_146_base / "Default" / "Cookies")
        res_146_off = _run_linux146_in_container(
            udd_146_off,
            port,
            "/inspect",
            ready_expr="window.__CHECK_DONE === true",
        )
        res_146_off["bookmarks_after"] = (udd_146_off / "Default" / "Bookmarks").exists()
        if (udd_146_off / "Default" / "History").exists():
            ch = sqlite3.connect(str(udd_146_off / "Default" / "History"))
            res_146_off["history_urls_after"] = ch.execute("SELECT count(*) FROM urls WHERE url LIKE '%/seed'").fetchone()[0]
            ch.close()

        # 4. Test Path B: CDP injection + offline Bookmarks -> Restart -> Inspect (NO mock keychain)
        inject_payload = {
            "origin_url": f"http://127.0.0.1:{port}/",
            "cookies": [
                {
                    "name": item["name"],
                    "value": item["decrypt"]["plaintext_after_32"],
                    "url": f"http://127.0.0.1:{port}/",
                    "path": item["path"],
                    "httpOnly": item["is_httponly"],
                    "secure": False,
                    "expires": int(time.time()) + 3600,
                }
                for item in decrypted_158
            ],
            "ls": {"ls_k1": "ls_v158", "ls_json": json.dumps({"ver": 158, "keep": True})},
            "idb": {"id": 1, "tag": "idb_v158"},
        }

        udd_145_cdp = work / "udd_145_cdp"
        cdp_init_145 = _run_local_browser(CLOAK_145, udd_145_cdp, f"http://127.0.0.1:{port}/empty", inject_payload=inject_payload)
        shutil.copy2(udd_158 / "Default" / "Bookmarks", udd_145_cdp / "Default" / "Bookmarks")
        _clean_singleton(udd_145_cdp)
        res_145_cdp = _run_local_browser(
            CLOAK_145,
            udd_145_cdp,
            f"http://127.0.0.1:{port}/inspect",
            ready_expr="window.__CHECK_DONE === true",
        )
        res_145_cdp["inject_step"] = cdp_init_145
        res_145_cdp["bookmarks_after"] = (udd_145_cdp / "Default" / "Bookmarks").exists()

        udd_146_cdp = work / "udd_146_cdp"
        udd_146_cdp.mkdir(parents=True, exist_ok=True)
        cdp_init_146 = _run_linux146_in_container(udd_146_cdp, port, "/empty", inject_payload=inject_payload)
        shutil.copy2(udd_158 / "Default" / "Bookmarks", udd_146_cdp / "Default" / "Bookmarks")
        _clean_singleton(udd_146_cdp)
        res_146_cdp = _run_linux146_in_container(
            udd_146_cdp,
            port,
            "/inspect",
            ready_expr="window.__CHECK_DONE === true",
        )
        res_146_cdp["inject_step"] = cdp_init_146
        res_146_cdp["bookmarks_after"] = (udd_146_cdp / "Default" / "Bookmarks").exists()

        # Also check Chrome Safe Storage Keychain entry existence (metadata only, no -w prompt)
        kc_chrome = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", "Chrome Safe Storage"],
            capture_output=True,
            text=True,
        )

        out = {
            "seed_158": seed_158,
            "chrome_158_custom_udd_v11_prefix": v11_sample_pfx,
            "decrypted_158": decrypted_158,
            "schemas": {
                "chrome_158": schema_158,
                "macos_cloak_145": schema_145,
                "linux_cloak_146": schema_146,
            },
            "naive_copy": {
                "macos_145": res_145_naive,
                "linux_146": res_146_naive,
            },
            "offline_schema_converted": {
                "macos_145": res_145_off,
                "linux_146": res_146_off,
            },
            "cdp_injected_plus_restart": {
                "macos_145": res_145_cdp,
                "linux_146": res_146_cdp,
            },
            "keychain_chrome_safe_storage_exists": kc_chrome.returncode == 0,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    finally:
        srv.shutdown()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
