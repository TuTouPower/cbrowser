---
tid: "t0411"
slug: "artifact_bulk_management_ui"
title: "环境文件批量管理与全局文件管理界面"
kind: "entry"
created_at: "2026-12-21T08:12:01+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0411_artifact_bulk_management_ui"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "6ba096f76a5decea4a90c2fa4702222af504af58"
spec_source_sha: "2f64869106c90f48052f78e17c902d5935bb0578"
depends_on: "t0410"
conflicts_with: ""
spec: "storage_and_artifacts"
note: "用户 2026-12-21 需求：数据面批量能力的前端交互，依赖后端批量契约"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-21：新增 `ArtifactBatchControls.tsx`（批量栏、删除/移动/复制对话框与逐项结果）、`useArtifactBatch.ts`（选择集与批量动作）、`artifact_batch_utils.ts`（ZIP 下载触发与格式化）、`ProfileArtifactItems.tsx`（单环境文件行/卡片）、`GlobalFilesPage.tsx`（全局文件页）；重构 `ProfileFilesTab.tsx` 接入多选与批量操作。
- 2026-12-21：扩展 `shared/api/client.ts`（共享 `requestWithParser`、批量查询/删除/复制/移动/ZIP 下载与 UTF-8 附件文件名解析）与 `types.ts`；`useArtifacts.ts` 增加集合查询与批量 mutation；`useProfileEventsSync` 的 `artifacts_changed` 同步失效全局集合；`AppLayout` 增加「文件」导航并注册 `/files` 路由；补齐中英文文案。
- 2026-12-21：更新 `docs/blueprint/artifacts.md` 第 4 节与 `docs/blueprint/frontend.md` 路由及批量文件交互约定。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-21T09:30:08+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0411_gen_f0001|minor|遗留|全局文件页及既有集合页总数收缩后未钳制越界页码|t0414|
|t0411_gen_f0002|minor|遗留|目标环境列表加载失败未展示错误原因与重试入口|t0415|
|t0411_gen_f0003|minor|遗留|全局页同名文件复选框可访问名称未包含环境信息|t0415|
|t0411_gen_f0004|minor|遗留|README 与 UI 设计 spec 仍描述三入口导航|t0415|
|t0411_gen_f0005|minor|遗留|E2E 未直接构造中文同名文件自动重命名断言|t0415|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`npm --prefix src/frontend test` 通过（107 files / 842 tests，含 `test:types`）；`npm --prefix src/frontend run design:lint` 与 `design:check` 通过；`npm --prefix src/frontend run build` 通过并校验 dist 新鲜度；`PYTHONPATH=src/backend:tests/fixtures .../gate_venv/bin/python -m pytest tests/e2e/test_t0411_artifact_bulk_management_e2e.py -v -n 0 -s` 通过（1 passed）。
- 黑盒：真实 ASGI 服务进程（`create_asgi_app` + uvicorn，加载生产前端 dist）与真实 Chrome 159.0.8154.112 无头浏览器；登录后完成单环境文件页批量 ZIP 下载（中文文件名归档）、批量复制同名自动重命名、批量移动中文文件与批量删除，再进入主导航 `/files` 全局页完成搜索筛选、跨页选择、批量 ZIP 下载、跨环境复制跳过同环境项、跨环境移动自动重命名与批量删除，最后核对单环境/全局列表一致、无未捕获页面错误，并验证复选框可访问名称、键盘聚焦与空格切换。证据：`.scratch/e2e_t0411/e2e.log`、`.scratch/e2e_t0411/capture.log`、`.scratch/e2e_t0411/capture_result.json`、`.scratch/e2e_t0411/single_files_batch.png`、`.scratch/e2e_t0411/global_files_page.png`。
- review：Round 1 PASS（single），5 条 minor 遗留至 t0414、t0415，无 critical/important。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 交付单环境文件批量选择/全选与四项批量操作、全局 `/files` 文件管理页、导航入口、API 客户端扩展、双语与可访问交互、组件与真实 Chrome E2E 回归；5 条非阻断 minor 见 t0414、t0415。

### 长期文档闭环

- 已更新 `docs/blueprint/artifacts.md` 第 4 节前端批量文件能力与测试覆盖，以及 `docs/blueprint/frontend.md` 路由表与第 5 节批量文件交互约定。
