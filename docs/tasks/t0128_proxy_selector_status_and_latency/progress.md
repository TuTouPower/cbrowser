---
tid: "t0128"
slug: "proxy_selector_status_and_latency"
title: "环境新建与编辑代理下拉框展示探测状态、延迟与具体失败原因"
kind: "entry"
created_at: "2026-12-05T04:33:24+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0128_proxy_selector_status_and_latency"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "e9eb6d51a2794fc6ccc6a1b130472e4e74097d72"
spec_source_sha: "4853770d27622a7753f1f51b744b6af11482e76f"
depends_on: "t0127"
conflicts_with: ""
spec: "profile_management,proxy_management"
note: "来源 p203：在环境表单代理选择框展示代理可用延迟、具体失败原因与未测速状态，且不污染名称搜索"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 按 TDD 先红后绿先行编写 `src/frontend/src/features/profiles/t128_proxy_selector_status.test.tsx`，验证修改前代理下拉框不展示延迟/失败原因/未测速状态且触发器无状态回显（红灯失败）。
- 扩展 `src/frontend/src/shared/ui/Select.tsx`（`SelectOption.suffix` / `suffixTitle`、`SelectTrigger`、`SelectItem`）：将右侧附属徽标放在 `SelectPrimitive.ItemText` 之外，保持 Radix Value 与 `SearchableSelect` 过滤严格只消费 `option.label`，同时在触发器与下拉项保持单行 `truncate` + 右侧 `shrink-0` 徽标与完整 `title` 回显。
- 在 `src/frontend/src/shared/presentation.ts` 补齐 `proxy_auth_rejected` 本地化错误键映射，并在 `ProfileNetworkSection.tsx` 接入 `ok`（`{latency_ms}ms` / `可用`）、`failed`（具体失败原因 + 原始错误码 `title`）、`pending`（`探测中`）、`unknown`（`未测速`）及「直连」无后缀渲染；同步补充 `SearchableSelect.test.tsx` 单测与 `docs/specs/profile_management.md`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T05:00:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`npm run test:types`、`npx vitest run src/shared/ui/Select.test.tsx src/shared/ui/SearchableSelect.test.tsx src/features/profiles/t128_proxy_selector_status.test.tsx src/features/profiles/ProfileForm.test.tsx src/features/profiles/ProfileForm.t058.test.tsx`（49 passed）、`npm run design:lint`、`npm run design:check` 与 `npm run build`（含 `verify:dist`）全部通过
- 黑盒：通过组件集成测试验证 `ProfileNetworkSection` 在新建/编辑环境下五类代理状态下拉展示、触发器回显及按状态词搜索零误命中隔离行为
- review：`review_general.md` PASS（Round 1）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 在新建与编辑环境的代理选择框与触发器中直观展示代理探测延迟、可用状态、具体失败原因及未测速状态，同时保持按代理名称搜索严格隔离不误匹配状态文案。

### 长期文档闭环

- specs_index: `docs/specs/profile_management.md` front matter `tasks` 已登记 `t128` 并补充规范正文。
