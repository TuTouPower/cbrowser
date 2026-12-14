# Task spec

## 背景

- 来源：t0391 测试轴 Round 4 遗留 minor t0391_test_f0013（及同型 request_keyframe 回执链失败模式），t0391 已 PASS 收尾，按收敛规则旁支承接。
- 内容：补 `DockerSandboxBackend.set_capture_demand` 与 `request_keyframe` 的 ok→bool 翻译在 guest 拒绝（ok=False）时返回 False 的失败模式断言（经真实 wrapper 而非直供 fake），消除翻译层回归为恒 True 时三层链静默失效的盲区。
