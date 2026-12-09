# Task review t0355（reviewer_focus: 代码）

- task：`t0355_migration_index_schema_validation`
- spec：`docs/tasks/t0355_migration_index_schema_validation/task.md`
- diff_anchor：`7add9552b55f5b8762e2cf9f7be0bc2ff2338ae4`
- target：`git diff 7add9552b55f5b8762e2cf9f7be0bc2ff2338ae4`
- round：1
- reviewed_at：2026-12-09T14:55:12+08:00

## Findings

### t0355_code_f0001 - artifacts 索引 `direction` 未先做类型判定，畸形值输出 Python 内部文案

- 严重度：minor
- 锚点：AC-0002「CLI 输出稳定原因」的弱化；失败场景：`artifacts_index.json` 条目 `direction` 为数组时，报 `corrupt artifacts_index.json: cannot use 'list' as a set element (unhashable type: 'list')`
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:307-316`
- 问题：`item["direction"] not in {"upload", "download"}` 在 `isinstance` 类型检查之前求值。`direction` 为 list/dict 时集合成员测试先抛 `TypeError`，被 `:330` 的 `except` 包装成 `MigrationIntegrityError`——无 traceback、CLI 仍非零退出、源与目标仍不变，故不阻断；但文案是 CPython 内部措辞且不指向字段名，与同函数其它条目的 `invalid field types` 不一致。实测：`direction=["upload"]` → `corrupt artifacts_index.json: cannot use 'list' as a set element (unhashable type: 'list')`。
- 建议：成员测试前先判 `isinstance(item["direction"], str)`（或把 `direction` 并入统一 str 类型检查链），失败统一走 `artifact item has invalid field types`。

### t0355_code_f0002 - `verify_vault_and_artifacts` 复杂度与长度继续上升，缺条目级校验函数

- 严重度：minor
- 锚点：行为缺陷风险（同形校验散落、校验顺序不一致已产出 f0001）；非 AC 违反
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:191-354`（`verify_vault_and_artifacts`）
- 问题：函数 164 行，本轮新增约 18 个分支点，AST 近似圈复杂度 ≈ 58（本轮前约 40），远超「≥ 15 且本 task 仍增加分支」的 minor 阈值。sealed 与 artifacts 两处「missing 检查 → unknown 检查 → 类型 or 链」同形重复，仅字段集合不同，导致字段/文案/顺序需要两处同步维护。
- 建议：抽出 `_require_exact_fields(entry, required, label)` 与 `_validate_sealed_asset_entry` / `_validate_artifact_item`，主函数只保留文件名级编排。

## 结论

- 前轮 finding 复核：Round 1，无前轮。
- 本轮新发现：2 条（均 minor）。
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 642 行（实现源码 ≥400 的 minor 阈值，本轮 +23）；`tests/unit/test_t0350_docker_desktop_migration.py` 1278 行（测试源码 ≥1200 的 important 阈值，本轮 +50，建议后续拆分而非继续堆大）。两者未直接导致可观测缺陷，按降级规则只列结论。
    - 范围外观察：`docs/blueprint/testing.md` 的 diff 同时给既有 `t0359` 小节列表插入了空行，属与本 task 无关的格式噪音。
    - 测试层缺口（属 test reviewer）：AC-0002 的「CLI 非零退出」与「Artifact 不进入桌面数据根」在新增用例中无显式断言（实现层已满足，见下方复验证据）。
- 总体判断：实现与测试真实支撑 AC-0001/0002/0003，失败发生在切换与合并之前，源与目标数据保持原状；仅两条 minor，判 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。实测 sealed/artifacts 两个索引各注入未知键后均抛 `MigrationIntegrityError: ... has unknown fields [...]`，归档 mtime/size 不变、目标目录仅保留预置哨兵文件，无 `TypeError` traceback。
- AC-0002：TICK-VALID，re_verified。`file_count="12"`、`total_bytes=-1`、`size_bytes="12"`/`-1`、`file_count=true` 均在 `verify_vault_and_artifacts` 以 `invalid field types` 拒绝；实跑 `scripts/migrate_docker_to_desktop.py migrate --source-archive ...` 退出码 1、stderr 单行稳定原因、桌面数据根未创建，校验位于 `docker_desktop_migration.py:449`（切换前）。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0350_docker_desktop_migration.py` 39 passed、`tests/integration/test_t0350_docker_migration_e2e.py` 5 passed、`tests/unit/test_t0356_migrated_profile_compat.py` 13 passed。

coverage = 3 / 3

reviewed_scope: e44778fed35faaca

verdict: PASS

## Round 2 (2026-12-09T15:01:33+08:00)

### 前轮 finding 复核

- t0355_code_f0001：已消除。`src/backend/cbrowser/next_core/docker_desktop_staging.py:307-308` 在成员测试前新增 `not isinstance(item["direction"], str)`；实测 `direction` 为 `["upload"]`、`{"a": 1}`、`1`、`None`、`true` 均抛 `corrupt artifacts_index.json: artifact item has invalid field types`，不再出现 CPython `unhashable` 文案，与同字段其它类型错误文案一致。
- t0355_code_f0002：仍存在，已按处置遗留至 `t0360`（draft，note 明确指向本 finding）。`verify_vault_and_artifacts` 现 165 行、AST 近似 CC ≈ 59（本轮 +1），sealed/artifacts 同形校验结构未拆；无新增可观测缺陷，minor 不阻断。`docs/tasks/t0360_migration_index_validation_split/task.md` 目前仍是占位模板，建议实施前补全契约再启动。

### 本轮新发现

- 0 条。

### 未进表的提示

- 文件过大：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 643 行（实现源码 ≥400 minor 阈值，本轮 +1）；`tests/unit/test_t0350_docker_desktop_migration.py` 1291 行（测试源码 ≥1200 important 阈值，本轮 +13），建议后续拆分而非继续堆大。按降级规则只列结论。
- 复杂度：`verify_vault_and_artifacts` 近似 CC ≈ 59，见 f0002 遗留。
- 范围外观察：`docs/tasks/t0360_migration_index_validation_split/` 为纯新增 draft（未跟踪、内容为空模板），按规则排除出 scope；`docs/tasks/t0355_migration_index_schema_validation/progress.md` 尚未登记 Round 1 处置表（正文仍为「尚无 review」），属流程记账缺口，建议实施方补齐。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑 `test_migration_index_unknown_keys_are_rejected` 两个索引参数全通过，且用例断言归档 SHA-256 不变、目标数据根未创建；实测失败均为 `has unknown fields` 的 `MigrationIntegrityError`。
- AC-0002：TICK-VALID，re_verified。类型/负数/布尔/`direction` 非字符串/`content_sha256` 非字符串共 11 个参数化用例全部通过并以 `invalid field types` 失败；校验仍位于 `docker_desktop_migration.py:449`（切换前），CLI `main` 捕获 `MigrationError` 返回 1。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 46 passed，`tests/integration/test_t0350_docker_migration_e2e.py` + `tests/unit/test_t0356_migrated_profile_compat.py` 18 passed。

coverage = 3 / 3

reviewed_scope: e028876970694a8b

verdict: PASS

## Round 3 (2026-12-09T15:04:26+08:00)

### 前轮 finding 复核

- t0355_code_f0001：已消除（沿用 Round 2 核实结论，本轮交付内容未变）。`src/backend/cbrowser/next_core/docker_desktop_staging.py:307-308` 保持 `isinstance(item["direction"], str)` 前置判定，非字符串 `direction` 统一以 `artifact item has invalid field types` 失败；`progress.md` Round 2 表登记为已修，与 diff 一致。
- t0355_code_f0002：仍存在，处置为遗留至 `t0360`（draft）。`verify_vault_and_artifacts` 仍为 165 行、近似 CC ≈ 59，sealed/artifacts 同形校验未拆；本轮交付内容未变，无新增可观测缺陷，minor 不阻断。`t0360` 当前仍为空模板草稿。

### 本轮新发现

- 0 条。

### 未进表的提示

- 交付内容自 Round 2 以来无变化，`git diff 7add9552b55f5b8762e2cf9f7be0bc2ff2338ae4` 与 Round 2 审查对象一致（scope 指纹同为 `e028876970694a8b`）。
- 文件过大：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 643 行；`tests/unit/test_t0350_docker_desktop_migration.py` 1291 行（测试源码 ≥1200 important 阈值）。按降级规则只列结论，拆分方向并入 `t0360`。
- 复杂度：`verify_vault_and_artifacts` 近似 CC ≈ 59，见 f0002 遗留。
- 流程提示（非本轴 finding）：`docs/tasks/t0355_migration_index_schema_validation/review_test.md:10` 仍绑定旧指纹 `e44778fed35faaca`，`task.py review-status` 因此报 `review_scope=stale`；需 test reviewer 以当前内容重审并绑定 `e028876970694a8b` 后 overall 才能闭环。另 `progress.md` 处置表以「Round 2」命名承载 Round 1 finding，Round 1 无独立表，属记账偏差。
- `docs/tasks/t0360_migration_index_validation_split/` 为空模板 draft，`task.md` 契约区尚未填写，承接 f0002 前需先补全。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。交付内容未变，`sealed_index.json` / `artifacts_index.json` 未知键仍以 `has unknown fields` 的 `MigrationIntegrityError` 拒绝；新增用例断言源归档 SHA-256 不变且目标数据根未创建，46 passed。
- AC-0002：TICK-VALID，re_verified。字段类型/负数/布尔/非字符串 `direction` 等 11 个参数化用例通过，均在切换前的 `docker_desktop_migration.py:449` 失败；CLI `main` 捕获 `MigrationError` 返回 1。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 46 passed，`tests/integration/test_t0350_docker_migration_e2e.py` + `tests/unit/test_t0356_migrated_profile_compat.py` 18 passed。

coverage = 3 / 3

reviewed_scope: e028876970694a8b

verdict: PASS

## Round 4 (2026-12-09T15:14:31+08:00)

### 前轮 finding 复核

- t0355_code_f0001：已消除，无回归。`src/backend/cbrowser/next_core/docker_desktop_staging.py:307-308` 保持 `isinstance(item["direction"], str)` 前置判定；实现文件自 Round 3 起逐字节未变（`git diff 7add9552b55f5b8762e2cf9f7be0bc2ff2338ae4 -- src` 与上轮相同）。
- t0355_code_f0002：仍存在，维持遗留至 `t0360`（draft）。`verify_vault_and_artifacts` 仍为 165 行、近似 CC ≈ 59，sealed/artifacts 同形校验未拆；minor，不阻断。
- 范围外（test 轴）处置复核：`t0355_test_f0004` 已在测试参数表补 `direction="sideways"`、`total_bytes=True`、`size_bytes=True` 三条，实测均以 `invalid field types` 失败；`t0355_test_f0003` 已在 `docs/tasks/t0360_migration_index_validation_split/task.md` 正文补登 CLI 畸形索引用例要求。

### 本轮新发现

- 0 条。

### 未进表的提示

- 本轮交付变化仅为 `tests/unit/test_t0350_docker_desktop_migration.py` 新增 3 条参数用例，实现代码零改动；scope 指纹因此由 `e028876970694a8b` 变为 `b63a5ae960e7cf8e`。
- 文件过大：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 643 行；`tests/unit/test_t0350_docker_desktop_migration.py` 1294 行（测试源码 ≥1200 important 阈值），拆分方向并入 `t0360`。
- 复杂度：`verify_vault_and_artifacts` 近似 CC ≈ 59，见 f0002 遗留。
- 流程提示（非本轴 finding）：`docs/tasks/t0355_migration_index_schema_validation/review_test.md:91` 仍绑定旧指纹 `e028876970694a8b`，`task.py review-status` 报 `review_scope=stale`；需 test reviewer 以当前内容重审并绑定 `b63a5ae960e7cf8e`，overall 才能闭环。
- `docs/tasks/t0360_migration_index_validation_split/task.md` 仅追加一行登记，契约区仍为占位模板，承接 f0002 前需补全。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。未知键用例继续断言源归档 SHA-256 不变与桌面数据根未创建；`sealed_index.json` / `artifacts_index.json` 均以 `has unknown fields` 的 `MigrationIntegrityError` 失败。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数（含新增 `direction="sideways"`、`total_bytes=True`、`size_bytes=True`）全部以 `invalid field types` 失败；校验位于 `docker_desktop_migration.py:449`（切换前），CLI `main` 捕获 `MigrationError` 返回 1。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed，`tests/integration/test_t0350_docker_migration_e2e.py` + `tests/unit/test_t0356_migrated_profile_compat.py` 18 passed。

coverage = 3 / 3

reviewed_scope: b63a5ae960e7cf8e

verdict: PASS

## Round 5 (2026-12-09T15:21:15+08:00)

### 前轮 finding 复核

- t0355_code_f0001：已消除，无回归。实现文件与测试文件自 Round 4 起内容未变（`git diff 7add9552b55f5b8762e2cf9f7be0bc2ff2338ae4 -- src tests` 与上轮一致），`docker_desktop_staging.py:307-308` 的字符串前置判定仍在。
- t0355_code_f0002：仍存在，维持遗留至 `t0360`（draft）。`verify_vault_and_artifacts` 仍为 165 行、近似 CC ≈ 59；minor，不阻断。

### 本轮新发现

- 0 条。

### 未进表的提示

- 本轮交付增量为 `docs/specs/standalone_desktop_app.md` front matter tasks 补登 `t0355` 与 `progress.md` 收尾文本；`src`/`tests` 相对 Round 4 零改动，scope 指纹由 `b63a5ae960e7cf8e` 变为 `2c2fce8c58485534`，变化仅来自 spec 登记与流程文件入库。
- spec 登记核对：`docs/specs/standalone_desktop_app.md:4` 现为 `[t0175, t0349, t0350, t0355, t0356, t0357, t0359]`，与本 task 关联关系一致，无行为面影响。
- 文件过大：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 643 行；`tests/unit/test_t0350_docker_desktop_migration.py` 1294 行（测试源码 ≥1200 important 阈值），拆分方向并入 `t0360`。
- 复杂度：`verify_vault_and_artifacts` 近似 CC ≈ 59，见 f0002 遗留。
- 流程提示（非本轴 finding）：`review_test.md` 本轮已同步绑定 `2c2fce8c58485534`（Round 5），`task.py review-status` 现报 `review_scope=ok`、overall=PASS；此前 test 报告落后于 scope 的记账偏差已消除。
- `docs/tasks/t0360_migration_index_validation_split/task.md` 契约区仍为占位模板，承接 f0002 前需补全。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。实现与用例未变，未知键仍以 `has unknown fields` 的 `MigrationIntegrityError` 失败，用例断言源归档 SHA-256 不变与桌面数据根未创建。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数全部以 `invalid field types` 失败，校验位于 `docker_desktop_migration.py:449`（切换前），CLI `main` 捕获 `MigrationError` 返回 1。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed，`tests/integration/test_t0350_docker_migration_e2e.py` + `tests/unit/test_t0356_migrated_profile_compat.py` 18 passed。

coverage = 3 / 3

reviewed_scope: 2c2fce8c58485534

verdict: PASS

## Round 6 (2026-12-09T15:25:32+08:00)

### 前轮 finding 复核

- t0355_code_f0001：已消除，无回归。`src`/`tests` 相对 Round 5 零改动（`git diff --numstat` 仍为 `src` +24/-0、`tests` +66/-0），`docker_desktop_staging.py:307-308` 的字符串前置判定仍在。
- t0355_code_f0002：仍存在，遗留去向由 `t0360` 更正为 `t0361`（`progress.md` Round 2/3 表与 `t0361` note 一致，旧 `t0360` 目录已删除）。`verify_vault_and_artifacts` 仍为 165 行、近似 CC ≈ 59；minor，不阻断。

### 本轮新发现

- 0 条。

### 未进表的提示

- 本轮交付增量为遗留 `fix_ref` 更正（`t0360`→`t0361`）、草稿目录改名与正文登记、`progress.md` 记账文本、`review_limit` 5→6；`src`/`tests`/`task.md`/spec 正文均未变，scope 指纹由 `2c2fce8c58485534` 变为 `8301b576b3638ffd`。
- scope 变化原因：`docs/tasks/t0361_migration_index_validation_split/task.md` 契约区仍为占位模板，未通过 draft 文档校验，故该旁支 draft 未被 scope 白名单排除而计入指纹；补全其契约后同类草稿改动将不再影响指纹。
- 文件过大：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 643 行；`tests/unit/test_t0350_docker_desktop_migration.py` 1294 行（测试源码 ≥1200 important 阈值），拆分方向并入 `t0361`。
- 复杂度：`verify_vault_and_artifacts` 近似 CC ≈ 59，见 f0002 遗留。
- 轮次：本 task 已用满 6 轮预算（`review_limit` 由 5 调至 6），本轮为终审轮；后续若再改交付内容将无剩余审阅轮次。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。实现与用例未变，未知键仍以 `has unknown fields` 的 `MigrationIntegrityError` 失败，用例断言源归档 SHA-256 不变与桌面数据根未创建。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数全部以 `invalid field types` 失败，校验位于 `docker_desktop_migration.py:449`（切换前），CLI `main` 捕获 `MigrationError` 返回 1。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed，`tests/integration/test_t0350_docker_migration_e2e.py` + `tests/unit/test_t0356_migrated_profile_compat.py` 18 passed。

coverage = 3 / 3

reviewed_scope: 8301b576b3638ffd

verdict: PASS

## Round 7 (2026-12-09T15:29:18+08:00)

### 前轮 finding 复核

- t0355_code_f0001：已消除，无回归。`src`/`tests` 相对 Round 6 零改动（`git diff --numstat` 仍为 `src` +24/-0、`tests` +66/-0），`docker_desktop_staging.py:307-308` 的字符串前置判定仍在。
- t0355_code_f0002：仍存在，fix_ref 指向 `t0361`（minor，不阻断）。`verify_vault_and_artifacts` 仍为 165 行、近似 CC ≈ 59；`t0361` 已按主仓状态提交迁出本 worktree，本 worktree 内无法复核其草稿内容，登记口径以主仓为准。

### 本轮新发现

- 0 条。

### 未进表的提示

- 本轮交付增量为 `t0361` 草稿移出本 worktree、`progress.md` 记账与 `review_limit` 6→7；`src`/`tests`/`task.md`/spec 正文未变，scope 指纹由 `8301b576b3638ffd` 变为 `c5b1904a3f6aeace`（移除 `docs/tasks/t0361_*` 两文件对指纹的贡献）。
- `docs/tasks/t0361_migration_index_validation_split/` 在本 worktree 已不可见，`task.py list` 只显示 `t0355`；f0002 的承接任务存在性依赖主仓，若主仓未实际落地需在 finalization 前确认。
- 文件过大：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 643 行；`tests/unit/test_t0350_docker_desktop_migration.py` 1294 行（测试源码 ≥1200 important 阈值），拆分方向并入 `t0361`。
- 复杂度：`verify_vault_and_artifacts` 近似 CC ≈ 59，见 f0002 遗留。
- 轮次：`review_limit` 已调至 7，本轮为终审轮；后续若再改交付内容将无剩余审阅轮次。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。实现与用例未变，未知键仍以 `has unknown fields` 的 `MigrationIntegrityError` 失败，用例断言源归档 SHA-256 不变与桌面数据根未创建。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数全部以 `invalid field types` 失败，校验位于 `docker_desktop_migration.py:449`（切换前），CLI `main` 捕获 `MigrationError` 返回 1。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed，`tests/integration/test_t0350_docker_migration_e2e.py` + `tests/unit/test_t0356_migrated_profile_compat.py` 18 passed。

coverage = 3 / 3

reviewed_scope: c5b1904a3f6aeace

verdict: PASS

## Round 8 (2026-12-09T15:32:53+08:00)

### 前轮 finding 复核

- t0355_code_f0001：已消除，无回归。`src`/`tests` 相对 Round 7 零改动（`git diff --numstat` 仍为 `src` +24/-0、`tests` +66/-0），`docker_desktop_staging.py:307-308` 的字符串前置判定仍在。
- t0355_code_f0002：仍存在，fix_ref `t0361`（minor，不阻断）。`verify_vault_and_artifacts` 仍为 165 行、近似 CC ≈ 59。

### 本轮新发现

- 0 条。

### 未进表的提示

- 本轮唯一变化为 `progress.md` 收尾报告补齐结构（进度表正文属流程文件，已从 scope 指纹排除），交付内容与 Round 7 完全一致，`reviewed_scope` 维持 `c5b1904a3f6aeace`。
- 收尾报告声称 `scripts/run_gates.sh` 全绿，属实施侧 claim；reviewer 本轮独立复跑 `tests/unit/test_t0350_docker_desktop_migration.py`（49 passed）与 `tests/integration/test_t0350_docker_migration_e2e.py` + `tests/unit/test_t0356_migrated_profile_compat.py`（18 passed），未复跑全套 gate。
- 文件过大：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 643 行；`tests/unit/test_t0350_docker_desktop_migration.py` 1294 行（测试源码 ≥1200 important 阈值），拆分方向并入 `t0361`。
- 复杂度：`verify_vault_and_artifacts` 近似 CC ≈ 59，见 f0002 遗留。
- 轮次：`review_limit` 已扩至 8，本轮为第 8 轮（预算上限）；后续若再改交付内容需再扩预算。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。实现与用例未变，未知键仍以 `has unknown fields` 的 `MigrationIntegrityError` 失败，用例断言源归档 SHA-256 不变与桌面数据根未创建。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数全部以 `invalid field types` 失败，校验位于 `docker_desktop_migration.py:449`（切换前），CLI `main` 捕获 `MigrationError` 返回 1。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t0350_docker_desktop_migration.py` 49 passed，`tests/integration/test_t0350_docker_migration_e2e.py` + `tests/unit/test_t0356_migrated_profile_compat.py` 18 passed。

coverage = 3 / 3

reviewed_scope: c5b1904a3f6aeace

verdict: PASS
