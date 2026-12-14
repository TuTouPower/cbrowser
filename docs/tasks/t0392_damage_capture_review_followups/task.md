# Task spec

## 背景

- 来源：t0390 双轴评审 Round 2 遗留 minor（t0390_code_f0005、t0390_code_f0006、t0390_test_f0007、t0390_test_f0008），t0390 已 PASS 收尾，按收敛规则旁支承接。
- 内容：补经 `_handle_client` 的 request_keyframe 处理路径用例（已启用且基线有效、画面静止时断言下一拍全覆盖），消除直调 `_reset_baseline` 的接线残余；基线代次检查与置位同锁原子化（或置位后复核回清），关闭重置恰落两步之间的残余窗口；抽「poll → Subtract → 再 drain」收集阶段为私有方法降低 `_capture_tick` 圈复杂度；动画窗增加无全窗填充的冻结模式补强 motion 停止后最终像素证据敏感度。
