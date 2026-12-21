"""t0411 real-browser E2E for single-environment and global artifact batch management."""

from __future__ import annotations

import asyncio
from pathlib import Path
import socket
import tempfile
import threading
import time
import zipfile

import pytest
import uvicorn
from playwright.async_api import async_playwright, expect

from cbrowser.next_core import create_asgi_app

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = REPO_ROOT / "src" / "frontend" / "dist"
ADMIN_PASSWORD = "t0411-real-browser-secret"


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _row(page, test_id: str, name: str, env: str | None = None):
    locator = page.locator(f'[data-testid="{test_id}"]').filter(has_text=name)
    if env is not None:
        locator = locator.filter(has_text=env)
    return locator


async def _select_row(page, test_id: str, name: str, env: str | None = None) -> None:
    row = _row(page, test_id, name, env)
    await expect(row).to_have_count(1)
    await row.get_by_role("checkbox").click()


async def _confirm_transfer(page) -> None:
    await expect(page.get_by_test_id("artifact-transfer-target")).to_be_visible()
    confirm = page.get_by_test_id("artifact-transfer-confirm")
    await expect(confirm).to_be_enabled()
    await confirm.click()


@pytest.mark.asyncio
async def test_t0411_single_and_global_artifact_batch_management_real_chrome() -> None:
    from scripts.verify_frontend_dist import verify_frontend_build_freshness

    assert (FRONTEND_DIST / "index.html").is_file(), "Missing production bundle; run npm run build"
    verify_frontend_build_freshness(FRONTEND_DIST, REPO_ROOT / "src" / "frontend")

    port = _free_tcp_port()
    origin = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        app = create_asgi_app(
            data_root=tmp_path / "data",
            admin_credential=ADMIN_PASSWORD,
            allowed_origin=origin,
            static_dir=FRONTEND_DIST,
            supervisor_tick_sec=0.2,
        )
        p1 = app.hub.store.create_profile(name="Alpha Env").profile_id
        p2 = app.hub.store.create_profile(name="Beta Env").profile_id
        chinese_name = "WorkBuddy入门与Harness_15阶段.md"
        chinese_renamed = chinese_name.removesuffix(".md") + "_1.md"
        for profile_id, name, content in (
            (p1, chinese_name, b"alpha-chinese"),
            (p1, "notes.txt", b"alpha-notes"),
            (p1, "global-a.txt", b"global-a"),
            (p2, chinese_name, b"beta-chinese"),
            (p2, "报告.md", b"beta-report"),
            (p2, "archive.zip", b"beta-archive"),
            (p2, "notes.txt", b"beta-notes"),
            (p2, "global-b.txt", b"global-b"),
        ):
            app.artifacts.store_artifact(
                profile_id=profile_id,
                direction="upload",
                filename=name,
                content=content,
            )
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10.0
        while not server.started and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert server.started

        pw = await async_playwright().start()
        browser = await pw.chromium.launch(
            channel="chrome",
            headless=True,
            args=["--no-sandbox"],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
            accept_downloads=True,
        )
        try:
            page = await context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            await page.goto(
                f"{origin}/login?next=/profiles/{p1}/files",
                wait_until="domcontentloaded",
            )
            await page.fill('[data-testid="login-password"]', ADMIN_PASSWORD)
            await page.click('[data-testid="login-submit"]')
            await page.wait_for_url(f"{origin}/profiles/{p1}/files", timeout=10000)
            await expect(_row(page, "artifact-item", chinese_name)).to_be_visible()

            # Accessible checkbox can receive keyboard focus and toggle selection.
            first_checkbox = _row(page, "artifact-item", chinese_name).get_by_role("checkbox")
            await first_checkbox.focus()
            assert await first_checkbox.evaluate("el => document.activeElement === el")
            await page.keyboard.press("Space")
            await expect(page.get_by_test_id("artifact-batch-count")).to_contain_text("1")
            await page.get_by_test_id("artifact-batch-clear").click()
            await expect(page.get_by_test_id("artifact-batch-count")).to_contain_text("0")

            # Single environment batch download -> one ZIP with Chinese filename.
            await _select_row(page, "artifact-item", chinese_name)
            async with page.expect_download() as download_info:
                await page.get_by_test_id("artifact-batch-download").click()
            download = await download_info.value
            assert download.suggested_filename.startswith("cbrowser-files-")
            assert download.suggested_filename.endswith(".zip")
            saved_zip = tmp_path / "single.zip"
            await download.save_as(str(saved_zip))
            with zipfile.ZipFile(saved_zip) as archive:
                assert chinese_name in archive.namelist()
                assert archive.read(chinese_name) == b"alpha-chinese"
            await page.get_by_test_id("artifact-batch-clear").click()

            # Single environment copy -> collision auto-renamed in target.
            await _select_row(page, "artifact-item", "notes.txt")
            await page.get_by_test_id("artifact-batch-copy").click()
            await _confirm_transfer(page)
            await expect(page.get_by_test_id("artifact-batch-result")).to_contain_text(
                "notes_1.txt"
            )

            # Single environment move -> Chinese file leaves source and auto-renames on conflict.
            await _select_row(page, "artifact-item", chinese_name)
            await page.get_by_test_id("artifact-batch-move").click()
            await _confirm_transfer(page)
            await expect(page.get_by_test_id("artifact-batch-result")).to_contain_text(
                "_1.md"
            )
            await expect(_row(page, "artifact-item", chinese_name)).to_have_count(0)

            # Target environment keeps its original Chinese file and receives the renamed copy.
            await page.goto(f"{origin}/profiles/{p2}/files", wait_until="domcontentloaded")
            await expect(_row(page, "artifact-item", chinese_name)).to_be_visible()
            await expect(_row(page, "artifact-item", chinese_renamed)).to_be_visible()
            await expect(_row(page, "artifact-item", "notes_1.txt")).to_be_visible()

            # Single environment batch delete -> copied renamed file removed.
            await _select_row(page, "artifact-item", "notes_1.txt")
            await page.get_by_test_id("artifact-batch-delete").click()
            await expect(page.get_by_test_id("artifact-delete-dialog")).to_contain_text("1")
            await page.get_by_test_id("artifact-delete-confirm").click()
            await expect(_row(page, "artifact-item", "notes_1.txt")).to_have_count(0)

            # Global files page is reachable from primary navigation.
            await page.locator('nav a[href="/files"]').click()
            await page.wait_for_url(f"{origin}/files", timeout=10000)
            await expect(page.get_by_test_id("global-files-page")).to_be_visible()
            await expect(_row(page, "global-artifact-item", "global-a.txt")).to_be_visible()
            await expect(_row(page, "global-artifact-item", "global-b.txt")).to_be_visible()

            # Search filter works and selection survives filter changes.
            await _select_row(page, "global-artifact-item", "global-a.txt")
            await _select_row(page, "global-artifact-item", "global-b.txt")
            await page.get_by_test_id("global-files-search").fill("global-b")
            await expect(_row(page, "global-artifact-item", "global-b.txt")).to_be_visible()
            await expect(_row(page, "global-artifact-item", "global-a.txt")).to_have_count(0)
            await expect(page.get_by_test_id("artifact-batch-count")).to_contain_text("2")
            await page.get_by_test_id("global-files-search").fill("")
            await expect(_row(page, "global-artifact-item", "global-a.txt")).to_be_visible()

            # Global batch download across environments produces one ZIP.
            async with page.expect_download() as global_download_info:
                await page.get_by_test_id("artifact-batch-download").click()
            global_download = await global_download_info.value
            saved_global_zip = tmp_path / "global.zip"
            await global_download.save_as(str(saved_global_zip))
            with zipfile.ZipFile(saved_global_zip) as archive:
                names = archive.namelist()
                assert any(name.endswith("/global-a.txt") for name in names)
                assert any(name.endswith("/global-b.txt") for name in names)

            # Global batch copy: same-environment item skipped, cross-env item copied.
            await page.get_by_test_id("artifact-batch-copy").click()
            await _confirm_transfer(page)
            result = page.get_by_test_id("artifact-batch-result")
            await expect(result).to_contain_text("global-b.txt")
            await expect(result).to_contain_text("1")
            await page.get_by_test_id("artifact-batch-clear").click()

            # Global batch move: p2 global-b moves to p1 and auto-renames.
            await _select_row(page, "global-artifact-item", "global-b.txt", env="Beta Env")
            await page.get_by_test_id("artifact-batch-move").click()
            await _confirm_transfer(page)
            await expect(page.get_by_test_id("artifact-batch-result")).to_contain_text(
                "global-b_1.txt"
            )

            # Global batch delete: p1 global-a removed.
            await _select_row(page, "global-artifact-item", "global-a.txt")
            await page.get_by_test_id("artifact-batch-delete").click()
            await page.get_by_test_id("artifact-delete-confirm").click()
            await expect(_row(page, "global-artifact-item", "global-a.txt")).to_have_count(0)

            # Single-environment and global views agree after all operations.
            await page.goto(f"{origin}/profiles/{p1}/files", wait_until="domcontentloaded")
            await expect(_row(page, "artifact-item", "global-a.txt")).to_have_count(0)
            await expect(_row(page, "artifact-item", "global-b.txt")).to_be_visible()
            await expect(_row(page, "artifact-item", "global-b_1.txt")).to_be_visible()
            await expect(_row(page, "artifact-item", "notes.txt")).to_be_visible()
            await expect(_row(page, "artifact-item", chinese_name)).to_have_count(0)

            await page.goto(f"{origin}/profiles/{p2}/files", wait_until="domcontentloaded")
            await expect(_row(page, "artifact-item", chinese_name)).to_be_visible()
            await expect(_row(page, "artifact-item", chinese_renamed)).to_be_visible()
            await expect(_row(page, "artifact-item", "notes_1.txt")).to_have_count(0)
            await expect(_row(page, "artifact-item", "global-b.txt")).to_have_count(0)

            assert page_errors == [], f"Uncaught browser errors: {page_errors}"
        finally:
            await context.close()
            await browser.close()
            await pw.stop()
            server.should_exit = True
            thread.join(timeout=5.0)
