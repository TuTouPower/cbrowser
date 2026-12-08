# Task review t129（reviewer_focus: 代码）

- task：`t129_direct_profile_dns_and_effective_timezone`
- spec：`docs/tasks/t129_direct_profile_dns_and_effective_timezone/task.md`
- diff_anchor：`a8a7f95da5524ff7d9334fceee732f39cbd75bf0`
- target：`git diff a8a7f95da5524ff7d9334fceee732f39cbd75bf0`
- round：1
- reviewed_at：2026-12-05T05:36:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：`linux_sandbox_driver.py`（`render_nftables_atomic_ruleset`）已彻底移除全局 `flush ruleset`，改为 `table inet cbrowser_egress` + `delete table inet cbrowser_egress` + `table inet cbrowser_egress { ... }` 原子幂等替换自有表，保留容器网络命名空间内 Docker 原生 `table ip nat`（`127.0.0.11:53` DNAT/SNAT），并在直连模式显式放行回环 `127.0.0.11` UDP/TCP DNS 转发、代理模式维持双栈 `policy drop`；`identity_guard.py`、`state_store.py`、`sandbox_zygote.py`、`docker_backend.py`、`guest_daemon.py` 与 `control_server.py` 统一按 `manual -> proxy -> host` 确定性解析非空 `effective_timezone` 与 `timezone_source` 并双通道注入 `--timezone=<effective_timezone>` 与 `TZ=<effective_timezone>`；前端解耦语言切换对自动时区的覆写，并在表单、表格、卡片、会话详情完整展示生效时区及自动标识，严格满足 `AC-0001`..`AC-0004`。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/linux_sandbox_driver.py`，生成脚本不含全局 `flush ruleset`，以 `table inet cbrowser_egress` + `delete table inet cbrowser_egress` 幂等重建自有表；`allow_loopback_dns=True` 放行 `127.0.0.11` UDP/TCP，`proxy_enforced=True` 维持 `policy drop` 仅放行目标代理端点并阻断本地/外部 DNS 旁路。
- AC-0002：TICK-VALID，re_verified。核验 `identity_guard.py`（`resolve_effective_timezone`）、`state_store.py`（`resolve_profile_effective_timezone`）、`sandbox_zygote.py`、`docker_backend.py`、`guest_daemon.py` 与 `linux_sandbox_driver.py`（`build_cloakbrowser_launch_argv`），三态解析、API 响应序列化、`--timezone=` 与 `TZ=` 环境变量全链路一致。
- AC-0003：TICK-VALID，re_verified。核验 `ProfileNetworkSection.tsx` 切换语言仅联动 `include_cjk_fonts` 而不篡改 `timezone=null`，自动模式渲染 `profile-form-effective-timezone` 预览；`EnvironmentTable.tsx`、`EnvironmentCard.tsx` 与 `SessionDetailsPanel.tsx` 通过 `formatEffectiveTimezoneLabel` 展示 `effective_timezone` 与自动标识。
- AC-0004：TICK-VALID，re_verified。核验 `schemas/openapi/cbrowser_v1.json` 与 `cbrowser_v1.d.ts` 完全同步（`check:api` 零差异），`docs/specs/browser_isolation.md`、`docs/specs/profile_management.md` 与 `docs/blueprint/security.md` 已同步更新，`design:lint`、`design:check`、`test:types` 与生产构建全部通过。

coverage = 4 / 4

reviewed_scope: bbd1eba07f2ab58e

verdict: PASS
