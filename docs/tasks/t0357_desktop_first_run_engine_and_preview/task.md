# Task spec

## 背景

- 现象：桌面应用首次启动后点击环境 Start，界面提示 `missing_engine_binary: Missing or invalid engine build directory: ~/Library/Application Support/cbrowser/engine-cache/chromium-145.0.7632.109.2`；手动执行 `python3 -m cbrowser.engine_artifacts ensure-cache --cache-dir ...` 后才能启动。运行中的环境在卡片视图始终显示灰色预览占位，`runtime.preview_captured_at` 恒为 `null`。
- 影响：新机器首次使用无法直接启动浏览器；`t0351` AC-0001 的“采集预览”在 GUI 无触发入口。后端 `GET /api/v1/profiles/{id}/preview` 实测可返回 PNG，问题在前端/时间戳链路。
- 根因：桌面 CLI 启动流程没有调用 `engine_artifacts.ensure_verified_engine_cache`（指南写“首次启动自动下载”与实现不一致）；前端 `EnvironmentCard` 仅在 `preview_captured_at` 非空时请求预览图，但代码库没有任何写入该字段的路径，也没有 GUI 采集动作。
- 测试缺口：`t0349` 前端测试只覆盖带 `preview_captured_at` 的渲染；桌面 CLI 测试未覆盖空 engine-cache 的首启路径；没有预览采集写入链路的 API/UI 测试。
- 线索：`t0351` 现场与 `docs/tasks/t0351_desktop_app_oms_gui_e2e/evidence/05-card-preview.png`。

## 契约区

### 范围

- 桌面模式启动时在构建 macOS 后端前确保钉扎引擎缓存：缓存缺失则下载、验签、解压并校验；校验失败或下载失败时仍启动控制面并输出稳定原因码，不阻塞管理界面。
- 为运行中的 profile 提供 GUI 预览采集动作：后端新增受鉴权与 CSRF 保护的采集端点，成功后写入 `runtime.preview_captured_at` 并通过既有 runtime_state SSE 推送；前端在卡片/行操作区提供“采集预览”按钮并展示返回图像。
- 补充后端 CLI/端点与前端动作的自动化测试。

### 非范围

- 修改引擎制品签名、下载源或钉扎版本。
- 为已停止环境伪造预览图。
- 实时视频流或周期自动截图。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：桌面模式在 engine-cache 为空时启动，自动下载并校验钉扎引擎；随后启动 `macos` 环境成功，无需手动运行 `ensure-cache`。下载或校验失败时控制面仍可访问，并记录稳定原因码。
- [x] AC-0002：运行中的环境在 GUI 提供“采集预览”动作；触发后后端返回 PNG、`runtime.preview_captured_at` 更新，卡片按该时间戳请求并显示预览图；停止状态的环境不提供该动作或明确拒绝且不写时间戳。
- [x] AC-0003：采集结果在应用重启后保留：重启后卡片仍按已持久化的 `preview_captured_at` 请求预览，后端能返回对应图像。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001：引擎下载可用注入 fetcher 的单元测试覆盖；真实桌面首启用临时 engine-cache 的集成验证。
- AC-0002、AC-0003：后端端点与持久化可自动测试；GUI 动作通过前端组件测试与真实桌面点击验收。

## 上下文区

- 关联 spec：docs/specs/standalone_desktop_app.md
- 来源：t0351 阻塞项（首启引擎与预览采集）

### 有意不测

- 下载失败后的自动重试与断点续传：保持现有 `engine_artifacts` 语义，仅接入启动路径。

### 测试策略

- 后端：桌面启动 ensure-cache 调用与失败降级；预览采集端点的鉴权、CSRF、运行态校验、时间戳写入与 SSE 事件。
- 前端：运行中卡片显示采集动作、点击调用端点、成功刷新预览、停止状态不显示或禁用；重启后按持久化时间戳渲染。
- 真机：临时数据根首启下载真实引擎并启动环境；GUI 点击采集后卡片显示截图。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。`engine_artifacts.ensure_verified_engine_cache` 与 `ZygoteSandboxCoordinator.capture_preview` 均已有真实实现与测试。

### 风险与回退

- 风险：首启同步下载延长桌面壳等待端口时间；预览采集在原生窗口最小化或权限受限时失败。
- 回退：下载失败仅记录错误并继续启动控制面；预览失败返回 `preview_not_available`，不写时间戳。

### 依赖与约束

- 依赖：`t0349`（桌面壳与打包）、`t0350`（桌面数据根）、`t0351`（发现问题的验收现场）。
- 约束：不得在未运行环境生成伪造预览；不得绕过鉴权与 CSRF。

### Finalization 时更新的 blueprint

- `docs/blueprint/testing.md`：桌面首启引擎与预览采集回归入口。
- `docs/specs/standalone_desktop_app.md`：登记 `t0357`。
