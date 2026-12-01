---
pid: "p191"
slug: "t117_review_test_residual_gaps"
status: "closed"
resolution: "resolved"
reason: "补齐 t117_test_f020(X-Cbrowser-Idle-Decision-At 头解析)/f023(existing stream 替换扣额)/f024(set_preview_interest ttl)/f025(Event 确定性同步)；test_t113_idle_sleep_behavior.py + test_t117_lifecycle_regressions.py 28 passed"
fix_ref: "main"
---
# p191 t117 review 的次要测试覆盖残余

- 现象：t117 第四轮 review 的 minor 残余：API 双认证会话 observer 身份、`start()` 触发的 preview 重建任务、观察循环投递过期重注册、拓扑修复预算不变、AC-006 RPC 决策头接线。
- 影响：核心行为已有单测/集成/E2E 覆盖；这些缺口降低对接线与竞态回归的敏感度，不阻断当前验收。
- 根因：测试从单会话/直接方法调用切入，未覆盖真实 API 会话身份、后台任务入口与 HTTP header 路径。
- 测试缺口：另含第七轮 t117_test_f023（真实替换分支扣额）、f024（Supervisor ttl 覆盖/control 路由接线）、f025（慢写用例用固定 sleep 而非阶段同步）；建议后续补双会话集成、`start()` 生命周期、观察循环时间、Supervisor PATCH header、替换分支扣额、ttl 覆盖与慢写事件同步。
- 线索：`docs/tasks/t117_runtime_convergence_and_idle_lifecycle_root_fix/review_test.md` 的 minor findings；`tests/integration/test_t113_lifecycle_integration.py`。
- 处理：main；resolution=resolved；reason=补齐 t117_test_f020(X-Cbrowser-Idle-Decision-At 头解析)/f023(existing stream 替换扣额)/f024(set_preview_interest ttl)/f025(Event 确定性同步)；test_t113_idle_sleep_behavior.py + test_t117_lifecycle_regressions.py 28 passed
