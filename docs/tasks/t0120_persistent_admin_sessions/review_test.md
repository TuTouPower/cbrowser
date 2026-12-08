# Task review t120（reviewer_focus: 测试）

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
- 未进表的提示：触及存量容器 E2E 文件 `tests/e2e/test_clean_slate_container_e2e.py`（719 行，新增真实容器销毁重建会话保持与撤销用例）；新建 `tests/unit/test_t120_persistent_admin_sessions.py`（112 行）与 `tests/integration/test_t120_asgi_persistent_sessions.py`（557 行）均未超阈值；无弱化或删除任何既有断言。
- 总体判断：测试以注入可控时钟 + 真实 `create_asgi_app` 两段停启完整覆盖全入口持久登录、Cookie 属性矩阵、登出永久撤销、TTL 边界到期落盘清理、磁盘零明文、SSE 零凭据泄漏、恢复点正交隔离及 AST 裸属性守护，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。运行 `tests/integration/test_t120_asgi_persistent_sessions.py::AsgiPersistentAdminSessionsIntegrationTest::test_cookies_and_across_restart_survival_for_all_entrypoints` 通过，实证 HTTPS/HTTP `Set-Cookie` 属性及停机重启后免密访问 `/api/v1/auth/me`、HTTP 读写、Extensions/Artifacts、SSE 与 `/stream/` WebSocket，且坏凭据 401、缺防跨站头/跨源 403。
- AC-0002：TICK-VALID，re_verified。运行 `test_logout_revocation_expiry_sse_hygiene_and_restore_point_isolation` 通过，实证登出返回 `Max-Age=0`、全入口立即 401/4401、跨重启不复活且其他并发会话保持 200。
- AC-0003：TICK-VALID，re_verified。运行 `tests/unit/test_t120_persistent_admin_sessions.py`（含 16 个非法 TTL 子用例）与集成测试 `ttl - 1s` / `== ttl` 边界断言通过，实证非法配置启动失败且到期记录从磁盘自动清空。
- AC-0004：TICK-VALID，re_verified。运行单元 `0o600` 权限自愈测试与集成全目录字节扫描、`sse_ring` 扫描及恢复点创建/回滚用例通过，且 `test_no_bare_sessions_dict_in_next_core_sources` AST 校验零裸字典残留。
- AC-0005：TICK-VALID，re_verified。`[deploy]` 条款已由 `tests/e2e/test_clean_slate_container_e2e.py::CleanSlateContainerE2ETest::test_single_core_container_rebuild_preserves_admin_session_and_logout_revokes` 交付并通过收集校验，配合两段停启 ASGI 集成闭环。

coverage = 5 / 5

reviewed_scope: 2002b5a20f85aeff

verdict: PASS
