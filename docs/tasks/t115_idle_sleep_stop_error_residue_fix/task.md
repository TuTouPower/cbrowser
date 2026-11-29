# Task spec

## 背景

p178 在生产复现：US-zkc、Japan-td、Japan-ttp 三个经 idle_sleep 停止的 profile 持续显示全局「运行时协调错误：Runtime start failed; retry required」≥2.5 小时，而权威状态均为 stopped/stopped、无实例、failure_count>0。t112 移除命令式 start RPC 后错误只来自权威领域事实；t113 引入 idle_sleep 停止路径，但停止不清零历史 failure_count，协调器又把该计数当作当前错误且不认 stopped 为收敛。retry-limit 终止观察循环后，error 失去清除路径，领域事实投影退化为永久假错误。需从根因修正 failure_count 语义与 error 清除路径，不做局部补丁。

## 契约区

### 范围

- 已收敛到 stopped（无实例）的 profile 不再出现在 `runtime-alerts`、不展示协调错误横幅，即使历史 failure_count>0 或曾 restart_blocked。
- 保持 running 意图下的真实失败可见：权威上报 observed_state=error 或业务级收敛超时仍产生横幅。
- 覆盖 idle_sleep 停止、手动停止、Supervisor 观察上报三条路径，以及观察循环达 retry-limit 后的清除语义。

### 非范围

- t112 已删除的命令式 start/stop RPC 与 TransportError 误报路径，不重新引入。
- 前端 Banner 组件视觉改版、dismiss 交互与 i18n 文案变更。
- idle_sleep 的触发阈值与时机。
- 底层启动失败成因（Docker、代理、字体、端口）的诊断与修复。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：`GET /api/v1/profiles/runtime-alerts` 对 `desired_state=stopped`、`observed_state=stopped`、`runtime_instance_id=None`、`failure_count>0` 的 profile 不返回条目；对 `restart_blocked` 但已 stopped 收敛的同类 profile 同样不返回。
- [ ] AC-002：对 running 意图且权威上报 `observed_state=error` 的 profile，`runtime-alerts` 仍返回 `Runtime start failed; retry required`；业务级收敛超时错误同样保留。真实失败不因本变更丢失。
- [ ] AC-003：经 idle_sleep 或手动停止一个带失败历史的 profile 后，全局错误横幅不出现该 profile 的错误；停止前已存在的该错误横幅在停止收敛后自动消失，无需用户手动干预。
- [ ] AC-004：协调器观察循环因 `stop_max_retries` 达上限终止后，后续针对该 profile 的权威状态上报或意图变更仍能清除残留 error，retry-limit 不再造成永久残留。
- [ ] AC-005：[deploy] 在真实部署重放 p178 场景（`container_exit` 累加 failure_count → idle_sleep 停止），环境列表页全局 Banner 不显示该启动失败错误；切到 running 意图且真实启动失败时横幅仍显示。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试，AC-005 需在真实部署或隔离 Docker 栈上执行。

## 上下文区

- 关联 spec：docs/specs/runtime_lifecycle.md
- 来源：[p178](../../pending/p178_idle_sleep_stopped_keeps_start_error.md)（2026-11-29 用生产 runtime-alerts 与 DB 状态复现：3 个 stopped/stopped + failure_count>0 的 profile 持续报错；最小复现证明 reconcile 本身能清除，缺陷在清除路径中断）

### 有意不测

- 纯 UI 横幅样式与文案本地化：沿用现有 i18n key，不在本 task 变更。
- 引擎或 Docker 层启动失败的具体原因分类：不属于协调错误投影语义。

### 测试策略

- 单元层：构造 stopped/stopped + failure_count>0 与 restart_blocked 的 runtime，断言 reconcile 后 `get_last_error` 为 `None`；构造 running + observed_state=error，断言仍写入错误。
- 集成层：idle_sleep 停止带失败历史的 profile 后 `GET /api/v1/profiles/runtime-alerts` 不含该 profile；retry-limit break 后上报权威观察或新意图仍能清除残留 error。
- E2E 层：[deploy] 重放 `container_exit` → idle_sleep 停止，订阅 SSE 并轮询 runtime-alerts，断言全局 Banner 从未出现或自动消失；对照真实启动失败时仍显示。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无

### 风险与回退

- 风险：放宽 stopped 意图下的错误判定可能掩盖真实失败；须以 running 意图的权威失败可见性（AC-002）对冲。
- 回退：撤回实现提交；错误判定回退到当前 `failure_count>0` 无条件写入逻辑。

### 依赖与约束

- 无前置 task。t112、t113 已合并且本 task 修正其交互缺口，不重新引入命令式生命周期 RPC。

### Finalization 时更新的 blueprint

- `docs/specs/runtime_lifecycle.md`：登记 coordinator error 在 stopped 意图下的收敛语义。
- `docs/blueprint/architecture.md`：补充 idle_sleep 与协调错误投影的职责边界。
