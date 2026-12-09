# Task spec

## 背景

- 来源：t0177 review 遗留（test f0008 / f0009、code f0026，均为 minor）。
- 内容：加固 Chrome 导入失败路径与计数正确性：把两个仍非判别性的旧回滚用例（`test_failure_injection_rolls_back_existing_profile`、`test_cancel_during_injection_rolls_back_and_releases_fence`）改为在抑制回滚时必失败；补齐写中断、损坏快照、畸形 NDJSON、`os.replace` 切换失败等失败注入用例并覆盖 `OSError -> disk_full` 映射；对 `Storage.setCookies` 返回 `{}` 的静默拒绝 Cookie 按 host 读回核对、修正 `imported` 计数。价值：避免失败回滚、按类型计数语义回归，支撑 t0353 真机验收。

## 契约区

### 范围

- 加固 `t0177` 遗留的两个非判别性回滚用例：抑制回滚时用例必须失败。
- 补齐导入失败注入：畸形 NDJSON、切换 `os.replace` 失败 → `disk_full`、失败/取消后目标与 workspace/fence 无残留。
- 修正 `Storage.setCookies` 返回 `{}`（静默拒绝）时的按 host 读回核对与 imported 计数。

### 非范围

- 不新增导入数据类型、不改真实浏览器/Keychain 协议。
- 不重构 ImportJob 状态机。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：既有环境失败与取消两条回滚用例具备判别性——将 `_rollback_existing` 替换为 no-op 后，用例断言的失败残留（导入的 Bookmarks/状态）实际出现，证明原断言不是恒真。
- [x] AC-0002：畸形 NDJSON 以 `invalid_bundle` 失败且不残留 profile/binding；`_swap_into_place` 抛 `OSError` 时作业返回 `disk_full` 且原目标 sentinel 不变；失败后 workspace/fence 清理。
- [x] AC-0003：`Storage.setCookies` 返回 `{}` 时按 host/name/path 读回核对：未落盘 Cookie 记 `failed`，实际落盘 Cookie 记 `imported`，不得把静默拒绝计为导入成功。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/chrome_data_import.md
- 来源：t0177 review test f0008 / f0009、code f0026

### 有意不测

- 真实 Chrome 158 的 CDP 行为：由 `t0352`/`t0353` 真机 E2E 覆盖；本 task 用确定性桥接桩验证失败路径。

### 测试策略

- 在 `tests/unit/test_t0354_chrome_import_failure_injection.py` 使用 t0177 helpers 与自定义 CDP responder 覆盖静默拒绝/读回成功、畸形包、切换失败与两条回滚 mutation guard。
- 运行 `scripts/run_gates.sh` 全量门禁。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。

### 风险与回退

- 风险：读回核对增加一次 CDP 调用；大 Cookie 集合导入变慢。
- 回退：每批 Cookie 在写入后只做一次 `Storage.getCookies` 读回，不为每条 Cookie 单独拉取整罐。

### 依赖与约束

- 依赖：`t0177`（已合入 main）。
- 约束：不修改真实用户 Chrome；所有测试使用临时数据根。

### Finalization 时更新的 blueprint

- `docs/blueprint/testing.md`：登记导入失败注入与静默 Cookie 读回回归。
