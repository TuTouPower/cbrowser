---
tid: "t0118"
slug: "runtime_resource_and_contract_hardening"
title: "运行时长生命周期资源与契约收口：缓存、探测配额、观测终止、操作日志与门禁稳定性"
kind: "entry"
created_at: "2026-11-30T16:39:32+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0118_runtime_resource_and_contract_hardening"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "4b548731651d78deba9ce998564a05908d300855"
spec_source_sha: "5432fc9287826d0973f662ada3bad3589d410097"
depends_on: ""
conflicts_with: "t0117"
spec: "proxy_management,release_deployment,runtime_lifecycle,ui_design_system"
note: "来源：2026-11-30 最近 10 天 commit 合并审阅的 P2/P3 资源、测试与部署契约问题；避免按单点补丁拆碎"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

无

## 实施笔记（2026-12-01）

- AC-001：GeoIP Reader 缓存按 (path, dev, ino, mtime_ns) 单飞构造；租约引用计数保证替换后的旧 Reader 在在途查询结束后 close；缓存上界 4；打开失败明确且不破坏旧查询。
- AC-002：Native CDP auth 状态按 (session, requestId) 隔离；requestPaused/重复 auth/target destroy/detach 清理，容量/TTL tombstone 防迟到复活；协议已核实 Fetch 无 requestFinished。
- AC-003/004：自动与 job 探测共用 semaphore；自动准入上界 concurrency+queue limit，超界写 failed/probe_queue_overflow；迁移 0022 持久化 endpoint fingerprint，启动把中断 pending 追加 failed，旧端点/凭据晚到不覆盖。
- AC-005：OperationJournal 区分内部 stop 与用户可重放操作；内部 stop 按 Profile/全局上界回收，保留期同 ID 同结果，过期旧请求不触碰新实例。
- AC-006：t095 墙钟断言退役，改为受控阻塞/释放事件证明并发与排队；串行实现会失败。
- 门禁稳定性根因：发布脚本原来把 revision/down_revision 累加成换行分隔的字符串，再用 `grep -qx` 逐个探测 head；完整套件下该探测间歇性漏掉一个 down_revision，让 `0003` 被误判成第二个 head，发布系统因此拒绝部署。已改为单次 `awk` 关联表计算唯一 head，去掉字符串探测路径；完整 `tests/unit -n 0` 2650 passed。
- AC-007：五项调优变量进入 compose/.env.example/release；wake 默认统一 45s，API 与 Supervisor 共用 runtime_tuning。
- AC-008：运行时横幅按启动失败/重试/收敛超时/未知来源映射，en/zh 移除“运行时协调错误”。
- 验证：非 E2E 门禁 `.scratch/gate_none_t118/manifest.json` all_passed=true；t118 新增单测 43 passed；完整门禁 `.scratch/gate_e2e_t118b/manifest.json` all_passed=true，run_id `9b864b2f10074f6a91f4ff32ca77109b`，E2E 67 passed/48 deselected（唯一排除 p188 主仓基线 `test_supervisor_real_container_retry_e2e`）。

## 规格审阅修订（2026-11-30）

审阅文件：`/tmp/codex_review_t117_t118.txt`。本次只修订规格，未修改代码、未执行 task/门禁/复现脚本。

|审阅项|结论|处置|落点|
|---|---|---|---|
|1. 部署测试漏实际唤醒等待|成立|AC-007 列出五项变量及单位/默认值/消费服务：`STREAM_ON_DEMAND=1`、`IDLE_SLEEP=1`、`IDLE_SLEEP_THRESHOLD=900s`、`STREAM_IDLE_GRACE_SEC=30s`、`WAKE_TIMEOUT_SEC=45s`；唤醒超时统一为一个值，由 API 自动化等待与 Supervisor 需求保留共同消费；测试不设值、显式开关、非默认值及实际消费；正式 release 固定、回退取目标 release 值，并在 `.env.example` 记录。|task.md AC-007、测试策略、Finalization|
|2. 探测归属/队列容量/终态规则未定义|成立|AC-003 明确自动与作业共享并发上限、在途/排队上界、过载结果和受理承诺；AC-004 明确 pending 在完成/失败/超时/重启/排队拒绝后的终态，历史仅追加，旧端点/旧凭据晚到结果不覆盖新观测，collection/单条解除 pending 且可重测。非范围允许内部存储/迁移承载探测身份，但不改用户可见语义。|task.md 范围、非范围、AC-003、AC-004|
|3. 操作日志缺保留上界与过期重放契约|成立|AC-005 要求配置 Profile/全局上界，保留期内同 operation 同结果，保留期外旧请求不得触碰新实例，只能得到与权威观测一致的过期/no-op 结果；区分内部 idle_sleep/reconcile stop 与用户可重放操作，覆盖超上界、同 ID 异请求、停机恢复、跨重启。|task.md AC-005、Finalization|
|4. Reader 在途查询时替换库|成立|AC-001 明确旧 Reader 在查询进行中不得提前关闭，旧查询结束后再关闭淘汰；新查询用新库；新库打开失败行为明确；缓存按配置路径有界，首次并发只构造一个有效 Reader。|task.md AC-001、测试策略|
|5. CDP 清理可用提前淘汰换有界|成立|AC-002 补同一活请求二次挑战、错误凭据重复挑战、跨 session 隔离、detach/destroy、迟到事件不复活的断言；清理需保护活跃请求；对固定 Chromium CDP 终态事件序列登记 `UNVERIFIED-SPIKE`，实施时以目标引擎验证锁定。|task.md AC-002、未知契约清单、测试策略|
|6. t095/横幅验收口径可再收紧|部分成立|t095 部分成立：改 AC-006 为受控阻塞/释放证明同时推进与超限排队，保留串行实现会失败的可证伪性，替换旧时序断言按测试退役规则留理由。横幅部分成立：改 AC-008 为按错误来源映射断言运行时失败/收敛超时呈现、新意图消失、传输异常不误入，不以禁用旧词为唯一断言。另核对该项引用的 p180 两份原始日志 `.scratch/review_10d/gates_unit.txt`、`t095_single.txt` 当前不存在，属于 pending 登记证据路径缺失；本次修订写域仅限两个 task 目录，不修改 pending，t118 实施时须重新留存证据，不能引用失效路径。|task.md AC-006、AC-008、测试策略；本 progress 留痕|
|跨 1. 串行约束与门禁归属|成立|t118 front matter 已登记 `conflicts_with=t117`，不新增硬依赖；两 task 不同 worktree 串行，t117 生命周期语义先稳定，t118 再做资源/契约收口；t117 的已知 t095 flake 由本 task AC-006 修复，t117 只按单跑复核记录，不把 flake 当作其行为回归。|task.md 依赖与约束、progress 留痕|
|跨 2. 门禁/场景/文档闭环落点|成立|AC-009 保留行为/回归，具体门禁命令放入测试策略并注明真实栈证据单独记录；Finalization 增加 `ui_design_system.md` 与 `blueprint/supervisor.md`，分别核对横幅文案与 stop operation 重放口径；真实栈整套 E2E 仍按 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 执行。|task.md AC-009、测试策略、Finalization|

未发现完全不成立项；第 6 项因原始证据路径缺失标记为部分成立并留痕。上述修订不改变 task 的 backlog 状态，不构成实现或验收。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-01T23:12:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0118_code_f0001|important|已修|converge_orphaned_pending_observations 与 fail_latest_pending_observation 按当前端点与凭据身份分区收敛|src/backend/cbrowser/adapters/database/repository.py:2666|
|t0118_code_f0002|important|已修|将 prestart_cleanup: 纳入 INTERNAL_OPERATION_PREFIXES，受 per-profile/global 上界裁剪|src/backend/cbrowser/supervisor/operation_journal.py:31|
|t0118_code_f0003|minor|已修|撤回范围外 preview_capture.py set_interest 改动，恢复到 diff_anchor 4b54873|src/backend/cbrowser/runtime_agent/preview_capture.py:391|
|t0118_code_f0004|minor|已修|prune_internal 解析 JSON 后校验 isinstance(record, dict)，非对象跳过|src/backend/cbrowser/supervisor/operation_journal.py:173|
|t0118_code_f0005|minor|撤回|非阻断圈复杂度提示，保留现有实现并在后续维护拆分；无行为缺陷|src/backend/cbrowser/runtime_agent/native_cdp.py:409|
|t0118_test_f0001|important|已修|新增 test_late_old_endpoint_terminal_does_not_shadow_current_pending 覆盖 A pending→切换 B→A 晚到→重启|tests/unit/test_t118_probe_quota_and_observation.py:174|
|t0118_test_f0002|important|已修|新增 test_prestart_cleanup_is_internal_and_pruned 覆盖 prestart_cleanup: 内部判定与 per-profile 上界裁剪|tests/unit/test_t118_operation_journal_retention.py:236|
|t0118_test_f0003|minor|已修|useRuntimeSnapshot.test.ts 新增 en/zh 横幅文案与无“协调错误”断言|src/frontend/src/app/useRuntimeSnapshot.test.ts:38|
|t0118_test_f0004|minor|撤回|protocols 已核实 Fetch 无 requestFinished，真实引擎认证由 test_p102_authenticated_proxy_sdk_hardening_e2e 覆盖，且有容量/TTL 兜底|tests/unit/test_t118_native_cdp_state_lifecycle.py:1|
|t0118_test_f0005|minor|撤回|.env.example 已包含完整五项变量、单位与消费服务说明，且 compose/release/API/Supervisor 行为消费已全部测到|tests/unit/test_t118_deployment_contract.py:77|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`.scratch/gate_e2e_t118d/manifest.json` 中 `protocol_drift_check`/`requirements_check`/`contract`/`unit`(2650 passed)/`integration`/`design_lint`/`design_check`/`frontend_test`/`frontend_build`/`image_packages` 全绿；随后修复 f003/f004/test_f002/test_f003 后重跑 `test_t118_*.py`+`test_t027_release_controller.py`（98 passed）、`test_t095_probe_job_progress.py -n 4`（7 passed）、`npm test --prefix src/frontend`（92 files / 787 passed）、`git diff --check` 通过
- 黑盒：`.scratch/gate_e2e_t118b/manifest.json` all_passed=true（67 passed/48 deselected，排除 p188 `test_supervisor_real_container_retry_e2e`）；`.scratch/gate_e2e_t118d` E2E 66 passed/1 failed（`test_supervisor_quota_chain_reaches_real_chrome` 在高负载下帧率窗口波动），随后单独复跑该用例 1 passed in 79.07s
- review：Round 2 独立 review 见 `review_code.md` / `review_test.md`
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- t118 进程级资源/探测/日志/部署/横幅收口完成；遗留见 p188/p189/p190/p191。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
