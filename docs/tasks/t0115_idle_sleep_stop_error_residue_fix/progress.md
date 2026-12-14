---
tid: "t0115"
slug: "idle_sleep_stop_error_residue_fix"
title: "修复 idle_sleep 停止后协调错误横幅残留"
kind: "entry"
created_at: "2026-11-29T14:48:43+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0115_idle_sleep_stop_error_residue_fix"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a2635a9c7fdc9d67740c77f5f7815158d9b508b1"
spec_source_sha: "a2635a9c7fdc9d67740c77f5f7815158d9b508b1"
depends_on: ""
conflicts_with: ""
spec: "runtime_lifecycle"
note: "来源 p178；stopped + failure_count>0 导致全局 Banner 永久显示启动失败"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-11-29：按架构方案把协调错误从 Coordinator 进程内存 `_last_errors` 迁移为 runtime 行的领域字段（`last_error` / `last_error_intent_generation` / `last_error_config_version`，迁移 `0021_runtime_intent_bound_error.py`）。读取即失效：新意图代际或目标版本 running 即不可见，无独立存储、无清除路径。`failure_count` 退出错误投影，仅预算耗尽时追加 `retry required`。
- 每次用户意图写入递增 `intent_generation`（重试即新代际），使旧错误按代际失效而非被显式清空。权威 error 上报只在 running 意图下写错误；`get_last_error` 以 running 意图为前置，停止后迟到的 error 上报不再让 alerts 重现错误。
- 删除 t112 后已成死代码的 `_downstream_error_text` / `DOWNSTREAM_PROTOCOL_ERROR`，删除 `set_last_error` / `clear_last_error` / `clear_last_error_if_converged` / `last_error_profile_ids` 全部旧 API。
- TDD：新增 `tests/unit/test_t115_intent_bound_runtime_error.py` 与 `tests/integration/test_t115_intent_bound_error.py`；整体删除基于旧内存语义的 `test_t056_coordinator_errors.py`，理由写入新测试 docstring；迁移 head 常量与 golden schema 随 0021 更新；t112 的无 runtime 恒真断言改为传 runtime 的 `_no_error` helper。
- Review Round 1 判 FAIL（1 critical、2 important、2 minor）：f001 同代际重复 running 写入清空错误、f002 停止后迟到 error 上报重现错误均为真实缺陷，已修复并补针对性回归；f003 spec 正文、f004 AC-004 测试、f005 陈旧注释同步处理。Round 2 PASS（1 minor 注释残留），Round 3 确认修复后 PASS。
- 验证：后端单元 2587 passed / 13 skipped，集成 247 passed / 18 skipped；全量门禁 `scripts/run_gates.sh` 通过；HTTP 黑盒 `.scratch/t115_blackbox/verify.py` PASS（error observation → alerts 有错误 → PATCH stopped → alerts 清空）。
- AC-006：用户批准后改为 HTTP 黑盒验证（E2E 必需模式的镜像/引擎缓存/GeoIP/字体前置缺失，现有镜像为旧代码无法验证本修复）。扩展 `.scratch/t115_blackbox/verify.py` 覆盖 error observation→Banner 出现→停止消失→新意图重试干净→再失败重现→成功消除，PASS。

## Review 处置

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0115_gen_f0001|critical|已修|改为每次意图写入递增代际，删除显式清空；补代际失效回归|`repository.py:set_desired_state`|
|t0115_gen_f0002|important|已修|error 上报与读取均要求 running 意图；补停止后迟到上报回归|`repository.py:report_observed_state` / `runtime_coordinator.py:get_last_error`|
|t0115_gen_f0003|important|已修|spec 正文登记意图代际绑定、读取即失效、failure_count 退出投影|`docs/specs/runtime_lifecycle.md`|
|t0115_gen_f0004|minor|已修|补 restart_blocked→重新 running 失效测试；修 t112 恒真断言|`tests/integration/test_t115_intent_bound_error.py` / `tests/unit/test_api_runtime_coordinator.py`|
|t0115_gen_f0005|minor|已修|修正 coordinator 内存错误相关陈旧注释|`profile_service.py` / `router.py`|

Round 2 PASS（仅 1 minor docstring 残留，Round 3 已修并确认）。AC-001~005 均 `TICK-VALID`；AC-006 已打勾并由 HTTP 黑盒复验。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：AC-001~006 全部满足
- 测试：后端单元 2587 passed / 13 skipped；集成 247 passed / 18 skipped；全量门禁 `scripts/run_gates.sh` 通过；`git diff --check` 干净
- 黑盒：HTTP 黑盒 PASS（真实 DB + 真实 app + 真实 HTTP 端点，覆盖 error observation→alerts 有错误→停止意图→alerts 清空，证据 `.scratch/t115_blackbox/result.log`）；真实 Docker E2E 必需模式因缺镜像/缓存/字体未执行；AC-006 改由 HTTP 黑盒覆盖可观察生命周期
- review：Round 1 FAIL（5 finding 全修）→ Round 2 PASS → Round 3 PASS；review_general.md 最终 verdict PASS
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 协调错误改为绑定意图代际的 runtime 行字段，读取即失效、无清除路径；`failure_count` 回归重试预算单一职责。idle_sleep 停止后错误按代际失效，不再永久残留。

### 长期文档闭环

- `docs/specs/runtime_lifecycle.md` front matter `tasks` 已登记 `t115`，正文已改写入意图代际绑定语义。
- `docs/blueprint/architecture.md` 5.4 节已更新为 Supervisor 唯一收敛、错误绑定意图的投影模型。
- `docs/blueprint/decisions/20261129_intent_bound_runtime_error.md` 记录「错误为意图属性、无独立清除路径」决策。
