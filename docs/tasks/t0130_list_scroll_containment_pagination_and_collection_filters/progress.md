---
tid: "t0130"
slug: "list_scroll_containment_pagination_and_collection_filters"
title: "修复管理列表下滑视口错位腰斩、常驻分页与每页容量选择及状态筛选排序"
kind: "entry"
created_at: "2026-12-05T04:33:24+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0130_list_scroll_containment_pagination_and_collection_filters"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "82263decfac738ce32515ee38b76f6d8acd50393"
spec_source_sha: "4853770d27622a7753f1f51b744b6af11482e76f"
depends_on: "t0129"
conflicts_with: ""
spec: "profile_management,proxy_management,ui_design_system"
note: "来源 p204：锁定根视口滚动与隐藏节点包含块，重构常驻无遮挡分页栏（支持每页条数与页码跳转及切页保数），补齐代理与环境列表状态筛选与多维排序"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- TDD Red：先新增后端测试 `tests/unit/test_t130_collection_filters_sort_and_pagesize.py` 与前端测试 `src/frontend/src/features/profiles/t130_scroll_pagination_and_filters.test.tsx`，实测红灯失败（`FAILED (failures=2)` 与 Vitest `4 failed`：缺少 `sort=status`、代理 `status` 过滤、根视口滚动锁定、常驻分页容量切换与多维排序）。
- 根视口滚动锁定与 `.sr-only` 包含块隔离（`globals.css`、`AppLayout.tsx`、`ProxyTable.tsx`、`ProfileForm.tsx`、`EnvironmentSwitcher.tsx`、`NativeSurfaceCanvas.tsx`）：对 `html, body, #root` 锁定 `height: 100%; overflow: hidden; overscroll-behavior: none;`，外壳与 `<main>` 均建立 `relative` 包含块（`h-dvh`），移除非会话路由 `<Outlet />` 包裹层的 `min-h-none` 限高，为 `ProxyListPage` 补齐 `p-lg` 内边距，并为全部生产组件 `.sr-only` 直接父节点补齐 `relative`，彻底根除下滑触底时外层窗口滚动把应用壳顶向半屏黑底的问题。
- 常驻无遮挡分页组件与零闪烁切页（`CollectionPagination.tsx`、`useProfilesQuery.ts`、`BatchActionBar.tsx`、`EnvironmentListPage.tsx`、`ProxyListPage.tsx`）：在 `useProfilesCollectionQuery` 与 `useProxiesCollectionQuery` 接入 `placeholderData: keepPreviousData`；提炼共享 `CollectionPagination` 在 `total > 0`（含单页 `total <= page_size`）时常驻吸底展示，支持 `20 / 50 / 100 / 200` 页容量切换与 `localStorage` 持久化、页码直达点击与上/下一页；将 `BatchActionBar` 改为流式内嵌于 `env-bottom-dock` 粘性底栏上方，消除勾选遮挡。
- 代理与环境状态筛选、多维排序及 OpenAPI 同步（`control_server.py`、`state_store.py`、`cbrowser_v1.json`、`cbrowser_v1.d.ts`、`client.ts`、`useProxyFilters.ts`、`ProxyListToolbar.tsx`、`ProxyTable.tsx`、`useEnvironmentFilters.ts`、`EnvironmentListToolbar.tsx`、`EnvironmentTable.tsx`、`i18n.tsx`）：将集合分页上限提升至 `200`；代理集合与批量测速 `filters` 新增 `status` 四态过滤与 `default / latency / name / name_desc / used_by / status` 排序及表头快捷点击排序；环境集合将「手动排序」收敛为「默认排序」（兼容 `manual` 与 `default`），新增 `status` 与 `name_desc` 排序及表头快捷排序，并修复 `sort=recent` 仅按真实运行启停时间 `max(last_started_at, last_stopped_at)` 降序排列且从未运行环境排后。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T06:30:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`unittest`（`test_t130_collection_filters_sort_and_pagesize.py`、`test_t129_direct_dns_and_effective_timezone.py`、`test_t127_running_exact_collection.py`、`test_next_core_subsystems.py`、`test_repo_hygiene.py` 等 24 项全绿），`vitest`（`t130_scroll_pagination_and_filters.test.tsx`、`EnvironmentListPage.test.tsx`、`ProxyListPage.test.tsx`、`SessionHeader.test.tsx`、`i18n.test.tsx` 共 100 项全绿），`npm run check:api`、`npm run test:types`、`npm run design:lint`（0 error / 0 warning）、`npm run design:check` 与 `npm run build`（含 `verify:dist`）全绿
- 黑盒：前端集成测试完整覆盖单页/多页常驻分页、异步在途切页保数零闪烁、`BatchActionBar` 同栈无遮挡共存、代理测速透传状态筛选与环境/代理表头点击排序
- review：`review_code.md` PASS（Round 1）与 `review_test.md` PASS（Round 1）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 彻底修复 `p204` 管理列表下滑视口半屏黑底截断、分页栏单页消失/切页闪烁/无每页容量设置/被批量操作栏遮挡，以及代理管理缺少状态筛选与多维排序、环境管理默认排序文案误导与 `recent` 排序混入配置更新时间的问题。

### 长期文档闭环

- specs_index: `docs/specs/proxy_management.md` front matter `tasks` 已登记 `t130` 并补充规范正文，同时同步更新 `docs/blueprint/frontend.md`。
