---
tid: "t0395"
slug: "incremental_download_reconciliation"
title: "下载增量同步与列表查询去除历史文件重复校验"
kind: "bug"
created_at: "2026-12-14T21:45:17+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0395_incremental_download_reconciliation"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "094b221f451e67c5a55b10b88767ba81232fa4ce"
spec_source_sha: "094b221f451e67c5a55b10b88767ba81232fa4ce"
depends_on: ""
conflicts_with: "t0393"
spec: "storage_and_artifacts,runtime_lifecycle"
note: "P0，消除巡检和列表查询对未变化下载文件的重复读取与校验"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 将 `GET /api/v1/profiles/{id}/artifacts` 改为纯索引读取（`artifacts.list_for_profile`），移除列表请求路径上的目录扫描与阻塞等待；`ProfileArtifactCatalog` 细化 `_items_lock` 与按环境串行的 `_reconcile_locks`，确保列表读取不等待文件校验。
- 在 `ProfileArtifactCatalog` 新增持久化源文件元数据指纹缓存 `download_sync_state.json`（记录 `size`/`mtime_ns`/`ctime_ns`/`dev`/`ino` 与 `sha256`）、`O_NOFOLLOW` 流式分块读取/校验与写入前后元数据比对（防符号链接、防校验期并发改写与并发删除复活）、写入静默期保护（后台对账 `settle_seconds=0.2`）及超配额暂缓与 `delete_artifact` 空间恢复自动唤醒。
- 在 `asgi_app.py` 接入 `watchfiles.awatch` 监听 `/exchange/downloads` + 低频元数据补偿巡检（`1.0s`）、受控 CDP 自动化断开回调、`ZygoteSandboxCoordinator.on_profile_stopped` 停机后最终对账及启动全量对账，并经 `asyncio.to_thread` 在后台工作线程运行重 I/O；Round 2 修复 multi-loop `app` 复用锁竞争及 Round 1 review finding；Round 3 将增量下载同步链路拆分为 `download_sync.py`、`download_reconciler.py`、`artifact_delete.py` 与 `download_scheduler.py`（压低所有改动模块行数及圈复杂度），补齐 `delete_artifact` 与并发对账间的 `_pending_deletes` 防复活保护、按环境并发调度与并发启动对账（消除跨环境大文件阻塞）、`RLock` 内分配单调对账序号与线程锁保护及关闭事件循环安全兜底、`os.scandir` 瞬时 `OSError` 保留缓存，以及 `test_t0395_*` 并发/乱序补齐与分拆。
- 对照 `tests/unit/test_p194_download_auto_sync.py` 与 `tests/integration/test_next_core_asgi_lifecycle.py` 中旧查询触发同步测试：按规范整段退役并保留注释，新增事件驱动、零读取、阻塞、并发改写与停机找回覆盖（`tests/unit/test_t0395_incremental_download_sync.py`）；同步更新 `docs/blueprint/artifacts.md`、`docs/specs/storage_and_artifacts.md` 与 `docs/specs/runtime_lifecycle.md`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-14T22:25:11+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0395_code_f0001|important|已修|同名同大小超配额缓存改按sha256判重而非name+size|src/backend/cbrowser/next_core/artifacts_and_extensions.py|
|t0395_code_f0002|minor|已修|按profile加asyncio.Lock串行应用对账结果防旧active_downloads覆写|src/backend/cbrowser/next_core/asgi_app.py|
|t0395_code_f0003|minor|已修|delete_artifact移出全局锁外哈希并引入mutation_epoch与对账对齐|src/backend/cbrowser/next_core/artifacts_and_extensions.py|
|t0395_code_f0004|minor|已修|合并只读哈希与暂存复制为单一流式校验helper|src/backend/cbrowser/next_core/artifacts_and_extensions.py|
|t0395_code_f0005|minor|已修|拆分子方法降低reconcile_profile_downloads/delete_artifact/app圈复杂度|src/backend/cbrowser/next_core/artifacts_and_extensions.py|
|t0395_test_f0001|minor|已修|补齐完成与取消双分支evaluate_idle_sleep放行及静默期active_downloads断言|tests/unit/test_t0395_incremental_download_sync.py|
|t0395_test_f0002|minor|已修|补齐乱序watcher批次、watcher异常降级及单次os.read OSError重试用例|tests/unit/test_t0395_incremental_download_sync.py|

### Round 2 (2026-12-14T22:55:10+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0395_code_f0005|minor|已修|拆分download_sync/download_reconciler/artifact_delete/download_scheduler降低函数圈复杂度至15以下且主文件小于基线|src/backend/cbrowser/next_core/download_reconciler.py|
|t0395_code_f0006|important|已修|delete_artifact第一段锁先unlink cached_hits并对to_hash登记_pending_deletes防并发对账复活已删条目|src/backend/cbrowser/next_core/artifact_delete.py|
|t0395_code_f0007|important|已修|run_download_sync_loop与启动全量对账改为按profile并发任务调度避免单环境大文件阻塞其他环境|src/backend/cbrowser/next_core/download_scheduler.py|
|t0395_code_f0008|minor|已修|单调epoch改在_profile_reconcile_lock内分配且loop锁与SSE发射纳入seq锁并捕获已关闭loop异常|src/backend/cbrowser/next_core/download_scheduler.py|
|t0395_code_f0009|minor|已修|reconcile_catalog_downloads将os.scandir前移至快照与finalize前使瞬时OSError不清空_sync_state|src/backend/cbrowser/next_core/download_reconciler.py|
|t0395_test_f0003|minor|已修|删除未使用_chaotic_awatch并用Event门控_targeted_awatch在ordered.bin同步及SSE订阅后投递乱序批次|tests/unit/test_t0395_download_watch_and_sleep_guard.py|

### Round 3 (2026-12-14T23:21:46+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0395_code_f0010|minor|遗留|Round 3双审已PASS，为保持已审reviewed_scope有效不回改源码，由follow-up草稿t0399移除artifacts_and_extensions未使用import stat|t0399|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`tests/unit` 全量（734 passed + 1 serial passed，34 subtests）、`tests/integration` 全量（23 passed）以及定向增量同步/监听防休眠/并发断连/生命周期/卫生/依赖套件（47 passed，含 `test_t0395_incremental_download_sync.py` 7 passed、`test_t0395_download_watch_and_sleep_guard.py` 4 passed、`test_t0395_download_concurrency_and_disconnect.py` 5 passed、`test_t0395_download_lifecycle_integration.py` 1 passed、`test_next_core_asgi_lifecycle.py`、`test_p194_download_auto_sync.py`、`test_t0372_core_decouple_and_unified_cli.py`、`test_repo_hygiene.py`、`test_t051_generation_hygiene.py`、`test_t0370_legacy_cleanup_and_deps.py`）全部通过。
- 黑盒：真实 Docker `cbrowser-core:2.0.0` + 6 个常驻 `cbrowser-zygote:2.0.0` 容器隔离基准（`.scratch/e2e_t0395/live_benchmark_ac0005.py`，`run_id=b17282c9`）与真实 Google Chrome + `cbrowser-core` UI SSE 验证（`.scratch/e2e_t0395/live_ui_and_sse_e2e.py`）：112 个合计 503,776,000 B（约 480.44 MiB）历史下载首次同步后，60s 空闲 cgroup CPU 中位数 1.3471%（proc1 0.7357%~1.0395% < 3%）、`/proc/1/io` `rchar_delta` 共 17,568 B（历史文件零读取）；60s 每秒 1 次列表查询中位延迟 3.708 ms（最大 80.593 ms）、cgroup CPU 中位数 1.4135%、`rchar_delta` 17,568 B；投放 1 MiB（1,048,576 B）新文件 0.3956 s 列表可见、0.4037 s 完成下载且 SHA-256 校验通过（`rchar_delta` 2,099,344 B），UI `/profiles/{id}/files` 无需刷新自动收到 SSE 并展示同名同大小覆盖两个版本（证据见 `.scratch/e2e_t0395/ac0005_report.json` 与 `.scratch/e2e_t0395/live_files_ui.png`）。
- review：`review_code.md` Round 3 判 PASS、`review_test.md` Round 3 判 PASS（全部 5 条 AC 均为 `TICK-VALID`，仅余 1 条非阻断 minor `t0395_code_f0010` 由 `t0399` 遗留跟进）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 消除周期巡检、列表查询与自动化断开对历史未变下载文件的重复内容读取与摘要计算；`GET /artifacts` 纯读索引、无目录扫描及校验阻塞，后台事件监听+补偿对账+停机后对账与真机基准全部达标。

### 长期文档闭环

已将规格变更回写至 `docs/specs/storage_and_artifacts.md`、`docs/specs/runtime_lifecycle.md` 及 `docs/blueprint/artifacts.md`（front matter `spec: "storage_and_artifacts,runtime_lifecycle"`；本任务无独立 spike）。
