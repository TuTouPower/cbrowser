---
tid: "t0120"
slug: "persistent_admin_sessions"
title: "管理员会话持久化与 30 天登录态保持"
kind: "entry"
created_at: "2026-12-04T22:25:54+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0120_persistent_admin_sessions"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "0c6650f35052eed1defaf5672e09fe4f4d22e586"
spec_source_sha: "0c6650f35052eed1defaf5672e09fe4f4d22e586"
depends_on: ""
conflicts_with: ""
spec: "access_control"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 独立会话持久化：新增 `src/backend/cbrowser/next_core/session_store.py`（`AdminSessionStore`），将会话独立存储于 `<data_root>/auth/admin_sessions.json`（目录 `0o700`、文件经 `atomic_write_bytes` 强制 `0o600`），仅落盘单向 `digest_sha256`、配对防跨站令牌与创建/到期时间戳，与 `state/` 及 `storage/snapshots/` 恢复点彻底物理隔离。
- TTL 配置与 Cookie 生命周期：默认 30 天（`2592000` 秒），支持 `session_ttl_seconds` 参数、`--session-ttl-seconds` CLI 选项与 `CBROWSER_SESSION_TTL_SECONDS` 环境变量覆盖，对布尔值、非整数、空串及 `<= 0` 在启动期立即抛 `ValueError`；登录响应为双 Cookie 同步注入 `Max-Age={ttl}`，登出响应注入 `Max-Age=0` 并同步原子删除持久记录。
- 单入口鉴权收口：移除 `SingleCoreControlHub` 裸内存字典，新增 `verify_session` / `authorize_read` 并与 `authorize_mutation` 对齐，将 `control_server.py` 与 `asgi_app.py` 全部 HTTP 读写、SSE、Preview/Artifacts/Extensions 及 `/stream/` WebSocket 统一收口，附带 AST 扫描回归测试防止裸字典回流。
- 验证：按 TDD 先红后绿完成 `test_t120_persistent_admin_sessions.py`（单元）、`test_t120_asgi_persistent_sessions.py`（ASGI 两段停启集成）与 `test_clean_slate_container_e2e.py` 容器重建用例。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T00:32:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/unit/test_t120_persistent_admin_sessions.py tests/integration/test_t120_asgi_persistent_sessions.py tests/unit/test_next_core.py tests/unit/test_next_core_subsystems.py` 全部通过（含 16 个非法 TTL 子用例与 AST 裸字典扫描）；容器重建 E2E 用例收集通过
- 黑盒：通过真实 `create_asgi_app` 两段停启集成验证跨重启免密访问 HTTP 读写、SSE、二进制下载与 `/stream/` WebSocket、登出跨重启永久 401、TTL 边界到期自动清理及恢复点回滚隔离；交付 `CBROWSER_RUN_E2E=1` 真实容器销毁重建 E2E
- review：full 级 `review_code.md` 与 `review_test.md` Round 1 双 PASS，零 finding
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 实现单核控制面独立 `0o600` 原子持久化的管理员会话存储（默认 30 天 TTL、仅落盘 SHA-256 摘要、与恢复点隔离），统一收口全链路会话校验并补齐 Cookie `Max-Age` 与登出永久撤销语义。

### 长期文档闭环

- specs_index: `docs/specs/access_control.md` 已登记 `t120` 并补齐单核持久化会话与统一鉴权契约；`docs/blueprint/architecture.md` 与 `docs/blueprint/testing.md` 已同步更新。
