# Task spec

## 背景

- 来源：t0392 测试轴 Round 1 遗留 minor（t0392_test_f0001、t0392_test_f0002），t0392 已 PASS 收尾，按收敛规则旁支承接。
- 内容：handler `request_keyframe` 用例对帧 `_apply` 后断言与参考帧逐字节相等（或 tile 坐标集合无重叠全覆盖）；竞态用例对在途拍断言面积等于 W\*H 且 `_apply` 像素等于参考帧，并显式断言下一拍返回值与 `valid` 的预期。
