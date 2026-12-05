---
slug: agent_executor
status: active
tasks: [baseline]
---
# 需求规范：Agent 执行器（`cbrowser-agent`）

本规约定义宿主端受控浏览器执行器 CLI（版本 `v1`，命令入口 `cbrowser-agent`，实现位于 `src/backend/cbrowser/agent_executor/`，薄入口指令位于 `assets/skills/cbrowser-agent/SKILL.md`）的输入输出协议、跨调用状态持久化、页面所有权账本、`ref` 存活校验与弹窗处理契约。

> **服务端对接范围说明**：`cbrowser-agent` 通过 `WS /api/v1/automation/profiles/{profileId}/cdp`（由 `src/backend/cbrowser/next_core/cdp_automation.py` 执行 `cbat_` Bearer 鉴权与 Host/Origin 围栏）接入目标环境。单核页面级 CDP 会话透传对接边界见 [受控 CDP 自动化蓝图](../blueprint/automation.md)。

## 1. CLI 协议与凭据边界

- **调用接口**：`cbrowser-agent` 从 `stdin` 读取顶层含 `"version": 1` 的 JSON 动作程序，在 `stdout` 输出结构化 JSON 执行回执；生产路径直接使用原始 CDP 协议（依赖 `targetId` 维护身份与账本），不依赖 Playwright 直连。
- **凭据传入与脱敏**：仅支持通过 `--token-file <path>`（建议权限 `0600`，权限过宽时向 `stderr` 输出告警）或环境变量 `CBROWSER_AGENT_TOKEN` 传入 `cbat_` 令牌，不提供 `--token` 命令行参数（防止进程列表泄露）；CLI 输出、错误、日志与状态文件统一对令牌执行脱敏。`extract` 步骤主动返回的页面数据归调用方自行保管。
- **支持步骤**：`targets`、`new_page`、`adopt`、`snapshot`、`click`、`input`、`navigate`、`wait_for`、`extract`、`dialog_answer`、`dialog_wait`、`set_input_files`、`permission`、`wait_for_target_count`、`cleanup`。
- **稳定错误码**：`ref_stale`、`target_not_found`、`step_timeout`、`tunnel_rejected`、`cdp_error`、`invalid_program`、`connection_failed`、`dialog_not_open`、`dialog_timeout`、`cancelled`、`internal_error`。

## 2. 跨调用状态文件与页面所有权账本

1. **状态文件绑定（`state.py`）**：
    - 每次 CLI 调用为独立进程，通过 `--state-file`（默认 `<cache>/cbrowser/agent-executor/<profile>_<runtime>.json`，`0600` 原子写入）跨调用保存快照 `ref` 映射与页面账本元数据（不含凭据或 Cookie）。
    - 状态文件显式绑定 `(profile_id, runtime_instance_id)`，加载时若绑定不符、版本不匹配或 JSON 损坏则整体丢弃重置，防止旧实例状态混入新会话。
2. **页面来源、管理权与清理权三分离（`ledger.py`）**：
    - 会话启动时先执行 `Target.getTargets` 记录基线页面（标记为 `user` / `unknown`），再开启 `Target.setDiscoverTargets` 并叠加存活的持久化账本。
    - 仅本次会话经 `createTarget` 新建的页面（以及同时满足 `openerId` 为受管页、5 秒动作时序窗口与账本证据的新弹窗）具备 `cleanable=true` 清理权；`adopt` 仅授予管理权，绝不授予清理权。
    - **最后一页保护与退出语义**：清理操作永不关闭浏览器最后一个剩余页面标签（全为可清理页时保留最新创建的一页并返回 `last_tab_protected`）；CLI 正常成功退出保留受管页供下一调用继续，失败或取消时自动执行安全清理，正常收尾通过显式 `cleanup` 步骤触发。

## 3. DOM/Accessibility 快照与 `ref` 严格校验

- **帧级编号与归属（`refs.py`）**：组合 `Page.getFrameTree`、`DOM.getDocument`（`depth=-1, pierce=True`）与 `Accessibility.getFullAXTree` 生成形如 `f<frame_index>e<seq>` 的元素引用；帧归属以 DOM 树映射为准（不依赖子帧中为空的 AX `frameId`），子帧无 AX 节点的交互元素一并纳入快照。
- **动作前逐项存活校验**：消费 `ref` 时依次核对 `runtime_instance_id`、目标页面存活、目标 `frameId` 与 `loaderId` 未发生导航变更、`DOM.resolveNode`/`describeNode` 签名一致及 `isConnected === true`；任一失配立即返回 `ref_stale` 要求重新 `snapshot`，绝不静默重绑其他节点。
- **文件选择步骤**：`set_input_files` 在当前会话内先请求 `DOM.getDocument` 再调用 `DOM.setFileInputFiles`，支持跨调用新连接独立完成文件注入。

## 4. JavaScript 弹窗、权限提示与控制调用错误解析

- **Dialog 感知分发（`dialogs.py`）**：动作前挂载 `Page` 域弹窗监听；`click` 分发期间并发轮询弹窗状态，若 `mousePressed` 即触发模态弹窗阻塞渲染线程则提前返回弹窗信息并标注 `release_skipped: true`，由调用方通过 `dialog_answer`（仅允许 `accept` / `dismiss`，非法值报 `invalid_program`）显式应答，CLI 绝不自动确认弹窗。
- **原生权限提示**：CDP 不提供原生浏览器权限弹窗事件，`permission` 步骤固定返回需真人介入结构化回执，绝不伪造自动授权。
- **控制接口严格错误解析**：执行器发起控制面 HTTP 请求收到 `409` 时仅解析符合统一 `ErrorResponse` 契约的响应（映射为 `control_conflict`），非规范响应体一律判为 `control_protocol_error`。
