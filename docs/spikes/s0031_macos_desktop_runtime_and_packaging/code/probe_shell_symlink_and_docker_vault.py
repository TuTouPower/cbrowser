#!/usr/bin/env python3
"""Spike s0031 probe 2: Swift WKWebView .app bundle, symlink install/upgrade, window capture, proxy CONNECT, os_crypt."""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from probe_macos_engine import (
    _cdp_eval,
    _free_port,
    _make_auth_proxy_server,
    _make_bridge_proxy_server,
)

SWIFT_SHELL_SOURCE = r'''
import AppKit
import Foundation
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private let appVersion: String
    private let targetURL: URL
    private let outJSON: URL
    private var finished = false

    init(version: String, targetURL: URL, outJSON: URL) {
        self.appVersion = version
        self.targetURL = targetURL
        self.outJSON = outJSON
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let cfg = WKWebViewConfiguration()
        webView = WKWebView(frame: NSRect(x: 0, y: 0, width: 640, height: 420), configuration: cfg)
        webView.navigationDelegate = self
        window = NSWindow(
            contentRect: NSRect(x: 100, y: 100, width: 640, height: 420),
            styleMask: [.titled, .closable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "cbrowser-spike-\(appVersion)"
        window.contentView = webView
        webView.load(URLRequest(url: targetURL))

        DispatchQueue.main.asyncAfter(deadline: .now() + 8.0) {
            if !self.finished {
                self.writeReport(navOk: false, jsResult: "timeout")
                NSApp.terminate(nil)
            }
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.evaluateJavaScript("window.__PROBE ? JSON.stringify(window.__PROBE) : document.body.innerText") { res, err in
            if let err = err {
                self.writeReport(navOk: false, jsResult: "err:\(err)")
            } else {
                self.writeReport(navOk: true, jsResult: "\(res ?? "")")
            }
            self.finished = true
            NSApp.terminate(nil)
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        self.writeReport(navOk: false, jsResult: "didFail:\(error)")
        self.finished = true
        NSApp.terminate(nil)
    }

    private func writeReport(navOk: Bool, jsResult: String) {
        let bundlePath = Bundle.main.bundlePath
        let execPath = Bundle.main.executablePath ?? ""
        let resolvedBundle = URL(fileURLWithPath: bundlePath).resolvingSymlinksInPath().path
        let payload: [String: Any] = [
            "app_version": appVersion,
            "bundle_id": Bundle.main.bundleIdentifier ?? "",
            "bundle_path": bundlePath,
            "resolved_bundle_path": resolvedBundle,
            "executable_path": execPath,
            "argv0": ProcessInfo.processInfo.arguments.first ?? "",
            "nav_ok": navOk,
            "js_result": jsResult,
            "pid": ProcessInfo.processInfo.processIdentifier,
        ]
        if let data = try? JSONSerialization.data(withJSONObject: payload, options: [.prettyPrinted]) {
            try? data.write(to: outJSON)
        }
    }
}

func argValue(_ prefix: String) -> String? {
    for arg in ProcessInfo.processInfo.arguments {
        if arg.hasPrefix(prefix) {
            return String(arg.dropFirst(prefix.count))
        }
    }
    return nil
}

let version = argValue("--version=") ?? "0.0.0"
let urlStr = argValue("--smoke-url=") ?? "about:blank"
let outPath = argValue("--out-json=") ?? "/tmp/cb_spike_app.json"

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = AppDelegate(
    version: version,
    targetURL: URL(string: urlStr)!,
    outJSON: URL(fileURLWithPath: outPath)
)
app.delegate = delegate
app.run()
'''


def _build_swift_app(app_dir: Path, version: str, work: Path) -> None:
    src = work / f"Shell_{version}.swift"
    src.write_text(SWIFT_SHELL_SOURCE, encoding="utf-8")
    macos_dir = app_dir / "Contents" / "MacOS"
    res_dir = app_dir / "Contents" / "Resources"
    macos_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)
    bin_path = macos_dir / "TestCB"
    subprocess.run(
        [
            "/usr/bin/swiftc",
            str(src),
            "-o",
            str(bin_path),
            "-framework",
            "AppKit",
            "-framework",
            "WebKit",
        ],
        check=True,
    )
    info_plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key><string>TestCB</string>
    <key>CFBundleIdentifier</key><string>dev.cbrowser.spike.testcb</string>
    <key>CFBundleName</key><string>TestCB</string>
    <key>CFBundleShortVersionString</key><string>{version}</string>
    <key>CFBundleVersion</key><string>{version}</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict>
</plist>
"""
    (app_dir / "Contents" / "Info.plist").write_text(info_plist, encoding="utf-8")
    subprocess.run(["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(app_dir)], check=True)


def _atomic_symlink(target: Path, link_path: Path) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_link = link_path.parent / f".{link_path.name}.tmp.{os.getpid()}"
    if tmp_link.exists() or tmp_link.is_symlink():
        tmp_link.unlink()
    os.symlink(os.path.relpath(target, start=link_path.parent), tmp_link)
    os.replace(tmp_link, link_path)


def _test_symlink_launch(link_path: Path, version: str, smoke_url: str, out_json: Path) -> dict[str, Any]:
    if out_json.exists():
        out_json.unlink()
    subprocess.run(
        [
            "/usr/bin/open",
            "-n",
            "-W",
            str(link_path),
            "--args",
            f"--version={version}",
            f"--smoke-url={smoke_url}",
            f"--out-json={out_json}",
        ],
        check=True,
        timeout=20,
    )
    return json.loads(out_json.read_text(encoding="utf-8"))


def _make_tls_echo_server(work: Path) -> tuple[ThreadingHTTPServer, int]:
    cert_path = work / "loopback.crt"
    key_path = work / "loopback.key"
    if not cert_path.exists():
        subprocess.run(
            [
                "/usr/bin/openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-keyout",
                str(key_path),
                "-out",
                str(cert_path),
                "-days",
                "1",
                "-nodes",
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1,DNS:localhost",
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    class TLSHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = json.dumps(
                {
                    "tls": True,
                    "path": self.path,
                    "ua": self.headers.get("User-Agent", ""),
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), TLSHandler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    port = srv.server_address[1]
    return srv, port


def _decrypt_v10_with_password(blob: bytes, password: bytes) -> dict[str, Any]:
    if not blob.startswith((b"v10", b"v11")):
        return {"ok": False, "reason": "no_v10_v11_prefix"}
    ct = blob[3:]
    key = hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", 1003, 16)
    iv = b" " * 16
    res = subprocess.run(
        [
            "/usr/bin/openssl",
            "enc",
            "-d",
            "-aes-128-cbc",
            "-K",
            key.hex(),
            "-iv",
            iv.hex(),
            "-nopad",
        ],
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
        "utf8_full": unpadded.decode("utf-8", "replace"),
        "utf8_after_32": unpadded[32:].decode("utf-8", "replace") if len(unpadded) > 32 else "",
        "first32_hex": unpadded[:32].hex(),
    }


def _probe_keychain_chromium_safe_storage() -> bool:
    res = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", "Chromium Safe Storage"],
        capture_output=True,
        text=True,
    )
    return res.returncode == 0


def _probe_headed_window_and_capture(binary: Path, work: Path, url: str) -> dict[str, Any]:
    udd = work / "udd_win_capture"
    if udd.exists():
        shutil.rmtree(udd)
    cdp_port = _free_port()
    proc = subprocess.Popen(
        [
            str(binary),
            f"--user-data-dir={udd}",
            f"--remote-debugging-port={cdp_port}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            url,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Wait for CDP to be ready
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=1.0).read()
                break
            except Exception:
                time.sleep(0.15)

        # Query window id via small Swift helper using CGWindowListCopyWindowInfo
        swift_wid = work / "find_wid.swift"
        swift_wid.write_text(
            r'''
import CoreGraphics
import Foundation
let targetPid = Int32(CommandLine.arguments[1])!
let opts: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
if let list = CGWindowListCopyWindowInfo(opts, kCGNullWindowID) as? [[String: Any]] {
    for w in list {
        if let pid = w[kCGWindowOwnerPID as String] as? Int32, pid == targetPid,
           let wid = w[kCGWindowNumber as String] as? UInt32,
           let layer = w[kCGWindowLayer as String] as? Int, layer == 0 {
            print(wid)
            break
        }
    }
}
''',
            encoding="utf-8",
        )
        wid_res = subprocess.run(["/usr/bin/swift", str(swift_wid), str(proc.pid)], capture_output=True, text=True)
        wid = wid_res.stdout.strip().splitlines()[0] if wid_res.stdout.strip() else ""
        shot_path = work / "window_shot.png"
        if shot_path.exists():
            shot_path.unlink()
        cap_rc = None
        cap_err = ""
        if wid:
            cap = subprocess.run(["/usr/sbin/screencapture", "-x", "-l", wid, str(shot_path)], capture_output=True, text=True)
            cap_rc = cap.returncode
            cap_err = cap.stderr.strip()

        return {
            "pid": proc.pid,
            "cg_window_id": wid,
            "screencapture_rc": cap_rc,
            "screencapture_stderr": cap_err,
            "screenshot_bytes": shot_path.stat().st_size if shot_path.exists() else 0,
        }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def _check_kimicu_socket() -> dict[str, Any]:
    sock_path = Path("/tmp/kimi-cu-runtime.sock")
    if not sock_path.exists():
        return {"present": False}
    try:
        # KimiCU uses HTTP over Unix socket (let's check via curl --unix-socket /health or /state)
        res = subprocess.run(
            ["/usr/bin/curl", "-sS", "--unix-socket", str(sock_path), "http://localhost/health"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return {"present": True, "health_rc": res.returncode, "health_body": res.stdout[:400], "stderr": res.stderr[:200]}
    except Exception as exc:
        return {"present": True, "error": str(exc)}


def _inspect_macos_bundle_files(app_root: Path) -> list[dict[str, Any]]:
    candidates = [
        "Contents/MacOS/Chromium",
        "Contents/Info.plist",
        "Contents/Frameworks/Chromium Framework.framework/Versions/Current/Chromium Framework",
        "Contents/Frameworks/Chromium Framework.framework/Versions/Current/Resources/icudtl.dat",
        "Contents/Frameworks/Chromium Framework.framework/Versions/Current/Resources/v8_context_snapshot.arm64.bin",
        "Contents/Frameworks/Chromium Framework.framework/Versions/Current/Helpers/Chromium Helper.app/Contents/MacOS/Chromium Helper",
    ]
    rows = []
    for rel in candidates:
        p = app_root / rel
        if p.exists():
            h = hashlib.sha256()
            with p.open("rb") as fp:
                while chunk := fp.read(1024 * 1024):
                    h.update(chunk)
            rows.append({"rel_path": rel, "size": p.stat().st_size, "sha256": h.hexdigest(), "is_symlink": p.is_symlink()})
        else:
            rows.append({"rel_path": rel, "missing": True})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-dir", default=".scratch/s0031/engine-cache")
    parser.add_argument("--work-dir", default=".scratch/s0031/probe_shell")
    args = parser.parse_args()

    cache_dir = Path(args.cache_dir).resolve()
    work = Path(args.work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    chromium_app = cache_dir / "chromium-145.0.7632.109.2" / "Chromium.app"
    chromium_bin = chromium_app / "Contents" / "MacOS" / "Chromium"

    class SimpleHTTPHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            html = b"<!doctype html><html><body><script>window.__PROBE={ok:true,ua:navigator.userAgent};</script>SHELL_OK</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    http_srv = ThreadingHTTPServer(("127.0.0.1", 0), SimpleHTTPHandler)
    http_port = http_srv.server_address[1]
    tls_srv, tls_port = _make_tls_echo_server(work)
    auth_srv, auth_obs = _make_auth_proxy_server("tlsuser", "tlspass")
    auth_port = auth_srv.server_address[1]
    bridge_srv = _make_bridge_proxy_server(auth_port, "tlsuser", "tlspass")
    bridge_port = bridge_srv.server_address[1]
    for s in (http_srv, tls_srv, auth_srv, bridge_srv):
        threading.Thread(target=s.serve_forever, daemon=True).start()

    try:
        # 1. Build v1 and v2 Swift WKWebView .app bundles and test atomic symlink install/upgrade
        v1_app = work / "install" / "v1" / "TestCB.app"
        v2_app = work / "install" / "v2" / "TestCB.app"
        _build_swift_app(v1_app, "1.0.0", work)
        _build_swift_app(v2_app, "2.0.0", work)

        link_app = work / "apps" / "TestCB.app"
        _atomic_symlink(v1_app, link_app)
        launch_v1 = _test_symlink_launch(link_app, "1.0.0", f"http://127.0.0.1:{http_port}/v1", work / "out_v1.json")

        _atomic_symlink(v2_app, link_app)
        launch_v2 = _test_symlink_launch(link_app, "2.0.0", f"http://127.0.0.1:{http_port}/v2", work / "out_v2.json")

        # Relativize paths before printing
        for obj in (launch_v1, launch_v2):
            for k in ("bundle_path", "resolved_bundle_path", "executable_path", "argv0"):
                if isinstance(obj.get(k), str):
                    obj[k] = obj[k].replace(str(work), "<work>")

        # 2. Test HTTPS CONNECT tunnel via bridge -> auth proxy on macOS Chromium 145
        udd_tls = work / "udd_tls_bridge"
        if udd_tls.exists():
            shutil.rmtree(udd_tls)
        cdp_port = _free_port()
        proc = subprocess.Popen(
            [
                str(chromium_bin),
                "--headless=new",
                f"--user-data-dir={udd_tls}",
                f"--remote-debugging-port={cdp_port}",
                "--no-first-run",
                "--no-default-browser-check",
                "--ignore-certificate-errors",
                "--fingerprint=42424",
                "--fingerprint-platform=macos",
                "--fingerprint-hardware-concurrency=12",
                f"--proxy-server=http://127.0.0.1:{bridge_port}",
                "--proxy-bypass-list=<-loopback>",
                "--disable-quic",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                f"https://127.0.0.1:{tls_port}/tls-probe",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            tls_res = asyncio.run(_cdp_eval(cdp_port, f"127.0.0.1:{tls_port}", "({text: document.body.innerText, hc: navigator.hardwareConcurrency, ua: navigator.userAgent})"))
        finally:
            proc.terminate()
            proc.wait(timeout=5)

        # 3. Check what encrypted the v10 cookie in macOS CloakBrowser 145 (udd_sandbox from probe 1 if present)
        cookie_db = work.parent / "probe_work" / "udd_sandbox" / "Default" / "Cookies"
        decrypt_probe: dict[str, Any] = {"cookie_db_exists": cookie_db.exists()}
        if cookie_db.exists():
            conn = sqlite3.connect(str(cookie_db))
            row = conn.execute("SELECT encrypted_value FROM cookies WHERE name='cb_test'").fetchone()
            conn.close()
            if row:
                blob = row[0]
                decrypt_probe["peanuts"] = _decrypt_v10_with_password(blob, b"peanuts")
                decrypt_probe["empty"] = _decrypt_v10_with_password(blob, b"")
                decrypt_probe["keychain_chromium_safe_storage_present"] = _probe_keychain_chromium_safe_storage()

        # 4. Headed window + CGWindowID + screencapture test + KimiCU runtime socket check
        win_cap = _probe_headed_window_and_capture(chromium_bin, work, f"http://127.0.0.1:{http_port}/win")
        kimicu = _check_kimicu_socket()

        # 5. Bundle file SHA-256 inventory
        bundle_files = _inspect_macos_bundle_files(chromium_app)

        # 6. Check /Applications permissions (read-only stat)
        apps_stat = Path("/Applications").stat()
        groups = subprocess.run(["/usr/bin/id", "-Gn"], capture_output=True, text=True).stdout.strip().split()

        print(
            json.dumps(
                {
                    "swift_symlink_v1": launch_v1,
                    "swift_symlink_v2": launch_v2,
                    "tls_connect_via_bridge": tls_res,
                    "auth_proxy_observed": auth_obs,
                    "cl145_cookie_decrypt": decrypt_probe,
                    "headed_window_capture": win_cap,
                    "kimicu_socket": kimicu,
                    "chromium_145_bundle_files": bundle_files,
                    "applications_dir": {
                        "mode_octal": oct(apps_stat.st_mode & 0o777),
                        "writable_by_current_user": os.access("/Applications", os.W_OK),
                        "user_groups": groups,
                    },
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    finally:
        for s in (http_srv, tls_srv, auth_srv, bridge_srv):
            s.shutdown()
            s.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
