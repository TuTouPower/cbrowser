---
pid: "p207"
slug: "p192_e2e_audio_toggle_snapshot_effect_race"
status: "closed"
resolution: "transferred"
reason: "已核实范围并转交该 task"
fix_ref: "t134"
---
# p207 test_p192 真实浏览器 E2E 静音按钮断言未等待 SessionPane useEffect 快照同步导致 1 帧竞态

- 现象：运行 `tests/e2e/test_p192_real_browser_ui_e2e.py::test_p192_real_chromium_login_canvas_input_audio_and_downloads_e2e` 时，第 318–319 行 `await audio_btn.click()` 后立即同步读取 `await audio_btn.get_attribute("aria-pressed")`，返回 `"false"` 触发断言失败。
- 影响：仅影响 `test_p192_real_browser_ui_e2e.py` 第 318–321 行真实浏览器 E2E 用例的断言时序稳定性；生产界面点击静音按钮后在下一帧正常更新（已扫 `tests/e2e/` 其余用例无同类非重试 `get_attribute` 紧跟被动 `useEffect` 跨组件回传位点）。
- 根因：提交 `5eb11c69`（`t121`）将单/多窗统一为 `SessionPage` + `SessionPane` 架构后，`SessionPane` 内部 `session.toggleAudio()` 更新 `audioMuted` 后经被动 `useEffect`（`session_pane.tsx:216-240`）回调 `handleSnapshotChange` 再驱动父级 `SessionHeader` 重绘；而 `test_p192_real_browser_ui_e2e.py:319` 仍沿用 `t121` 之前的非自动重试 `locator.get_attribute("aria-pressed")`，在第二次渲染提交前读取了旧 DOM 属性。
- 测试缺口：日常非 E2E 门禁未开启 `CBROWSER_RUN_E2E=1`，`t121` 合入时仅跑了 jsdom 组件单测（`fireEvent.click` 在 `act()` 内同步排空被动 effect），未暴露真实浏览器跨帧 `useEffect` 同步延迟；应改用 Playwright 自动重试断言 `expect(audio_btn).to_have_attribute("aria-pressed", "true")`（或从状态源消除跨组件被动 effect 中转）。
- 线索：`PYTHONPATH=.:src/backend:tests/fixtures pytest tests/e2e/test_p192_real_browser_ui_e2e.py -q`
- 处理：t134；resolution=transferred；reason=已核实范围并转交该 task
