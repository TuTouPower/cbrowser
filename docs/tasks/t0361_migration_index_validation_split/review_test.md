# Task review t0361（reviewer_focus: 测试）

- task：`t0361_migration_index_validation_split`
- spec：`docs/tasks/t0361_migration_index_validation_split/task.md`
- diff_anchor：`58fd4ec18785f6ec8cb1c6ab1e71f1db2742f6ff`
- target：`git diff 58fd4ec18785f6ec8cb1c6ab1e71f1db2742f6ff`
- round：1
- reviewed_at：2026-12-09T15:54:16+08:00
    reviewed_scope: d57bd83b6bfbab84

## Findings

### t0361_test_f0001 - CLI 验收只跑了索引未知键分支，`invalid field types` 分支无回归测试

- 严重度：minor
- 锚点：AC-0001（CLI 遇未知键**或**字段类型错误均须退出码 1、stderr 含稳定原因、桌面数据根未创建）
- 位置：`tests/integration/test_t0350_docker_migration_e2e.py:373` `test_cli_malformed_index_reports_stable_reason_without_target`
- 问题：新增 CLI 用例只注入 `vault/sealed_index.json` 的 `unexpected_field`，断言 `"unknown fields" in proc.stderr`；AC-0001 同时要求字段类型错误路径输出 `invalid field types`，该分支在 CLI 层无任何用例，`artifacts_index.json` 也未在 CLI 层覆盖。现有 unit 用例（`tests/unit/test_t0350_docker_desktop_migration.py:1259`）只在库层验证类型错误，未验证 CLI 退出码与桌面根未创建。reviewer 手工复验当前行为正确（`vault/sealed_index.json` 与 `artifacts/artifacts_index.json` 类型错误均退出码 1、stderr 含 `invalid field types`、目标根不存在），故是回归防护缺口而非当前行为缺陷。
- 建议：将新增用例改为 `pytest.mark.parametrize`，覆盖 `(index 路径, 注入方式)` 二维组合：(sealed/artifacts) × (unknown field / 类型错误)，共用同一份 fixture 与断言。

## 结论

- 改测方向复核：无。本轮 diff 只新增用例与文档，未改动任何既有测试断言（`tests/unit/test_t0350_docker_desktop_migration.py` 与既有 integration 用例零改动）。
- 本轮新发现：1 条（minor）。
- 未进表的提示：
    - `tests/integration/test_t0350_docker_migration_e2e.py:21` 在模块级从 `tests.unit.test_t0350_docker_desktop_migration` 导入私有 fixture 构造器，与同文件 `:45` 的函数内导入重复；单元测试 helper 未来签名变动会直接炸集成套件收集。属测试结构整理，不阻断。
    - 新增用例以「终态目标根不存在」断言 AC 的「桌面数据根未被创建」，无法区分「从未创建」与「创建后回滚删除」；当前 CLI 路径在解包/校验失败即返回，用户可观察终态一致，故不单独出 finding。
- 总体判断：核心交付可信，新增 CLI 用例真实走 `scripts/migrate_docker_to_desktop.py` 子进程并断言退出码、stderr、目标根三要素；仅有一条 minor 覆盖扩展建议，无阻断项。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/integration/test_t0350_docker_migration_e2e.py:373` 子进程跑 CLI 断言退出码 1、stderr 含 `unknown fields`、`desktop_data` 不存在；reviewer 另手工复验两索引类型错误分支同样退出码 1 且目标根未创建。
- AC-0002：TICK-VALID，re_verified。重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed，该文件相对 anchor 零改动，未知键/类型错误/合法三态语义未变。
- AC-0003：TICK-VALID，re_verified。`src/backend/cbrowser/next_core/docker_desktop_staging.py:366` 主入口仅剩四个 helper 调用，逐字段细节已迁入 `_validate_sealed_index` / `_validate_artifacts_index`；本机重跑 unit 796 passed、integration 31 passed（未重跑前端与构建组）。

coverage = 3 / 3

verdict: PASS

## Round 2 (2026-12-09T16:04:21+08:00)

- round：2
    reviewed_scope: e1e58670fa91c9bf

### 前轮 finding 复核

- t0361_test_f0001（minor，CLI 只覆盖未知键分支）：已消除。`tests/integration/test_t0350_docker_migration_e2e.py:373` 由单例改为三例循环，新增 `vault/sealed_index.json` + `file_count="12"` 类型错误分支，断言 `invalid field types`；同时补 `artifacts/artifacts_index.json` 未知键分支。三例均断言退出码 1、对应稳定原因、目标根不存在，未弱化断言，未用条件跳过。本机独立复跑 1 passed；全量 integration 31 passed、`tests/unit/test_t0350_docker_desktop_migration.py` 49 passed。实现层相对 anchor 无新一轮改动（`src/` diff 与 Round 1 一致）。

### 本轮新发现

### t0361_test_f0002 - CLI 畸形索引用例仍缺 `artifacts_index.json` 类型错误组合

- 严重度：minor
- 锚点：AC-0001（未知键**或**字段类型错误的索引，两个索引都在范围内）
- 位置：`tests/integration/test_t0350_docker_migration_e2e.py:373` `test_cli_malformed_index_reports_stable_reason_without_target` 的 `cases` 列表
- 问题：`cases` 覆盖 (sealed, unknown)、(sealed, type)、(artifacts, unknown)，缺 (artifacts, type)。`_validate_artifacts_index` 的类型校验分支（`artifact item has invalid field types`）在 CLI 层无回归防护；该分支在 unit 层由 `tests/unit/test_t0350_docker_desktop_migration.py:1259` 覆盖，且 reviewer Round 1 手工复验过 CLI 行为正确（exit 1、stderr 含 `invalid field types`、目标根不存在），故只是网格缺口，不是当前行为缺陷。
- 建议：向 `cases` 追加一条 `("artifacts/artifacts_index.json", "items", "size_bytes", "12", "invalid field types")`，无需改结构。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/integration/test_t0350_docker_migration_e2e.py:373` 三例循环断言退出码 1、`unknown fields` / `invalid field types` 稳定原因、`desktop_data-*` 不存在；本机复跑通过，缺失组合行为经 Round 1 手工 CLI 复验正确。
- AC-0002：TICK-VALID，re_verified。重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed，该文件相对 anchor 零改动，三态语义与 t0355 一致。
- AC-0003：TICK-VALID，re_verified。`src/backend/cbrowser/next_core/docker_desktop_staging.py:366` 主入口仅委托四个 helper，细节已迁出；本机重跑 unit 796 passed、integration 31 passed（未重跑前端与构建组）。

coverage = 3 / 3

verdict: PASS

## Round 3 (2026-12-09T16:07:52+08:00)

- round：3
    reviewed_scope: b4efa96cdaf5719e

### 前轮 finding 复核

- t0361_test_f0001（minor，CLI 只覆盖未知键分支）：仍为已消除。`tests/integration/test_t0350_docker_migration_e2e.py:373` 循环用例保留类型错误断言，未出现回退。
- t0361_test_f0002（minor，缺 `artifacts_index.json` 类型错误组合）：已消除。`cases` 第 4 条新增 `("artifacts/artifacts_index.json", "items", "size_bytes", "12", "invalid field types")`，网格补齐 2 索引 × 2 畸形类型；三处断言（退出码 1 / 稳定原因 / 目标根不存在）与前三例一致，未弱化、未条件跳过。

### 本轮新发现

0 条。

### 危险模式扫描

恒真断言、删/反转 expect、注释掉断言、弱化断言、删测试、`.skip` / `.only`、`eslint-disable` / `type: ignore`、mock 误用、阈值掩盖、条件跳过、`.value =` 替代交互、存在即通过：本轮 diff 仅向既有循环追加一条 case 元组，全部未命中。改测方向复核：无既有断言被改动。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/integration/test_t0350_docker_migration_e2e.py:373` 四例覆盖两索引的未知键与类型错误，逐例断言退出码 1、`unknown fields` / `invalid field types`、`desktop_data-*` 不存在；本机复跑 1 passed。
- AC-0002：TICK-VALID，re_verified。重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed，该文件相对 anchor 零改动。
- AC-0003：TICK-VALID，re_verified。`src/backend/cbrowser/next_core/docker_desktop_staging.py:366` 主入口仅委托四个 helper；`src/` 相对 Round 2 无新一轮改动；本机重跑 integration 31 passed、迁移单测 49 passed（未重跑前端与构建组）。

coverage = 3 / 3

reviewed_scope: b4efa96cdaf5719e

verdict: PASS
