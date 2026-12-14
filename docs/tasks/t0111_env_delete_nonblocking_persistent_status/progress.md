---
tid: "t0111"
slug: "env_delete_nonblocking_persistent_status"
title: "环境删除改为确认后即刻关闭与常驻进度状态"
kind: "entry"
created_at: "2026-11-28T03:19:06+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0111_env_delete_nonblocking_persistent_status"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "effb2c8a64293b36f880ad299c6db007fafe5633"
spec_source_sha: "effb2c8a64293b36f880ad299c6db007fafe5633"
depends_on: ""
conflicts_with: ""
spec: "profile_management"
note: "来源 p171；用户裁决保留二次确认但确认后立即关闭；根因为异步任务被建模成阻塞模态且状态未投影到列表行"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 前端：删除对话框收敛为纯二次确认，确认即关闭；新增 `useDeletionSessions` 以会话数组持有冻结目标、幂等键、提交阶段与超时，按 operation_id 去重并投影到列表行徽章与全局非阻塞状态条；刷新用 sessionStorage 恢复本标签页未终结会话。
- 后端：`POST /profile-deletions` 接受 `Idempotency-Key` 并作为批次身份，重复提交复用同一批次并加入既有意图，避免回执丢失后盲目重发造成重复删除；同步导出 OpenAPI 与生成类型。
- 门禁：`scripts/run_gates.sh` exit 0（protocol_drift / requirements / contract / unit / integration / design / frontend_test / frontend_build 全绿）；黑盒必需模式因缺 8 项 E2E 镜像与缓存前置在收集期 fail-closed（exit 77），本 task 无 `[deploy]` AC，真实栈顺延本地补验，不以桩结果冒充。
- review：full 双轴 3 轮；Round 1 code FAIL（2 important + 1 minor），Round 2 双轴 PASS，Round 3 修复最后一条 minor 后双轴 PASS，13/13 AC `TICK-VALID`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-28T04:48:31+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0111_code_f0001|important|已修|批次查询失败经 queryError 映射为「结果待确认」，刷新入口保留|src/frontend/src/features/profiles/useDeletionSessions.ts:190|
|t0111_code_f0002|important|已修|成功提示改为按 session.key 去重，每批只发一次且取首个完成目标|src/frontend/src/features/profiles/useDeletionSessions.ts:206|
|t0111_code_f0003|minor|已修|删除三个零引用删除 hook 及相关 import|src/frontend/src/features/profiles/useProfilesQuery.ts:360|
|t0111_test_f0001|minor|已修|新增 toast-item 计数断言，锁定每批一次成功提示|src/frontend/src/features/profiles/EnvironmentListPage.test.tsx:1129|
|t0111_test_f0002|minor|已修|清空筛选后断言行与徽章一致（Round 3 补齐）|src/frontend/src/features/profiles/EnvironmentListPage.test.tsx:1296|

### Round 2 (2026-11-28T04:56:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0111_code_f0004|minor|已修|提示文案改用首个真正 done 操作的名称，不再误指失败目标|src/frontend/src/features/profiles/useDeletionSessions.ts:213|

### Round 3 (2026-11-28T05:02:00+08:00)

Round 3 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh` exit 0；前端 Vitest 761/761、类型检查通过，后端 unit/integration 全绿，新增 9 项删除 API 集成用例与 42 项页面层用例（含提交阶段、多批次、刷新恢复、超时、迟到终态）。
- 黑盒：`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 在收集期因缺 8 项 E2E 镜像/缓存前置 fail-closed（exit 77）；本 task 无 `[deploy]` AC，已记录待本地补验，不以非 E2E 证据冒充。
- review：full 双轴 3 轮，Round 1 code FAIL、Round 2 双轴 PASS、Round 3 双轴 PASS；`task.py review-status` overall=PASS，13/13 AC `TICK-VALID`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 删除确认后立即关闭弹窗，进度改为列表行常驻徽章与全局非阻塞状态条；回执丢失用幂等键安全重取，多批次并存且按 operation_id 去重，超时有界轮询并支持状态刷新与失败重试。
- 遗留：真实 Docker/Chrome E2E 环境前置缺失，本地补验待执行。
- specs_index：`docs/specs/profile_management.md` 的 `tasks` 已登记 t111；`docs/blueprint/architecture.md` 已同步删除状态投影范式。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
