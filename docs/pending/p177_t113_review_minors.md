---
pid: "p177"
slug: "t113_review_minors"
status: "closed"
resolution: "resolved"
reason: "三处 minor 清理：agent.py consumer_state 仅在 set_consumer_active 返回 ok 时上报 ok，disconnected/error 上报 error 并补三态单测；删除 lifecycle 集成测试中重复的 test_t113_control_server_cdp_waits_for_late_agent_uds_socket 定义；steady_state 测量测试顶部补 import pytest。验证：PYTHONPATH=src/backend pytest 三文件 -q 得 24 passed；ruff 无新增错误"
fix_ref: "p177_t113_review_minors"
---
# p177 t113 Round 5 评审遗留 minor 卫生清理

- 来源：t113 遗留（Round 5 两路评审 PASS 遗留 3 条非阻断 minor：`t113_code_f031`、`t113_test_f020`、`t113_test_f021`）
- 内容：
    - `t113_code_f031`：`src/backend/cbrowser/runtime_agent/agent.py:587` 对 `CdpProxyManager.set_consumer_active` 返回 `"disconnected"`（`not self.agent_ws or self.shutting_down`）仍映射为 `ControlResponse(status="ok")`，使 `core.py:2615-2620` 写入 `_browser_consumer_active[key] = active`；应改为仅在 `outcome.get("status") == "ok"` 时返回 `"ok"`，其余非 `"ok"` 返回 `"error"`，并补单测覆盖。
    - `t113_test_f020`：`tests/integration/test_t113_lifecycle_integration.py:999-1083` 与 `:1173-1257` 重复定义了同名函数 `test_t113_control_server_cdp_waits_for_late_agent_uds_socket`（后者覆盖前者并实际运行通过）；删除其中一份重复定义，保持单份定义。
    - `t113_test_f021`：`tests/unit/test_t113_steady_state_measurement.py:1-10,104-106` 在函数签名注解中使用了 `pytest.MonkeyPatch` 与 `pytest.CaptureFixture[str]`，但文件顶部缺少 `import pytest`（因启用 `from __future__ import annotations` 运行期未报错）；顶部补齐 `import pytest`。
    - 原因：t113 在 Round 5（已达 `max_review_round=5`）两路复审均已 `PASS`；改动源码或测试会使已通过的 `review_scope` 失效，故在收尾时建档遗留并在后续清理。
- 处理：p177_t113_review_minors；resolution=resolved；reason=三处 minor 清理：agent.py consumer_state 仅在 set_consumer_active 返回 ok 时上报 ok，disconnected/error 上报 error 并补三态单测；删除 lifecycle 集成测试中重复的 test_t113_control_server_cdp_waits_for_late_agent_uds_socket 定义；steady_state 测量测试顶部补 import pytest。验证：PYTHONPATH=src/backend pytest 三文件 -q 得 24 passed；ruff 无新增错误
