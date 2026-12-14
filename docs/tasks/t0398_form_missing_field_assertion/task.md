# Task spec

## 背景

- 来源：t0393 测试轴 Round 2 遗留 minor t0393_test_f0005，t0393 已 PASS 收尾，按收敛规则旁支承接。
- 内容：在 `ProfileForm.test.tsx` 已删字段缺席循环数组补 `"capture_preview"` 一键，断言表单提交载荷不含已退役键（防 Object.assign 式静默附加回归）。
