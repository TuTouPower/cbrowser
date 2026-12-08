# Task review t120（reviewer_focus: 代码）

- task：`t120_persistent_admin_sessions`
- spec：`docs/tasks/t120_persistent_admin_sessions/task.md`
- diff_anchor：`0c6650f35052eed1defaf5672e09fe4f4d22e586`
- target：`git diff 0c6650f35052eed1defaf5672e09fe4f4d22e586`
- round：1
- reviewed_at：2026-12-05T00:35:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：触及存量文件 `src/backend/cbrowser/next_core/control_server.py`（1488 行，将内存会话字典替换为 `AdminSessionStore` 单点校验入口）与 `src/backend/cbrowser/next_core/asgi_app.py`（836 行，收敛全部裸属性校验并补齐 Cookie `Max-Age`）；新建独立模块 `src/backend/cbrowser/next_core/session_store.py`（178 行，职责单一清晰），按降级规则仅提示存量文件规模。
- 总体判断：会话存储采用独立 `<data_root>/auth/admin_sessions.json`、`0o600` 原子落盘与单向 SHA-256 摘要，全链路鉴权统一收口至 `verify_session`，与业务状态图和恢复点严格隔离，满足全部安全与架构契约，判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/session_store.py:72-159`、`src/backend/cbrowser/next_core/control_server.py:690-733` 与 `src/backend/cbrowser/next_core/asgi_app.py:809-826`，登录下发双 Cookie 均带 `Path=/; Max-Age=2592000; SameSite=Strict`（HTTPS 附加 `Secure`、会话专属 `HttpOnly`），全入口经 `verify_session` 跨重启持续有效，错误凭据 401、缺失/错误防跨站头或异源写请求 403。
- AC-0002：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/session_store.py:161-171` 与 `src/backend/cbrowser/next_core/asgi_app.py:827-829`，登出原子移除持久记录并下发 `Max-Age=0`，跨重启不可复活且按摘要键隔离不影响其他独立会话。
- AC-0003：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/session_store.py:21-57,125-159` 与 `src/backend/cbrowser/next_core/cli.py:60,136`，默认 `2592000` 秒，支持参数与环境变量覆盖，布尔/非整数/`<=0` 启动期即抛 `ValueError`；`expires_at <= now` 立即拒绝并原子清理持久文件。
- AC-0004：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/session_store.py:92-123` 与 `src/backend/cbrowser/next_core/storage_cow.py:165-232`，磁盘仅存 `digest_sha256` 且强制 `0o600`，登录/登出/清理零 SSE 广播，会话文件独立于 `state/` 与 `storage/snapshots/`，空目录/旧目录无损启动。
- AC-0005：TICK-VALID，re_verified。`[deploy]` 条款实现链路已完备（`Dockerfile.core` 与 `cli.py` 默认挂载 `/data` 下自动持久化 `/data/auth/admin_sessions.json`），配套容器重建 E2E 与进程内两段停启集成均已就位。

coverage = 5 / 5

reviewed_scope: 2002b5a20f85aeff

verdict: PASS
