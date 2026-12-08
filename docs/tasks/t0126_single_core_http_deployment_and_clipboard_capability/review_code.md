# Task review t126（reviewer_focus: 代码）

- task：`t126_single_core_http_deployment_and_clipboard_capability`
- spec：`docs/tasks/t126_single_core_http_deployment_and_clipboard_capability/task.md`
- diff_anchor：`0f12cdacbdbae404ab3b7f1526bf4d427bd65c04`
- target：`git diff 0f12cdacbdbae404ab3b7f1526bf4d427bd65c04`
- round：1
- reviewed_at：2026-12-05T03:05:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：单核容器与 CLI 默认切换至明文 HTTP（保留可选 `--tls-dir` 与外层反代 HTTPS），登录/登出认证 Cookie 按请求真实来源协议动态判定安全传输标记，前端一键复制统一收口至 `canWriteClipboard()` 在非安全上下文静默关闭且零警告干扰，严格满足 `AC-0001`..`AC-0005` 与 `DESIGN.md` 规范。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `config/docker/single_core/Dockerfile.core`、`compose.clean_slate.yaml`、`src/backend/cbrowser/next_core/cli.py`、`control_server.py` 与 `asgi_app.py`，默认监听明文 HTTP 并派生本机回环允许源，仅显式传入 `--tls-dir` 时启用内置证书。
- AC-0002：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/asgi_app.py` 的 `_is_tls_request` 与登录/登出响应头构造，按反代协议头、请求 `Origin` 与 ASGI `scheme` 动态决定是否附带安全属性，多源混合配置下明文 HTTP 与 HTTPS 互不干扰。
- AC-0003：TICK-VALID，re_verified。核验 `src/frontend/src/shared/clipboard.ts`、`SessionDetailsPanel.tsx` 与 `ProfileAutomationTab.tsx`，在安全上下文且剪贴板写入接口可用时完整保留参数点击复制、自动化端点复制与已复制反馈。
- AC-0004：TICK-VALID，re_verified。核验 `SessionDetailsPanel.tsx`、`ProfileAutomationTab.tsx`、`clipboard_bridge.ts` 与 `WorkbenchSessionPage.tsx`，在非安全上下文或缺少写入接口时移除复制按钮与 button 可点击态、保留纯文本展示，且 `ClipboardPermissionHint` 完全静默零警告。
- AC-0005：TICK-VALID，re_verified。核验 `docs/specs/access_control.md`、`docs/specs/release_deployment.md`、`docs/blueprint/security.md` 与 `docs/blueprint/architecture.md` 均已同步更新并登记 `t126`，设计门禁与构建全部通过。

coverage = 5 / 5

reviewed_scope: 7b7fc902012bdb46

verdict: PASS
