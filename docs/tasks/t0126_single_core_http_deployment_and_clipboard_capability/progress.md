---
tid: "t0126"
slug: "single_core_http_deployment_and_clipboard_capability"
title: "单核默认切换 HTTP 部署并在非安全上下文自动关闭一键复制"
kind: "entry"
created_at: "2026-12-05T02:31:11+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0126_single_core_http_deployment_and_clipboard_capability"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "0f12cdacbdbae404ab3b7f1526bf4d427bd65c04"
spec_source_sha: "0f12cdacbdbae404ab3b7f1526bf4d427bd65c04"
depends_on: ""
conflicts_with: ""
spec: "access_control,release_deployment"
note: "来源 p200：单核默认切换明文 HTTP 部署（保留可选 TLS/反代 HTTPS）、动态判定认证 Cookie Secure 属性，并按安全上下文静默开关前端一键复制"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 按 TDD 先红后绿先行编写 `tests/unit/test_t126_http_deploy_and_cookie_security.py` 及 `SessionDetailsPanel.test.tsx` / `ProfileAutomationTab.test.tsx` 非安全上下文用例，确认红灯后实施代码。
- 将 `Dockerfile.core`、`compose.clean_slate.yaml`、`cli.py serve`、`control_server.py` 与 `asgi_app.py` 默认监听协议切换为明文 HTTP（默认允许回环 `http://127.0.0.1:56661` 与 `http://localhost:56661`，容器端口 `8080`），仅在显式指定 `--tls-dir` 时启用内置 TLS。
- 在 `asgi_app.py` 新增 `_is_https_request` 按请求真实协议（`X-Forwarded-Proto` -> `Origin` -> `Referer` -> `scope["scheme"]`）动态判定登录/登出 Cookie 的安全传输标记，修复多允许源与明文 HTTP 下的会话保持问题。
- 新增 `src/frontend/src/shared/clipboard.ts`（`isBrowserSecureContext` / `canWriteClipboard`），统一驱动 `SessionDetailsPanel`、`ProfileAutomationTab`、`ClipboardPermissionHint` 与 `WorkbenchSessionPage`：在安全上下文开启一键复制，在局域网明文 HTTP 等非安全上下文自动隐藏复制按钮与可点击态且零警告横幅干扰。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T03:05:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/unit/test_t126_http_deploy_and_cookie_security.py tests/unit/test_t054_no_default_port_literal.py tests/integration/test_t120_asgi_persistent_sessions.py tests/integration/test_next_core_asgi_lifecycle.py`、`npm run design:lint`、`npm run design:check`、`npm run test:types`、Vitest（`clipboard.test.ts`、`SessionDetailsPanel.test.tsx`、`ClipboardPermissionHint.test.tsx`、`ProfileAutomationTab.test.tsx`）及 Vite 生产构建全部通过
- 黑盒：通过 ASGI 协议级请求验证明文 HTTP、局域网 HTTP、反代 HTTPS 与直连 HTTPS 下的认证 Cookie 动态属性，并通过组件集成测试验证安全上下文复制开启与非安全上下文静默隐藏且零警告横幅
- review：`review_code.md` PASS，`review_test.md` PASS（Round 1）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成单核服务与容器编排默认切换明文 HTTP 部署（保留 `--tls-dir` 可选内置 TLS 与外层反代 HTTPS）、认证会话与防跨站 Cookie 安全属性按请求实际协议动态判定，以及前端一键复制按安全上下文与剪贴板能力自动静默开关。

### 长期文档闭环

- specs_index: `docs/specs/access_control.md` 与 `docs/specs/release_deployment.md` front matter `tasks` 均已登记 `t126`，并同步更新 `docs/blueprint/security.md` 与 `docs/blueprint/architecture.md`。
