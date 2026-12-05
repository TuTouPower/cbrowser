"""Real-browser UI & HTTP E2E verification for t131.

Verifies against the real single-core ASGI application (`create_asgi_app` + `uvicorn`)
serving the fresh production Vite bundle (`src/frontend/dist`) inside headless Chromium:
1. AC-001: Static hosting HTTP cache contract (`GET` & `HEAD`, `/assets/*` `immutable`,
   `/` & SPA fallback `no-cache, must-revalidate` + strong `ETag` + `If-None-Match -> 304`).
2. AC-002..AC-005: Real browser login -> `/environments` -> `ProfileEditDialog` showing:
   - Proxy status suffix (`46ms`),
   - Direct `inferred_timezone` (`Asia/Tokyo`) display in `TimezoneCombobox` when following proxy,
   - Strict `locale` independence (`中文 (zh-CN)` preserved when selecting a JP proxy),
   - Zero redundant alignment banner or effective-timezone subtext,
   - Persistent symmetric dual buttons (`保存修改` + `保存并启动` when stopped -> atomic
     `POST /api/v1/profiles/{id}/restart` -> `保存修改` + `保存并重启` when running),
   - Zero bottom-left clipboard toast (`剪贴板访问将按需请求`) and zero uncaught page errors.
"""

from __future__ import annotations

import asyncio
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pytest
import uvicorn
from e2e_env import require_e2e_env
from playwright.async_api import Page

from cbrowser.next_core import (
    ProxyObservation,
    create_asgi_app,
)
from tests.e2e.test_p192_real_browser_ui_e2e import (
    FRONTEND_DIST,
    REPO_ROOT,
    SimulatedDesktopBackend,
    _free_tcp_port,
    _launch_real_browser,
)

pytestmark = [pytest.mark.serial]


@pytest.mark.e2e_images()
@pytest.mark.asyncio
async def test_t131_real_chromium_static_cache_proxy_timezone_and_dual_save_restart_e2e() -> None:
    from scripts.verify_frontend_dist import verify_frontend_build_freshness

    assert (FRONTEND_DIST / "index.html").is_file()
    verify_frontend_build_freshness(FRONTEND_DIST, REPO_ROOT / "src" / "frontend")

    port = _free_tcp_port()
    origin = f"http://127.0.0.1:{port}"
    admin_pw = "t131-real-browser-secret"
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
        prx = app.hub.store.upsert_proxy(
            name="🇯🇵 日本实验性 IEPL 专线 1",
            scheme="http",
            host="127.0.0.1",
            port=21001,
            region_label="JP",
        )
        app.hub.store.record_proxy_observation(
            prx.proxy_id,
            ProxyObservation(
                status="ok",
                endpoint_fingerprint=prx.endpoint_fingerprint,
                credential_revision=prx.credential_revision,
                egress_ip="1.1.1.1",
                country_code="JP",
                country_name="Japan",
                city="Tokyo",
                latency_ms=46,
                observed_at="2026-01-01T00:00:00+00:00",
            ),
        )
        prof = app.hub.store.create_profile(
            name="176",
            locale="zh-CN",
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
            # 1. Static HTTP caching contract over real TCP socket (GET, HEAD, ETag, 304)
            asset_js = next((FRONTEND_DIST / "assets").glob("index-*.js")).name
            async with httpx.AsyncClient(base_url=origin, trust_env=False) as hc:
                r_root = await hc.get("/")
                assert r_root.status_code == 200
                assert r_root.headers.get("cache-control") == "no-cache, must-revalidate"
                etag = r_root.headers.get("etag")
                assert etag and etag.startswith('"')
                r_304 = await hc.get("/", headers={"If-None-Match": etag})
                assert r_304.status_code == 304
                assert r_304.content == b""
                r_head = await hc.head("/environments")
                assert r_head.status_code == 200
                assert r_head.content == b""
                assert r_head.headers.get("cache-control") == "no-cache, must-revalidate"
                r_asset = await hc.get(f"/assets/{asset_js}")
                assert r_asset.status_code == 200
                assert r_asset.headers.get("cache-control") == "public, max-age=31536000, immutable"

            # 2. Real Chromium UI: login -> /environments -> ProfileEditDialog on stopped profile
            page: Page = await context.new_page()
            page_errors: list[str] = []
            restart_statuses: list[int] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on(
                "response",
                lambda resp: restart_statuses.append(resp.status)
                if urlparse(resp.url).path == f"/api/v1/profiles/{profile_id}/restart"
                else None,
            )

            await page.goto(f"{origin}/login", wait_until="domcontentloaded")
            await page.fill('[data-testid="login-password"]', admin_pw)
            await page.click('[data-testid="login-submit"]')
            await page.wait_for_selector('[data-testid="env-table"]', timeout=10000)

            await page.click(f'[data-testid="env-action-edit-{profile_id}"]')
            dialog = page.locator('[data-testid="env-edit-dialog"]')
            await dialog.wait_for(state="visible", timeout=5000)

            # Stopped profile persistently renders dual buttons: 保存修改 + 保存并启动
            save_btn = dialog.locator('[data-testid="profile-form-submit"]')
            action_btn = dialog.locator('[data-testid="profile-form-submit-restart"]')
            assert (await save_btn.inner_text()).strip() == "保存修改"
            assert (await action_btn.inner_text()).strip() == "保存并启动"

            # Proxy dropdown displays 46ms status suffix; selecting JP proxy fills Asia/Tokyo while keeping zh-CN
            await dialog.locator('[data-testid="profile-form-proxy"] [role="combobox"]').click()
            jp_opt = page.get_by_role("option", name=re.compile(r"日本实验性 IEPL 专线 1"))
            await jp_opt.wait_for(state="visible", timeout=5000)
            assert "46ms" in (await jp_opt.inner_text())
            await jp_opt.click()

            tz_input = dialog.locator('[data-testid="profile-form-timezone"]')
            assert await tz_input.input_value() == "Asia/Tokyo"
            locale_text = await dialog.locator('[data-testid="profile-form-locale"]').inner_text()
            assert "中文" in locale_text
            assert await dialog.locator('[data-testid="profile-form-alignment-summary"]').count() == 0
            assert await dialog.locator('[data-testid="profile-form-effective-timezone"]').count() == 0
            assert "已按代理" not in (await dialog.inner_text())

            # Click 保存并启动 -> invokes atomic POST /api/v1/profiles/{id}/restart and starts profile
            await action_btn.click()
            await dialog.wait_for(state="hidden", timeout=10000)
            assert 200 in restart_statuses
            assert app.hub.store.profiles[profile_id].runtime.observed_state == "running"

            # Reopen edit dialog on running profile -> primary button now shows 保存并重启
            await page.click(f'[data-testid="env-action-edit-{profile_id}"]')
            await dialog.wait_for(state="visible", timeout=5000)
            assert (await dialog.locator('[data-testid="profile-form-submit-restart"]').inner_text()).strip() == "保存并重启"
            await dialog.locator('[data-testid="profile-form-name"]').fill("176-restarted")
            await dialog.locator('[data-testid="profile-form-submit-restart"]').click()
            await dialog.wait_for(state="hidden", timeout=10000)
            assert restart_statuses.count(200) == 2
            assert app.hub.store.profiles[profile_id].name == "176-restarted"
            assert "剪贴板访问将按需请求" not in (await page.inner_text("body"))
            assert page_errors == [], f"Uncaught browser errors detected: {page_errors}"
        finally:
            await context.close()
            await browser.close()
            await pw.stop()
            server.should_exit = True
            thread.join(timeout=5.0)


@pytest.mark.e2e_images("CBROWSER_CORE_IMAGE")
@pytest.mark.asyncio
async def test_t131_real_core_container_static_cache_and_purified_api_e2e() -> None:
    env = require_e2e_env("CBROWSER_CORE_IMAGE", docker=True)
    core_image = env["CBROWSER_CORE_IMAGE"]

    allowed_origin = "http://127.0.0.1:8080"
    cname = f"cbrowser-e2e-t131-{secrets.token_hex(4)}"
    admin_pw = f"t131_adm_{secrets.token_urlsafe(12)}"

    with tempfile.TemporaryDirectory() as tmp:
        tpath = Path(tmp)
        data_dir = tpath / "data"
        for sub in ("state", "auth", "storage", "vault", "artifacts"):
            (data_dir / sub).mkdir(parents=True)
            os.chmod(data_dir / sub, 0o777)
        pw_file = tpath / "admin_password"
        pw_file.write_text(admin_pw, encoding="utf-8")
        os.chmod(pw_file, 0o644)

        subprocess.run(
            [
                "docker",
                "run",
                "-d",
                "--rm",
                "--name",
                cname,
                "--label",
                "com.cbrowser.gate-run=1",
                "--read-only",
                "--tmpfs",
                "/tmp:rw,size=128m",
                "-p",
                "127.0.0.1::8080",
                "-e",
                f"CBROWSER_ALLOWED_ORIGIN={allowed_origin}",
                "-v",
                f"{data_dir}/state:/data/state:rw",
                "-v",
                f"{data_dir}/auth:/data/auth:rw",
                "-v",
                f"{data_dir}/storage:/data/storage:rw",
                "-v",
                f"{data_dir}/vault:/data/vault:rw",
                "-v",
                f"{data_dir}/artifacts:/data/artifacts:rw",
                "-v",
                f"{pw_file}:/run/secrets/admin_password:ro",
                core_image,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        try:
            port_out = subprocess.check_output(
                ["docker", "port", cname, "8080/tcp"],
                text=True,
            ).strip()
            host_port = int(port_out.splitlines()[0].rsplit(":", 1)[1])
            base_url = f"http://127.0.0.1:{host_port}"
            async with httpx.AsyncClient(base_url=base_url, trust_env=False, timeout=5.0) as hc:
                deadline = time.monotonic() + 15.0
                healthy = False
                while time.monotonic() < deadline:
                    try:
                        rh = await hc.get("/api/v1/health")
                        if rh.status_code == 200 and rh.json().get("status") == "ok":
                            healthy = True
                            break
                    except httpx.HTTPError:
                        await asyncio.sleep(0.2)
                assert healthy, "cbrowser-core container did not become healthy"

                # AC-001 inside real read-only Docker container
                r_root = await hc.get("/")
                assert r_root.status_code == 200
                assert r_root.headers.get("cache-control") == "no-cache, must-revalidate"
                etag = r_root.headers.get("etag")
                assert etag
                assert (await hc.get("/", headers={"If-None-Match": etag})).status_code == 304
                assert (await hc.head("/")).status_code == 200

                m = re.search(r'/assets/index-[^"]+\.js', r_root.text)
                assert m is not None
                r_js = await hc.get(m.group(0))
                assert r_js.status_code == 200
                assert r_js.headers.get("cache-control") == "public, max-age=31536000, immutable"

                # Login + purified Profile & Proxy contract inside real container
                r_login = await hc.post(
                    "/api/v1/auth/login",
                    json={"password": admin_pw},
                    headers={"Origin": allowed_origin},
                )
                assert r_login.status_code == 200
                csrf = hc.cookies.get("cbrowser_csrf")
                assert csrf
                write_hdrs = {"Origin": allowed_origin, "X-CSRF-Token": csrf}

                r_prx = await hc.post(
                    "/api/v1/proxies",
                    json={"name": "🇯🇵 Tokyo", "proxy_url": "http://127.0.0.1:21001"},
                    headers=write_hdrs,
                )
                assert r_prx.status_code == 201
                assert r_prx.json()["inferred_timezone"] == "Asia/Tokyo"

                r_prof = await hc.post(
                    "/api/v1/profiles",
                    json={"name": "ContainerPure", "locale": "zh-CN"},
                    headers=write_hdrs,
                )
                assert r_prof.status_code == 201
                body = r_prof.json()
                for retired in ("geoip", "include_cjk_fonts", "identity_guard"):
                    assert retired not in body
        finally:
            subprocess.run(["docker", "rm", "-f", cname], capture_output=True, check=False)
