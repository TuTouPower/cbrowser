---
pid: "p171"
slug: "env_delete_stuck_progress_modal_and_ambient_status"
status: "closed"
resolution: "transferred"
reason: "已核实阻塞模态与无常驻状态仍在，按用户裁决保留确认但确认即关，转交 t111"
fix_ref: "t111"
---
# p171 环境删除卡在进度弹窗“正在删除环境”且关闭后无可见状态

- 来源：用户 2026-11-27 反馈：“点击删除某个环境，会弹出一个弹窗，然后一直是‘删除中’，卡在那里，要等很久。不能我点击删除就立刻删除吗？在界面上显示一个‘删除中’的状态，这样用户交互设计更好，你思考一下。”bug-to-pending 分析登记，未在生产代码落修复。
- 现象：
    - 环境列表（`/`）点击单项或批量删除 → 居中确认弹窗 → 点“删除”后弹窗原地变为进度态：标题 `envDeleteProgressTitle` = “正在删除环境”，逐项阶段显示“已排队 / 正在停止 / 正在清理”，底部唯一按钮为 `t("cancel")` = “取消”（`DeleteEnvironmentsDialog.tsx:62-76, 140-196`）。
    - 运行态环境的删除在 `stopping` 阶段可停留很久（后端上限 120s，叠加 Supervisor 收敛与 Docker teardown），阶段文案长时间不变，用户感知为“卡在删除中”。
    - 点“取消”只关弹窗，不取消后端删除；关闭后页面任何位置都不再显示“正在删除 / 正在停止”，列表行仍是普通状态，仿佛什么都没发生。用户失去进度可见性，只能等列表在某次 `done` 后突然刷新、环境消失。
    - 用户期望：点击即触发删除，界面上以常驻“删除中”状态呈现，而不是被模态弹窗扣住。
- 影响：
    - 单项删除与批量删除共用同一进度弹窗（`EnvironmentListPage.tsx:274-282, 461-494`），同类症状覆盖两条入口及表格/卡片两种布局。
    - 关闭弹窗后 `useDeletionBatchQuery` 仍在页面顶层每秒轮询（`useProfilesQuery.ts:380-409`），后端删除继续但用户无处观察；重新打开任意删除时 `openDeleteDialog` 把 `deletionBatchId` 置空，旧批次进度被丢弃。
    - “取消”按钮语义误导：文案承诺取消，实际只关闭弹窗（AC-004 明确“关闭不取消后端”），既没有取消能力，也没有“后台继续”的正确提示。
    - 不阻断数据正确性：后端删除最终收敛到 done/failed；影响的是用户感知、可控感与等待体验。
- 根因（可验证机制与分类）：**产品交互/UX 设计缺陷 + 后端收敛延迟**，非环境、非配置、非测试假绿。
    1. **进度呈现被建模成阻塞式模态**：`DeleteEnvironmentsDialog.tsx:62-73` 以 `operations !== null` 判定 `started`，以“全部 op 为 done/failed”判定 `settled`；`settled` 前底部按钮固定为 `t("cancel")`，组件无超时、无兜底、无“后台继续”出口。后端已是 `POST /profile-deletions` 返回 202 + 后台任务（异步），UI 却用一个必须等到终态才能点“完成”的模态把用户扣住，违背“后台异步”的初衷。
    2. **轮询无超时/无异常兜底**：`useProfilesQuery.ts:389-396` 的 `refetchInterval` 只要存在非终态 op 就永远返回 1000ms；后端任务若崩溃未写 failed、或重启后未 `resume_pending_deletions`，前端永久停在进度态。
    3. **缺少环境状态呈现**：`useProfilesQuery.ts:398-407` 仅在 `doneIds` 非空时 invalidate 列表；`stopping/cleaning` 期间行数据不刷新，页面没有把 `deletionBatch.operations` join 到行上的“删除中”徽章。因此关弹窗后没有任何常驻状态——正是用户要求补的那一块。对照：批量 start/stop/move 已在页面底部用非阻塞 `role="status"` 横幅 `env-batch-job-status`（`EnvironmentListPage.tsx:430-447`）呈现进度，删除是唯一用阻塞模态的异类。
    4. **后端动作本身耗时真实存在**：`profile_service.py:1147-1187` 的 stop 阶段写 `desired_state=stopped` 后循环等待 Supervisor 上报 `stopped`，最长 `deletion_stop_timeout_seconds = 120.0`（L351），轮询 0.5s；Supervisor 侧有 30s fallback 扫描（`supervisor/runner.py:54-65`）、Docker teardown（`container.stop(timeout=8)` + 网络/容器删除，单次调用 `network_timeout=30s`），cleaning 阶段多个 `shutil.rmtree` 无超时（`profile_service.py:1202-1333`）。即使 UI 改好，实际删除仍可能需要一分钟以上，需要给出时间预期或收敛优化。
    5. **同类/对照位点**：
        - 已确认同类：单项 + 批量删除共用 `DeleteEnvironmentsDialog` 与 `useDeletionBatchQuery`；“取消”按钮误导语义对两条入口同时成立。全仓仅此一处 `refetchInterval`（已 grep 确认），无其他同类轮询位点。
        - 对照（正面，可复用）：批量 start/stop/move 的 `env-batch-job-status` 非阻塞横幅（SSE 驱动，p152/t095）。
        - 另一删除路径（症状不同，范围待定）：详情页 `MaintenanceTab.tsx:150-194` 走同步 `DELETE /profiles/{id}`（`router.py:544-582`、`profile_service.py:1335-1369` 内联 `await`），HTTP 阻塞到终态、无进度弹窗；同属“删除要等很久”，但不符合本条的“弹窗卡住”现象，不默认纳入本次修复范围。
- 设计诉求与建议方向（供立项参考，不在本条修代码）：
    - 保留确认弹窗作为破坏性操作的二次确认（safety），但**确认后立即关闭弹窗**，不把用户留在进度态里；若用户明确要求去掉确认，应作为独立可选项评估，不与本条混在一起。
    - 把删除进度改成**常驻环境状态**：确认后目标行立即显示“删除中”徽章（join `deletionBatch.operations` by `profile_id`，复用 `operationByProfile` 现有 join 方式）；done → 行消失 + toast；failed → 行内错误 + 重试入口。用户可继续操作列表。这与现有 `env-batch-job-status` 的非阻塞范式一致，不必新造交互。
    - 修正按钮语义：进度态按钮改为“关闭 / 后台继续”，并提示删除仍在后台进行；不要叫“取消”。
    - 增加前端兜底：批次非终态超过阈值（如 150s，覆盖后端 120s + 余量）显示“删除耗时异常”并提供重试/反馈入口，避免无限轮询无提示。
    - 后端层面单独评估：核对 Supervisor 事件丢失/收敛慢导致吃满 120s 的原因；阶段文案加时间预期（如“正在停止，最长约 2 分钟”）；清理阶段大目录 rmtree 是否需超时/分段。此项与 UI 改造可拆成不同验收点。
- 测试缺口：
    - 前端 `EnvironmentListPage.test.tsx:378-397` 的 fake 每次 `getDeletionBatch` 都把非终态 op 直接推进到 done/failed，从不产生持续中间态，因此“进度态卡住”零覆盖；也没有“关弹窗后常驻状态仍在”的断言。
    - 应补组件/页面层：持续 `stopping/cleaning` 下进度呈现、关弹窗后行内“删除中”徽章、done/failed 转换、按钮文案语义、超时兜底；需覆盖单项与批量两条入口。
    - 后端 `tests/unit/test_t078_deletion_lifecycle.py` / `tests/integration/test_t078_deletion_api.py` 把 poll/timeout 缩小到 0.01~0.02s / 1~5s，无生产 120s/0.5s 常量、无 stage 停留时长或 SLA 断言、无“Supervisor 事件丢失吃满 120s”的端到端场景；真实栈证据在 gitignore 的 `.scratch/local_verify_20261118/`（p128），仓库内不可复现。
- 线索：
    - `.scratch/repro_delete_stuck.test.tsx` + `.scratch/repro_delete_stuck.vitest.config.mjs`：执行 `./src/frontend/node_modules/.bin/vitest run --config .scratch/repro_delete_stuck.vitest.config.mjs`，2 passed。
        - 用例 A：直接渲染生产 `DeleteEnvironmentsDialog`，operations 固定 `stage: "stopping"`，断言标题“正在删除环境”、阶段“正在停止”、底部按钮为“取消”而非“完成”——证明无超时/无“后台继续”出口。
        - 用例 B：渲染生产 `EnvironmentListPage`，`getDeletionBatch` 永远返回 `stopping`，确认后关弹窗，断言 body 不再含“正在删除环境/正在停止”（无常驻状态），且 2.3s 内 `getDeletionBatch` 调用次数继续增加（后台轮询未停）。未访问真实服务、未删除任何环境；证据为组件结构与交互复现，不冒充真实浏览器耗时测量。
- 处理：t111；resolution=transferred；reason=已核实阻塞模态与无常驻状态仍在，按用户裁决保留确认但确认即关，转交 t111
