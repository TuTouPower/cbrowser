"""Measure viewer-first-frame latency after stream container recreation.

Usage: python measure_first_frame.py <session_url> <session_cookie>
Uses the official Chrome viewer page; measures from navigation start to
the iframe reporting framesDecoded>0 and connected via __getWebRTCStats.
"""
import sys
import time
from playwright.sync_api import sync_playwright

url = sys.argv[1]
cookie = sys.argv[2] if len(sys.argv) > 2 else ""
root = url.rsplit("/session/", 1)[0]

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
    ctx = browser.new_context(ignore_https_errors=True)
    if cookie:
        ctx.add_cookies([{"name": "cbrowser_session", "value": cookie,
                          "url": root + "/"}])
    page = ctx.new_page()
    t0 = time.monotonic()
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    first = None
    deadline = t0 + 30
    while time.monotonic() < deadline:
        try:
            stats = page.evaluate("""async () => {
                const f = document.querySelector('iframe[data-testid="sess-iframe"]');
                if (!f || !f.contentWindow) return null;
                const fn = f.contentWindow.__getWebRTCStats;
                if (typeof fn !== 'function') return null;
                return await fn();
            }""")
        except Exception:
            stats = None
        if (isinstance(stats, dict) and stats.get("connected")
                and isinstance(stats.get("video"), dict)
                and stats["video"].get("framesDecoded", 0) > 0):
            first = time.monotonic()
            print("first_frame_latency_s=", round(first - t0, 2))
            print("framesDecoded=", stats["video"]["framesDecoded"])
            break
        time.sleep(0.2)
    if first is None:
        print("first_frame_latency_s= NONE (30s timeout)")
    browser.close()
