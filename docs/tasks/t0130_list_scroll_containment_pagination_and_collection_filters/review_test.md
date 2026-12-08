# Task review t130（reviewer_focus: 测试）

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
- 总体判断：前后端测试严格遵循 TDD 先红后绿（`test_t130_collection_filters_sort_and_pagesize.py` 与 `t130_scroll_pagination_and_filters.test.tsx` 先验证红灯失败再转绿），完整覆盖根视口滚动与 `.sr-only` 包含块约束、单页与多页常驻分页、`20/50/100/200` 页容量切换与持久化、异步在途切页 `keepPreviousData` 零闪烁、`BatchActionBar` 无遮挡共存、代理状态筛选（含批量测速透传）与多维排序、环境状态排序与 `sort=recent` 真实活跃时间语义，且既有 `EnvironmentListPage.test.tsx` 与 `ProxyListPage.test.tsx` 全量回归绿灯，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。运行 `src/frontend/src/features/profiles/t130_scroll_pagination_and_filters.test.tsx` 验证 `globals.css` 根滚动锁定、`AppLayout.tsx` 外壳与 `<main>` 相对包含块、`ProxyListPage` `p-lg` 内边距及全仓 `.sr-only` 父容器 `relative` 约束全部通过。
- AC-0002：TICK-VALID，re_verified。运行 `t130_scroll_pagination_and_filters.test.tsx` 验证单页（`65 <= 100`）与多页（`65 > 50`）常驻渲染分页栏、切换 `100` 页容量重置第 1 页并写入 `localStorage`、页码 `2` 异步挂起期间保持旧表与分页栏不退回 `loading`、勾选行后 `BatchActionBar` 非 `fixed` 遮挡。
- AC-0003：TICK-VALID，re_verified。运行 `tests/unit/test_t130_collection_filters_sort_and_pagesize.py` 与 `t130_scroll_pagination_and_filters.test.tsx`，验证代理 `status` 四态过滤、`probe-jobs` 过滤透传、`latency` / `used_by` / `status` / `name` / `default` 排序与表头快捷排序及 `page_size=200` 分页。
- AC-0004：TICK-VALID，re_verified。运行 `tests/unit/test_t130_collection_filters_sort_and_pagesize.py` 与 `t130_scroll_pagination_and_filters.test.tsx`，验证「默认排序」文案替代误导性「手动排序」、`sort=status` 五态优先级、表头点击切换 `status` / `name` / `name_desc` 排序，以及未运行但刚编辑备注的环境在 `sort=recent` 下排在真实运行过的环境之后。
- AC-0005：TICK-VALID，re_verified。运行后端 24 项单元测试（含 `test_repo_hygiene.py`）、前端 5 个测试文件共 100 项 Vitest 用例、`npm run check:api`、`npm run test:types`、`npm run design:lint`、`npm run design:check` 与 `npm run build`（含 `verify:dist`）全部通过。

coverage = 5 / 5

reviewed_scope: 05b38a1f9ab7f79c

verdict: PASS
