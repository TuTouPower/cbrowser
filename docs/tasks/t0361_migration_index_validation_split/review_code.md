# Task review t0361（reviewer_focus: 代码）

- task：`t0361_migration_index_validation_split`
- spec：`docs/tasks/t0361_migration_index_validation_split/task.md`
- diff_anchor：`58fd4ec18785f6ec8cb1c6ab1e71f1db2742f6ff`
- target：`git diff 58fd4ec18785f6ec8cb1c6ab1e71f1db2742f6ff`
- round：1
- reviewed_at：2026-12-09T16:01:00+08:00

## Findings

无（0 条）。本轮命中项均不满足 blocking 硬阈值或不属代码轴，见结论段。

## 结论

- 前轮 finding 复核：不适用（Round 1）。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 643 → 660 行（净 +17），已越实现源码 400 行阈值，未到 800 行 important 阈值；本次拆分方向减小了单个函数体积，但未减小文件规模，后续新增校验宜继续外移。
    - 圈复杂度：`_validate_sealed_index`（`src/backend/cbrowser/next_core/docker_desktop_staging.py:191`）手算 McCabe ≈ 22，主要由 9 项串联的字段类型 `or` 链与 2 层 `for` 贡献。该函数是本 task 从 `verify_vault_and_artifacts` 原样外移的代码，分支数与拆分前完全一致（逐行归一化比对仅差 `is_file()` 守卫反转与 `vault_dir` 赋值上移），本 task 未新增分支；若基于规则「新建函数 ≥15」视为 minor，亦仅属拆分搬运，不作为缺陷。建议后续用字段规格表（schema → 校验器映射）替代长 `or` 链。
    - 范围外观察：测试层专项（新增 CLI 用例现覆盖 sealed 未知键 / sealed 类型错误 / artifacts 未知键三态；integration 模块直接 import `tests.unit` 私有 fixture helper，跨测试层耦合）按职责归属 test reviewer，本轮不重复出 finding。
    - 交付内容在派审后发生变动：`tests/integration/test_t0350_docker_migration_e2e.py` 于 15:54:50 由单用例扩展为三态（sealed 未知键 / sealed `file_count` 类型错误 / artifacts 未知键），本轮已按最新工作树重跑该文件（6 passed）；源码 `src/backend/cbrowser/next_core/docker_desktop_staging.py` 未再变动（blob `e22ec374`）。本报告 `reviewed_scope` 按最新工作树计算。
- 总体判断：拆分保持校验顺序（sealed → extensions → artifacts → restore points）、异常类型与消息前缀不变，无范围漂移、无安全/并发/资源面新增风险，代码轴无阻断项，可 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立构造畸形归档并跑 CLI：sealed `file_count` 置字符串、artifacts `size_bytes` 置字符串、两处加未知键，四种输入均退出码 1，stderr 含 `unknown fields` / `invalid field types`，`--desktop-data-root` 目标均未创建（`scripts/migrate_docker_to_desktop.py:main` 捕获 `MigrationError` → stderr + `return 1`）。
- AC-0002：TICK-VALID，re_verified。将拆分前后 `verify_vault_and_artifacts` 函数体归一化逐行比对，仅差 `is_file()` 守卫反转与 `vault_dir` 赋值上移；重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed，重跑 `tests/integration/test_t0350_docker_migration_e2e.py` 6 passed。
- AC-0003：TICK-VALID，re_verified。`verify_vault_and_artifacts`（`src/backend/cbrowser/next_core/docker_desktop_staging.py:366`）只剩 4 行委托调用，逐字段校验位于 4 个私有 helper；`.scratch/gates.log` 在源码最后修改（15:47）之后（15:49）跑完全量门禁且全绿，其后交付内容仅 `.scratch` 外文档与 integration 用例变动，该 integration 文件已由本轮 reviewer 重跑（6 passed）。

coverage = 3 / 3

reviewed_scope: e1e58670fa91c9bf

verdict: PASS

## Round 2 (2026-12-09T16:04:35+08:00)

### 前轮 finding 复核

- 代码轴：Round 1 为 0 finding，无需复核；本轮按新指纹重新扫描交付内容。
- 前轮 blocker：无。
- 测试轴 `t0361_test_f0001`（minor，非本报告 finding）：已由 test reviewer 处置，`tests/integration/test_t0350_docker_migration_e2e.py` CLI 用例扩为参数化四态（sealed 未知键 / sealed `file_count` 类型错误 / artifacts 未知键 / artifacts `size_bytes` 类型错误），每态断言退出码 1、stderr 期望原因与目标目录未创建。本轮不做测试层判定，仅确认该改动未触及实现路径：源码 `src/backend/cbrowser/next_core/docker_desktop_staging.py` blob 仍为 `e22ec374`，与 Round 1 审查对象一致。

### 本轮新发现

0 条。当前交付（源码 blob `e22ec374`、integration 用例 blob `7ae76479`）无新增可观测缺陷；拆分后的 4 个 helper 与 `verify_vault_and_artifacts`（`src/backend/cbrowser/next_core/docker_desktop_staging.py:366`）保持 Round 1 结论。

### 本轮复验证据

- `PYTHONPATH=".:src/backend:tests/fixtures" pytest tests/unit/test_t0350_docker_desktop_migration.py tests/integration/test_t0350_docker_migration_e2e.py -q` → 55 passed（49 迁移单测 + 6 integration）。
- 手工 CLI 四态复验（与交付用例同构）：均退出码 1，stderr 分别命中 `unknown fields` / `invalid field types`，`--desktop-data-root` 目标均未创建。
- `.scratch/gates.log`（15:49:10）在源码最后修改（15:47:01）之后跑完且全绿；其后交付变动仅 integration 用例（16:04:45，第三态补为四态）与该文件本轮重跑（55 passed），文档与 `progress.md` 不影响实现。
- 交付漂移披露：派审快照指纹为本轮 `reviewed_scope` 之外的中间态（用例三态），实施侧在 16:04:45 将用例补为四态；本报告按当前工作树（用例 blob `7ae76479`）复跑并绑定指纹。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。CLI 四态畸形归档复验全部退出码 1、stderr 含 `unknown fields` / `invalid field types`、桌面数据根未创建；交付 integration 用例覆盖四态并 6 passed。
- AC-0002：TICK-VALID，re_verified。拆分前后 `verify_vault_and_artifacts` 函数体归一化比对仅差 `is_file()` 守卫反转与 `vault_dir` 赋值上移；重跑迁移单测 49 passed。
- AC-0003：TICK-VALID，re_verified。主入口只剩 `src/backend/cbrowser/next_core/docker_desktop_staging.py:366` 的 4 行委托调用，逐字段校验全在 4 个私有 helper；源码未在门禁后变动，门禁日志全绿。

coverage = 3 / 3

reviewed_scope: b4efa96cdaf5719e

verdict: PASS

## Round 3 (2026-12-09T16:08:19+08:00)

### 前轮 finding 复核

- 代码轴：Round 1 与 Round 2 均为 0 finding，无可复核的代码 finding。
- 前轮 blocker：无。
- 前轮 minor 归属测试轴（`t0361_test_f0001`、`t0361_test_f0002`），由 test reviewer 闭环；本轮确认处置未触及实现路径：`src/backend/cbrowser/next_core/docker_desktop_staging.py` blob 仍为 `e22ec374`，仍与 Round 1 审查对象一致。
- Round 2 末尾的交付漂移已收敛：integration 用例 blob `7ae76479`（参数化四态）自 16:04:45 起未再变动，`progress.md` 仅追加处置表（流程文件，不进指纹）。

### 本轮新发现

0 条。当前交付（源码 blob `e22ec374`、integration 用例 blob `7ae76479`、`task.md` blob `9c52927`）在代码轴无新增可观测缺陷；`verify_vault_and_artifacts`（`src/backend/cbrowser/next_core/docker_desktop_staging.py:366`）的 4 行委托结构与 Round 1 结论一致。

### 本轮复验证据

- `PYTHONPATH=".:src/backend:tests/fixtures" pytest tests/unit/test_t0350_docker_desktop_migration.py tests/integration/test_t0350_docker_migration_e2e.py -q` → 55 passed（49 迁移单测 + 6 integration，含 CLI 四态畸形索引用例）。
- 源码未在 Round 2 之后改动（blob 比对一致），拆分前后函数体归一化比对结论沿用：仅差 `is_file()` 守卫反转与 `vault_dir` 赋值上移。
- `.scratch/gates.log`（15:49:10）仍为源码最后修改（15:47:01）之后的全绿全量门禁记录；其后仅测试用例与流程文档变动，相关套件本轮已重跑通过。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。交付 integration 用例参数化覆盖 sealed 未知键 / sealed `file_count` 类型错误 / artifacts 未知键 / artifacts `size_bytes` 类型错误四态，断言退出码 1、stderr 稳定原因与目标目录未创建，本轮重跑 6 passed；实现侧 `scripts/migrate_docker_to_desktop.py:main` 捕获 `MigrationError` → stderr + `return 1`。
- AC-0002：TICK-VALID，re_verified。拆分前后 `verify_vault_and_artifacts` 函数体归一化比对仅差 `is_file()` 守卫反转与 `vault_dir` 赋值上移；重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed。
- AC-0003：TICK-VALID，re_verified。主入口只剩 `src/backend/cbrowser/next_core/docker_desktop_staging.py:366` 的 4 行委托调用，逐字段校验全在 4 个私有 helper；源码未在门禁后变动，门禁日志全绿。

coverage = 3 / 3

reviewed_scope: b4efa96cdaf5719e

verdict: PASS
