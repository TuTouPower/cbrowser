"""Real-browser Chromium CJK IME & SearchableSelect combobox E2E verification for t132.

Verifies against the real single-core ASGI application (`create_asgi_app` + `uvicorn`)
serving the fresh production Vite bundle (`src/frontend/dist`) inside headless Chromium:
1. AC-002 & AC-003 (Toolbar `SearchField`): During CJK IME composition (`compositionstart`
   -> `input('r')` -> `input('dongjing')` + composing `Enter`/`Escape`), URL query params
   remain untouched (`""`) and Chinese rows do not flash empty; upon `compositionend('东京')`,
   URL updates and filters to the matching Chinese row.
2. AC-001, AC-002 & AC-003 (`ProfileEditDialog` -> Proxy `SearchableSelect`):
   Opening the proxy combobox focuses the search `<input>`, and across `compositionstart` ->
   `input('r')` -> `input('riben')` -> composing `ArrowDown`/`Enter`/`Escape` ->
   `compositionend('日本')` (unmounting selected `'直连'`) -> pointer `hover()` ->
   `ArrowUp`/`ArrowDown` + `Enter`, the search `<input>` records strictly `0` `blur` events,
   keeps `document.activeElement`, filters accurately on commit, and saves the chosen proxy.
"""

from __future__ import annotations

import asyncio
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import unquote

import pytest
import uvicorn
from playwright.async_api import Page

from cbrowser.next_core import ProxyObservation, create_asgi_app
from tests.e2e.test_p192_real_browser_ui_e2e import (
    FRONTEND_DIST,
    REPO_ROOT,
    SimulatedDesktopBackend,
    _free_tcp_port,
    _launch_real_browser,
)

pytestmark = [pytest.mark.serial]


async def _ime_compose_step(locator, next_value: str) -> None:
    await locator.evaluate(
        """(el, val) => {
            const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
            setter.call(el, val);
            el.dispatchEvent(new InputEvent('input', { bubbles: true, data: val, isComposing: true }));
        }""",
        next_value,
    )


async def _ime_composing_key(locator, key: str) -> None:
    await locator.evaluate(
        """(el, k) => {
            const ev = new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, isComposing: true });
            el.dispatchEvent(ev);
        }""",
        key,
    )


async def _ime_commit(locator, committed: str) -> None:
    await locator.evaluate(
        """(el, val) => {
            const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
            setter.call(el, val);
            el.dispatchEvent(new InputEvent('input', { bubbles: true, data: val, isComposing: true }));
            el.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: val }));
        }""",
        committed,
    )


@pytest.mark.e2e_images()
@pytest.mark.asyncio
async def test_t132_real_chromium_cjk_ime_searchable_select_and_toolbar_search_e2e() -> None:
    from scripts.verify_frontend_dist import verify_frontend_build_freshness

    assert (FRONTEND_DIST / "index.html").is_file()
    verify_frontend_build_freshness(FRONTEND_DIST, REPO_ROOT / "src" / "frontend")

    port = _free_tcp_port()
    origin = f"http://127.0.0.1:{port}"
    admin_pw = "t132-real-browser-ime-secret"
    sim_backend = SimulatedDesktopBackend()

    with tempfile.TemporaryDirectory() as tmp:
        app = create_asgi_app(
            data_root=Path(tmp) / "data",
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
            asset_kind="font_set", source_dir=fdir, platform="windows"
        )
        prx_jp_1 = app.hub.store.upsert_proxy(
            name="🇯🇵 日本实验性 IEPL 专线 1", scheme="http", host="127.0.0.1", port=21001, region_label="JP"
        )
        prx_jp_2 = app.hub.store.upsert_proxy(
            name="🇯🇵 日本东京住宅 2", scheme="http", host="127.0.0.1", port=21002, region_label="JP"
        )
        prx_us_1 = app.hub.store.upsert_proxy(
            name="🇺🇸 美国洛杉矶专线", scheme="http", host="127.0.0.1", port=21003, region_label="US"
        )
        for prx, cc, cname, ms in (
            (prx_jp_1, "JP", "Japan", 46),
            (prx_jp_2, "JP", "Japan", 68),
            (prx_us_1, "US", "United States", 130),
        ):
            app.hub.store.record_proxy_observation(
                prx.proxy_id,
                ProxyObservation(
                    status="ok",
                    endpoint_fingerprint=prx.endpoint_fingerprint,
                    credential_revision=prx.credential_revision,
                    egress_ip="1.1.1.1",
                    country_code=cc,
                    country_name=cname,
                    city="Tokyo" if cc == "JP" else "LA",
                    latency_ms=ms,
                    observed_at="2026-01-01T00:00:00+00:00",
                ),
            )

        prof_tokyo = app.hub.store.create_profile(
            name="东京主力号", locale="zh-CN", screen_width=1280, screen_height=720, font_set_id=f_rec.asset_id
        )
        app.hub.store.create_profile(
            name="纽约测试号", locale="zh-CN", screen_width=1280, screen_height=720, font_set_id=f_rec.asset_id
        )

        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10.0
        while not server.started and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert server.started

        pw, browser, context = await _launch_real_browser()
        try:
            page: Page = await context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))

            await page.goto(f"{origin}/login", wait_until="domcontentloaded")
            await page.fill('[data-testid="login-password"]', admin_pw)
            await page.click('[data-testid="login-submit"]')
            await page.wait_for_selector('[data-testid="env-table"]', timeout=10000)

            # 1. Toolbar SearchField: TransitionLane rapid typing, mid-string caret insert, and CJK IME buffering
            env_search = page.locator('[data-testid="env-search"]')
            await env_search.click()
            await env_search.press_sequentially("tokyo")
            assert await env_search.input_value() == "tokyo"
            await page.wait_for_function("() => window.location.search === '?q=tokyo'")
            await env_search.fill("ac")
            await page.wait_for_function("() => window.location.search === '?q=ac'")
            await env_search.evaluate("el => el.setSelectionRange(1, 1)")
            await env_search.press_sequentially("xy")
            assert await env_search.input_value() == "axyc"
            await page.wait_for_function("() => window.location.search === '?q=axyc'")
            await env_search.fill("")
            await page.wait_for_function("() => window.location.search === ''")

            await env_search.click()
            await env_search.evaluate("el => el.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true, data: '' }))")
            await _ime_compose_step(env_search, "d")
            await _ime_compose_step(env_search, "dongjing")
            await _ime_composing_key(env_search, "Escape")
            await _ime_composing_key(env_search, "Enter")
            assert await env_search.input_value() == "dongjing"
            assert await page.evaluate("() => window.location.search") == ""
            assert await page.locator("text=东京主力号").is_visible()
            assert await page.locator("text=纽约测试号").is_visible()

            await _ime_commit(env_search, "东京")
            await env_search.press_sequentially("主力")
            assert await env_search.input_value() == "东京主力"
            await page.wait_for_function("() => decodeURIComponent(window.location.search).includes('东京主力')")
            assert "东京主力" in unquote(await page.evaluate("() => window.location.search"))
            assert await page.locator("text=东京主力号").is_visible()
            await page.locator("text=纽约测试号").wait_for(state="hidden", timeout=5000)
            await env_search.fill("")
            await page.locator("text=纽约测试号").wait_for(state="visible", timeout=5000)

            # 2. ProfileEditDialog -> trigger toggle, outside-click focus, Dialog IME Escape, and Proxy SearchableSelect IME
            await page.click(f'[data-testid="env-action-edit-{prof_tokyo.profile_id}"]')
            await page.wait_for_selector('[data-testid="profile-form"]', timeout=5000)
            proxy_trigger = page.locator('[data-testid="profile-form-proxy"] button[role="combobox"]')

            # Second click on open trigger closes cleanly; outside click onto name input keeps focus on name input
            await proxy_trigger.click()
            await page.locator('[role="listbox"]').wait_for(state="visible", timeout=5000)
            await proxy_trigger.click()
            await page.locator('[role="listbox"]').wait_for(state="hidden", timeout=5000)
            await proxy_trigger.click()
            await page.locator('[role="listbox"]').wait_for(state="visible", timeout=5000)
            await page.click('[data-testid="profile-form-name"]')
            await page.locator('[role="listbox"]').wait_for(state="hidden", timeout=5000)
            assert await page.evaluate("() => document.activeElement?.getAttribute('data-testid')") == "profile-form-name"

            # Composing Escape inside TimezoneCombobox when its own list is closed must NOT close ProfileEditDialog
            tz_input = page.locator('[data-testid="profile-form-timezone"]')
            await tz_input.click()
            await page.keyboard.press("Escape")
            await page.locator('[data-testid="profile-form-timezone-listbox"]').wait_for(state="hidden", timeout=5000)
            await tz_input.evaluate("el => el.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true, data: '' }))")
            await _ime_composing_key(tz_input, "Escape")
            assert await page.locator('[data-testid="profile-form"]').is_visible()
            await tz_input.evaluate("el => el.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: '' }))")

            await proxy_trigger.click()

            proxy_search = page.locator('[role="dialog"] input[type="search"], [data-radix-popper-content-wrapper] input[type="search"]').last
            await proxy_search.wait_for(state="visible", timeout=5000)
            await page.wait_for_function(
                "() => document.activeElement?.tagName === 'INPUT' && document.activeElement.getAttribute('type') === 'search'"
            )
            await proxy_search.evaluate("el => { window.__imeBlurCount = 0; el.addEventListener('blur', () => { window.__imeBlurCount += 1; }); }")

            await proxy_search.evaluate("el => el.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true, data: '' }))")
            await _ime_compose_step(proxy_search, "r")
            await page.wait_for_timeout(80)
            await _ime_compose_step(proxy_search, "riben")
            await _ime_composing_key(proxy_search, "ArrowDown")
            await _ime_composing_key(proxy_search, "Enter")
            await _ime_composing_key(proxy_search, "Escape")

            assert await page.evaluate("() => window.__imeBlurCount") == 0
            assert await page.evaluate("() => document.activeElement?.getAttribute('type')") == "search"
            assert await page.get_by_role("option", name="🇯🇵 日本实验性 IEPL 专线 1").is_visible()
            assert await page.get_by_role("option", name="🇺🇸 美国洛杉矶专线").is_visible()

            await _ime_commit(proxy_search, "日本")
            await page.get_by_role("option", name="🇺🇸 美国洛杉矶专线").wait_for(state="hidden", timeout=5000)
            assert await page.evaluate("() => window.__imeBlurCount") == 0
            assert await page.evaluate("() => document.activeElement?.getAttribute('type')") == "search"

            opt_jp2 = page.get_by_role("option", name="🇯🇵 日本东京住宅 2")
            await opt_jp2.hover()
            assert await page.evaluate("() => window.__imeBlurCount") == 0
            assert await page.evaluate("() => document.activeElement?.getAttribute('type')") == "search"

            await page.keyboard.press("ArrowUp")
            await page.keyboard.press("ArrowDown")
            await page.keyboard.press("Enter")
            await page.locator('[role="listbox"]').wait_for(state="hidden", timeout=5000)

            await page.click('[data-testid="profile-form-submit"]')
            await page.locator('[data-testid="profile-form"]').wait_for(state="hidden", timeout=5000)
            assert app.hub.store.profiles[prof_tokyo.profile_id].proxy_id == prx_jp_2.proxy_id
            assert page_errors == []
        finally:
            await context.close()
            await browser.close()
            await pw.stop()
            server.should_exit = True
            thread.join(timeout=5.0)
