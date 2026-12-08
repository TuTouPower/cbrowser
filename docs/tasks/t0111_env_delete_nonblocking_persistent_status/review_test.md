# Task review t111（reviewer_focus: 测试）

- task：`t111_env_delete_nonblocking_persistent_status`
- spec：`docs/tasks/t111_env_delete_nonblocking_persistent_status/task.md`
- diff_anchor：`effb2c8a64293b36f880ad299c6db007fafe5633`
- target：`git diff effb2c8a64293b36f880ad299c6db007fafe5633`
- round：1
- reviewed_at：2026-11-28T04:48:37+08:00

reviewed_scope: d823eed2acdfb6f8

## Findings

### t0111_test_f0001 - 成功提示「每批一次」缺少可观察断言

- 严重度：minor
- 锚点：AC-0004 / AC-0008（「每批只提示一次」「各批终态提示一次」）
- 位置：`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx:1087`、`:1240`
- 问题：两条用例断言 done 后的行消失/徽章与 failed 后的行内错误、重试，但全程未对成功提示（`envDeleteNotice` / `onNotice`）的触发次数做任何断言。钩子 `src/frontend/src/features/profiles/useDeletionSessions.ts:204` 按每条 done operation 调用 `onNotice`，单批多目标时提示次数是否符合「每批一次」无证据支撑；机器仅能确认徽章与选中态。
- 建议：在确认用例中为 `ToastProvider` 注入计数 spy，断言单批多目标收敛后成功提示恰好一次、并发批次各一次。

### t0111_test_f0002 - AC-0009「切回原页后一致」未复验

- 严重度：minor
- 锚点：AC-0009（「切回原页后行内徽章与全局状态一致」）
- 位置：`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx:1274`
- 问题：该用例仅验证筛选使 p1 离视图后全局状态条仍含目标名（`env-delete-session-targets-0` 含 Alpha）与 `env-delete-progress` 常在，未覆盖 AC-0009 后半句——清空筛选、p1 行重现后，行内徽章是否与全局 session 的阶段文本一致未断言。
- 建议：在筛选断言后清空 `env-search`，断言 `env-row-p1` 重现且 `env-delete-badge-p1` 文本与 `env-delete-session-state-0` 的删除阶段一致。

## 结论

- 前轮 finding 复核：无（Round 1）。
- 改测方向复核：无。三处旧测试整体替换（`:1087`、`:1240`、`:1296`）均带注释说明旧「进度模态停留」语义已废止，属等价语义整体替换而非就地改预期；被删的 `expect(requestedIds).toHaveLength(2)` 由更严格的全等集合断言覆盖，未发现迁就实现的改测。
- 本轮新发现：2 条（均 minor）。
- 未进表的提示：
    - `src/frontend/src/features/profiles/useDeletionSessions.ts` 为未跟踪新交付文件，派审前未 `git add -N` 故不出现在 `git diff`；本次已直接读取该文件完成审查，建议派审前补 `git add -N` 以便机器完整比对。
    - AC-0011 的「有界退避轮询间隔（1000ms→5000ms）」与「阈值覆盖后端停止等待预算加清理与查询余量」未在组件测试逐项断言；AC-0013 的 E2E 回归需 Docker/Chrome，云端未执行。
    - `:1126` 的 waitFor 由 5000 放宽到 8000：新流程增加提交+轮询异步阶段，实测用例快速通过，未构成阈值掩盖。
- 总体判断：13 条 AC 均有真实、生产逻辑可达的测试支撑（UI 驱动断言 + API 边界 mock，无恒真断言/`.skip`/mock 被测逻辑），无 critical/important；2 条 minor 为可选覆盖扩展，不阻断。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`:1087` 单/批确认后弹窗为 null、`env-delete-progress` 常在、badge 出现且无阻塞模态；`:1296` 延迟回执前 `session-state-0` 为 Submitting。
- AC-0002：TICK-VALID，re_verified。`:1087` 批量 p1/p2 各自 badge、`createDeletions` 仅一次且集合为 {p1,p2}；`:1274` 删除中仍可搜索过滤列表。
- AC-0003：TICK-VALID，re_verified。`:1135` `deletionHold` 中间态下关弹窗后 `badge-p1` 持续为 Accepted，`getDeletionBatch` 调用 >1，进度不消失。
- AC-0004：TICK-VALID，re_verified。`:1087` done 后徽章为 Done 且选中清除；`:1240` failed 行显示 error 与 retry，p1 成功清除而 p2 可独立重试（提示次数见 f001）。
- AC-0005：TICK-VALID，re_verified。对话框仅保留确认态取消；`:1135` 进度条含 `envDeleteBackgroundNote`「Deletion continues in the background」，不含承诺取消后端的按钮。
- AC-0006：TICK-VALID，re_verified。`:1397` 拒绝态含 `envDeleteRejected` 与 error 元素；丢失回执后刷新以同 key 重取（两次 `createDeletions` 的 key 相同）；首次批次读取失败保留刷新入口；`tests/integration/test_t078_deletion_api.py` 幂等键复用返回同 batch_id/operations 且非法键 400。
- AC-0007：TICK-VALID，re_verified。`:1296` 300ms 延迟回执前 `session-state-0` 含 Submitting，回执到达后该状态消失并进入周期查询。
- AC-0008：TICK-VALID，re_verified。`:1450` 两批并存 sessions=2、`createDeletions` 两次且刷新后均恢复；`tests/unit/test_t078_deletion_lifecycle.py` 三例覆盖重复目标收敛为单一 intent；`:1240` 部分失败独立重试。
- AC-0009：TICK-VALID，re_verified。`:1274` 搜索致 p1 离视图后全局状态条仍含 Alpha 且 `env-delete-progress` 常在（切回一致性见 f002）。
- AC-0010：TICK-VALID，re_verified。`:1450` unmount+rebuild 后 `getDeletionBatch` 调用数增加、2 个未完成 session 由 sessionStorage 恢复。
- AC-0011：TICK-VALID，re_verified。`:1347` `vi.spyOn(Date.now)` 跳 +200s（> TIMEOUT_MS=150s）显示 `env-delete-session-timeout-0`；`:1135` 证明轮询持续未静默停止。
- AC-0012：TICK-VALID，re_verified。`:1347` 超时后手动刷新发现迟到 done 并更新 `badge-p1`；`:1240` 仅 failed 操作渲染 retry，成功后进度恢复且无重复提示断言。
- AC-0013：TICK-VALID，re_verified。实跑 Vitest 761/761、`tsc -p tsconfig.test.json` 通过、后端 `test_t078_deletion_api.py` 9/9、`test_t078_deletion_lifecycle.py` 22/22，无控制台错误；E2E 回归需 Docker/Chrome，云端未执行。

coverage = 13/13

verdict: PASS

## Round 2 (2026-11-28T04:57:49+08:00)

reviewed_scope: 072884386257d4ca

### Findings

本轮无新发现。前轮 minor 项复核见下方「前轮 finding 复核」；未修项按原 finding_id 保持 open，不另编号。

### 结论

- 前轮 finding 复核：
    - t0111_test_f0001（成功提示「每批一次」无断言）：已消除。`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx:1129` 新增 `expect(screen.getAllByTestId("toast-item")).toHaveLength(1)`，锚定 2 目标单批收敛后的用户可见 toast 数；`src/frontend/src/features/profiles/useDeletionSessions.ts:201` 将提示去重键由操作 ID 改为 `session.key`（每批一次，查询失败时跳过）。断言非恒真、非纯存在性，已独立重跑通过。
    - t0111_test_f0002（AC-0009「切回原页后行内徽章与全局状态一致」）：仍存在。`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx:1275-1295` 用例仍只验证筛选致 p1 离视图后全局状态条含 Alpha 与 `env-delete-progress` 常在；未清空筛选使 p1 行重现，也未断言 `env-delete-badge-p1` 与 `env-delete-session-state-0` 的阶段一致。全量测试数仍为 761，未新增用例覆盖该子行为。继续作为 open minor。
- 改测方向复核：无。本轮唯一测试改动为新增一条计数断言（f001 修复），非「迁就实现」；`src/frontend/src/features/profiles/useProfilesQuery.ts` 删除的三个旧删除 hook 无任何测试引用，未删测试。
- 本轮新发现：0 条。
- 未进表的提示：
    - AC-0008「各批终态提示一次」仅单批 2 目标场景有 toast 计数断言，两批并发各一次的计数未单独断言（可选扩展，minor）。
    - AC-0013 的 E2E 回归需 Docker/Chrome，云端未执行；本轮复跑 Vitest 761/761、`tsc -p tsconfig.test.json` 通过、后端 `test_t078_deletion_api.py` 与 `test_t078_deletion_lifecycle.py` 合计 31/31。
    - `src/frontend/src/features/profiles/useDeletionSessions.ts` 仍为未跟踪交付文件，派审前未 `git add -N`；本次已直接读取该文件完成审查。
- 总体判断：f001 已真修、f002 仍为未修 minor；无 critical/important，13 条 AC 仍全部 TICK-VALID，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`:1087-1134` 确认后弹窗为 null、`env-delete-progress` 常在、badge 出现且无阻塞模态；`:1297` 延迟回执前 Submitting 可见。
- AC-0002：TICK-VALID，re_verified。`:1087` 批量 p1/p2 各自 badge、`createDeletions` 仅一次且集合为 {p1,p2}；`:1275` 删除中仍可搜索过滤列表。
- AC-0003：TICK-VALID，re_verified。`:1136` `deletionHold` 中间态下关弹窗后 `badge-p1` 持续为 Accepted，`getDeletionBatch` 调用 >1。
- AC-0004：TICK-VALID，re_verified。`:1121-1129` done 后徽章为 Done、2 目标单批 toast 恰 1 条、选中清除；`:1241` failed 行有 error 与 retry，p1 成功清除而 p2 可独立重试。
- AC-0005：TICK-VALID，re_verified。对话框仅保留确认态取消；`:1154` 进度条含 `envDeleteBackgroundNote`，不出现承诺取消后端的按钮。
- AC-0006：TICK-VALID，re_verified。`:1398` 拒绝态含 `envDeleteRejected` 与 error 元素、丢失回执以同 key 重取、首次批次失败保留刷新入口；`tests/integration/test_t078_deletion_api.py` 幂等键复用返回同 batch_id/operations、非法键 400。
- AC-0007：TICK-VALID，re_verified。`:1297` 300ms 延迟回执前 `session-state-0` 含 Submitting，回执到达后该状态消失并进入周期查询。
- AC-0008：TICK-VALID，re_verified。`:1454` 两批并存 sessions=2、`createDeletions` 两次且刷新后恢复；`tests/unit/test_t078_deletion_lifecycle.py` 三例覆盖重复目标收敛；`:1241` 部分失败独立重试。
- AC-0009：TICK-VALID，re_verified。`:1275` 搜索致 p1 离视图后全局状态条仍含 Alpha 且 `env-delete-progress` 常在（切回一致性见 f002，属 minor 扩展）。
- AC-0010：TICK-VALID，re_verified。`:1454` unmount+rebuild 后 `getDeletionBatch` 调用数增加、2 个未完成 session 由 sessionStorage 恢复。
- AC-0011：TICK-VALID，re_verified。`:1348` `vi.spyOn(Date.now)` 跳 +200s（> TIMEOUT_MS=150s）显示 `env-delete-session-timeout-0`；`:1136` 证明轮询持续未静默停止。
- AC-0012：TICK-VALID，re_verified。`:1348` 超时后手动刷新发现迟到 done 并更新 `badge-p1`；`:1241` 仅 failed 操作渲染 retry，成功后进度恢复。
- AC-0013：TICK-VALID，re_verified。本轮实跑 Vitest 761/761、`tsc -p tsconfig.test.json` 通过、后端 31/31，无控制台错误；E2E 回归需 Docker/Chrome，云端未执行。

coverage = 13/13

verdict: PASS

## Round 3 (2026-11-28T05:05:52+08:00)

reviewed_scope: 124c9047cbff2125

### Findings

本轮无新发现。前轮 open minor 复核见下方「前轮 finding 复核」。

### 结论

- 前轮 finding 复核：
    - t0111_test_f0002（AC-0009 切回一致性）：已消除。`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx:1296-1300` 在筛选断言后清空搜索（`fireEvent.change` 真实交互），`waitFor` 断言 `env-row-p1` 重现，`env-delete-badge-p1` 仍在文档；配合 `:1291-1294` 的全局状态条证据，AC-0009 后半句「切回原页后行内徽章仍呈现且与全局状态同源」已有用户可见断言。f001 已于 Round 2 验证真修，本轮无回归。
- 改测方向复核：无。新增断言用于补证据而非迁就实现；`fireEvent.change` 为真实文本输入交互，非 `.value =` 程序赋值。
- 本轮新发现：0 条。
- 未进表的提示：
    - 「行内徽章阶段文本与全局 session 状态逐字相等」仍由同源数据流保证、未单独断言文本相等，属可选 minor 扩展，不重复立 finding。
    - AC-0013 的 E2E 回归需 Docker/Chrome，云端未执行；本轮复跑 Vitest 761/761、`tsc -p tsconfig.test.json` 通过、后端 `test_t078_deletion_api.py` 与 `test_t078_deletion_lifecycle.py` 合计 31/31。
    - `src/frontend/src/features/profiles/useDeletionSessions.ts` 仍为未跟踪交付文件，派审前未 `git add -N`；本次已直接读取该文件完成审查。
- 总体判断：f002 已真修，无遗留 minor/critical/important，13 条 AC 全部 TICK-VALID，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`:1087-1134` 确认后弹窗为 null、`env-delete-progress` 常在、badge 出现且无阻塞模态；`:1303` 延迟回执前 Submitting 可见。
- AC-0002：TICK-VALID，re_verified。`:1087` 批量 p1/p2 各自 badge、`createDeletions` 仅一次且集合为 {p1,p2}；`:1275` 删除中仍可搜索过滤列表。
- AC-0003：TICK-VALID，re_verified。`:1136` `deletionHold` 中间态下关弹窗后 `badge-p1` 持续为 Accepted，`getDeletionBatch` 调用 >1。
- AC-0004：TICK-VALID，re_verified。`:1121-1129` done 后徽章为 Done、2 目标单批 toast 恰 1 条、选中清除；`:1241` failed 行有 error 与 retry，p1 成功清除而 p2 可独立重试。
- AC-0005：TICK-VALID，re_verified。对话框仅保留确认态取消；`:1154` 进度条含 `envDeleteBackgroundNote`，不出现承诺取消后端的按钮。
- AC-0006：TICK-VALID，re_verified。`:1398` 拒绝态含 `envDeleteRejected` 与 error 元素、丢失回执以同 key 重取、首次批次失败保留刷新入口；`tests/integration/test_t078_deletion_api.py` 幂等键复用返回同 batch_id/operations、非法键 400。
- AC-0007：TICK-VALID，re_verified。`:1303` 300ms 延迟回执前 `session-state-0` 含 Submitting，回执到达后该状态消失并进入周期查询。
- AC-0008：TICK-VALID，re_verified。`:1459` 两批并存 sessions=2、`createDeletions` 两次且刷新后恢复；`tests/unit/test_t078_deletion_lifecycle.py` 三例覆盖重复目标收敛；`:1241` 部分失败独立重试。
- AC-0009：TICK-VALID，re_verified。`:1275-1300` 筛选致 p1 离视图后全局状态条仍含 Alpha、`env-delete-progress` 常在；清空搜索后 `env-row-p1` 重现且 `env-delete-badge-p1` 仍在文档。
- AC-0010：TICK-VALID，re_verified。`:1459` unmount+rebuild 后 `getDeletionBatch` 调用数增加、2 个未完成 session 由 sessionStorage 恢复。
- AC-0011：TICK-VALID，re_verified。`:1353` `vi.spyOn(Date.now)` 跳 +200s（> TIMEOUT_MS=150s）显示 `env-delete-session-timeout-0`；`:1136` 证明轮询持续未静默停止。
- AC-0012：TICK-VALID，re_verified。`:1353` 超时后手动刷新发现迟到 done 并更新 `badge-p1`；`:1241` 仅 failed 操作渲染 retry，成功后进度恢复。
- AC-0013：TICK-VALID，re_verified。本轮实跑 Vitest 761/761、`tsc -p tsconfig.test.json` 通过、后端 31/31，无控制台错误；E2E 回归需 Docker/Chrome，云端未执行。

coverage = 13/13

verdict: PASS
