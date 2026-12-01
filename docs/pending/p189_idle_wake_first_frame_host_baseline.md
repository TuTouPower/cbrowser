---
pid: "p189"
slug: "idle_wake_first_frame_host_baseline"
status: "closed"
resolution: "obsolete"
reason: "用户确认关闭：本机冷启动唤醒基线已放宽为 20s，不作为阻塞缺陷继续跟踪"
---
# p189 空闲休眠唤醒首帧在本机冷启动基线超过 15 秒

- 现象：真实栈 `idle_sleep -> Viewer wake` 三次样本为 19.5s、19.2s、22.6s，忙时 21.9s；冷启动 Chrome 与 Stream，超过原 AC-004 的 15s 唤醒中位数目标。
- 影响：t117 AC-004 的唤醒 SLA 在本机无法按 15s 验收；不改变 Wake 语义或代码正确性。用户 2026-12-01 确认按本机真实栈基线放宽为 20s，并保留 p189 跟踪性能优化。
- 根因：真实 Chrome + Selkies Stream 冷启动与 WebRTC 首帧耗时；本机负载下 Browser 容器启动与首帧解码占主导，不是 Wake 决策或状态机错误。同一套已修复代码的主故障 E2E 三样本与固定端点均通过。
- 测试缺口：性能回归需独立基准（固定负载、预热/冷启动分组、P50/P95），不应把产品 SLA 绑定在单一功能 E2E 的 15s 硬阈值；本轮以 20s 中位数和原始 3 样本留证。
- 线索：`.scratch/gate_e2e_final10/logs/e2e.log`；本轮 wake 单跑输出 19.5/19.2/22.6s；测试 `tests/e2e/test_t117_media_topology_recovery_e2e.py::test_t117_idle_wake_first_frame_three_samples`。
- 处理：resolution=obsolete；reason=用户确认关闭：本机冷启动唤醒基线已放宽为 20s，不作为阻塞缺陷继续跟踪
