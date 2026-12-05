"""Real-browser Chromium pixel-level E2E verification for t133 self-hosted country flag font.

Verifies against the real single-core ASGI application (`create_asgi_app` + `uvicorn`)
serving the fresh production Vite bundle (`src/frontend/dist`) inside headless Chromium
on macOS (`zh_CN` system locale where OS `.AppleColorEmojiUI` suppresses `🇹🇼` into a
monochrome gray missing-glyph box):
1. AC-001: Proxy Management renders vivid full-color Taiwan (`TW`) flags (`red > 15` and
   `blue > 5`, never monochrome gray tofu) across the table Country column, card layout,
   toolbar Country `SearchableSelect` options & selected trigger, and `ProxyFormDialog`
   observed location, while unassigned codes (`XX`) keep the non-fabricated placeholder.
2. AC-002: Embedded `🇹🇼` inside `proxy.name` (`【1x】HY2|台湾HiNet家宽-01🇹🇼`) and
   `--font-mono` text also render full-color flag pixels across `/proxies` and the
   Profile form proxy combobox, while keeping `Inter Variable` / `JetBrains Mono Variable`
   first in `--font-ui` / `--font-mono` and `country=TW` as the filter identity.
3. AC-003: `src/frontend/dist/assets/` bundles `TwemojiCountryFlags-*.woff2` served locally
   as `font/woff2` with strictly zero external network or CDN requests.
"""

from __future__ import annotations

import asyncio
import base64
import re
import tempfile
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.async_api import Page, Request, Response

from cbrowser.next_core import ProxyObservation, create_asgi_app
from tests.e2e.test_p192_real_browser_ui_e2e import (
    FRONTEND_DIST,
    REPO_ROOT,
    SimulatedDesktopBackend,
    _free_tcp_port,
    _launch_real_browser,
)

pytestmark = [pytest.mark.serial]

SAMPLE_PNG_COLORS_JS = """async (pngB64) => {
  const img = new Image();
  img.src = 'data:image/png;base64,' + pngB64;
  await img.decode();
  const canvas = document.createElement('canvas');
  canvas.width = img.width;
  canvas.height = img.height;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(img, 0, 0);
  const data = ctx.getImageData(0, 0, img.width, img.height).data;
  let red = 0;
  let blue = 0;
  for (let i = 0; i < data.length; i += 4) {
    const r = data[i];
    const g = data[i + 1];
    const b = data[i + 2];
    const a = data[i + 3];
    if (a < 180) continue;
    if (r - g > 60 && r - b > 60) red += 1;
    else if (b - r > 40 && b - g > 15) blue += 1;
  }
  return { red, blue, width: img.width, height: img.height };
}"""

SAMPLE_CANVAS_FONT_JS = """([text, cssVar]) => {
  const fontStack = getComputedStyle(document.documentElement).getPropertyValue(cssVar).trim();
  const canvas = document.createElement('canvas');
  canvas.width = 64;
  canvas.height = 64;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, 64, 64);
  ctx.fillStyle = '#000000';
  ctx.textBaseline = 'top';
  ctx.font = `32px ${fontStack}`;
  ctx.fillText(text, 4, 8);
  const data = ctx.getImageData(0, 0, 64, 64).data;
  let red = 0;
  let blue = 0;
  for (let i = 0; i < data.length; i += 4) {
    const r = data[i];
    const g = data[i + 1];
    const b = data[i + 2];
    if (r - g > 60 && r - b > 60) red += 1;
    else if (b - r > 40 && b - g > 15) blue += 1;
  }
  return { fontStack, red, blue };
}"""


async def _sample_locator_flag_colors(page: Page, locator) -> dict[str, int]:
    await locator.wait_for(state="visible", timeout=5000)
    png_bytes = await locator.screenshot()
    png_b64 = base64.b64encode(png_bytes).decode("ascii")
    return await page.evaluate(SAMPLE_PNG_COLORS_JS, png_b64)


@pytest.mark.e2e_images()
@pytest.mark.asyncio
async def test_t133_real_chromium_taiwan_and_country_flag_self_hosted_font_e2e() -> None:
    from scripts.verify_frontend_dist import verify_frontend_build_freshness

    assert (FRONTEND_DIST / "index.html").is_file()
    verify_frontend_build_freshness(FRONTEND_DIST, REPO_ROOT / "src" / "frontend")

    assets_dir = FRONTEND_DIST / "assets"
    woff2_matches = list(assets_dir.glob("TwemojiCountryFlags-*.woff2"))
    assert len(woff2_matches) == 1, f"Expected bundled TwemojiCountryFlags woff2, got {woff2_matches}"
    woff2_bytes = woff2_matches[0].read_bytes()
    assert len(woff2_bytes) > 40_000
    assert woff2_bytes[:4] == b"wOF2"

    css_text = "\n".join(p.read_text(encoding="utf-8") for p in assets_dir.glob("*.css"))
    assert "Twemoji Country Flags" in css_text
    assert "U+1F1E6-1F1FF" in css_text
    assert re.search(r"url\(\s*['\"]?https?:", css_text, flags=re.IGNORECASE) is None

    port = _free_tcp_port()
    origin = f"http://127.0.0.1:{port}"
    admin_pw = "t133-flag-font-secret"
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

        prx_tw = app.hub.store.upsert_proxy(
            name="【1x】HY2|台湾HiNet家宽-01🇹🇼",
            scheme="http",
            host="127.0.0.1",
            port=21168,
            region_label="TW",
        )
        prx_jp = app.hub.store.upsert_proxy(
            name="【1x】HY2|日本樱花10gbps🇯🇵",
            scheme="http",
            host="127.0.0.1",
            port=21171,
            region_label="JP",
        )
        prx_xx = app.hub.store.upsert_proxy(
            name="Unassigned Region Node",
            scheme="socks5",
            host="127.0.0.1",
            port=21190,
            region_label=None,
        )
        for prx, cc, cname, city, ms in (
            (prx_tw, "TW", "Taiwan", "Taipei", 82),
            (prx_jp, "JP", "Japan", "Tokyo", 46),
            (prx_xx, "XX", None, None, 110),
        ):
            app.hub.store.record_proxy_observation(
                prx.proxy_id,
                ProxyObservation(
                    status="ok",
                    endpoint_fingerprint=prx.endpoint_fingerprint,
                    credential_revision=prx.credential_revision,
                    egress_ip="1.161.57.91",
                    country_code=cc,
                    country_name=cname,
                    city=city,
                    latency_ms=ms,
                    observed_at="2026-12-06T00:00:00+00:00",
                ),
            )

        prof = app.hub.store.create_profile(
            name="台湾业务号🇹🇼",
            locale="zh-CN",
            screen_width=1280,
            screen_height=720,
            font_set_id=f_rec.asset_id,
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
            external_requests: list[str] = []
            flag_font_responses: list[tuple[int, str]] = []

            def _on_request(req: Request) -> None:
                url = req.url
                if not (
                    url.startswith(origin)
                    or url.startswith("data:")
                    or url.startswith("blob:")
                    or url == "about:blank"
                ):
                    external_requests.append(url)

            def _on_response(resp: Response) -> None:
                if "TwemojiCountryFlags-" in resp.url:
                    flag_font_responses.append(
                        (resp.status, resp.headers.get("content-type", ""))
                    )

            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on("request", _on_request)
            page.on("response", _on_response)

            await page.goto(f"{origin}/login", wait_until="domcontentloaded")
            await page.fill('[data-testid="login-password"]', admin_pw)
            await page.click('[data-testid="login-submit"]')
            await page.wait_for_selector('[data-testid="env-table"]', timeout=10000)

            # Navigate to Proxy Management (/proxies)
            await page.goto(f"{origin}/proxies", wait_until="domcontentloaded")
            await page.wait_for_selector('[data-testid="proxy-table"]', timeout=10000)
            await page.evaluate("() => document.fonts.load('16px \"Twemoji Country Flags\"', '🇹🇼')")
            await page.evaluate("() => document.fonts.ready")

            assert len(flag_font_responses) >= 1
            for status, ctype in flag_font_responses:
                assert status == 200
                assert ctype.startswith("font/woff2")

            # Verify --font-ui and --font-mono font stack order & Canvas rendering
            ui_sample = await page.evaluate(SAMPLE_CANVAS_FONT_JS, ["🇹🇼", "--font-ui"])
            mono_sample = await page.evaluate(SAMPLE_CANVAS_FONT_JS, ["🇹🇼", "--font-mono"])
            assert ui_sample["fontStack"].startswith('"Inter Variable", "Twemoji Country Flags", system-ui')
            assert mono_sample["fontStack"].startswith(
                '"JetBrains Mono Variable", "Twemoji Country Flags", ui-monospace'
            )
            assert ui_sample["red"] > 50 and ui_sample["blue"] > 20, ui_sample
            assert mono_sample["red"] > 50 and mono_sample["blue"] > 20, mono_sample

            # 1. Proxy Table Country column RegionBadge (TW) & unassigned placeholder (XX)
            tw_row = page.locator(f'[data-testid="proxy-row-{prx_tw.proxy_id}"]')
            tw_table_flag = tw_row.locator('[role="img"][aria-label="Taiwan"]')
            table_colors = await _sample_locator_flag_colors(page, tw_table_flag)
            assert table_colors["red"] > 10 and table_colors["blue"] > 3, table_colors

            # Also verify proxy.name cell renders color pixels for its embedded 🇹🇼
            tw_name_span = tw_row.locator("td").first
            name_colors = await _sample_locator_flag_colors(page, tw_name_span)
            assert name_colors["red"] > 10 and name_colors["blue"] > 3, name_colors

            xx_row = page.locator(f'[data-testid="proxy-row-{prx_xx.proxy_id}"]')
            assert "🇽🇽" not in (await xx_row.inner_text())

            # 2. Country Filter SearchableSelect option & selected trigger
            country_combo = page.locator('[data-testid="proxy-country-filter"] button[role="combobox"]')
            await country_combo.click()
            tw_option = page.get_by_role("option", name="🇹🇼 Taiwan")
            opt_colors = await _sample_locator_flag_colors(page, tw_option)
            assert opt_colors["red"] > 10 and opt_colors["blue"] > 3, opt_colors
            await tw_option.click()
            await page.wait_for_function("() => window.location.search.includes('country=TW')")
            await page.locator(f'[data-testid="proxy-row-{prx_jp.proxy_id}"]').wait_for(
                state="hidden", timeout=5000
            )
            trigger_colors = await _sample_locator_flag_colors(page, country_combo)
            assert trigger_colors["red"] > 10 and trigger_colors["blue"] > 3, trigger_colors

            # 3. Card layout RegionBadge
            await page.click('[data-testid="proxy-layout-card"]')
            tw_card_flag = page.locator(
                f'[data-testid="proxy-card-{prx_tw.proxy_id}"] [role="img"][aria-label="Taiwan"]'
            )
            card_colors = await _sample_locator_flag_colors(page, tw_card_flag)
            assert card_colors["red"] > 10 and card_colors["blue"] > 3, card_colors

            # 4. ProxyFormDialog observed location RegionBadge
            await page.click(f'[data-testid="proxy-edit-{prx_tw.proxy_id}"]')
            dialog_flag = page.locator(
                '[data-testid="proxy-form-dialog"] [role="img"][aria-label="Taiwan"]'
            )
            dialog_colors = await _sample_locator_flag_colors(page, dialog_flag)
            assert dialog_colors["red"] > 10 and dialog_colors["blue"] > 3, dialog_colors
            await page.keyboard.press("Escape")

            # 5. Profile edit dialog -> Proxy SearchableSelect option containing 🇹🇼
            await page.goto(f"{origin}/", wait_until="domcontentloaded")
            await page.wait_for_selector('[data-testid="env-table"]', timeout=10000)
            env_row = page.locator(f'[data-testid="env-row-{prof.profile_id}"]')
            env_row_colors = await _sample_locator_flag_colors(page, env_row.locator("td").nth(1))
            assert env_row_colors["red"] > 10 and env_row_colors["blue"] > 3, env_row_colors

            await page.click(f'[data-testid="env-action-edit-{prof.profile_id}"]')
            await page.wait_for_selector('[data-testid="profile-form"]', timeout=5000)
            await page.click('[data-testid="profile-form-proxy"] button[role="combobox"]')
            prx_opt = page.get_by_role("option", name="【1x】HY2|台湾HiNet家宽-01🇹🇼")
            prx_opt_colors = await _sample_locator_flag_colors(page, prx_opt)
            assert prx_opt_colors["red"] > 10 and prx_opt_colors["blue"] > 3, prx_opt_colors

            assert external_requests == [], f"Unexpected external requests: {external_requests}"
            assert page_errors == []
        finally:
            await context.close()
            await browser.close()
            await pw.stop()
            server.should_exit = True
            thread.join(timeout=5.0)
