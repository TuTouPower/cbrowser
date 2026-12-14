# Task spec

## 背景

- 来源：t0396 Round 2 review 遗留（`t0396_code_f0009`、`t0396_test_f0004`）
- 内容：
    1. 将 `src/backend/cbrowser/next_core/guest_daemon.py:520-627` 中 `X11FramebufferReader.set_browser_occluded` 的 `occluded=False` 恢复与 `IsViewable` 后设焦点等待循环拆为私有辅助方法（如 `_restore_and_focus_window`），把单函数圈复杂度从 17 降至 15 以下。
    2. 清理 `tests/unit/test_t0396_wait_error_recovery.py:16,113-114,139,153-154,263` 中未使用的 `_image` 导入、第 263 行占位断言与未消费记录字段 `eval_calls_after_timeout` / `generate_clicks`（或补充对应行为断言），修正 `tests/unit/test_t0396_flow_wait_client.py:441` 过期注释，并补齐 `src/backend/cbrowser/agent_executor/sites/flow_viewer_wait.py:178-189` 格式点击后预算到期触发 `transient_error` 退出等待的单测（顺带可补充完整 Flow `_image`/`_video`/`_upscale` 带 `set_render_wait` 与 `--max-cost` 回归用例）。

## 契约区

### 范围

- 将 `src/backend/cbrowser/next_core/guest_daemon.py` 中 `X11FramebufferReader.set_browser_occluded` 的 `occluded=False` 窗口恢复与等待 `IsViewable` 后设焦点逻辑拆出为私有辅助函数，将单函数圈复杂度降至 15 以下，保持原有 `_read_lock` 锁范围与窗口恢复语义不变。
- 清理 `tests/unit/test_t0396_wait_error_recovery.py` 未使用的 `_image` 导入、占位断言及未消费记录字段（补充显式复查零调用断言或移除死字段），并修正 `tests/unit/test_t0396_flow_wait_client.py` 第 441 行过期注释。
- 为 `src/backend/cbrowser/agent_executor/sites/flow_viewer_wait.py` 中格式点击后等待超时且 `/exchange/downloads` 未落盘触发 `transient_error` 退出等待的分支补充单测覆盖，并补充完整 Flow `_image` / `_video` / `_upscale` 配合 `set_render_wait` 与 `--max-cost` 预检的回归用例。

### 非范围

- 不更改 `wait_mode` 仲裁协议、CDP 方法白名单、X11 遮蔽（`0.5s`）与恢复（`2.0s`）超时参数及既有错误码语义。
- 不为测试便利放宽既有 `t0396` / `t0391` 用例断言；不引入新依赖。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：拆分后的窗口恢复路径保持既有遮蔽/恢复/超时契约不变：仅在目标客户端窗口状态变为 `IsViewable`（`map_state == 2`）之后才发送输入焦点并返回 `True`（超时返回 `False`、异常安全兜底），且 `set_browser_occluded` 与新抽私有辅助函数的 McCabe 圈复杂度均低于 15。
- [ ] AC-0002：`_download_via_viewer` 在点击目标格式后等待超时且 `/exchange/downloads` 未发现新文件时，退出 `download_ready` 等待态后抛出 `transient_error` 并完整保留 `charge_status`、`format_clicked` 等上下文；完整 `_image` / `_video` / `_upscale` 动作在启用 `set_render_wait` 时执行 `--max-cost` 预检且仅提交 1 次生成请求、异常或完成后确保等待态已清理。
- [ ] AC-0003：`tests/unit/test_t0396_wait_error_recovery.py` 消除未使用导入、占位断言与只记不验字段（超时 `restore_failed` 路径显式断言未在等待期触发遮蔽下复查），`tests/unit/test_t0396_flow_wait_client.py` 注释准确对齐实际覆盖范围，`t0391` 与 `t0396` 相关测试及项目静态门禁全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。AC-0001 使用确定性 X11 桩验证恢复轮询、焦点时机与超时语义，并通过 McCabe 圈复杂度静态计算核验复杂度阈值，执行期补充隔离 Zygote 容器 X11 恢复实景验证；AC-0002 与 AC-0003 通过单元测试与集成测试自动验证。

## 上下文区

- 来源：`t0396` Round 2 独立评审遗留（`t0396_code_f0009`、`t0396_test_f0004`）

### 有意不测

- 真实多窗口 WM 异步并发时序压测：单测使用可控 `map_state` 序列桩稳定复现 `IsViewable` 重试与超时路径，执行期另用单容器 Xvfb 实测验证。

### 测试策略

- 为 `guest_daemon.X11FramebufferReader.set_browser_occluded` 增补或强化 `occluded=False` 延迟 `IsViewable` 后设焦、重映射重发及 2s 超时失败单测，并计算重构前后函数 McCabe 圈复杂度确认 `< 15`。
- 运行 `tests/unit/test_t0391*.py`、`tests/unit/test_t0396*.py`、`tests/integration/test_t0396*.py` 与 `tests/unit/test_t0385*.py`，核对无 `.skip`/`xfail` 或占位断言。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。

### 风险与回退

- 风险：拆分辅助方法时改变 `_read_lock` 持有边界或 `_map_and_activate` 闭包的局部列表引用，可能导致异步恢复期漏发重映射。
- 回退：仅保留测试清理与新增单测，回退 `guest_daemon.py` 函数拆分以恢复既有单函数实现。

### 依赖与约束

- `t0396` 已合入 `main`；当前 `main` 无并发 `todo`/`active` 任务，不新增第三方依赖。

### Finalization 时更新的 blueprint

- 无（内部辅助方法拆分与测试清理/补强，不改变系统架构或长期规约）。
