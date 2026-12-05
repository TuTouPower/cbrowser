---
name: cbrowser-agent
description: 用 cbrowser 受控浏览器执行页面动作，走宿主 CLI `cbrowser-agent`，不直接拼 CDP、不用 Playwright 直连浏览器。
---

# cbrowser-agent 执行器（薄入口）

对 cbrowser 受控浏览器执行自动化页面动作时，统一调用宿主 CLI `cbrowser-agent`（入口定义见 `pyproject.toml` `[project.scripts]`，源码位于 `src/backend/cbrowser/agent_executor/`），禁止直接拼接裸 CDP、禁止用 Playwright 直连容器内浏览器端口、禁止发送 `Browser.close`。

## 调用前核对

1. **核对 CLI 参数与协议版本**：先运行 `cbrowser-agent --help` 核对当前参数表面；通过 `stdin` 传入的动作程序 JSON 顶层字段 `"version"` 必须等于 `1`，否则 CLI 立即以 `invalid_program` 拒绝。
2. **核对服务端自动化端点状态**：完整执行器动作步骤、错误码、页面账本、`ref` 存活校验与 Dialog 规则以 [Agent 执行器规约](../../../docs/specs/agent_executor.md) 为唯一契约权威。控制面（`next_core/cdp_automation.py`）在 `WS /api/v1/automation/profiles/{profileId}/cdp` 提供 `cbat_` Bearer 鉴权与 Host/Origin 防重绑定围栏；调用页面级动作前须确认目标运行环境已接入沙箱浏览器 CDP 会话（边界见 [受控 CDP 自动化蓝图](../../../docs/blueprint/automation.md)）。

## 调用规则与成功判据

- **进程与跨调用状态**：每次 CLI 调用为独立短生命周期进程，`stdin` 读入动作程序 JSON，`stdout` 输出机器可读 JSON 结果；`ref` 映射与页面账本通过 `--state-file`（默认 `<cache>/cbrowser/agent-executor/<profile>_<runtime>.json`，`0600` 原子写）按 `(profile, runtime_instance)` 跨调用保持。
- **凭据传入边界**：仅通过 `--token-file <path>`（文件权限 `0600`）或环境变量 `CBROWSER_AGENT_TOKEN` 传入 `cbat_` 令牌；禁止将令牌、Cookie 或认证头写入动作程序、日志或状态文件。
- **快照与引用闭环**：执行 `click` / `input` 前必须先执行 `snapshot` 获取当前 `f<frame>e<seq>` 引用；收到错误码 `ref_stale` 时必须重新 `snapshot` 获取新引用，禁止重试旧 `ref`。
- **弹窗、权限与清理**：JavaScript 弹窗统一用 `dialog_answer` 显式应答；浏览器原生权限或设备提示使用 `permission` 步骤返回需人工介入结果并停止后续自动动作；任务正常完成时显式执行 `cleanup` 关闭本次会话创建的受管标签页（CLI 正常退出默认保留受管页供后续调用续用，异常或取消时自动触发安全清理）。

## 禁止事项

- 禁止发送 `Browser.close`、`Browser.setDownloadBehavior` / `Page.setDownloadBehavior`、`Emulation.set*` 覆盖族及 `Network.emulateNetworkConditions`。
- 禁止关闭用户原有标签页或最后一个剩余页面标签，禁止假设 `ref` 在页面导航或 DOM 节点替换后仍然有效。
- `extract` 返回的脚本求值结果属于调用方主动读取的业务数据，由调用方自行承担脱敏与保管责任。
