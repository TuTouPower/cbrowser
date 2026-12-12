# Task spec

## 背景

- 现象：`tests/e2e/test_p192_real_browser_ui_e2e.py::test_p192_real_chromium_login_canvas_input_audio_and_downloads_e2e` 在第 335 行稳定失败（`ValueError: invalid literal for int() with base 10: ''`），`[data-testid="sess-diag-frames-decoded"]` 的 `.inner_text()` 返回空字符串。
- 影响：真实无头/桌面 Chromium 下，所有使用 `RollingNumber` 包裹的数值显示（`diagnostics_overlay.tsx`、`SessionStagePanel.tsx`、`window_picker.tsx`、`ExtensionLibrarySection.tsx`、`SettingsDialog.tsx`、`ProxyTable.tsx`、`ProxyListPage.tsx`、`ProxyFormDialog.tsx`、`ProfileAutomationTab.tsx` 等）均将数字渲染在自定义元素 `<number-flow-react>` 内部，light DOM `innerText` / `textContent` 为空，阻断 `tests/e2e/test_p192_real_browser_ui_e2e.py` 及标准文本/可访问性读取。
- 根因：提交 `35a7eea6` 在 `src/frontend/src/shared/ui/MotionPrimitives.tsx`（第 144-196 行）实现 `RollingNumber` 时，以 `IS_JSDOM` 分叉逻辑仅在 JSDOM 走明文 `<span>` 回退，而在真实浏览器渲染 `@number-flow/react` 的 `<NumberFlow>`；`@number-flow/react/dist/NumberFlow-client-BGPmzcXX.mjs` 第 101-104 行在 `BROWSER=true` 时显式向 light DOM 写入空字符串 `__html: ''`，数字仅存于自定义元素内部 Shadow DOM。全仓 `RollingNumber` 引用点均通过上述搜索定位并列于影响范围，已扫无第二套数字滚动原语实现。
- 测试缺口：`MotionPrimitives.test.tsx` 仅在 JSDOM 下命中 `<span>` 回退分支导致漏检；修复后需同时在真实 Chromium（`test_p192_real_browser_ui_e2e.py`）和单元层验证 `innerText` / 数字可读性与动效行为。
- 线索：无（`env PYTHONPATH=src/backend:tests/fixtures pytest -q tests/e2e/test_p192_real_browser_ui_e2e.py` 直接稳定复现）
