# Task spec

## 背景

- 来源：t0177 review 遗留（test f0008 / f0009、code f0026，均为 minor）。
- 内容：加固 Chrome 导入失败路径与计数正确性：把两个仍非判别性的旧回滚用例（`test_failure_injection_rolls_back_existing_profile`、`test_cancel_during_injection_rolls_back_and_releases_fence`）改为在抑制回滚时必失败；补齐写中断、损坏快照、畸形 NDJSON、`os.replace` 切换失败等失败注入用例并覆盖 `OSError -> disk_full` 映射；对 `Storage.setCookies` 返回 `{}` 的静默拒绝 Cookie 按 host 读回核对、修正 `imported` 计数。价值：避免失败回滚、按类型计数语义回归，支撑 t0353 真机验收。
