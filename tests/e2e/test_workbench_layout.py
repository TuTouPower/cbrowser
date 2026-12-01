"""Six real Profile desktops in one production workbench, including clipboard ownership."""

from __future__ import annotations

import asyncio
import json
from functools import partial
from pathlib import Path

import pytest
from frontend_app_probe.harness import FrontendAppTopologyHarness
from gateway_probe.browser_oracle import browser_eval
from playwright.async_api import Page, async_playwright
from wait import poll_until

pytestmark = [
    pytest.mark.serial,
    pytest.mark.e2e_images(
        "CBROWSER_API_TEST_IMAGE",
        "CBROWSER_CADDY_TEST_IMAGE",
        "CBROWSER_GATEWAY_IMAGE",
        "CBROWSER_RUNTIME_TEST_IMAGE",
        "CBROWSER_STREAM_TEST_IMAGE",
        "CBROWSER_SUPERVISOR_TEST_IMAGE",
    ),
]

COLORS = ["#b33545", "#378548", "#3156aa", "#b45e23", "#7840b3", "#187f8d"]
PANES = '[data-testid="wb-pane"]'
MEDIA_PAGE = """<!doctype html><meta charset="utf-8">
<style>html,body{margin:0;height:100%;background:COLOR}
textarea{position:absolute;left:8%;top:15%}button{position:absolute;right:2%;bottom:3%;width:12%;height:12%}
i{position:absolute;left:5%;bottom:10%;font:24px sans-serif}</style>
<textarea id="probe_input" autofocus></textarea><i></i><button onclick="this.dataset.hit='yes'">edge</button>
<script>let n=0;setInterval(()=>document.querySelector('i').textContent='LABEL '+ ++n,110)</script>"""


async def seed(harness):
    windows = []
    async with await harness.api_client() as api:
        for i, color in enumerate(COLORS):
            name = f"Workbench {i + 1}"
            response = await api.post(
                "/api/v1/profiles",
                json={
                    "name": name,
                    "geoip": False,
                    "clipboard_sync": i != 2,
                    "screen_width": 960,
                    "screen_height": 640,
                },
            )
            response.raise_for_status()
            pid = response.json()["id"]
            await harness.set_desired_state(pid, "running")
            await harness.wait_runtime(pid, observed="running")
            roles = harness.role_container_names(pid)
            browser = roles.get("browser")
            assert browser, f"Browser container missing for {pid}: {roles}"
            target = await asyncio.to_thread(
                browser_eval,
                browser,
                "document.title",
                None,
                MEDIA_PAGE.replace("COLOR", color).replace("LABEL", name),
            )
            # On-demand media creates Stream only when a Viewer connects;
            # clipboard oracles resolve the Stream container at use time.
            windows.append((pid, name, browser, None, target["target_id"]))
    return windows


async def remote(window, expression):
    result = await asyncio.to_thread(browser_eval, window[2], expression, window[4])
    return result["value"]


async def decoded(page, ids):
    return await page.evaluate(
        """async ids => Object.fromEntries(await Promise.all(ids.map(async id => {
      const frame = [...document.querySelectorAll('[data-testid="wb-pane"]')].find(el=>el.dataset.profile===id)?.querySelector('iframe');
      const s = await frame?.contentWindow?.__getWebRTCStats?.();
      return [id, s?.connected ? s?.video?.framesDecoded ?? 0 : 0];
    })))""",
        ids,
    )


async def advancing(page, ids):
    before = await decoded(page, ids)
    return await poll_until(
        lambda: decoded(page, ids),
        lambda now: all(now[i] > before[i] for i in ids),
        timeout=55,
        interval=0.3,
        description="all selected streams decoding",
    )


def pane(page, pid):
    return page.locator(f'{PANES}[data-profile="{pid}"]')


async def choose_preset(page, name):
    await page.get_by_test_id("wb-layout").click()
    await page.get_by_role("button", name=name, exact=True).click()


async def refs(page, capture=False):
    return await page.locator(PANES).evaluate_all(
        """(panes, capture) => {
      if (capture) window.wbTestPeers = new Map();
      return panes.filter(pane => {
        const win = pane.querySelector('iframe')?.contentWindow;
        if (capture) window.wbTestPeers.set(pane.dataset.profile,[win?.document,win?.__activePC]);
        const [doc,pc] = window.wbTestPeers.get(pane.dataset.profile) ?? [];
        return win && doc===win.document && pc && pc===win.__activePC;
      }).map(p=>p.dataset.profile);
    }""",
        capture,
    )


async def focus_viewer(page, pid):
    await pane(page, pid).locator("iframe").evaluate("f=>f.focus()")
    await pane(page, pid).frame_locator("iframe").locator("#overlayInput").focus()


async def remote_clipboard_matches(harness, window, expected):
    script = (
        "import sys; from selkies.input_handler import _X11ClipboardMonitor; "
        "c=_X11ClipboardMonitor(); v,m=c.read(False); c.close(); sys.exit(0 if v==sys.argv[1] else 1)"
    )
    roles = harness.container_names(window[0])
    assert roles is not None, f"Stream container missing for {window[1]}"
    container = harness.docker_client.containers.get(roles[1])
    result = await asyncio.to_thread(
        container.exec_run, ["python3", "-c", script, expected]
    )
    assert result.exit_code in (0, 1) and not result.output, (
        "X11 clipboard oracle failed"
    )
    return result.exit_code == 0


async def copy_remote(window, marker):
    assert await remote(
        window,
        f"""(() => {{
      const e=document.querySelector('textarea'); e.value={json.dumps(marker)}; e.focus(); e.select();
      return document.execCommand('copy');
    }})()""",
    )


async def clipboard_checks(page: Page, harness, windows):
    async def host_matches(marker):
        return await page.evaluate(
            "async v=>(await navigator.clipboard.readText())===v", marker
        )

    for i in (0, 1):
        win = windows[i]
        await pane(page, win[0]).get_by_test_id("wb-activate").click()
        to_remote = f"workbench-host-{i}"
        await page.evaluate("v=>navigator.clipboard.writeText(v)", to_remote)
        await focus_viewer(page, win[0])
        await poll_until(
            partial(remote_clipboard_matches, harness, win, to_remote),
            bool,
            timeout=10,
            interval=0.25,
            description=f"host clipboard to focused {win[1]}",
        )
        marker = f"workbench-remote-{i}"
        await copy_remote(win, marker)
        await poll_until(
            partial(host_matches, marker),
            bool,
            timeout=10,
            interval=0.15,
            description="focused Profile clipboard to host",
        )
        await copy_remote(windows[1 - i], "workbench-background-copy")
        # Cover the remote clipboard monitor's polling interval using a real positive barrier.
        await poll_until(
            partial(
                remote_clipboard_matches,
                harness,
                windows[1 - i],
                "workbench-background-copy",
            ),
            bool,
            timeout=8,
            interval=0.2,
            description="background copy arrived in its own X11",
        )
        assert await host_matches(marker)

    disabled = windows[2]
    await page.wait_for_function(
        """id=>[...document.querySelectorAll('[data-testid=wb-pane]')].find(p=>p.dataset.profile===id)?.querySelector('iframe')?.contentWindow.clipboard_enabled===false""",
        arg=disabled[0],
    )
    await pane(page, disabled[0]).get_by_test_id("wb-activate").click()
    await page.evaluate("navigator.clipboard.writeText('workbench-off-host')")
    await focus_viewer(page, disabled[0])
    assert not await remote_clipboard_matches(harness, disabled, "workbench-off-host")
    await copy_remote(disabled, "workbench-off-remote")
    await poll_until(
        lambda: remote_clipboard_matches(harness, disabled, "workbench-off-remote"),
        bool,
        timeout=8,
        interval=0.2,
        description="disabled Profile has its local copied text",
    )
    assert await host_matches("workbench-off-host")


@pytest.mark.asyncio
async def test_six_profile_workbench(tmp_path: Path):
    harness = FrontendAppTopologyHarness(tmp_path / "workbench")
    await harness.start()
    try:
        windows = await seed(harness)
        async with await harness.api_client() as api:
            preference = await api.patch(
                "/api/v1/settings", json={"theme": "system", "locale": "zh"}
            )
            preference.raise_for_status()
        ids = [w[0] for w in windows]
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                channel="chrome",
                headless=True,
                args=[
                    "--ignore-certificate-errors",
                    "--autoplay-policy=no-user-gesture-required",
                ],
            )
            context = await browser.new_context(
                ignore_https_errors=True,
                viewport={"width": 1440, "height": 900},
                locale="zh-CN",
                color_scheme="light",
                permissions=["clipboard-read", "clipboard-write"],
            )
            page = await context.new_page()
            await page.goto(harness.origin + "/login")
            await page.get_by_test_id("login-password").fill(harness.admin_password)
            await page.get_by_test_id("login-submit").click()
            await page.wait_for_url(harness.origin + "/")
            await page.goto(harness.origin + "/session")
            await page.get_by_role("link", name=windows[0][1], exact=False).click()
            await advancing(page, ids[:1])
            assert await refs(page, True) == ids[:1]
            await page.get_by_test_id("wb-picker").click()
            assert await page.get_by_role(
                "checkbox", name=windows[0][1], exact=True
            ).is_checked()
            for win in windows:
                await page.get_by_role("checkbox", name=win[1], exact=True).check()
            await page.get_by_test_id("wb-open").click()
            await advancing(page, ids)
            assert set(await refs(page, True)) == set(ids)
            viewer_ids = await page.locator(
                PANES
            ).evaluate_all("""panes =>
              Promise.all(panes.map(async p => (await p.querySelector('iframe').contentWindow.__getWebRTCStats())?.tab_id))""")
            assert all(viewer_ids) and len(set(viewer_ids)) == len(ids)
            for i, win in enumerate(windows):
                pixel = (
                    await pane(page, win[0])
                    .locator("iframe")
                    .evaluate("""f => {
                  const v=f.contentDocument.querySelector('video'), c=document.createElement('canvas');
                  c.width=c.height=1; const ctx=c.getContext('2d');
                  ctx.drawImage(v,v.videoWidth*.55,v.videoHeight*.7,1,1,0,0,1,1);
                  return [...ctx.getImageData(0,0,1,1).data];
                }""")
                )
                rgb = bytes.fromhex(COLORS[i][1:])
                assert max(abs(a - b) for a, b in zip(pixel, rgb)) < 25, (win[1], pixel)

            for i in (0, 1):
                await remote(windows[i], "document.querySelector('textarea').focus()")
                await focus_viewer(page, ids[i])
                await page.keyboard.press(f"Digit{i + 1}")
            for i in (0, 1):
                assert await remote(
                    windows[i], "document.querySelector('textarea').value"
                ) == str(i + 1)
            first = pane(page, ids[0]).locator("iframe")
            second = pane(page, ids[1]).locator("iframe")
            for iframe in (first, second):
                await iframe.evaluate("""f => {
                  const w=f.contentWindow;
                  w.wbWheelCount=0;
                  w.addEventListener('wheel',()=>w.wbWheelCount++,true);
                }""")
            wheel_count = "f=>f.contentWindow.wbWheelCount"
            await focus_viewer(page, ids[0])
            await second.hover()
            remote_wheels = await second.evaluate(wheel_count)
            await page.mouse.wheel(0, 120)
            await first.hover()
            before_wheel = await first.evaluate(wheel_count)
            await page.mouse.wheel(0, 120)
            await poll_until(
                lambda: first.evaluate(wheel_count),
                lambda n: n > before_wheel,
                timeout=4,
                description="wheel in active viewer",
            )
            assert await second.evaluate(wheel_count) == remote_wheels
            await focus_viewer(page, ids[0])
            frame = pane(page, ids[0]).frame_locator("iframe").locator("#overlayInput")
            await frame.evaluate("""el => {
                const w=el.ownerDocument.defaultView;
                w.wbImeEvents=[];
                for(const type of ['compositionstart','compositionupdate','compositionend','input','textInput']){
                  el.ownerDocument.addEventListener(type,e=>w.wbImeEvents.push([type,e.isTrusted,e.target.id]),true);
                }
            }""")
            cdp = await context.new_cdp_session(page)
            await cdp.send(
                "Input.imeSetComposition",
                {"text": "wen", "selectionStart": 3, "selectionEnd": 3},
            )
            await asyncio.sleep(0.2)
            await cdp.send("Input.insertText", {"text": "中文"})
            try:
                await poll_until(
                    partial(
                        remote, windows[0], "document.querySelector('textarea').value"
                    ),
                    lambda v: v == "1中文",
                    timeout=8,
                    interval=0.2,
                    description="IME commit in focused pane",
                )
            except TimeoutError as e:
                facts = await frame.evaluate("""el => {
                  const w=el.ownerDocument.defaultView;
                  return {focused:el.ownerDocument.hasFocus(),events:w.wbImeEvents,
                    commits:w.__sentDataChannelMessages.filter(m=>typeof m==='string' && m.startsWith('co,end,')).length};
                }""")
                raise AssertionError(f"IME input evidence: {facts}") from e
            finally:
                await cdp.detach()
            assert await frame.evaluate("""el => {
                const w=el.ownerDocument.defaultView;
                return w.wbImeEvents.some(([type,trusted])=>type==='compositionstart' && trusted)
                  && w.__sentDataChannelMessages.includes('co,end,中文');
            }""")
            assert (
                await remote(windows[1], "document.querySelector('textarea').value")
                == "2"
            )
            await clipboard_checks(page, harness, windows)
            for name in ("左三右三", "一行六窗", "上三下三"):
                await choose_preset(page, name)
            await page.get_by_test_id("wb-zoom").click()
            await page.get_by_test_id("wb-zoom").click()
            await page.get_by_test_id("wb-layout").click()
            await page.get_by_role("button", name="自定义布局").click()
            await page.get_by_role("button", name="移到右侧").click()
            await page.get_by_role("button", name="应用", exact=True).click()
            await advancing(page, ids)
            assert set(await refs(page)) == set(ids)
            assert await remote(windows[0], "[screen.width,screen.height]") == [
                960,
                640,
            ]

            # Map an actual host click into a colored remote desktop near its bottom-right edge.
            point = await remote(
                windows[0],
                """(() => {const r=document.querySelector('button').getBoundingClientRect();
              return [(r.x+r.width/2)/screen.width,(screen.height-innerHeight+r.y+r.height/2)/screen.height];})()""",
            )
            offset = (
                await pane(page, ids[0])
                .locator("iframe")
                .evaluate(
                    """(f,[x,y])=>{
              const v=f.contentDocument.querySelector('video'), b=v.getBoundingClientRect(), a=f.getBoundingClientRect();
              const scale=Math.min(b.width/v.videoWidth,b.height/v.videoHeight), w=v.videoWidth*scale,h=v.videoHeight*scale;
              return [a.left+b.left+(b.width-w)/2+x*w,a.top+b.top+(b.height-h)/2+y*h];
            }""",
                    point,
                )
            )
            await page.mouse.click(*offset)
            await poll_until(
                lambda: remote(
                    windows[0], "document.querySelector('button').dataset.hit"
                ),
                lambda v: v == "yes",
                timeout=6,
                interval=0.25,
                description="remote edge target hit",
            )

            # Disconnect one real peer while editing. Keep its position through the edit and reconnect only it.
            await page.get_by_test_id("wb-layout").click()
            await page.get_by_role("button", name="自定义布局").click()
            await (
                pane(page, ids[0])
                .locator("iframe")
                .evaluate("f=>f.contentWindow.__activePC.close()")
            )
            await advancing(page, ids[1:])
            assert set(await refs(page)) == set(ids)
            await page.wait_for_function(
                """id=>{
              const pane=[...document.querySelectorAll('[data-testid=wb-pane]')].find(p=>p.dataset.profile===id);
              return pane?.querySelector('[data-testid=sess-page]')?.dataset.stage==='media_no_frames';
            }""",
                arg=ids[0],
            )
            await page.get_by_role("button", name="交换", exact=True).click()
            await page.get_by_role("button", name="应用", exact=True).click()
            await pane(page, ids[0]).get_by_test_id("wb-actions").click()
            await page.get_by_role("menuitem", name="重连").click()
            await advancing(page, ids)
            assert set(await refs(page)) == set(ids[1:])
            await focus_viewer(page, ids[0])
            await remote(windows[0], "document.querySelector('textarea').select()")
            await page.keyboard.press("Digit9")
            assert (
                await remote(windows[0], "document.querySelector('textarea').value")
                == "9"
            )
            await pane(page, ids[0]).get_by_test_id("wb-actions").click()
            await page.get_by_role("menuitem", name="移出工作台").click()
            await advancing(page, ids[1:])
            assert set(await refs(page)) == set(ids[1:])
            assert (await harness.get_runtime(ids[0]))["observed_state"] == "running"
            await page.locator("html.light").wait_for(state="attached")
            await page.screenshot(path=tmp_path / "five_windows.png")
            await page.emulate_media(color_scheme="dark")
            await page.set_viewport_size({"width": 390, "height": 844})
            await page.get_by_test_id("wb-picker").click()
            await page.get_by_role("checkbox", name=windows[0][1], exact=True).check()
            await page.get_by_test_id("wb-open").click()
            await advancing(page, ids)
            await page.wait_for_function("""() => {
                const canvas=document.querySelector('[data-testid="wb-canvas"]').getBoundingClientRect();
                return Math.abs(canvas.left)<1 && Math.abs(canvas.width-innerWidth)<1 &&
                  [...document.querySelectorAll('[data-testid="sess-page"]')].every(p => p.dataset.stage==="connected");
            }""")
            await page.locator("html.dark").wait_for(state="attached")
            await page.screenshot(path=tmp_path / "narrow_six_windows.png")
            await page.get_by_test_id("wb-layout").click()
            await page.get_by_role("button", name="自定义布局").click()
            await page.get_by_role("button", name="交换", exact=True).click()
            await page.get_by_role("button", name="应用", exact=True).click()
            await pane(page, ids[2]).get_by_test_id("wb-activate").click()
            layout_state = """panes => panes.map(p=>[p.dataset.profile,p.dataset.active,p.style.cssText])"""
            saved_layout = await page.locator(PANES).evaluate_all(layout_state)
            await page.reload()
            await advancing(page, ids)
            assert await page.locator(PANES).evaluate_all(layout_state) == saved_layout

            await refs(page, True)
            await harness.set_desired_state(ids[0], "stopped")
            await harness.wait_runtime(ids[0], observed="stopped")
            await (
                pane(page, ids[0]).get_by_test_id("sess-stage-action-launch").wait_for()
            )
            async with await harness.api_client() as api:
                response = await api.delete(f"/api/v1/profiles/{ids[0]}")
                response.raise_for_status()
            await (
                pane(page, ids[0])
                .get_by_test_id(f"sess-not-found-{ids[0]}")
                .wait_for(timeout=18000)
            )
            await advancing(page, ids[1:])
            assert set(await refs(page)) == set(ids[1:])
            await browser.close()
    finally:
        await harness.cleanup()
