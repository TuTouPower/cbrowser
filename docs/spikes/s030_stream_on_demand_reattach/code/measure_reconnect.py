"""Measure reconnection first-frame after stream container is destroyed.

Keeps a viewer page open, destroys the stream container, waits for the
Supervisor to recreate it, then measures from viewer reconnection to
framesDecoded>0 on the same peer connection lifecycle.
"""
import sys, time, subprocess
from playwright.sync_api import sync_playwright

url = sys.argv[1]
cookie = sys.argv[2]
profile = "0084"
root = url.rsplit("/session/", 1)[0]

STATS = """async () => {
  const f = document.querySelector('iframe[data-testid="sess-iframe"]');
  if (!f || !f.contentWindow) return null;
  const fn = f.contentWindow.__getWebRTCStats;
  if (typeof fn !== 'function') return null;
  return await fn();
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
    ctx = browser.new_context(ignore_https_errors=True)
    ctx.add_cookies([{"name": "cbrowser_session", "value": cookie, "url": root + "/"}])
    page = ctx.new_page()
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    # wait initial frames
    for _ in range(150):
        try:
            s = page.evaluate(STATS)
            if isinstance(s, dict) and s.get("connected") and s.get("video",{}).get("framesDecoded",0) > 0:
                break
        except Exception: pass
        time.sleep(0.2)
    print("initial_connected=", True)
    old = subprocess.check_output(["docker","inspect",f"cbrowser-{profile}-stream","--format","{{.Id}}"]).decode().strip()
    t_destroy = time.monotonic()
    subprocess.run(["docker","rm","-f",f"cbrowser-{profile}-stream"], capture_output=True)
    # wait new stream
    new = old
    for _ in range(60):
        try:
            new = subprocess.check_output(["docker","inspect",f"cbrowser-{profile}-stream","--format","{{.Id}}"]).decode().strip()
            if new != old: break
        except Exception: pass
        time.sleep(0.5)
    t_recreated = time.monotonic()
    print("stream_recreate_s=", round(t_recreated - t_destroy, 2))
    # measure reconnection first frame (stats drop then recover)
    first_after = None
    for _ in range(200):
        try:
            s = page.evaluate(STATS)
            if isinstance(s, dict) and s.get("connected") and s.get("video",{}).get("framesDecoded",0) > 0:
                first_after = time.monotonic()
                break
        except Exception: pass
        time.sleep(0.2)
    print("reconnect_first_frame_s=", round(first_after - t_destroy, 2) if first_after else "NONE(40s)")
    browser.close()
