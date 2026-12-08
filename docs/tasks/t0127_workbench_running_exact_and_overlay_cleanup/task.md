# Task spec

## 背景

当前工作台会话入口页（`/session`）请求 `GET /api/v1/profiles/collection?status=running_exact` 获取严格处于运行中（`observed_state == "running"`）的环境，但单核后端 `SingleCoreControlHub._filter_and_sort_profiles` 漏实现了 `running_exact` 分支，将其按字面量与 `observed_state` 比对并全数过滤丢弃，导致已有多个环境运行中时工作台仍显示「当前没有运行中的环境」且右上角窗口选择器为空。同时，已连接会话画面（`stage === "connected"`）左下角仍常驻挂载已退役 Selkies WebRTC 架构的 `ClipboardPermissionHint` 提示框，而原生 `CBSF` 画布从不请求 `clipboard-read` 权限，导致该无关闭入口的提示框永久遮挡远程页面左下角内容。

## 契约区

### 范围

- 修复单核后端 `/api/v1/profiles/collection` 的 `status=running_exact` 过滤契约：
    - 在 `src/backend/cbrowser/next_core/control_server.py`（`_filter_and_sort_profiles`）中显式支持 `status == "running_exact"`，精确匹配归一化后 `observed_state == "running"` 的环境（排除 `"starting"`、`"stopping"`、`"stopped"`、`"error"`），保持 `status == "running"` 包含 `"running"` 与 `"starting"` 的既有桶语义不变。
    - 确保工作台入口页（`SessionEntryPage`）列表及右上角 `<WindowPicker>` 在存在运行中环境时均能真实展示并可进入会话。
- 彻底移除已退役的会话左下角剪贴板权限常驻提示浮层：
    - 移除 `src/frontend/src/features/browser-session/session_pane.tsx` 中的 `<ClipboardPermissionHint />` 挂载点，删除已退役的 `ClipboardPermissionHint.tsx`、`clipboard_bridge.ts` 及其过时单测，并清理 `src/frontend/src/i18n.tsx` 中不再被引用的 `clipboardPermissionPrompt*` / `clipboardPermissionDenied*` 词条。
    - 保持 `NativeSurfaceCanvas` 的按需 `onPaste` 粘贴行为、`clipboard_mode` 隔离门控及右侧详情栏/自动化面板的安全上下文一键复制行为完全不变。

### 非范围

- 不修改 `NativeSurfaceCanvas` 的键盘/粘贴协议或 `SessionDetailsPanel` 的一键复制逻辑。
- 不删除未接入生产路由的 `src/frontend/src/next_workbench/` 早期独立原型文件。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：当存在 `running`、`starting`、`stopped`、`error` 等多态环境时，请求 `GET /api/v1/profiles/collection?status=running_exact` 仅返回 `observed_state == "running"` 的环境及准确 `total`（不包含 `starting`）；请求 `status=running` 仍返回 `running` 与 `starting` 的并集。
- [x] AC-0002：在真实后端集合响应驱动下，`SessionEntryPage`（`/session`）准确列出全部运行中环境并同步供给右上角 `<WindowPicker>`，仅在确实无任何 `running` 环境时才显示空态。
- [x] AC-0003：单窗会话与分屏工作台激活窗格在 `stage === "connected"` 时（无论浏览器 `navigator.permissions` 返回 `"prompt"`、`"denied"` 或 `"granted"`）均不再渲染左下角剪贴板权限提示浮层（`sess-clipboard-hint`），画面区域零常驻剪贴板提示遮挡。
- [x] AC-0004：相关前后端单元/集成测试、`i18n` 键值对称测试、`design:lint`、`design:check`、`test:types` 及前端生产构建全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。后端 `SingleCoreControlHub` / ASGI 集合查询契约与前端 `SessionEntryPage`、`SessionPane` 组件行为均可通过 pytest 与 Vitest 自动化测试独立验证。

## 上下文区

- 关联 spec：docs/specs/profile_management.md
- 来源：p205（工作台入口 `running_exact` 过滤断层）、p206（会话左下角遗留剪贴板权限常驻浮层）（2026-12-05 核实复现）

### 有意不测

- 浏览器系统级原生粘贴快捷键操作系统弹窗：由浏览器自身安全模型控制，不在单元层重复模拟。

### 测试策略

- 后端测试（先红后绿）：新增集合查询测试覆盖 `running`、`starting`、`stopped`、`error` 四态并存下 `status=running_exact` 与 `status=running` 的精确返回集与 `total`。
- 前端测试（先红后绿）：整体删除针对已退役旧 WebRTC 剪贴板提示框的过时测试并注明退役原因；新增/更新 `SessionPane` / `SessionPage` 测试断言 `stage === "connected"` 在任意权限返回值下均不渲染 `sess-clipboard-hint`，并验证 `SessionEntryPage` 与右上角 `<WindowPicker>` 正确展示运行中环境。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：清理 `i18n.tsx` 遗留剪贴板提示词条时须确保中英文词典键值严格一一对应，避免破坏 `i18n.test.tsx`。
- 回退：直接回滚 `t127` 合并提交即可恢复变更前状态。

### 依赖与约束

- 无前置未完成依赖；严格遵守 `DESIGN.md` 语义 token 与零多余浮层遮挡原则。

### Finalization 时更新的 blueprint

- `docs/blueprint/frontend.md`：同步说明会话连接态画布不再渲染旧 WebRTC 剪贴板权限常驻浮层。
