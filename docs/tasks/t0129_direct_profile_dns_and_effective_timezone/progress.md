---
tid: "t0129"
slug: "direct_profile_dns_and_effective_timezone"
title: "修复直连沙箱 nftables 清空 Docker DNS 无法上网并统一生效时区语义"
kind: "entry"
created_at: "2026-12-05T04:33:24+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0129_direct_profile_dns_and_effective_timezone"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a8a7f95da5524ff7d9334fceee732f39cbd75bf0"
spec_source_sha: "4853770d27622a7753f1f51b744b6af11482e76f"
depends_on: "t0128"
conflicts_with: ""
spec: "browser_isolation,profile_management"
note: "来源 p202：将 nftables flush ruleset 收敛为仅替换自有表保留 Docker 嵌入式 DNS，并在运行时统一解析注入与展示生效时区及来源"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- TDD Red：先新增后端测试 `tests/unit/test_t129_direct_dns_and_effective_timezone.py` 与前端测试 `src/frontend/src/features/profiles/t129_effective_timezone.test.tsx`，实测红灯失败（`flush ruleset` 仍在、缺少 `resolve_effective_timezone`、切语言覆盖 `timezone=null`、列表对自动时区留白）。
- 后端表级隔离修复（`linux_sandbox_driver.py`）：移除全局 `flush ruleset`，改用 `table inet cbrowser_egress` + `delete table inet cbrowser_egress` + `table inet cbrowser_egress { ... }` 幂等两步原子替换，完整保留容器命名空间内 Docker 原生 `table ip nat`（`127.0.0.11:53` DNAT/SNAT）；直连模式显式放行回环 `127.0.0.11` UDP/TCP DNS 转发，代理模式维持双栈 `policy drop`。
- 统一生效时区解析与双通道注入（`identity_guard.py`、`state_store.py`、`sandbox_zygote.py`、`docker_backend.py`、`guest_daemon.py`、`control_server.py`、`compose.core.yaml`）：建立纯函数 `resolve_effective_timezone` 按 `manual -> proxy -> host` 顺序解析确定性 IANA 时区与来源，启动沙箱时强制同时注入 `--timezone=<effective_timezone>` 与容器/子进程环境变量 `TZ=<effective_timezone>`，并在 Profile 详情与集合响应及 OpenAPI 中补充只读 `effective_timezone` 与 `timezone_source`。
- 前端交互解耦与展示（`ProfileNetworkSection.tsx`、`ProfileForm.tsx`、`EnvironmentTable.tsx`、`EnvironmentCard.tsx`、`SessionDetailsPanel.tsx`）：切换浏览器语言不再静默覆写 `timezone=null`，自动模式下表单实时预览预计生效时区及来源，列表/卡片/会话详情栏统一展示生效时区与自动标识。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T05:35:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`unittest`（`test_t129_direct_dns_and_effective_timezone.py`、`test_next_core_subsystems.py`、`test_t127_running_exact_collection.py` 共 9 项全绿），`vitest`（`t129_effective_timezone.test.tsx`、`profile_locale.test.ts`、`ProfileForm.test.tsx`、`ProfileForm.t058.test.tsx`、`EnvironmentListPage.test.tsx`、`SessionDetailsPanel.test.tsx`、`i18n.test.tsx` 共 99 项全绿），`check:api`、`test:types`、`design:lint`（0 error / 0 warning）、`design:check` 与 `npm run build`（含 `verify:dist`）全绿
- 黑盒：容器 E2E `test_clean_slate_container_e2e.py` 已补充 `seed_docker_nat.nft` 经多次幂等加载保留 `DOCKER_OUTPUT` 与代理模式 `policy drop` 阻断断言
- review：`review_code.md` PASS（Round 1）与 `review_test.md` PASS（Round 1）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 彻底修复 `p202` 直连环境因 `nft flush ruleset` 清空 Docker 嵌入式 DNS NAT 表导致无法解析域名上网的故障，并统一自动时区解析、启动注入、表单语言解耦与列表生效时区展示。

### 长期文档闭环

- specs_index: `docs/specs/browser_isolation.md` 与 `docs/specs/profile_management.md` front matter `tasks` 均已登记 `t129` 并补充规范正文，同时同步更新 `docs/blueprint/security.md`。
