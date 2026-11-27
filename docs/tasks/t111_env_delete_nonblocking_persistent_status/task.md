# Task spec

## 背景

p171 来自用户 2026-11-27 反馈：点击环境删除后弹窗原地变成进度态（「正在删除环境」），阶段文案长时间停在「正在停止」，底部唯一按钮「取消」只关弹窗不取消后端；关弹窗后页面任何位置都不再显示删除进度，用户失去可见性。2026-11-28 核实当前 main：生产组件 `DeleteEnvironmentsDialog.tsx` 仍以 `operations !== null` 判定 started、以全部终态判定 settled，settled 前按钮固定 `t("cancel")`；`useProfilesQuery.ts` 的 `refetchInterval` 只存在非终态 op 就永远返回 1000ms，无超时兜底；删除进度未 join 到列表行，`doneIds` 非空才 invalidate。

根因是状态模型错配：后端 `POST /profile-deletions` 返回 202 + 后台任务，前端却用「必须等终态才能退出」的阻塞模态承载异步任务，且删除状态真相（`deletionBatch.operations`）没有投影到列表行。对照批量 start/stop/move 已用非阻塞 `role="status"` 横幅 `env-batch-job-status` 呈现进度，删除是唯一异类。按铁律，改动目标是消除阻塞模态、建立单一删除状态投影，而非调轮询间隔或补文案。用户 2026-11-28 裁决：保留二次确认（safety），确认后立即关闭弹窗，不把用户扣在进度态。

## 契约区

### 范围

- `DeleteEnvironmentsDialog`：保留破坏性操作二次确认；点「删除」确认后立即关闭弹窗，不再原地切换到进度模态。
- 删除进度改为常驻非阻塞状态：确认后目标行按 `profile_id` join `deletionBatch.operations` 显示「删除中」徽章；`done` → 行消失 + 成功 toast；`failed` → 行内错误 + 重试入口。复用现有 `operationByProfile` join 方式与 `env-batch-job-status` 的非阻塞范式，不新造交互。
- 进度态按钮语义从「取消」改为「关闭 / 后台继续」，明确提示删除仍在后台进行，不再承诺用户可取消后端任务。
- 前端超时兜底：批次非终态超过阈值（覆盖后端 `deletion_stop_timeout_seconds=120.0` 加余量）显示「删除耗时异常」与重试/反馈入口，不再无限静默轮询；终态后停止轮询。
- 单项删除与批量删除两条入口统一到同一状态投影与交互语义（共用同一对话框与 `useDeletionBatchQuery`）。

### 非范围

- 不改后端删除收敛算法、120s 超时常数、Supervisor 30s fallback 扫描与 Docker teardown；该领域收敛延迟因单列为独立验收点或后续 task。
- 不去掉二次确认弹窗（用户 2026-11-28 明确裁决保留）。
- 不改详情页 `MaintenanceTab` 的同步 `DELETE /profiles/{id}` 路径：症状是 HTTP 阻塞而非模态卡住，p171 已标注范围待定，不默认纳入。
- 不新增 feature flag、兼容 wrapper 或双轨删除路径。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：单项删除点击确认后，确认弹窗立即关闭，目标环境行在同一交互周期内出现「删除中」常驻徽章；页面不再出现阻塞式进度模态。
- [ ] AC-002：批量删除确认后弹窗同样立即关闭，每个目标行各自显示「删除中」徽章；用户可继续操作列表（滚动、切换表格/卡片布局、触发其他非删除操作）。
- [ ] AC-003：后端删除持续处于 `stopping`/`cleaning` 中间态时，行内「删除中」徽章持续可见，不随弹窗关闭或列表重渲染而消失；不存在「关弹窗后无处观察进度」的窗口。
- [ ] AC-004：批次项收敛到 `done` 后对应行从列表消失并出现删除成功提示；收敛到 `failed` 后对应行显示行内错误与可点击的重试入口。
- [ ] AC-005：删除过程中不再出现承诺取消后端的「取消」按钮；若仍展示进度出口，文案为「关闭 / 后台继续」并明确提示删除在后台进行。
- [ ] AC-006：批次非终态超过前端兜底阈值时，页面显示「删除耗时异常」及重试/反馈入口；阈值大于后端 120s 上限，不再出现无提示的无限轮询。
- [ ] AC-007：所有目标 op 进入终态后 `useDeletionBatchQuery` 停止轮询；重新打开任意删除对话框时旧批次进度不再被无提示丢弃。
- [ ] AC-008：单项与批量两条入口的上述行为一致；既有删除相关单元、组件与 E2E 回归通过，无新增控制台错误、状态撕裂或误删。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-006 的「超过阈值」用注入时钟/可控计时器在组件测试验证，不依赖真实等待 120s；其余 AC 全部可自动测试：组件与页面层用 mock `getDeletionBatch` 返回持续 `stopping` 中间态，断言弹窗关闭、行内徽章、按钮文案、超时提示与轮询停止；E2E 断言删除完成后行消失与成功提示。真实后端收敛耗时不在本 task 验证（见有意不测）。

## 上下文区

- 关联 spec：docs/specs/profile_management.md
- 来源：p171（2026-11-28 核实：阻塞模态、无常驻行状态、「取消」语义误导、无超时兜底在代码仍存在；用户裁决保留二次确认但确认后立即关闭）

### 有意不测

- 真实 120s 后端收敛耗时与 Supervisor 事件丢失吃满超时的场景：属后端独立验收，本 task 用注入时钟验证前端兜底，不测真实耗时。
- 详情页 `MaintenanceTab` 同步 `DELETE` 路径：症状不同且 p171 标注范围待定，不在本 task。

### 测试策略

- 补组件/页面层测试：持续 `stopping`/`cleaning` 下的进度呈现、关弹窗后行内徽章、done/failed 转换、按钮文案语义、超时兜底、轮询停止，覆盖单项与批量两条入口。
- 修正现有 `EnvironmentListPage.test.tsx` 中每次 `getDeletionBatch` 都把非终态直接推进到终态的 fake，使其能产生持续中间态。
- 门禁按 `docs/blueprint/testing.md`：`scripts/run_gates.sh` 与 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：`deletionBatch.operations` 按 `profile_id` join 错位会把删除中状态写到错误的行；轮询停止条件出错会导致状态不刷新或请求不止；确认即关弹窗若未同步触发后端请求会造成删除漏发。
- 回退：单实现 commit，失败时 `git revert`；不保留旧阻塞模态或双轨路径。

### 依赖与约束

- 复用现有 `env-batch-job-status` 非阻塞横幅范式与 `operationByProfile` join 方式，避免第二种进度呈现机制。
- 后端 120s 收敛与清理优化明确不在本 task；本 task 只消费后端已有的 deletion batch 状态。
- 不新增依赖与配置开关。

### Finalization 时更新的 blueprint

- `docs/specs/profile_management.md`：front matter `tasks` 登记 t111。
- `docs/blueprint/architecture.md`：记录删除状态单一投影与非阻塞呈现范式，说明与批量操作横幅的一致性。
