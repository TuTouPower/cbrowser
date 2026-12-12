# Task spec

## 背景

单核净室切换期在 `src/frontend/src/next_workbench/` 下曾构建过一套平行原型应用（`CleanSlateApp`、`WorkbenchSessionPage`、`EnvironmentsAndProxiesView`、`api_client.ts`、`streamed_workbench.ts` 与 `clean_slate.html`），但生产入口 `index.html` 实际只复用了其中的 `NativeSurfaceCanvas` 与解码器，其余 6 个原型文件从未挂载；此外，早已被「设置弹窗」替代的旧版 `SettingsPage.tsx` 仅因导出了一个 22 行的字体名称格式化函数而被留在构建图中，曾直接诱发 `t0348` 将新功能误加进死页面、直到用户反馈 `t0363` 才补修的线上事故。需彻底清理前端死应用与寄生孤儿文件。

## 契约区

### 范围

- 将字体集显示名称格式化纯函数 `formatFontSetDisplayName` 从 `SettingsPage.tsx` 迁至独立的共享辅助模块供 `SettingsDialog.tsx` 与 `SessionDetailsPanel.tsx` 复用。
- 删除无人可达的 `src/frontend/src/features/settings/SettingsPage.tsx` 组件及其专属死单测（`SettingsPage.test.tsx`、`SettingsPage.network.test.tsx`）；核对 `a21_settings_contract.test.tsx`，将面向有效设置弹窗的契约断言保留或迁移至 `SettingsDialog` 测试。
- 删除未挂载的平行前端原型与孤儿文件：`src/frontend/clean_slate.html`、`src/frontend/vite.clean_slate.config.ts`、`src/frontend/package.json` 的 `build:clean-slate` 脚本、`src/frontend/src/routes/PlaceholderPage.tsx`、`src/frontend/src/features/browser-session/index.ts`，以及 `src/frontend/src/next_workbench/` 下的 `CleanSlateApp.tsx`、`EnvironmentsAndProxiesView.tsx`、`WorkbenchSessionPage.tsx`、`api_client.ts`、`main_clean_slate.tsx`、`streamed_workbench.ts` 及其专属测试（`next_frontend.test.tsx`、`streamed_workbench.test.ts`）。
- 完整保留生产工作台复用的 `NativeSurfaceCanvas.tsx`、`surface_canvas_decoder.ts` 及其全部画面/音频/全屏与输入测试。
- 按删除死应用测试后的真实活跃前端用例数同步校准 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` 的 `frontend_test` 最小基线。

### 非范围

- 不修改任何线上可达路由（`/`、`/proxies`、`/session`、`/profiles/:id/*`、`/login`）与设置弹窗的视觉样式或交互行为。
- 不修改后端源码或 OpenAPI 契约。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：前端生产构建入口唯一，从主入口出发的静态模块依赖图中不再包含未挂载的平行原型应用、废弃独立设置页或空白占位页面。
- [x] AC-0002：设置弹窗与工作台右侧详情栏的平台字体包名称展示行为与改动前完全一致，`/settings` 旧路由访问仍平滑重定向回环境管理主页。
- [x] AC-0003：1–6 窗统一工作台的原生画布渲染、音频帧解码、键鼠与输入法交互及全屏专注模式相关行为测试全部通过，不受平行原型清理影响。
- [x] AC-0004：前端设计令牌规范检查、严格类型检查、全部活跃组件单元测试及离线生产构建完整性校验均零告警通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/ui_design_system.md
- 附带涉及 spec：`docs/specs/webrtc_remote_display.md`、`docs/specs/gate_verification.md`
- 来源：docs/reviews/review_20261212_211536/review_architecture_simplification.md（问题 D3、3.3）

### 有意不测

- 真实浏览器视觉逐帧比对：本任务仅删除主路由树不可达的死文件并原样抽取纯函数，不改动线上可见组件样式，由现有组件与集成测试充分覆盖。

### 测试策略

- 为抽离出的字体名称格式化纯函数补齐/保留单元测试，确保 `SettingsDialog` 与 `SessionDetailsPanel` 渲染无回归。
- 运行 `npm --prefix src/frontend run design:lint`、`design:check`、`test`、`build` 及全量 `scripts/run_gates.sh` 校验类型、单测与生产包新鲜度。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：删除平行原型测试时需确认其中未包含尚未覆盖在主 `SessionPage` 测试里的 `NativeSurfaceCanvas` 唯一边界断言（如有则迁入保留的画布测试文件）。
- 回退：纯前端静态清理，单提交可一键回退。

### 依赖与约束

- 依赖 `t0369` 先行移除 `SettingsDialog.tsx` 与 `SettingsPage.tsx` 中的桌面能力代码分支；与 `t0370` 在 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` 存在重叠修改面，不可并发执行。

### Finalization 时更新的 blueprint

- `docs/blueprint/frontend.md`：更新前端模块说明，移除对 `CleanSlateApp` 平行入口与旧 `SettingsPage` 的历史提及。
- `docs/blueprint/testing.md`：同步更新 `frontend_test` 真实活跃用例数基线。
