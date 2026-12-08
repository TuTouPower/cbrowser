# Task review t129（reviewer_focus: 测试）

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
- 总体判断：前后端测试严格遵循 TDD 先红后绿，`ProfileForm.test.tsx` 与 `EnvironmentListPage.test.tsx` 中锁定已废止旧语义的测试已整体替换并写明 `p202/t129 AC-0003` 升级理由，新增单元/集成与容器 E2E 测试完整覆盖表级 `nftables` 幂等规则、`manual/proxy/host` 三分支生效时区解析与双通道注入、表单语言解耦及列表生效时区展示，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。运行 `tests/unit/test_t129_direct_dns_and_effective_timezone.py` 验证直连与代理规则文本不含全局 `flush ruleset`、含 `table inet cbrowser_egress` + `delete table inet cbrowser_egress` 及 `127.0.0.11` 放行/阻断边界，并核验 `tests/e2e/test_clean_slate_container_e2e.py` 增加容器内多次幂等加载保留 `DOCKER_OUTPUT` NAT 表断言。
- AC-0002：TICK-VALID，re_verified。运行 `tests/unit/test_t129_direct_dns_and_effective_timezone.py` 验证 `manual`、`proxy`、`host` 三分支解析、API 详情与集合响应字段，以及 `ZygoteSandboxCoordinator` 启动规格与 `--timezone=` / `TZ=` 注入。
- AC-0003：TICK-VALID，re_verified。运行 `t129_effective_timezone.test.tsx`、`ProfileForm.test.tsx` 与 `EnvironmentListPage.test.tsx`，验证切换语言不污染 `timezone: null`、表单预览预计生效时区及来源、列表与卡片对自动时区展示 `effective_timezone` 与自动标识。
- AC-0004：TICK-VALID，re_verified。运行后端 9 项单元测试、前端 7 个测试文件共 99 项 Vitest 用例、`npm run check:api`、`npm run test:types`、`npm run design:lint`、`npm run design:check` 与 `npm run build`（含 `verify:dist`）全部通过。

coverage = 4 / 4

reviewed_scope: bbd1eba07f2ab58e

verdict: PASS
