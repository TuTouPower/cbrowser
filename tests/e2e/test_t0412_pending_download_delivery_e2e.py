"""t0412 real-browser E2E for automatic host delivery of remote browser downloads."""

from __future__ import annotations

import asyncio
from pathlib import Path
import socket
import tempfile
import threading
import time

import pytest
import uvicorn
from playwright.async_api import async_playwright, expect

from cbrowser.next_core import create_asgi_app

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = REPO_ROOT / "src" / "frontend" / "dist"
ADMIN_PASSWORD = "t0412-real-browser-secret"


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _wait_for_file(path: Path, *, timeout: float = 15.0) -> bytes:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            try:
                data = path.read_bytes()
            except OSError:
                data = b""
            if data or path.stat().st_size == 0:
                return data
        await asyncio.sleep(0.05)
    raise AssertionError(f"host download did not appear: {path}")


async def _wait_until(predicate, *, timeout: float = 10.0, label: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"timed out waiting for {label}")


@pytest.mark.asyncio
async def test_t0412_remote_download_auto_saves_to_host_default_directory_real_chrome() -> None:
    from scripts.verify_frontend_dist import verify_frontend_build_freshness

    assert (FRONTEND_DIST / "index.html").is_file(), "Missing production bundle; run npm run build"
    verify_frontend_build_freshness(FRONTEND_DIST, REPO_ROOT / "src" / "frontend")

    port = _free_tcp_port()
    origin = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        host_downloads = tmp_path / "host-downloads"
        host_downloads.mkdir()
        user_data_dir = tmp_path / "chrome-profile"
        app = create_asgi_app(
            data_root=tmp_path / "data",
            admin_credential=ADMIN_PASSWORD,
            allowed_origin=origin,
            static_dir=FRONTEND_DIST,
            supervisor_tick_sec=0.1,
        )
        profile_id = app.hub.store.create_profile(name="Download Host").profile_id
        _, dl_dir = app.artifacts.ensure_exchange_dirs(profile_id)
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10.0
        while not server.started and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert server.started

        pw = await async_playwright().start()
        context = await pw.chromium.launch_persistent_context(
            user_data_dir,
            channel="chrome",
            headless=True,
            accept_downloads=True,
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
            args=["--no-sandbox"],
        )
        page_errors: list[str] = []

        def _watch_page(page) -> None:
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))

        for existing_page in context.pages:
            _watch_page(existing_page)
        context.on("page", _watch_page)

        async def _set_host_download_dir(page) -> None:
            cdp = await context.new_cdp_session(page)
            await cdp.send(
                "Browser.setDownloadBehavior",
                {
                    "behavior": "allow",
                    "downloadPath": str(host_downloads),
                    "eventsEnabled": False,
                },
            )

        async def _login(page) -> None:
            await page.goto(f"{origin}/login", wait_until="domcontentloaded")
            await page.fill('[data-testid="login-password"]', ADMIN_PASSWORD)
            await page.click('[data-testid="login-submit"]')
            await page.wait_for_selector('nav a[href="/files"]', timeout=10000)

        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await _set_host_download_dir(page)
            await _login(page)

            # 1. Management page online: Chinese-named remote download saves automatically.
            name1 = "季度报告 (1).pdf"
            content1 = b"%PDF-1.7-t0412-host-direct"
            (dl_dir / name1).write_bytes(content1)
            saved1 = host_downloads / name1
            assert await _wait_for_file(saved1) == content1
            await _wait_until(
                lambda: not (dl_dir / name1).exists() and not app.pending_downloads.list_pending(),
                label="sandbox temp cleanup after first delivery",
            )
            assert app.artifacts.list_for_profile(profile_id) == []
            await page.goto(f"{origin}/profiles/{profile_id}/files", wait_until="domcontentloaded")
            await expect(page.get_by_test_id("profile-files-tab")).to_be_visible()
            await expect(page.get_by_test_id("artifact-item")).to_have_count(0)

            # 2. Management page closed: download waits in sandbox; next open auto-delivers.
            await page.close()
            await asyncio.sleep(0.3)
            name2 = "closed-browser.txt"
            content2 = b"WAITING_FOR_MANAGEMENT_PAGE"
            (dl_dir / name2).write_bytes(content2)
            await _wait_until(
                lambda: any(it["name"] == name2 for it in app.pending_downloads.list_pending()),
                label="pending item while page closed",
            )
            await asyncio.sleep(0.5)
            assert not (host_downloads / name2).exists()
            assert (dl_dir / name2).exists()

            page2 = await context.new_page()
            await _set_host_download_dir(page2)
            await page2.goto(f"{origin}/", wait_until="domcontentloaded")
            await page2.wait_for_selector('nav a[href="/files"]', timeout=10000)
            assert await _wait_for_file(host_downloads / name2) == content2
            await _wait_until(
                lambda: not (dl_dir / name2).exists() and not app.pending_downloads.list_pending(),
                label="cleanup after closed-page delivery",
            )

            # 3. Two authenticated management tabs: exactly one host save.
            page3 = await context.new_page()
            await _set_host_download_dir(page3)
            await page3.goto(f"{origin}/", wait_until="domcontentloaded")
            await page3.wait_for_selector('nav a[href="/files"]', timeout=10000)
            name3 = "multi-tab.bin"
            content3 = b"MULTI_TAB_SINGLE_DELIVERY"
            (dl_dir / name3).write_bytes(content3)
            saved3 = host_downloads / name3
            assert await _wait_for_file(saved3) == content3
            await _wait_until(
                lambda: not (dl_dir / name3).exists() and not app.pending_downloads.list_pending(),
                label="cleanup after multi-tab delivery",
            )
            await asyncio.sleep(0.8)
            matches = sorted(p.name for p in host_downloads.iterdir() if p.name.startswith("multi-tab"))
            assert matches == [name3], matches
            assert sorted(p.name for p in host_downloads.iterdir()) == sorted([name1, name2, name3])
            assert app.artifacts.list_for_profile(profile_id) == []
            assert page_errors == [], f"Uncaught browser errors: {page_errors}"
        finally:
            await context.close()
            await pw.stop()
            server.should_exit = True
            thread.join(timeout=5.0)
