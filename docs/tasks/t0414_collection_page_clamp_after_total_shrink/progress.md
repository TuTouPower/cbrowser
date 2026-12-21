---
tid: "t0414"
slug: "collection_page_clamp_after_total_shrink"
title: "集合分页在总数收缩后自动钳制页码"
kind: "bug"
created_at: "2026-12-21T09:30:26+08:00"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: ""
note: "来源 t0411 review minor t0411_gen_f0001：删除/移动末页项后 totalPages 收缩但 page 未钳制，GlobalFilesPage/EnvironmentListPage/ProxyListPage 同形"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-21：新增共享 `useClampedCollectionPage`，在 `GlobalFilesPage`、`EnvironmentListPage`、`ProxyListPage` 统一按有效页展示并在 `totalPages < page` 时回钳页码，分页栏使用有效页，收缩过渡期间空数据不渲染假空态；三页各补末页收缩回归测试。
- 2026-12-21T10:00:14+08:00 | finished: draft -> done (delivery_mode=direct; base=015552f8e4e2)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`npm --prefix src/frontend run test:types` 通过；`npx vitest run src/features/artifacts/GlobalFilesPage.test.tsx src/features/profiles/EnvironmentListPage.test.tsx src/features/proxies/ProxyListPage.test.tsx` 通过（79 passed）；`npm --prefix src/frontend run design:lint` 与 `design:check` 通过；`npm --prefix src/frontend run build` 通过。
- 黑盒：真实 ASGI 服务进程（`create_asgi_app` + uvicorn，加载生产前端 dist）与真实 Chrome 159.0.8154.112；预置 45 个文件、20 条/页，翻到第 3 页全选删除 5 项，观测页码自动回到第 2 页并展示 20 条、状态栏为「第 2 页 / 共 2 页 · 共 40 条」，无假空态。证据：`.scratch/e2e_t0414/live_check.log`、`.scratch/e2e_t0414/live_result.json`、`.scratch/e2e_t0414/global_page_clamped.png`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 集合页总数收缩后统一钳制页码并避免假空态，三页共享实现与回归测试。

### 长期文档闭环

- 无。
