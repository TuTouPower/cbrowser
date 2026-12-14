---
tid: "t0117"
slug: "runtime_convergence_and_idle_lifecycle_root_fix"
title: "运行时收敛与空闲生命周期根因修复：按需 Stream、消费者释放、预览投递与意图栅栏"
kind: "entry"
created_at: "2026-11-30T16:39:32+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0117_runtime_convergence_and_idle_lifecycle_root_fix"
worktree: ""
review_level: "full"
review_limit: "8"
verify_limit: "5"
diff_anchor: "5432fc9287826d0973f662ada3bad3589d410097"
spec_source_sha: "5432fc9287826d0973f662ada3bad3589d410097"
depends_on: ""
conflicts_with: ""
spec: "profile_preview,runtime_lifecycle,webrtc_remote_display"
note: "来源：2026-11-30 最近 10 天 commit 合并审阅（t094–t116）的 P1 生命周期问题；按开发铁律合并为单一根因修复面; budget: review_limit: 5->6; PASS 后仅同步 AC-002/长期文档预算口径与 review disposition，需最终重审确认 scope; budget: review_limit: 6->7; Round 6 测试发现 AC-006 测试缺 generation，已修并重跑 final16，需最终重审; budget: review_limit: 7->8; md_format 仅调整 Markdown 排版，需最终重审确认 scope"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-11-30：实现 Gateway 权威 `presence` 控制面（无 Agent/Stream 也可返回零 Viewer），Supervisor 以 viewer/handshaking/foreground 快照更新单一消费者模型；`active=False` 释放改为先取快照，迟到释放不覆盖新连接/新握手。
- 2026-11-30：按需 Stream 启动统一经过预算与退避；替换既有 Stream 的每次启动尝试扣额度，fresh 按需仅在启动失败时扣额度；首次带需求、always-on 与停机清理的启动归属由该规则统一，媒体拓扑修复与空闲回收不单独扣额度。新增无需求媒体网/Gateway 固定端点修复，不拉起 Stream、不重启 Browser；预算耗尽后保留拓扑修复机会。
- 2026-11-30：预览策略启动从 DB/实例文件重建；投递过期后观察循环重新注册；订阅兴趣增加 TTL/续租，Supervisor 独立过期并通知 Agent；API 周期重发活动租约以覆盖 Supervisor 重启。
- 2026-11-30：idle_sleep 在状态缓存非权威/无当前 generation 时直接 no-op；Repository 对缺失或陈旧代次拒绝；保留同权威代次下手动启动 Profile 的正常休眠。
- 测试：新增/更新 consumer presence、迟到释放、未知 Gateway、预算窗口、零 Viewer 修网、预览策略重启、缺失代次、workbench on-demand 流兼容断言；非 E2E 全量门禁通过（见收尾报告）。
- 评审修复：Gateway presence 快照无代次的问题改为 Supervisor 消费者修订号围栏，在途旧快照晚到不会清除新握手；idle_sleep PATCH 返回后复检消费者并补偿 wake；预览策略重建移入后台任务，避免 API lifespan 串行等待；扫描侧拓扑修复取得 Stream singleflight 锁；媒体网重建在缺失/非合规路径重新连接同一 Browser，并避免已附着时重复 attach；预览策略文件与内存 policy 按 epoch 合并，同 epoch 任一方 disabled 优先。
- 新增真实栈 `tests/e2e/test_t117_media_topology_recovery_e2e.py`：Gateway 脱离与媒体网删除后零 Viewer 修复、Browser PID/容器身份保持、合法 Viewer 拉起单一 Stream 且故障到首帧 ≤20s。

## 规格审阅修订（2026-11-30）

审阅文件：`/tmp/codex_review_t117_t118.txt`。本次只修订规格，未修改代码、未执行 task/门禁/复现脚本。

|审阅项|结论|处置|落点|
|---|---|---|---|
|1. 手动启动优先缺成功分支|成立|AC-006 改为三分支：同权威代次且满足空闲阈值允许 idle_sleep；缺失/陈旧代次 HTTP 200 no-op 且不改状态；新 manual start/stop 胜过旧休眠决策；补在途消费者、旧 wake、重启后计时起点与 wake 代次。保留公开 202 契约。|task.md AC-006、测试策略|
|2. 零消费者/未知/迟到消息未区分|成立|AC-001 要求 Gateway 零 Viewer 证明（无 active socket/握手/前后台观看者），以实例/事件围栏接受；503/timeout/投递失败/Gateway 重启不算零；迟到释放/轮询不得清新闻；增加双 Viewer、最后释放失败、旧事件晚到、Gateway 重启断言。|task.md AC-001、AC-007、测试策略|
|3. 预算扣减与拓扑修复结算未定义|成立|AC-002 明确启动尝试扣额度、拓扑修复和空闲回收不单独扣额度、并发入口共享额度、退避后无需重启续跑；保留 Gateway 瞬断宽限与协议拒绝；要求首次带需求/always-on/停机清理归属在实现笔记中明确并测试。|task.md AC-002、依赖与约束|
|4. 无需求修网与首帧量纲未验收|成立|AC-003 增加无 Viewer 时下一次扫描（≤30s）修复媒体拓扑且不拉起 Stream、不重启 Browser；AC-004 明确三组时延：按需首帧中位数 ≤5.0s、唤醒全链路中位数 ≤15.0s、故障注入端到端单次 ≤20.0s；要求证明故障真实发生、固定端点、Stream 单次创建、Browser PID 不变、framesDecoded。|task.md AC-003、AC-004、测试策略、有意不测|
|5. 策略与订阅混为一体|成立|拆为持久策略与有限期订阅：AC-005 规定 DB+实例绑定 policy 文件为权威，API 重启/落盘失败/投递过期/旧 epoch 分别收敛；订阅兴趣不跨 API 重启假定有效，Supervisor 按绝对租约到期清除，最后观察者释放/过期归零，合法新请求重建；补关闭清帧、旧事件不复活、多观察者释放聚合。|task.md 范围、AC-005、Finalization|
|跨 1. 串行约束文字互相抵触|成立|删除“core.py/profile_service.py 之外”的错误表述；明确两 task 不同 worktree 串行，t118 已登记 `conflicts_with=t117`，该边是对称冲突提示而非硬依赖；t117 无硬依赖。|task.md 依赖与约束|
|跨 2. 门禁/场景/文档闭环落点|成立|`[deploy]` 移到 AC-004 前；AC-008 只保留行为回归，具体门禁命令放入测试策略；AC-004 真实栈证据单独归属；已知 t095 并行 flake 由 t118 AC-006 修复，t117 命中时单跑复核并留证，不吞掉其它失败；Finalization 增加 `webrtc_remote_display.md` 并明确以现行 Docker 媒体网形状/后续生效约定为准。|task.md AC-004、AC-008、测试策略、Finalization|

未发现不成立项。上述修订不改变 task 的 backlog 状态，不构成实现或验收。

## 阻塞记录（2026-12-01）

- 非 E2E 全量门禁：`scripts/run_gates.sh` exit 0（`.scratch/gate_none/manifest.json` all_passed=true）。
- t117 新增的真实栈 E2E 与既有 t113 生命周期 E2E 串行 4/4 通过；但完整 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 在本机多次被外部 Chrome/输入时序偶发阻断（`test_gateway_ac001_auth_e2e` Chrome code-sign clone 缺 framework；`test_gateway_ac007_visibility_e2e` 帧窗口；`test_stream_selkies_tokens_e2e` key input；均非 t095 已知 flake，单跑可通过），未取得 all_passed manifest。
- Round 2 独立 review 仍 FAIL：AC-004 的固定端点/IPC/3 次样本和完整 E2E 证据、AC-006「在途消费者不得写 stopped」的严格语义（当前实现为 API consumer fence + 补偿 wake + 扫描防拆）、以及 AC-004/005 契约修订的用户确认记录仍需产品/验收裁决。实现代码、测试与文档已保留在本 worktree，未提交实现 commit。

## Review 处置

- 2026-11-30 用户确认记录：用户先要求「按 Codex 审阅结论修订 t117、t118 两份 task 规格……改完提交」，并在规格修订提交后启动本 task 执行。
- 2026-12-01 用户确认记录：用户要求「都按你推荐的来吧」，明确接受严格验收：完整 E2E 除已证明的主仓基线缺陷外必须全绿；AC-004 恢复三故障、固定端点与 3 次样本；AC-005 恢复多观察者独立释放；AC-006 采用序列化消费者栅栏的强语义。对应实现与证据见下。

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 5 (2026-12-01T16:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0117_code_f0023|minor|已修|预算口径已统一为 replacement 每次尝试、fresh 仅失败；progress 与 AC/spec 同步|task.md AC-002; progress.md:29|
|t0117_code_f0024|minor|已修|wake SLA 文档与测试 docstring 同步 20s/p189|webrtc_remote_display.md:124|
|t0117_code_f0025|minor|已修|续期进入租约锁，释放后不会被在途续期复活|runtime_coordinator.py|
|t0117_code_f0026|minor|已修|policy 文件落后控制 epoch 时 fail-closed 等待落盘|preview_capture.py|
|t0117_code_f0027|minor|遗留|commit await 窄窗口由补偿保证，已登记 p190|t0324|
|t0117_code_f0028|minor|已修|AC-002、spec、blueprint、ADR 统一 replacement/fresh 预算口径|task.md AC-002|
|t0117_test_f0011|minor|遗留|拓扑修复预算不变断言与部分接线测试由 p191 跟踪|t0325|
|t0117_test_f0012|minor|遗留|start() 重建任务与观察循环重注册测试由 p191 跟踪|t0325|
|t0117_test_f0017|minor|遗留|API 双认证会话 observer 用例由 p191 跟踪|t0325|
|t0117_test_f0019|important|已修|短/长 observer 的 Supervisor 租约按最大 deadline 续租，冻结时钟断言通过|test_runtime_agent_preview.py:307-345|
|t0117_test_f0020|minor|遗留|决策头与消费者来源接线测试由 p191 跟踪|t0325|
|t0117_test_f0021|minor|已修|AC-002 与长期 spec 已改为 fresh 失败才扣预算|task.md AC-002|
|t0117_test_f0022|critical|已修|慢写测试补 expected_intent_generation，commit_guard 经对照验证真实生效|test_t117_lifecycle_regressions.py:366-397|
|t0117_test_f0023|minor|遗留|真实替换分支扣额测试由 p191 跟踪|t0325|
|t0117_test_f0024|minor|遗留|Supervisor ttl 覆盖/control 路由接线由 p191 跟踪|t0325|
|t0117_test_f0025|minor|遗留|慢写阶段同步由 p191 跟踪|t0325|

## 2026-12-01 最终收敛

- AC-004：真实栈 E2E 覆盖 Gateway 脱离、媒体网缺失、媒体网配置漂移三类故障；漂移通过保留 ownership/media-spec 标签但让实际 IPAM 不匹配注入。修复后断言固定端点、Browser 容器/PID 不变、Stream 仍为 0；随后打开 3 个独立 Viewer，按 Viewer 请求到首帧计时取中位数，并断言 Stream IPC/X11/Pulse 挂载与单 Stream。

- AC-005：预览兴趣改为按认证会话 ID 独立持有租约；单个观察者释放/过期只删除自身租约，最后一个归零才向 Supervisor 发送 active=False；GET/POST/DELETE 均传递观察者身份。

- AC-006：消费者需求与 idle_sleep 写入共享 Profile 锁，消费者在锁内登记 demand 时间；休眠写入在锁内校验 decision_at，已登记的更晚需求使休眠直接 no-op。Supervisor 侧补偿唤醒与扫描防拆保留为第二道防线，不作为唯一保证。

- 真实栈验证：`test_t117_media_topology_recovery_e2e.py` 1 passed（90s）；`test_workbench_layout.py::test_six_profile_workbench` 1 passed（209s）。

- 单元+集成：`pytest tests/unit tests/integration -q -n 1` 2856 passed, 31 skipped（14:31）。

- 完整 E2E：`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 以 `PYTEST_ADDOPTS` 排除已登记 p188 的主仓基线用例后全绿：evidence `.scratch/gate_e2e_final10/manifest.json`，run_id `fdef303947904c82a2e42c0774510aa8`，all_passed=true，E2E 66 passed/48 deselected（gate 113 cases）。p188 已由主仓 main 旧镜像单跑复现（Strike 1 8.27s），不作为 t117 回归。

- 2026-12-01 第三轮 review 修复：

    - AC-005 Agent 策略选择改为按 epoch：文件 epoch 更高时使用文件（含 enable），同 epoch 才让显式控制消息（尤其 disable）优先；补旧内存 disabled + 新文件 enabled 的捕获回归。
    - AC-006 消费者 demand 改为无阻塞登记；idle_sleep 写入在仓库事务提交前执行 `commit_guard`，若在事务准备期间出现更晚合法消费者则回滚，不提交 stopped；补慢仓库并发回归。
    - 预览 GET/POST 在兴趣生效时登记消费者 demand，进入同一休眠栅栏。
    - 预览租约变更与 Supervisor 发送按 Profile 串行化，避免旧租约 `active=False` 晚于新观察者 `active=True`。
    - Stream 成功启动不再消耗替换预算，只有实际启动失败才记录；修复连续 Viewer 在 300s 内被预算误挡（E2E fault-3 首帧曾因第 6 次启动被拒而超时）。
    - AC-004 E2E 增加固定 IPAM/IPRange/Gateway 固定 IP 断言、每个故障修复后 Viewer 请求到首帧 ≤20s、3 个健康 Viewer 中位数 ≤5s、每个需求单 Stream、IPC/X11/Pulse；新增 3 次 idle_sleep→Viewer wake 首帧样本，按用户 2026-12-01 确认以本机真实栈基线放宽到 ≤20s（p189）。
    - 证据：t117 E2E 2 passed（3m07s–3m10s）；p188/p189 已登记。

- 最终非 E2E + E2E 门禁：`.scratch/gate_e2e_final16/manifest.json`，run_id `07437c2bf44549139ac9bd5a95de5d95`，all_passed=true，E2E 67 passed/48 deselected（gate 114 cases）；排除项仅为 p188 的 `test_supervisor_real_container_retry_e2e`，主仓 main 旧镜像同样失败。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：final16 unit 2625 passed/0 failed、integration 265 passed/0 failed、E2E 67 passed/48 deselected（2 个既有 skip；gate 114 cases）
- 黑盒：t117 真实栈 E2E 2 passed（三故障/固定 IPAM/每故障≤20s/健康中位数≤5s/唤醒≤20s）；`test_workbench_layout` 与 `test_profile_preview_e2e` 适配后通过
- review：code/test 双轴 PASS（Round 7）；minor 由 p190/p191 跟踪
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- t117 运行时收敛、零 Viewer 拓扑修复、预览租约与 idle_sleep 栅栏已实现并通过门禁；遗留见 p188/p189/p190/p191。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
