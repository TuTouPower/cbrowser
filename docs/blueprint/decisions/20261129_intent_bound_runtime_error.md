# ADR：协调错误绑定意图代际，无独立清除路径（t115）

> **治理状态（2026-12-05 核定）**：`Accepted`（运行错误绑定当前状态并经 `runtime-alerts` / SSE 统一投影原则持续有效）

- 日期：2026-11-29
- 状态：accepted
- 来源：p178（生产环境三个 idle_sleep 停止的 profile 永久显示「Runtime start failed; retry required」）

## 上下文

t112 把生命周期收敛统一到 Supervisor 的持久化意图后，`last_coordinator_error` 仍是 Coordinator 进程内存里的粘性状态 `_last_errors`。它由重试预算计数 `failure_count` 写入，用 `config_version` 判定收敛，靠某个 reconcile 写路径清除。三套生命周期被人为耦合：

- 意图代际 `intent_generation`：每次期望状态写入 +1；
- 配置代际 `config_version`：配置变更 +1，防止旧实例掩盖新版本失败（t056 A26）；
- 重试预算 `failure_count` / `restart_blocked`：失败累加，新的 running 意图归零。

错误没绑定其中任何一个稳定代际。用户停止环境产生新意图后错误不失效；观察循环因 `stop_max_retries` 终止后清除路径消失；权威状态上报只 publish 不 reconcile，启动扫描又跳过已收敛的 stopped profile。结果是领域事实投影退化为永久假错误，且用户无法从 UI 消除。

## 决策

**错误是产生它的意图的领域属性，不是独立实体。**

1. 错误随 runtime 行持久化：`last_error`、`last_error_intent_generation`、`last_error_config_version`（迁移 0021）。写入与意图/权威观测同事务。
2. 读取即失效：`get_last_error(runtime)` 只认代际匹配且目标版本未被更新的 running 实例超越的错误。新意图写入即使错误不可见，无需任何写路径清除。
3. `failure_count` 完全退出错误投影，只服务自动重试退避。仅预算耗尽（`restart_blocked`）才在权威失败文案上追加 `retry required`。
4. 删除 Coordinator 的内存错误存储与 `set_last_error` / `clear_last_error` / `clear_last_error_if_converged` 全部清除 API；删除 t112 后已成死代码的 `_downstream_error_text` / `DOWNSTREAM_PROTOCOL_ERROR`。
5. 保留 t056 A26 的版本栅栏语义：旧版本 running 不消除新版本失败。前端 Banner、`runtime-alerts`、SSE `runtime_state` 与 runtime 视图 `error_reason` 共用同一读取判定。

## 后果

- 永久残留类缺陷在结构上不可能发生：错误生命周期由意图代际决定，与观察循环是否运行、retry-limit 是否触发、观察上报是否触发 reconcile 全部解耦。
- API 进程重启后错误状态不丢失；用户可见结果只取决于持久化的意图与权威观测。
- 旧的内存粘性语义测试整体删除，新模型下重写；迁移链 head 推进到 `a11500210001`。
- 不做前后兼容：不保留旧错误 API 的兼容层，不保留下游错误透传的死路径。
