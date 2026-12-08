# Task review t130（reviewer_focus: 代码）

- task：`t130_list_scroll_containment_pagination_and_collection_filters`
- spec：`docs/tasks/t130_list_scroll_containment_pagination_and_collection_filters/task.md`
- diff_anchor：`82263decfac738ce32515ee38b76f6d8acd50393`
- target：`git diff 82263decfac738ce32515ee38b76f6d8acd50393`
- round：1
- reviewed_at：2026-12-05T06:32:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：`globals.css` 已对 `html, body, #root` 明确约束 `height: 100%; overflow: hidden; overscroll-behavior: none;`，`AppLayout.tsx` 外壳与 `<main>` 建立 `relative` 包含块（`h-dvh`）并解除非会话路由内部容器的高度钳制，全仓生产组件的 `.sr-only` 直接父节点（`ProxyTable.tsx`、`ProfileForm.tsx`、`EnvironmentSwitcher.tsx`、`NativeSurfaceCanvas.tsx`）均补齐 `relative`，`ProxyListPage.tsx` 与 `EnvironmentListPage.tsx` 对齐 `p-lg` 页面留白；`useProfilesCollectionQuery` 与 `useProxiesCollectionQuery` 接入 `placeholderData: keepPreviousData`，共享 `CollectionPagination` 在 `total > 0` 时常驻停靠于底部粘性栏（支持 `20 / 50 / 100 / 200` 页容量切换与 `localStorage` 持久化、页码直达点击、与流式 `BatchActionBar` 同栈无遮挡共存）；前后端集合接口与 OpenAPI 同步补齐代理四态筛选、批量测速过滤透传、代理与环境多维排序、表头快捷排序及 `sort=recent` 真实活跃时间语义，严格满足 `AC-0001`..`AC-0005`。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `src/frontend/src/styles/globals.css`、`src/frontend/src/app/AppLayout.tsx`、`ProxyListPage.tsx` 及全部含 `.sr-only` 的生产组件（`ProxyTable.tsx`、`ProfileForm.tsx`、`EnvironmentSwitcher.tsx`、`NativeSurfaceCanvas.tsx`），根视口锁定 `overflow: hidden` 且所有 `.sr-only` 直接父节点具备 `relative` 包含块，仅由 `<main>` 承担纵向滚动。
- AC-0002：TICK-VALID，re_verified。核验 `CollectionPagination.tsx`、`useProfilesQuery.ts`、`BatchActionBar.tsx`、`EnvironmentListPage.tsx`、`ProxyListPage.tsx`、`control_server.py` 与 `state_store.py`，`total > 0`（含单页）常驻展示分页栏、支持 `20/50/100/200` 页容量持久化并重置页码至第 1 页、支持页码直达与 `keepPreviousData` 零闪烁切页，且 `BatchActionBar` 在 `env-bottom-dock` 内无遮挡叠放。
- AC-0003：TICK-VALID，re_verified。核验 `control_server.py`（`_filter_serialized_proxies` 与 `/api/v1/proxies/collection`、`/api/v1/proxies/probe-jobs`）、`useProxyFilters.ts`、`ProxyListToolbar.tsx`、`ProxyTable.tsx` 与 `ProxyListPage.tsx`，完整支持代理 `status` 筛选（含批量测速透传）与 `default / latency / name / name_desc / used_by / status` 排序及表头快捷切换。
- AC-0004：TICK-VALID，re_verified。核验 `control_server.py`（`_filter_and_sort_profiles`）、`useEnvironmentFilters.ts`、`EnvironmentListToolbar.tsx`、`EnvironmentTable.tsx` 与 `i18n.tsx`，「手动排序」文案已收敛为「默认排序」（兼容 `manual` 与 `default`），完整支持 `status`、`name_desc` 及表头名称/状态快捷排序，且 `sort=recent` 严格比较 `max(last_started_at, last_stopped_at)` 降序并将从未运行环境排后。
- AC-0005：TICK-VALID，re_verified。核验 `schemas/openapi/cbrowser_v1.json` 与 `cbrowser_v1.d.ts` 完全同步（`npm run check:api` 零差异），`docs/specs/proxy_management.md` 与 `docs/blueprint/frontend.md` 已同步更新，`design:lint`（0 error / 0 warning）、`design:check`、`test:types` 与生产构建（含 `verify:dist`）全部通过。

coverage = 5 / 5

reviewed_scope: 05b38a1f9ab7f79c

verdict: PASS
