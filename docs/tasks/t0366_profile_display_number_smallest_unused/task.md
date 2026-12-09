# Task spec

## 背景

- 来源：用户 2026-12-09 口述纠正：新建 Profile 应取最小未用编号，不能随高水位计数一直取更大的号，否则空缺编号永远用不了。
- 内容：现行 `AuthoritativeStateStore.create_profile` 默认取持久化计数器 `next_display_number`，且该计数器只增不减（删 Profile 不回收编号），现存 10 个 Profile 编号已达 84–97，1 等大量空缺号终身浪费。本条改为默认分配现存 Profile 未占用的最小正整数；显式传入 `display_number` 的迁移路径保持原样，持久化计数器字段保留为检查点兼容（迁移与旧检查点仍读写），不再驱动分配。
