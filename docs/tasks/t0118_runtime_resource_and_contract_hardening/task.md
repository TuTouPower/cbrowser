# Task spec

## 背景

2026-11-30 最近 10 天 commit 合并审阅确认了 t112/t113 生命周期之外的次生问题：多处长生命周期对象与 fire-and-forget 任务没有明确的所有者、上界和终态，导致进程级缓存的旧对象不释放、自动探测绕过并发配额、测速 pending 行在崩溃后永久悬挂、空闲休眠操作日志持续增长；同时 t095 时序门禁存在并行环境假失败，t113 的调优变量没有进入部署契约，t112 后的错误横幅文案仍描述旧的「协调错误」语义。

根因是**进程级资源与异步任务的 owner/生命周期边界缺失**：代码按「创建后尽快返回」实现，而对象和任务在成功/失败/重启后没有统一回收或收敛入口。按开发铁律，应以有界、单所有者、可观测终态的结构替代无界缓存、无配额 fire-and-forget 与纯内存 pending；测试和部署契约也跟随真实语义收口，而不是增加局部清理补丁。

## 契约区

### 范围

- **GeoIP Reader 生命周期**：按文件身份复用，但同一身份只允许一个 Reader；文件替换/重建时不得关闭仍在执行查询的旧 Reader，旧查询结束后关闭并淘汰；新文件打开失败时保留可用的旧 Reader 或明确失败；并发首次访问只有一个构造者；缓存上界与回收可验证。
- **Native CDP 会话状态**：代理认证 requestId 与 attached session id 在其请求/会话进入终态后清理，或使用有界结构并保护仍在活跃的请求；同一活请求的重复认证仍能稳定返回 `CancelAuth`；页面销毁、session detach、认证完成后不保留无主条目；迟到事件不得复活已清理状态。
- **探测执行统一配额**：自动探测（创建/更新代理触发）与作业成员探测共享同一全局并发预算；明确在途与排队上界、过载语义和受理后承诺；队列不丢已受理任务，自动探测也不得无限堆积；进程重启后已受理探测可恢复或收敛为可验证终态。
- **测速观测终态**：pending 观测在探测完成、失败、超时、进程重启或排队被拒后必须有明确终态；历史只追加不静默删除仍在使用的测量；旧端点/旧凭据的晚到结果不得覆盖更新观测；collection 与单条读模型不再永久显示 pending，用户可以重测。
- **操作日志上界**：空闲休眠/内部 stop 不再因每次新实例产生无界文件；明确哪些 operation 类型参与保留、按 Profile/全局的数量或期限上界、过期后的重放结果，以及已落盘历史如何进入新规则；保留期内同 operation 返回同一结果，保留期外旧请求不得触碰新实例。
- **测试、部署与 UI 契约**：t095 并发测试改为确定性断言；t113 调优变量进入 compose、`.env.example` 与 release 契约；全局运行时错误横幅文案与 t112/t115 的权威错误语义一致。

### 非范围

- 不改变按需 Stream、消费者释放、预览投递、空闲休眠代次的主要生命周期语义（由 t117 负责）。
- 不引入新的探测协议、缓存服务或外部依赖；不改用户可见的配置语义。
- 允许为实现探测/操作日志的恢复与终态而修改内部存储或增加内部迁移，但不得静默删除用户可见观测历史，也不得改变公开 API 成功/失败语义。
- 不修复与本次审阅无关的历史遗留。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：同一 GeoIP 文件身份连续查询复用同一个 Reader；数据库文件被替换/重建后，旧 Reader 在仍有查询进行时不得被提前关闭，旧查询正常结束后旧 Reader 被关闭并从缓存淘汰；新查询使用新数据库，缓存只保留当前配置路径对应的有界 Reader 集合。并发首次查询只构造一个有效 Reader；新数据库打开失败时行为明确且不破坏仍在进行的旧查询。
- [x] AC-0002：Native CDP 处理代理认证请求后，对应 requestId 在请求进入终态（认证/继续/失败/取消）后被移除或进入有界结构；同一活跃请求再次收到认证挑战仍返回 `CancelAuth`；不同 session 的 requestId 互不影响；页面/session 销毁后 attached session 记录不再保留；迟到事件不复活已清理状态。长序列请求与反复开关页面后集合大小不随历史数量无限增长；若清理依赖特定 Chromium CDP 事件序列，须在固定目标引擎上验证并留下依据。
- [x] AC-0003：自动代理探测与作业成员探测共享同一配置并发上限；同时创建/更新超过上限的代理时，在途峰值不超过上限，排队数量受显式上界约束；混合自动与作业路径并发也不突破上限。超过排队上界时返回明确的过载结果或写入明确的失败终态，不静默丢任务；已受理的作业探测最终全部到达 ok/failed/unknown 终态。
- [x] AC-0004：自动探测与作业探测共用同一套 pending 终态规则；探测完成、失败、超时、进程在排队/执行阶段退出或重启后，pending 观测收敛为 ok/failed/unknown，不得永久悬挂。历史记录保持只追加；同一代理的旧端点/旧凭据晚到结果不得覆盖更新的有效观测；重启后 collection 与单条状态解除 pending 且正常允许重测。
- [x] AC-0005：连续多轮空闲休眠/唤醒/stop 后，操作日志文件数量受配置的 Profile/全局上界约束，不随实例代次无界增长。保留期内同一 operation ID+请求返回同一结果；保留期外或已被清理的旧请求不得触碰新实例，只能得到与权威观测一致的 `already_absent`/`superseded_noop` 或明确过期结果；停机中断后的恢复与同 ID 异请求冲突行为可验证。内部 idle_sleep/reconcile stop 与用户可重放操作按不同保留规则处理。
- [x] AC-0006：t095 批量探测并发测试在 4-worker 并行门禁下稳定通过；用受控阻塞/释放事件证明多个任务同时推进、超限排队，且串行实现会使断言失败；不依赖受门禁负载影响的墙钟阈值。若替换旧时序断言，按 AGENTS.md 的测试退役规则保留/替换并说明与 t095 AC-0003 的关系。
- [x] AC-0007：部署契约列明五项 t113 调优变量（按需媒体、空闲休眠、休眠阈值、Stream 空闲宽限期、唤醒超时）的名称、单位、默认值、消费服务和 `.env.example` 说明；`CBROWSER_WAKE_TIMEOUT_SEC` 统一为一个默认值（45 秒），由 API 自动化等待和 Supervisor 需求保留共同消费，不再存在两个未设置默认。测试覆盖不设值、显式关闭开关、非默认值和 API/Supervisor 实际消费；正式 release 将这些值固定，回退使用目标 release 记录的值。
- [x] AC-0008：全局运行时错误横幅按权威语义分别呈现运行时失败与业务收敛超时，en/zh 文案不再称为「运行时协调错误」；新意图或收敛后横幅消失，传输异常/普通协议错误不误入全局横幅。测试断言错误来源到横幅的映射与清除，不把「禁用某个旧词」作为唯一验收。
- [x] AC-0009：既有代理、GeoIP、Native CDP、操作日志、前端与部署回归通过；新增资源回收、并发上限与排队、观测终态、日志保留、配置传递和文案断言；需要真实栈的整套 E2E 门禁仍按 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 执行并记录前置状态。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试：GeoIP/Reader、Native CDP 集合、探测配额/排队/终态、pending 观测、操作日志上界、测试并发、compose/`.env.example` 环境传递、release 固定与回退、i18n 文案均有单元或契约层断言；AC-0009 由既有门禁与真实栈 E2E 回归覆盖，真实栈证据单独记录。

## 上下文区

- 关联 spec：docs/specs/runtime_lifecycle.md
- 关联 spec：docs/specs/proxy_management.md
- 关联 spec：docs/specs/release_deployment.md
- 关联 spec：docs/specs/ui_design_system.md
- 来源：2026-11-30 最近 10 天 commit 合并审阅的 P2/P3 资源、测试与部署契约问题；对应 pending p180–p187 已转办本 task（2026-11-30，审阅复现/代码路径证据见各条目及 `.scratch/review_10d/`）。
- 来源：2026-11-30 Codex 对 t117/t118 的规格审阅（/tmp/codex_review_t117_t118.txt）；已补齐探测归属/队列上界/终态、日志保留、GeoIP 在途查询、CDP 终态事件、t095 确定性、部署五变量与 API/Supervisor 共同消费、横幅来源语义与跨 task 文档闭环。

### 有意不测

- 真实 mmdb 内容更新频率与生产代理认证流量：用临时文件/假 Reader 与事件序列覆盖回收路径，不以真实数据等待替代。
- 真实 Docker 重启期间的 pending 观测时序：用可控状态机与现有 job 恢复测试覆盖；真实容器恢复由既有 E2E 门禁覆盖。
- 浏览器厂商内部事件细节：若目标引擎的 CDP 终态事件序列无法由现有测试确定，按未知契约登记并在固定版本上验证，不以猜测作为产品行为。

### 测试策略

- 单元层：GeoIP 相同/替换身份、在途查询与并发首次查询；Native CDP 同请求二次挑战、跨 session、destroy/detach 与迟到事件；自动/作业混合探测峰值、排队上界与过载；pending 观测完成/失败/超时/重启与旧结果晚到；操作日志保留/过期重放/中断恢复；t095 受控阻塞并发；compose 五变量与 `.env.example`、release 固定/回退；i18n 文案来源。
- 集成层：创建/更新代理触发的自动探测与 job 路径共享配额；进程重启后的 pending 观测状态；API 与 Supervisor 同时读取同一唤醒超时值；操作日志跨重启同 ID 结果。
- 门禁按 `docs/blueprint/testing.md`：变更完成先跑 `scripts/run_gates.sh`；真实栈 E2E 用 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 并记录测试名、前置与结果。t095 旧用例退役/替换按 AGENTS.md 规则留理由。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 已核实：Chrome DevTools Protocol Fetch 域只定义 `requestPaused`/`authRequired` 等请求事件，不存在 `requestFinished`；终态清理不能依赖不存在的完成事件。实现以 `requestPaused` 后续、重复 auth、`Target.targetDestroyed`/`detachedFromTarget` 为清理信号，并用容量/TTL 上界兜底；测试见 `tests/unit/test_t118_native_cdp_state_lifecycle.py`，协议依据 https://chromedevtools.github.io/devtools-protocol/tot/Fetch/。

### 风险与回退

- 风险：GeoIP Reader 关闭与在途查询竞态；Native CDP 清理过早导致重复认证；自动探测纳入配额后突发请求等待变长；pending 清理误删仍在运行的探测；操作日志回收后旧请求重放语义变化；release 固定调优值影响回退。
- 回退：单实现 commit，失败时整体 `git revert`；缓存、队列和调优变量保留现有默认值，不新增兼容分支；操作日志回收不得删除保留期内记录。

### 依赖与约束

- 与 t117 都涉及运行时资源观测；t118 front matter 已登记 `conflicts_with=t117`，不同 worktree 串行实施，不把冲突告警当硬依赖。t117 负责生命周期语义，t118 在其后完成进程级资源与契约收口。
- 保持现有安全边界：扩展/字体路径校验、代理凭证不落日志、Native CDP 认证语义不变。
- 操作日志与 pending 观测的清理不得删除仍需恢复或审计的记录；内部存储变更须有迁移与回退边界。

### Finalization 时更新的 blueprint

- `docs/specs/proxy_management.md`：记录探测统一配额、排队上界、观测终态与旧结果围栏。
- `docs/specs/runtime_lifecycle.md`：记录操作日志保留上界、过期重放与重启恢复语义。
- `docs/specs/release_deployment.md`：登记五项 t113 调优变量的名称、默认值、消费服务、release 固定与回退口径。
- `docs/specs/ui_design_system.md`：核对并记录全局运行时错误横幅的文案语义（若该 spec 承载展示契约）。
- `docs/blueprint/supervisor.md`：同步 stop operation 日志的保留与重放口径。
- `docs/blueprint/architecture.md`：记录进程级有界资源/任务 owner 模型。
- `docs/blueprint/testing.md`：记录确定性并发门禁与 E2E 证据归属要求。
