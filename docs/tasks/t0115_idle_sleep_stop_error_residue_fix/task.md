# Task spec

## 背景

p178 在生产复现：US-zkc、Japan-td、Japan-ttp 经 idle_sleep 停止后仍永久显示「运行时协调错误：Runtime start failed; retry required」，而权威状态为 stopped/stopped、无实例。根因不是某条清除路径漏写，而是错误模型的架构缺陷：`last_coordinator_error` 是独立存活的粘性内存状态（`_last_errors`），由重试预算计数 `failure_count` 写入、用 `config_version` 判定收敛、靠某个 reconcile 恰好跑过清除。它既没绑定 `intent_generation`（用户意图代际），也没绑定任何自有生命周期。意图停止后错误不失效；retry-limit 终止观察循环后清除路径消失；观察上报不触发 reconcile。永久残留是该结构的必然结果。

按开发铁律不做局部修补：不在 stopped 分支加豁免、不在 retry-limit 后补清除口子。直接重构错误模型——**错误是"当前意图"的领域属性，不是独立实体**。

## 契约区

### 范围

- 把协调错误建模为 runtime 状态中与 `intent_generation` 绑定的字段，随新意图自动失效；删除独立的错误存储与全部清除路径。
- `failure_count` / `restart_blocked` 退出错误投影，回归自动重试预算的单一职责；进行中状态由 `observed_state=starting` 与 `next_retry_at` 表达。
- 统一全局 Banner、`runtime-alerts`、SSE 事件与 runtime 视图 `error_reason` 的错误判定出口。
- 保留 t056 A26 的配置版本栅栏（旧版本 running 不得掩盖新版本失败）与 t069 下游错误透传语义。

### 非范围

- t112 已删除的命令式 start/stop RPC 与 TransportError 误报路径，不重新引入。
- 前端 Banner 组件视觉、dismiss 交互与 i18n 文案变更。
- idle_sleep 的触发阈值与时机。
- 底层启动失败成因（Docker、代理、字体、端口）的诊断与修复。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：任一 profile 的协调错误随用户意图代际失效。desired_state 从 running 变为 stopped（含 idle_sleep）后，无论历史 `failure_count` / `restart_blocked` 取何值，`GET /api/v1/profiles/runtime-alerts` 不含该 profile，全局 Banner 不显示该错误；无需额外 reconcile、观察上报或人工干预。
- [x] AC-0002：running 意图下权威上报 `observed_state=error` 时 `runtime-alerts` 返回该失败；同一意图代际内，仅目标 config_version（或更新）的实例 running 后错误才消除，旧版本 running 不消除新版本失败。
- [x] AC-0003：running 意图下 `failure_count>0` 但未达阻塞阈值（自动重试进行中）时，`runtime-alerts` 不返回 `Runtime start failed; retry required`；进行中由 `observed_state=starting` 或 `next_retry_at` 表达。
- [x] AC-0004：running 意图下自动重试预算耗尽（`restart_blocked`）时 `runtime-alerts` 返回 `retry required`；用户发起新的 running 意图后该错误立即失效，与新意图的启动结果独立判定。
- [x] AC-0005：协调错误持久化于 runtime 状态且与意图同事务写入；API 进程重启后，意图代际未变的 profile 其用户可见错误与消除结果保持不变，不因内存状态丢失而改变。
- [x] AC-0006：调用方可观察的完整生命周期：权威 error 上报后全局 Banner 出现；idle_sleep 等价的停止意图后消失；新 running 意图重试仍干净；同一环境再次真实失败时重现；目标版本启动成功后再次消失。经真实 DB + 真实 app 的 HTTP 端点验证，证据 `.scratch/t115_blackbox/result.log`。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试；AC-0006 以真实 DB + 真实 app 的 HTTP 黑盒覆盖可观察生命周期，不依赖真实 Docker 容器。

## 上下文区

- 关联 spec：docs/specs/runtime_lifecycle.md
- 来源：[p178](../t0312_idle_sleep_stopped_keeps_start_error/task.md)（2026-11-29 用生产 runtime-alerts 与 DB 状态复现：3 个 stopped/stopped + failure_count>0 的 profile 持续报错；最小复现证明 reconcile 本身能清除，缺陷在错误无自有生命周期）

### 有意不测

- 纯 UI 横幅样式与文案本地化：沿用现有 i18n key，不在本 task 变更。
- 引擎或 Docker 层启动失败的具体原因分类：不属于协调错误模型。

### 测试策略

- 单元层：错误写入与读取的意图代际判定；`failure_count>0` 未阻塞时不写错误；`restart_blocked` 写错误；A26 配置版本栅栏；t069 非法下游响应仍记录协议错误。
- 集成层：idle_sleep 停止带失败历史的 profile 后 alerts 不含该 profile；API 重启后错误状态与意图代际一致；同一意图代际内目标版本 running 后错误消除。
- E2E 层：[deploy] 重放 `container_exit` → idle_sleep 停止，订阅 SSE 并轮询 runtime-alerts，断言 Banner 立即消失；再触发真实失败与恢复，断言 Banner 重现与消失。`test_t056_coordinator_errors.py` 基于旧的内存粘性语义，整体删除并在新模型下重写，不就地改预期。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无

### 风险与回退

- 风险：删除内存错误存储与清除 API 触及 SSE 事件契约与 t056 A26 / t069 透传语义；DB 迁移须保证存量错误不误显为新意图的错误。
- 回退：撤回实现提交；schema 变更须连同迁移一并回退，禁止留下孤儿列或半迁移状态。

### 依赖与约束

- 无前置 task。t112、t113 已合并且本 task 从根因修正其交互缺口，不重新引入命令式生命周期 RPC。

### Finalization 时更新的 blueprint

- `docs/specs/runtime_lifecycle.md`：登记协调错误与意图代际绑定的收敛语义。
- `docs/blueprint/architecture.md`：补充 idle_sleep 与协调错误投影的职责边界。
- `docs/blueprint/decisions/`：新增 ADR 记录"错误为意图属性、无独立清除路径"的决策与对 t056/t069 语义的保留。
