# Task spec

## 背景

- 现象：{发生什么预期外行为}
- 影响：{受影响的功能和范围；含已确认同类位点并集}
- 根因：{可验证机制与分类；已确认同类位点清单或「已扫无同类」}
- 测试缺口：{现有测试为何漏过、应补哪层验证；须覆盖各已确认位点}
- 线索：{`.scratch/` 最小复现路径；无则写「无」}

补充（t0355 遗留）：新增 `scripts/migrate_docker_to_desktop.py migrate --source-archive` 吃畸形索引的 CLI 级用例，断言退出码 1、stderr 含 `unknown fields` / `invalid field types` 且桌面数据根未创建。
