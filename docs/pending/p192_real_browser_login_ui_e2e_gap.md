---
pid: "p192"
slug: "real_browser_login_ui_e2e_gap"
status: "closed"
resolution: "resolved"
reason: "已为生产 ApiClient/ProfileEventsClient 强制绑定 globalThis.fetch 宿主并补齐单测（100 files/814 passed），修复 DiagnosticsOverlay 重新打开时原生画布遥测滞后缺陷，并补齐加载生产 dist 产物的真实 Chromium 全链路 UI E2E（tests/e2e/test_p192_real_browser_ui_e2e.py 实跑通过）"
fix_ref: "346b945"
---
# p192 真实浏览器登录与UI端到端测试缺失

- 现象：重构上线后，真实 Chrome 浏览器打开登录页输入正确管理员密码提交，直接报 `Failed to execute 'fetch' on 'Window': Illegal invocation`，未能发出登录请求；而全量前端单测与后端协议 E2E 均显示通过。
- 影响：所有基于默认 `SingleCoreApiClient`（未注入自定义 `fetchImpl`）的真实浏览器请求（登录、列表、SSE 等）；已修复 `src/frontend/src/next_workbench/api_client.ts`（commit `27e1d8d`），并已全量扫描 `src/frontend/src/next_workbench/` 确认无其他未绑定 `fetch` 位点。
- 根因：三层盲区叠加：（1）前端单测构造 `SingleCoreApiClient` 时全部显式传入 `fetchImpl: stubFetch`，未命中默认 `fetch` 分支；（2）Vitest/Node（undici）的 `fetch` 不校验宿主 `this === window`，与真实浏览器 WebIDL 行为不一致；（3）上线验证仅用 Python 协议脚本打后端 HTTPS/WSS 接口，未用真实 Chromium 加载打包产物走完整 UI 登录与核心交互闭环。
- 测试缺口：单测已补严格 `this === globalThis` 回归断言（`src/frontend/src/next_workbench/next_frontend.test.tsx`）；但仍缺少面向真实打包产物 + 真实 Chromium 的登录、主视图渲染与核心交互冒烟 E2E，需补充真实浏览器端到端门禁覆盖登录与主要页面加载。
- 线索：`src/frontend/src/next_workbench/api_client.ts`（commit `27e1d8d` 修复）；`src/frontend/src/next_workbench/next_frontend.test.tsx`。
- 处理：346b945；resolution=resolved；reason=已为生产 ApiClient/ProfileEventsClient 强制绑定 globalThis.fetch 宿主并补齐单测（100 files/814 passed），修复 DiagnosticsOverlay 重新打开时原生画布遥测滞后缺陷，并补齐加载生产 dist 产物的真实 Chromium 全链路 UI E2E（tests/e2e/test_p192_real_browser_ui_e2e.py 实跑通过）
