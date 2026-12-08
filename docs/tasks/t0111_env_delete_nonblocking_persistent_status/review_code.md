# Task review t111（reviewer_focus: 代码）

- task：`t111_env_delete_nonblocking_persistent_status`
- spec：`docs/tasks/t111_env_delete_nonblocking_persistent_status/task.md`
- diff_anchor：`effb2c8a64293b36f880ad299c6db007fafe5633`
- target：`git diff effb2c8a64293b36f880ad299c6db007fafe5633`
- round：1
- reviewed_at：2026-11-28T04:48:31+08:00

reviewed_scope: d823eed2acdfb6f8

## Findings

### t0111_code_f0001 - 首次批次查询失败显示「已受理」而非「结果待确认」

- 严重度：important
- 锚点：AC-0006（首次查询失败显示「结果待确认」与手动刷新入口，不误报未删除）
- 位置：`src/frontend/src/features/profiles/useDeletionSessions.ts:110-117`、`src/frontend/src/features/profiles/useDeletionSessions.ts:164-181`、`src/frontend/src/features/profiles/EnvironmentListPage.tsx:468-476`
- 问题：`submitMutation.onError`（:110-117）只在提交失败时把 session 置为 `unknown`；`useQueries`（:164-181）对批次查询失败没有任何 session 状态更新。因此「提交已受理、首次批次查询失败」时 `session.state === "accepted"` 且 `operations === []`，`stateLabel` 命中 `envDeleteAcceptedState`（`src/frontend/src/i18n.tsx:455` "Accepted, deleting in background" / "已受理，正在后台删除"），而非 `envDeleteUnknown`（`src/frontend/src/i18n.tsx:453` "结果待确认"）。虽然有刷新入口，但用户看到的是对进度的肯定式描述，与 AC-0006 明确要求的「结果待确认」不符。`envDeleteUnknown` 文案已被实现但绑定到提交错误分支，说明实现层区分了两种场景却漏掉查询失败这一支。
- 建议：在 `useQueries` 的结果上检测 `isError`（或给 session 增加 query-error 标记），当 `state === "accepted"` 且首次查询失败时让 `stateLabel` 走 `envDeleteUnknown`；保持刷新入口不变，且不把状态改成 `failed`/`rejected`。
- 最小修复方向：`DeletionView` 增加 `queryError: boolean`，`EnvironmentListPage.tsx:475` 的 `operations.length === 0` 分支前追加 `view.queryError ? t("envDeleteUnknown") : ...`。

### t0111_code_f0002 - 批量删除成功提示按目标逐个发出，违反「每批只提示一次」

- 严重度：important
- 锚点：AC-0004（出现删除成功提示，每批只提示一次）；范围「终态提示每批一次」
- 位置：`src/frontend/src/features/profiles/useDeletionSessions.ts:195-207`
- 问题：成功提示循环遍历每个 done 操作并逐个调用 `onNotice(operation.profile_name)`（:197-205），去重集合 `notified` 以 `operation.id` 为键（:198、:201）。一次批量提交含 N 个目标时产生 N 条 toast（由 `EnvironmentListPage.tsx:245-247` 的 `toast.show(t("envDeleteNotice", { name }))` 实际发出，`i18n.tsx:460` 文案为 "{name} deleted" / "{name} 已删除"）。AC-0004 与范围段均要求「每批只提示一次」，实现为「每目标一次」，多目标批次下用户看到 N 条成功提示；同一批内重复轮询不会重复提示，但批内多条的问题仍存在。
- 建议：按 session（批次）维度去重提示，每个 session 首次出现任一 done 操作时只发一条成功提示（可改为批次汇总文案或首个完成目标的名称），`notified` 键改用 `session.key`；部分失败的独立重试入口保持不变。

### t0111_code_f0003 - 删除流程重构后遗留三个零引用的导出 hook

- 严重度：minor
- 锚点：代码质量 / 死代码（未使用的函数）
- 位置：`src/frontend/src/features/profiles/useProfilesQuery.ts:371`（`useCreateDeletionsMutation`）、`:380`（`useDeletionBatchQuery`）、`:411`（`useRetryDeletionMutation`）
- 问题：本 diff 把 `EnvironmentListPage.tsx` 的删除提交/查询/重试改到 `useDeletionSessions`，移除了对这三个 hook 的 import。全仓（排除 node_modules/.git）grep 仅命中三处定义，无任何调用方，成为本次改动直接造成的死代码。
- 建议：删除这三个导出函数及其仅供它们的内部状态（若 `deletionKeys` 仍被 `useDeletionSessions` 使用则保留 `deletionKeys`）；若其它 task 仍需批量作业 hook，另立 follow-up，不在本 task 保留兼容 wrapper。

## 结论

- 本轮新发现：3 条（important 2，minor 1）
- 前轮 finding 复核：Round 1，无前轮
- 未进表的提示：
    - 文件过大（按降级规则不进表）：`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx` 1681 行（测试源码 important 阈值 1200，本 task 净增约 422 行）；`src/frontend/src/features/profiles/EnvironmentListPage.tsx` 614 行、`src/frontend/src/features/profiles/EnvironmentTable.tsx` 406 行（实现源码 minor 阈值 400，分别净增约 191 / 46 行）。均为手写源码，无生成物/vendor/lockfile 排除项。
    - 超时轮询 `useDeletionSessions.ts:169-179` 为 1s→5s 两档固定间隔，非递增「退避」；AC-0011 的核心（有界、不静默停止、手动刷新、阈值 150s 覆盖后端 120s 停止预算）已满足，仅措辞层面提示。
    - 只读验证：`EnvironmentListPage.test.tsx` 42/42 通过；`tests/integration/test_t078_deletion_api.py` 9/9 通过。测试通过不消除 f001/f002 的实现层 AC 偏差。
- 总体判断：AC-0004、AC-0006 存在实现层语义缺口（blocking important），覆盖打勾不成立，FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`confirmDelete`（`EnvironmentListPage.tsx:288-293`）先 `setDeleteTargets(null)` 再 `deletion.submit`，弹窗同周期关闭；`session.state === "submitting"` 映射 `envDeleteSubmitting`（:468-470），回执 `onSuccess` 写 `batchId` 后 `watched` 触发查询，行徽章由 `deletionStatusById` 注入；无阻塞进度模态。
- AC-0002：TICK-VALID，re_verified。批量入口与单项共用 `confirmDelete`；`deletionStatusById` 按 `profile_id` 建 Map（`useDeletionSessions.ts:209-225`），各目标行独立徽章；弹窗关闭后列表无模态遮罩，可继续操作。
- AC-0003：TICK-VALID，re_verified。徽章取自 `useQueries` 的批次数据（`useDeletionSessions.ts:164-193`），中间态 `stopping/cleaning` 由 `DELETION_STAGE_LABEL`（`EnvironmentTable.tsx:41-47`）呈现；弹窗关闭与列表重渲染不清除该投影。
- AC-0004：TICK-VOID，trust_prior。done 行清除、failed 行内错误与独立重试已实现，但成功提示逐目标发出（f002），「每批只提示一次」未落地，打勾不成立。
- AC-0005：TICK-VALID，re_verified。删除流程中无「取消」按钮（`DeleteEnvironmentsDialog.tsx` 仅剩确认前 cancel）；非终态会话显示 `envDeleteBackgroundNote`（`EnvironmentListPage.tsx:512-516`），`envDeleteDismiss` 仅终态出现，不承诺取消后端。
- AC-0006：TICK-VOID，trust_prior。拒绝态与回执丢失同键重取已实现，但首次批次查询失败显示 `envDeleteAcceptedState` 而非 `envDeleteUnknown`（f001），打勾不成立。
- AC-0007：TICK-VALID，re_verified。延迟提交期间 session 保持 `submitting`，`stateLabel` 显示 `envDeleteSubmitting`（:468-470）；`onSuccess` 后才写入 `batchId`/`acceptedAt` 并进入周期查询。
- AC-0008：TICK-VALID，re_verified。`sessions` 为数组，多个 `confirmDelete` 各自新增 session；`useQueries` 按 `batchId` 建独立查询；`operationByProfile`（`useDeletionSessions.ts:216-220`）按 `profile_id` 首次命中去重，后端 `_resolve_or_create_deletion`（`profile_service.py:933-989`）与 `seen` 集合（:920-924）保证不重复删除。
- AC-0009：TICK-VALID，re_verified。状态条（`EnvironmentListPage.tsx:449-...`）在 `deletion.sessions.length > 0` 时无条件渲染，与列表筛选/分页/切页无关；行徽章复用同一 `operationByProfile` 投影，切回后一致。
- AC-0010：TICK-VALID，re_verified。`loadSessions`（`useDeletionSessions.ts:35-51`）从 sessionStorage 恢复本标签页会话；`recoveredOnMount`（:149-158）仅对 `submitting`/`unknown` 用原 `key` 重取，`accepted` 会话按保存的 `batchId` 重新查询；终态会话不再触发 `refetchInterval`（:174），且不重新提交；sessionStorage 天然隔离其它标签页。
- AC-0011：TICK-VALID，re_verified。`TIMEOUT_MS = 150_000`（`useDeletionSessions.ts:12`）大于后端 `deletion_stop_timeout_seconds = 120.0`（`profile_service.py:351`）；`view.timedOut`（:188-191）显示 `envDeleteTimeout`；超时后 `refetchInterval` 返回 5000（:178）保持有界轮询，手动 `refresh` 入口常驻（:523-527）。
- AC-0012：TICK-VALID，re_verified。超时后非终态仍轮询，`refetchInterval` 在全部终态前不返回 false（:174-179）；`failed` 操作单独渲染重试按钮（:504-519），`refresh` 只 invalidate 批次查询（:234-247）；`notified`（:195-207）按 operation id 去重，重复成功提示不会发出。
- AC-0013：TICK-VALID，re_verified。单项与批量共用 `openDeleteDialog`/`confirmDelete` 与同一状态投影；只读运行 `EnvironmentListPage.test.tsx` 42/42、`test_t078_deletion_api.py` 9/9 通过，未见控制台错误或状态撕裂证据。

coverage = 11/13

verdict: FAIL

## Round 2 (2026-11-28T04:57:24+08:00)

- round：2
- reviewed_at：2026-11-28T04:57:24+08:00
- diff_anchor：`effb2c8a64293b36f880ad299c6db007fafe5633`
- target：`git diff effb2c8a64293b36f880ad299c6db007fafe5633`
- 复审方式：以当前 worktree 完整 diff/源码为准，逐条核实 f001/f002/f003 的修复是否真实落地，不采信处置表；扫描修复引入的新问题。

reviewed_scope: 072884386257d4ca

### 本轮 Findings

### t0111_code_f0004 - 批次成功提示取首个目标名称，部分失败时会误报失败目标已删除

- 严重度：minor
- 锚点：行为缺陷 + 失败场景：批次首个目标失败、后续目标成功时，成功 toast 报告失败目标已删除，与行内失败状态矛盾
- 位置：`src/frontend/src/features/profiles/useDeletionSessions.ts:206-214`
- 问题：f002 修复把提示改为按 session 去重（`:203` 以 `view.session.key` 为键），满足「每批只提示一次」；但 `:213` 取 `view.session.targets[0]?.name ?? done.profile_name` 作为提示文案的名称，取的是确认顺序的首个目标而非实际收敛到 done 的操作。场景：确认顺序 [A, B]，A 在 cleaning 失败、B 收敛到 done 时，`done` 为 B 的操作，但 toast 显示「A 已删除」（`i18n.tsx:460` `envDeleteNotice: "{name} deleted"`）；此时 A 的行内徽章仍显示失败与重试入口、B 的行已消失，用户收到与界面状态矛盾的成功反馈。该误报由本轮修复引入（Round 1 逐 done 操作提示时名称取自 `done.profile_name`）。
- 建议：改用实际成功操作的 `done.profile_name`，或改为不指向具体目标的批次级文案（如复用 `envDeleteBatchSummary` 的成功变体）；保留按 `session.key` 的一次性去重。
- 严重度说明：仅提示文案错指目标，项目状态投影、去重频率与重试入口均正确，不阻断 AC 语义，故定 minor。

### 结论

- 前轮 finding 复核（以 diff/代码为准）：
    - t0111_code_f0001（AC-0006 首次查询失败标签）：**已消除**。`DeletionView` 新增 `queryError: boolean`（`useDeletionSessions.ts:33`），由 `results[index]?.isError === true` 填充（`:197`）；`stateLabel` 在 `session.state === "unknown"` 之后、`operations.length === 0` 之前新增 `view?.queryError ? t("envDeleteUnknown") : ...` 分支（`EnvironmentListPage.tsx:475-476`）。测试 `shows submitting, rejected and unknown receipt states with recovery` 新增首次批次读取失败断言 `envDeleteUnknown` 与刷新入口，实测通过。
    - t0111_code_f0002（AC-0004 成功提示按目标逐个发出）：**已消除**。通知 effect 改为遍历 `views`、以 `view.session.key` 去重（`useDeletionSessions.ts:201-215`），每个 session 最多一次；测试 `closes the dialog on confirm and keeps durable deletion progress visible` 新增 `expect(screen.getAllByTestId("toast-item")).toHaveLength(1)`（两目标批次），实测通过。
    - t0111_code_f0003（三个零引用导出 hook）：**已消除**。`useProfilesQuery.ts` 删除 `useCreateDeletionsMutation` / `useDeletionBatchQuery` / `useRetryDeletionMutation` 及配套的两个 type import（`ProfileDeletionBatchResponse`、`ProfileDeletionOperation`）；全仓 grep 三个 hook 名零命中，`useQuery`/`extensionKeys`/`useEffect` 等保留符号仍有引用，未引入新死代码。
- 本轮新发现：1 条（minor，f004；由 f002 修复引入）
- 未进表的提示：
    - 文件过大（按降级规则不进表）：`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx` 1685 行（测试源码 important 阈值 1200）；`EnvironmentListPage.tsx` 616 行、`EnvironmentTable.tsx` 406 行、`useProfilesQuery.ts` 1653 行（实现源码 minor 阈值 400）。均为手写源码，无生成物/vendor/lockfile 排除项。
    - `EnvironmentListPage.tsx:477-481` 的嵌套三元缩进不一致（`:terminal` 分支相对上层外缩），语义无误，仅风格提示，不进表。
    - 三处前轮 blocker 均已独立核实修复；只读运行 `EnvironmentListPage.test.tsx` 42/42、`npm run test:types` 通过、`test_t078_deletion_api.py` 9/9 通过。
- 总体判断：无未解决 critical/important，全部 AC 打勾在代码层成立，仅余 1 条 minor（f004），PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`confirmDelete`（`EnvironmentListPage.tsx:275-280`）先 `setDeleteTargets(null)` 再 `deletion.submit`，弹窗同周期关闭；`session.state === "submitting"` 映射 `envDeleteSubmitting`（`:468-470`），`onSuccess` 写入 `batchId` 后 `watched`（`useDeletionSessions.ts:161-164`）触发查询，行徽章由 `deletionStatusById`（`EnvironmentListPage.tsx:282-298`）注入；无阻塞进度模态。
- AC-0002：TICK-VALID，re_verified。批量与单项共用 `confirmDelete`；`deletionStatusById` 按 `profile_id` 建 Map，各目标行独立徽章；弹窗关闭后列表无遮罩，可继续操作。
- AC-0003：TICK-VALID，re_verified。徽章取自 `useQueries` 的批次数据（`useDeletionSessions.ts:165-199`），中间态 `stopping/cleaning` 由 `DELETION_STAGE_LABEL`（`EnvironmentTable.tsx:41-47`）呈现；弹窗关闭与列表重渲染不清除该投影。
- AC-0004：TICK-VALID，re_verified。f002 修复后通知按 `session.key` 去重（`useDeletionSessions.ts:201-215`），两目标批次 toast 数断言为 1；done 行清除、failed 行内错误与独立重试（`:504-519`）不变。f004 为提示名称错指的 minor，不改变本 AC 的「每批一次/行消失/失败重试」语义。
- AC-0005：TICK-VALID，re_verified。删除流程中无「取消」按钮（`DeleteEnvironmentsDialog.tsx` 仅剩确认前 cancel）；非终态会话显示 `envDeleteBackgroundNote`（`EnvironmentListPage.tsx:514-518`），`envDeleteDismiss` 仅终态出现，不承诺取消后端。
- AC-0006：TICK-VALID，re_verified。f001 修复后 `queryError`（`useDeletionSessions.ts:33,197`）驱动 `stateLabel` 在首次查询失败时走 `envDeleteUnknown`（`EnvironmentListPage.tsx:475-476`），刷新入口常驻（`:525-529`）；拒绝态与回执丢失同键重取不变。
- AC-0007：TICK-VALID，re_verified。延迟提交期间 session 保持 `submitting`，`stateLabel` 显示 `envDeleteSubmitting`（`:468-470`）；`onSuccess` 后才写 `batchId`/`acceptedAt` 并进入周期查询。
- AC-0008：TICK-VALID，re_verified。`sessions` 为数组，多批各自新增；`useQueries` 按 `batchId` 建独立查询；`operationByProfile`（`useDeletionSessions.ts:217-233`）按 `profile_id` 首次命中去重；后端 `seen` 集合与按 profile 加锁（`profile_service.py:920-930`）保证不重复删除。
- AC-0009：TICK-VALID，re_verified。状态条（`EnvironmentListPage.tsx:449-...`）在 `deletion.sessions.length > 0` 时无条件渲染，与筛选/分页/切页无关；行徽章复用同一 `operationByProfile` 投影，切回后一致。
- AC-0010：TICK-VALID，re_verified。`loadSessions`（`useDeletionSessions.ts:36-52`）从 sessionStorage 恢复本标签页会话；`recoveredOnMount`（`:150-159`）仅对 `submitting`/`unknown` 用原 `key` 重取，`accepted` 按保存的 `batchId` 重新查询；终态不触发 `refetchInterval`（`:175`），不重新提交；sessionStorage 隔离其它标签页。
- AC-0011：TICK-VALID，re_verified。`TIMEOUT_MS = 150_000`（`useDeletionSessions.ts:12`）大于后端停止预算 120s（`profile_service.py:351`）；`view.timedOut`（`:189-192`）显示 `envDeleteTimeout`；超时后 `refetchInterval` 返回 5000（`:179`）保持有界轮询，手动 `refresh` 入口常驻（`:525-529`）。
- AC-0012：TICK-VALID，re_verified。超时后非终态仍轮询，`refetchInterval` 在全部终态前不返回 false（`:175-179`）；`failed` 操作单独渲染重试按钮（`EnvironmentListPage.tsx:504-519`），`refresh` 只 invalidate 批次查询（`useDeletionSessions.ts:242-255`）；`notified`（`:77,201-215`）按 session 去重，成功提示不重复。
- AC-0013：TICK-VALID，re_verified。单项与批量共用 `openDeleteDialog`/`confirmDelete` 与同一状态投影；只读运行 `EnvironmentListPage.test.tsx` 42/42、`npm run test:types` 通过、`test_t078_deletion_api.py` 9/9 通过，未见控制台错误或状态撕裂证据。

coverage = 13/13

verdict: PASS

## Round 3 (2026-11-28T05:06:11+08:00)

- round：3
- reviewed_at：2026-11-28T05:06:11+08:00
- diff_anchor：`effb2c8a64293b36f880ad299c6db007fafe5633`
- target：`git diff effb2c8a64293b36f880ad299c6db007fafe5633`
- 复审方式：以当前 worktree 完整 diff/源码为准，独立核实 f004 修复是否落地，不采信处置表；扫描修复引入的新问题。

reviewed_scope: 124c9047cbff2125

### 本轮 Findings

无（clean review，0 条新发现；finding 编号无新增，下一条仍为 f005）。

### 结论

- 前轮 finding 复核（以 diff/代码为准）：
    - t0111_code_f0004（成功提示取 `targets[0]` 误报失败目标）：**已消除**。`useDeletionSessions.ts:206-213` 现在用 `const done = view.operations.find((operation) => operation.stage === "done")` 取得首个真正收敛到 done 的操作，并以 `onNotice(done.profile_name)`（`:213`）发提示；不再读 `session.targets[0]`。场景复核：确认顺序 [A, B]，A 在 cleaning 失败、B 收敛到 done，`done` 即 B 的操作，toast 显示 B，与行内 A 失败/B 行消失一致。按 `session.key` 的一次性去重（`:203`、`:210`）保留，成功提示仍每批一次。测试 `closes the dialog on confirm and keeps durable deletion progress visible` 的 `toast-item` 数量为 1 仍然通过。
- 本轮新发现：0 条
- 未进表的提示：
    - 文件过大（按降级规则不进表）：`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx` 1691 行（测试源码 important 阈值 1200）；`EnvironmentListPage.tsx` 616 行、`useProfilesQuery.ts` 1653 行、`EnvironmentTable.tsx` 406 行（实现源码 minor 阈值 400）。均为手写源码，无生成物/vendor/lockfile 排除项。
    - 复杂度：`EnvironmentListPage.tsx:468-487` 的七层嵌套三元未达圈复杂度 ≥15 的 minor 阈值（约 CC=8），且本轮未新增分支，不进表。
    - 只读验证：`EnvironmentListPage.test.tsx` 42/42、`npm run test:types` 通过、`tests/integration/test_t078_deletion_api.py` 9/9 通过。
- 总体判断：无未解决 critical/important，本轮无新增 finding，全部 AC 打勾在代码层成立，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`confirmDelete`（`EnvironmentListPage.tsx:275-280`）先 `setDeleteTargets(null)` 再 `deletion.submit`，弹窗同周期关闭；`session.state === "submitting"` 映射 `envDeleteSubmitting`（`:468-470`），`onSuccess` 写 `batchId` 后 `watched`（`useDeletionSessions.ts:161-164`）触发查询，行徽章由 `deletionStatusById`（`EnvironmentListPage.tsx:282-298`）注入；无阻塞进度模态。
- AC-0002：TICK-VALID，re_verified。批量与单项共用 `confirmDelete`；`deletionStatusById` 按 `profile_id` 建 Map，各目标行独立徽章；弹窗关闭后列表无遮罩，可继续操作。
- AC-0003：TICK-VALID，re_verified。徽章取自 `useQueries` 批次数据（`useDeletionSessions.ts:165-199`），中间态 `stopping/cleaning` 由 `DELETION_STAGE_LABEL`（`EnvironmentTable.tsx:41-47`）呈现；弹窗关闭与列表重渲染不清除投影。
- AC-0004：TICK-VALID，re_verified。f004 修复后通知按 `session.key` 去重（`:203`、`:210`），名称取 `done.profile_name`（`:206-213`）即实际成功目标；两目标批次 toast 数为 1；done 行清除、failed 行内错误与独立重试（`EnvironmentListPage.tsx:504-519`）不变。
- AC-0005：TICK-VALID，re_verified。删除流程中无「取消」按钮（`DeleteEnvironmentsDialog.tsx` 仅剩确认前 cancel）；非终态会话显示 `envDeleteBackgroundNote`（`EnvironmentListPage.tsx:514-518`），`envDeleteDismiss` 仅终态出现，不承诺取消后端。
- AC-0006：TICK-VALID，re_verified。`queryError`（`useDeletionSessions.ts:33,197`）驱动 `stateLabel` 在首次查询失败时走 `envDeleteUnknown`（`EnvironmentListPage.tsx:475-476`），刷新入口常驻（`:525-529`）；拒绝态与回执丢失同键重取不变。
- AC-0007：TICK-VALID，re_verified。延迟提交期间 session 保持 `submitting`，`stateLabel` 显示 `envDeleteSubmitting`（`:468-470`）；`onSuccess` 后才写 `batchId`/`acceptedAt` 并进入周期查询。
- AC-0008：TICK-VALID，re_verified。`sessions` 为数组，多批各自新增；`useQueries` 按 `batchId` 建独立查询；`operationByProfile`（`useDeletionSessions.ts:217-233`）按 `profile_id` 首次命中去重；后端 `seen` 集合与按 profile 加锁（`profile_service.py:920-930`）保证不重复删除。
- AC-0009：TICK-VALID，re_verified。状态条（`EnvironmentListPage.tsx:449-...`）在 `deletion.sessions.length > 0` 时无条件渲染，与筛选/分页/切页无关；行徽章复用同一 `operationByProfile` 投影，切回后一致。
- AC-0010：TICK-VALID，re_verified。`loadSessions`（`useDeletionSessions.ts:36-52`）从 sessionStorage 恢复本标签页会话；`recoveredOnMount`（`:150-159`）仅对 `submitting`/`unknown` 用原 `key` 重取，`accepted` 按保存的 `batchId` 重新查询；终态不触发 `refetchInterval`（`:175`），不重新提交；sessionStorage 隔离其它标签页。
- AC-0011：TICK-VALID，re_verified。`TIMEOUT_MS = 150_000`（`useDeletionSessions.ts:12`）大于后端停止预算 120s（`profile_service.py:351`）；`view.timedOut`（`:189-192`）显示 `envDeleteTimeout`；超时后 `refetchInterval` 返回 5000（`:179`）保持有界轮询，手动 `refresh` 入口常驻（`:525-529`）。
- AC-0012：TICK-VALID，re_verified。超时后非终态仍轮询，`refetchInterval` 在全部终态前不返回 false（`:175-179`）；`failed` 操作单独渲染重试按钮（`EnvironmentListPage.tsx:504-519`），`refresh` 只 invalidate 批次查询（`useDeletionSessions.ts:242-255`）；`notified`（`:77,201-215`）按 session 去重，成功提示不重复。
- AC-0013：TICK-VALID，re_verified。单项与批量共用 `openDeleteDialog`/`confirmDelete` 与同一状态投影；只读运行 `EnvironmentListPage.test.tsx` 42/42、`npm run test:types` 通过、`test_t078_deletion_api.py` 9/9 通过，未见控制台错误或状态撕裂证据。

coverage = 13/13

verdict: PASS
