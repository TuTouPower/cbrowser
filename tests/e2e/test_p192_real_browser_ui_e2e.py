"""Real-browser UI E2E smoke & regression test for p192 (covering p192, p193, p194, p195).

Loads the production Vite bundle (`src/frontend/dist`) served by the real single-core
ASGI application (`create_asgi_app` + `uvicorn`) inside a real headless Chromium browser
via Playwright, verifying:
1. Zero `Failed to execute 'fetch' on 'Window': Illegal invocation` or uncaught page errors
2. Unauthenticated route guard (`/session/{id}` -> `/login?next=...`) with zero pre-login SSE/API leak
3. Wrong-password 401 banner + real password UI login + `cbrowser_session` / `cbrowser_csrf` + `/api/v1/events` SSE
4. UI environment launch -> live WebSocket `/stream/{id}/surface` -> real browser `DecompressionStream`
   decoding binary `CBSF` dirty-rect pixels onto `<canvas>` (`1280x720`) + `CBAU` audio packets
5. Real Chromium mouse click & keyboard press on `<canvas>` mapping accurately to remote `(640, 360)`
   coordinates with zero duplicate ASCII `text_commit`, plus per-tab audio mute button state
6. Automatic `/exchange/downloads` delivery to the host browser download directory (`t0412`)
   while completed downloads stay out of `/profiles/{id}/files` and `.crdownload` partials are ignored
"""

from __future__ import annotations

import asyncio
import math
import re
import socket
import struct
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
import uvicorn
from playwright.async_api import Browser, BrowserContext, Page, async_playwright, expect

from cbrowser.next_core import (
    DirtyRect,
    EgressRuleSet,
    InputEventFrame,
    ProfileRecord,
    SandboxRuntimeSpec,
    SurfaceSessionController,
    create_asgi_app,
    encode_audio_packet,
    encode_surface_packet,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = REPO_ROOT / "src" / "frontend" / "dist"

pytestmark = pytest.mark.e2e_images()


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _make_sine_pcm(samples: int = 960, rate: int = 24000, freq_hz: float = 440.0) -> bytes:
    vals = [int(10000 * math.sin(2.0 * math.pi * freq_hz * i / rate)) for i in range(samples)]
    return struct.pack(f"<{samples}h", *vals)


class SimulatedDesktopBackend:
    """Deterministic in-process SandboxBackend streaming real binary CBSF & CBAU packets."""

    def __init__(self) -> None:
        self._frame_subs: dict[str, set[asyncio.Queue[bytes]]] = {}
        self._audio_subs: dict[str, set[asyncio.Queue[bytes]]] = {}
        self._specs: dict[str, SandboxRuntimeSpec] = {}
        self.received_inputs: list[InputEventFrame] = []

    async def spawn(
        self,
        prof: ProfileRecord,
        spec: SandboxRuntimeSpec,
        *,
        proxy_url: str | None = None,
    ) -> dict[str, Any]:
        self._specs[prof.profile_id] = spec
        return {"profile_id": prof.profile_id, "proxy_url": proxy_url}

    async def stop(self, profile_id: str, handle: Any, *, max_wait_sec: float = 15.0) -> None:
        self._specs.pop(profile_id, None)

    async def refresh_egress(self, profile_id: str, handle: Any, rules: EgressRuleSet) -> None:
        pass

    async def forward_input(self, profile_id: str, handle: Any, event: InputEventFrame) -> None:
        self.received_inputs.append(event)


    async def read_pending_write_bytes(self, profile_id: str, handle: Any) -> int | None:
        return 0

    def subscribe_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=32)
        self._frame_subs.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
        subs = self._frame_subs.get(profile_id)
        if subs is not None:
            subs.discard(queue)

    def subscribe_audio_frames(self, profile_id: str) -> asyncio.Queue[bytes]:
        q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=32)
        self._audio_subs.setdefault(profile_id, set()).add(q)
        return q

    def unsubscribe_audio_frames(self, profile_id: str, queue: asyncio.Queue[bytes]) -> None:
        subs = self._audio_subs.get(profile_id)
        if subs is not None:
            subs.discard(queue)

    def is_audio_recently_audible(self, profile_id: str) -> bool:
        return True

    async def request_keyframe(self, profile_id: str, handle: Any) -> None:
        spec = self._specs.get(profile_id)
        width = spec.hardware.screen_width if spec else 1280
        height = spec.hardware.screen_height if spec else 720
        surf = SurfaceSessionController(remote_width=width, remote_height=height)
        surf.attach_viewer("sim")
        # Emerald 128x128 tile at (0, 0): RGBA = (16, 185, 129, 255)
        emerald_tile = bytes([16, 185, 129, 255]) * (128 * 128)
        pkt = surf.compose_next_frame([DirtyRect(x=0, y=0, width=128, height=128, raw_rgba=emerald_tile)])
        assert pkt is not None
        cbsf_bytes = encode_surface_packet(pkt)
        for q in list(self._frame_subs.get(profile_id, ())):
            q.put_nowait(cbsf_bytes)

        cbau_bytes, _ = encode_audio_packet(seq=1, pcm_s16le=_make_sine_pcm(960), sample_rate=24000, channels=1)
        for q in list(self._audio_subs.get(profile_id, ())):
            q.put_nowait(cbau_bytes)


async def _launch_real_browser() -> tuple[Any, Browser, BrowserContext]:
    pw = await async_playwright().start()
    launch_errors: list[str] = []
    browser: Browser | None = None
    candidates = (
        (pw.chromium, {"headless": True, "args": ["--no-sandbox", "--autoplay-policy=no-user-gesture-required"]}),
        (
            pw.chromium,
            {
                "headless": True,
                "args": [
                    "--no-sandbox",
                    "--single-process",
                    "--disable-gpu",
                    "--autoplay-policy=no-user-gesture-required",
                ],
            },
        ),
        (pw.chromium, {"channel": "chrome", "headless": True, "args": ["--no-sandbox", "--autoplay-policy=no-user-gesture-required"]}),
        (pw.webkit, {"headless": True}),
        (pw.firefox, {"headless": True}),
    )
    for engine, kwargs in candidates:
        try:
            browser = await engine.launch(**kwargs)
            break
        except Exception as exc:  # noqa: BLE001
            launch_errors.append(str(exc))
    if browser is None:
        await pw.stop()
        raise RuntimeError(f"Playwright browser binary unavailable: {launch_errors}")
    context = await browser.new_context(
        viewport={"width": 1440, "height": 900},
        locale="zh-CN",
    )
    return pw, browser, context


@pytest.mark.asyncio
async def test_p192_real_chromium_login_canvas_input_audio_and_downloads_e2e() -> None:
    from scripts.verify_frontend_dist import verify_frontend_build_freshness

    assert (FRONTEND_DIST / "index.html").is_file(), f"Missing production bundle at {FRONTEND_DIST}; run npm run build"
    verify_frontend_build_freshness(FRONTEND_DIST, REPO_ROOT / "src" / "frontend")

    port = _free_tcp_port()
    origin = f"http://127.0.0.1:{port}"
    admin_pw = "p192-real-browser-secret"
    sim_backend = SimulatedDesktopBackend()

    with tempfile.TemporaryDirectory() as tmp:
        data_root = Path(tmp) / "data"
        app = create_asgi_app(
            data_root=data_root,
            admin_credential=admin_pw,
            allowed_origin=origin,
            static_dir=FRONTEND_DIST,
            sandbox_backend=sim_backend,
            supervisor_tick_sec=0.5,
        )
        fdir = Path(tmp) / "fonts"
        fdir.mkdir()
        (fdir / "Arial.ttf").write_bytes(b"TTF" * 32)
        f_rec = app.hub.vault.import_and_seal_directory(
            asset_kind="font_set",
            source_dir=fdir,
            platform="windows",
        )
        prof = app.hub.store.create_profile(
            name="E2E-Browser-Profile",
            screen_width=1280,
            screen_height=720,
            font_set_id=f_rec.asset_id,
        )
        profile_id = prof.profile_id

        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        deadline = time.monotonic() + 10.0
        while not server.started and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert server.started, "uvicorn single-core server failed to start"

        pw, browser, context = await _launch_real_browser()
        try:
            page: Page = await context.new_page()
            page_errors: list[str] = []
            api_paths: list[str] = []
            api_statuses: dict[str, list[int]] = {}

            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on(
                "request",
                lambda req: api_paths.append(urlparse(req.url).path)
                if urlparse(req.url).path.startswith("/api/")
                else None,
            )
            page.on(
                "response",
                lambda resp: api_statuses.setdefault(urlparse(resp.url).path, []).append(resp.status)
                if urlparse(resp.url).path.startswith("/api/")
                else None,
            )

            # 1. Unauthenticated guard & ?next= preservation with zero pre-login SSE/profile leak
            await page.goto(f"{origin}/session/{profile_id}", wait_until="domcontentloaded")
            await page.wait_for_url(re.compile(r"/login\?next="), timeout=10000)
            assert parse_qs(urlparse(page.url).query).get("next") == [f"/session/{profile_id}"]
            await page.wait_for_selector('[data-testid="login-page"]', timeout=10000)
            assert "/api/v1/events" not in api_paths
            assert "/api/v1/profiles" not in api_paths
            assert page_errors == [], f"Unexpected page errors on login load: {page_errors}"

            # 2. Wrong password surfaces 401 cleanly (no `Illegal invocation`)
            await page.fill('[data-testid="login-password"]', "wrong-password")
            await page.click('[data-testid="login-submit"]')
            await page.wait_for_function(
                "() => document.body.innerText.includes('管理员密码错误')",
                timeout=10000,
            )
            assert 401 in api_statuses.get("/api/v1/auth/login", [])
            assert page_errors == [], f"Unexpected page errors after failed login: {page_errors}"

            # 3. Valid password logs in via real Window.fetch, opens SSE, and lands on /session/{id}
            await page.fill('[data-testid="login-password"]', admin_pw)
            await page.click('[data-testid="login-submit"]')
            await page.wait_for_url(re.compile(rf"/session/{profile_id}$"), timeout=10000)
            await page.wait_for_selector('[data-testid="sess-stage-action-launch"]', timeout=10000)
            assert 200 in api_statuses.get("/api/v1/auth/login", [])

            sse_deadline = time.monotonic() + 5.0
            while 200 not in api_statuses.get("/api/v1/events", []) and time.monotonic() < sse_deadline:
                await asyncio.sleep(0.05)
            assert 200 in api_statuses.get("/api/v1/events", []), f"SSE did not connect: {api_statuses}"

            # 4. Launch profile via UI -> CBSF frame decoded onto <canvas> (1280x720)
            await page.click('[data-testid="sess-stage-action-launch"]')
            await page.wait_for_selector('[data-testid="sess-stage"][data-stage="connected"]', timeout=10000)

            canvas_info = await page.evaluate(
                """() => {
                    const c = document.querySelector('[data-testid="sess-iframe"] canvas');
                    if (!c) return null;
                    const ctx = c.getContext('2d');
                    const px = Array.from(ctx.getImageData(16, 16, 1, 1).data);
                    return { width: c.width, height: c.height, px };
                }"""
            )
            assert canvas_info is not None
            assert canvas_info["width"] == 1280
            assert canvas_info["height"] == 720
            assert canvas_info["px"] == [16, 185, 129, 255]

            # 5. Real mouse click at center of <canvas> & keyboard press 'KeyA'
            canvas_loc = page.locator('[data-testid="sess-iframe"] canvas')
            box = await canvas_loc.bounding_box()
            assert box is not None and box["width"] > 400 and box["height"] > 200
            sim_backend.received_inputs.clear()
            await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            await page.keyboard.press("KeyA")

            inp_deadline = time.monotonic() + 5.0
            expected_kinds = {"pointer_down", "pointer_up", "key_down", "key_up"}
            while (
                not expected_kinds.issubset({ev.kind.value for ev in sim_backend.received_inputs})
                and time.monotonic() < inp_deadline
            ):
                await asyncio.sleep(0.05)

            kinds = [ev.kind.value for ev in sim_backend.received_inputs]
            assert "pointer_down" in kinds and "pointer_up" in kinds, kinds
            assert "key_down" in kinds and "key_up" in kinds, kinds
            assert "text_commit" not in kinds, f"Duplicate ASCII text_commit regression: {kinds}"
            p_down = next(ev for ev in sim_backend.received_inputs if ev.kind.value == "pointer_down")
            assert abs(p_down.x - 640) <= 5 and abs(p_down.y - 360) <= 5, (p_down.x, p_down.y)

            # Toggle per-tab audio mute button & diagnostics overlay (t134 / p207:
            # immediate get_attribute verifies synchronous commit-phase update;
            # Playwright expect verifies accessible state contract).
            audio_btn = page.locator('[data-testid="sess-audio-toggle"]')
            assert await audio_btn.get_attribute("aria-pressed") == "false"
            await expect(audio_btn).to_have_attribute("aria-pressed", "false")
            await audio_btn.click()
            assert await audio_btn.get_attribute("aria-pressed") == "true"
            await expect(audio_btn).to_have_attribute("aria-pressed", "true")
            await audio_btn.click()
            assert await audio_btn.get_attribute("aria-pressed") == "false"
            await expect(audio_btn).to_have_attribute("aria-pressed", "false")

            await page.click('[data-testid="sess-diag-toggle"]')
            await page.wait_for_selector('[data-testid="sess-diag-overlay"]', timeout=5000)
            frames_text = await page.locator('[data-testid="sess-diag-frames-decoded"]').inner_text()
            assert int(frames_text.strip()) >= 1

            # 6. Completed downloads auto-save through the host browser, never into the files page.
            host_downloads = Path(tmp) / "host_downloads"
            host_downloads.mkdir(parents=True, exist_ok=True)
            browser_downloads: list[Any] = []
            page.on("download", lambda download: browser_downloads.append(download))

            async def _wait_browser_download(expected_name: str, expected_bytes: bytes) -> None:
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline and not browser_downloads:
                    await asyncio.sleep(0.05)
                assert browser_downloads, f"browser did not trigger download {expected_name}"
                download = browser_downloads.pop(0)
                assert download.suggested_filename == expected_name
                saved = host_downloads / download.suggested_filename
                await download.save_as(str(saved))
                assert saved.read_bytes() == expected_bytes

            dl_dir = app.artifacts.exchange_downloads_dir(profile_id)
            dl_dir.mkdir(parents=True, exist_ok=True)
            chinese_download_name = "WorkBuddy入门与Harness_15阶段.md"
            monthly_bytes = b"%PDF-1.7-e2e-synced"
            chinese_bytes = "# 中文下载文件名".encode("utf-8")
            (dl_dir / "monthly_statement.pdf").write_bytes(monthly_bytes)
            await _wait_browser_download("monthly_statement.pdf", monthly_bytes)
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                if not (dl_dir / "monthly_statement.pdf").exists():
                    break
                await asyncio.sleep(0.05)
            assert not (dl_dir / "monthly_statement.pdf").exists()

            (dl_dir / chinese_download_name).write_bytes(chinese_bytes)
            (dl_dir / "in_progress.zip.crdownload").write_bytes(b"PK-partial")
            await _wait_browser_download(chinese_download_name, chinese_bytes)
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                if not (dl_dir / chinese_download_name).exists():
                    break
                await asyncio.sleep(0.05)
            assert not (dl_dir / chinese_download_name).exists()
            assert (dl_dir / "in_progress.zip.crdownload").exists()

            await page.goto(f"{origin}/profiles/{profile_id}/files", wait_until="domcontentloaded")
            await page.wait_for_selector('[data-testid="profile-files-tab"]', timeout=10000)
            await expect(page.get_by_test_id("artifact-item")).to_have_count(0)
            body_text = await page.inner_text("body")
            assert "monthly_statement.pdf" not in body_text
            assert chinese_download_name not in body_text
            assert "in_progress.zip.crdownload" not in body_text

            # Zero uncaught JS errors across the entire real-browser journey
            assert page_errors == [], f"Uncaught browser errors detected: {page_errors}"
        finally:
            await context.close()
            await browser.close()
            await pw.stop()
            server.should_exit = True
            thread.join(timeout=5.0)
