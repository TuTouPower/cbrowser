# Task review t0355（reviewer_focus: 测试）

- task：`t0355_migration_index_schema_validation`
- spec：`docs/tasks/t0355_migration_index_schema_validation/task.md`
- diff_anchor：`7add9552b55f5b8762e2cf9f7be0bc2ff2338ae4`
- target：`git diff 7add9552b55f5b8762e2cf9f7be0bc2ff2338ae4`
- round：1
- reviewed_at：2026-12-09T14:55:24+08:00

reviewed_scope: e44778fed35faaca

## Findings

### t0355_test_f0001 - 校验失败用例未断言源归档与桌面数据根保持原状

- 严重度：minor
- 锚点：AC-0001「源与目标数据不被修改」、AC-0002「Artifact 不进入桌面数据根」的可观测副作用部分无断言
- 位置：`tests/unit/test_t0350_docker_desktop_migration.py:1222`（`test_migration_index_unknown_keys_are_rejected`）、`tests/unit/test_t0350_docker_desktop_migration.py:1246`（`test_migration_index_field_type_errors_are_rejected`）
- 问题：两个新用例只用 `pytest.raises(...)` 断言异常类与消息，未断言失败后 `desktop_data_root` 未生成/未变更，也未断言源归档 hash 不变。若将来校验被挪到 clone/switch 之后（或在校验前写入目标），这两个用例仍会全绿，AC 的「源与目标数据不被修改」将失去回归保护。同文件 `test_archive_enospc_during_extraction_maps_to_disk_headroom_error`（`:966-973`）已展示该断言范式，本 task 未沿用。
- 建议：在两条新用例中补 `assert not (tmp_path / "desktop").exists()` 与源归档 sha256 前后一致断言。

### t0355_test_f0002 - 新增校验分支缺少对应用例

- 严重度：minor
- 锚点：AC-0002「字段类型错误被拒绝」的实现面大于测试面（覆盖扩展）
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:227`（`isinstance(entry["file_count"], bool)`）、`:228`（`entry["file_count"] < 0`）、`:230-232`（`total_bytes` bool/负数、`content_sha256` 非字符串）、`:308`（`direction` 枚举）、`:312-314`（`sha256`/`created_at`/`filename` 非字符串）
- 问题：实现新增 9 个失败分支，测试仅覆盖 `file_count="12"`、`total_bytes=-1`、`size_bytes="12"`、`size_bytes=-1` 四个。`bool`（Python 中 `isinstance(True, int)` 为真，删除 bool 排除后迁移仍成功）、负 `file_count`、非法 `direction`（旧实现会把非 `upload` 静默当作 `downloads` 子目录）、非字符串 `sha256`/`created_at`/`filename`/`content_sha256` 均无用例；这些分支若被回退不会被任何测试发现。
- 建议：把参数表扩为 `(index, field, bad_value)` 覆盖 bool、负 `file_count`、非法 `direction`、非字符串字段；或对每类分支至少各留一条。

### t0355_test_f0003 - AC-0002 的 CLI 非零退出与稳定原因只有间接证据

- 严重度：minor
- 锚点：AC-0002「CLI 以非零退出并输出稳定原因」
- 位置：`tests/unit/test_t0350_docker_desktop_migration.py:1237-1262`；CLI 侧仅 `tests/integration/test_t0350_docker_migration_e2e.py:243-253` 覆盖另一失败路径的 `returncode == 1`
- 问题：新用例停在 `migrate_to_desktop` 库层，没有一条用例让 `scripts/migrate_docker_to_desktop.py migrate --source-archive` 吃畸形索引并断言退出码与 stderr 文本。当前「稳定原因」由 unit 层异常消息断言、非零退出由 `scripts/migrate_docker_to_desktop.py:233-235` 的 `MigrationError -> 1` 分支推断，两者拼接而非端到端验证；CLI 若吞掉该异常或改错退出码，现有用例不会红。
- 建议：补一条 CLI 级用例（可直接 `main([...])` 或 subprocess），断言 `returncode == 1`、stderr 含 `unknown fields` / `invalid field types`、且桌面数据根未被创建。

## 结论

- 改测方向复核：无。diff 对 `tests/unit/test_t0350_docker_desktop_migration.py` 只有新增（+50/-0），未修改、删除或反转任何既有断言，不存在「迁就实现」的改测。
- 本轮新发现：3 条（均 minor）。
- 未进表的提示：
    - 参数 `file_count="12"` 在改动前已由既有 `isinstance(..., int)` 校验拦下，对新增行为零区分度，仅作回归保留，可不改。
    - 测试可信度复核（红灯证据）：把新校验从实现副本中移除后重跑，6 个新参数中 5 个失败（2 个未知键、`total_bytes=-1`、`size_bytes="12"`、`size_bytes=-1` 均 `DID NOT RAISE`），说明新用例确实触达生产逻辑而非假绿；`file_count="12"` 唯一通过属既有行为。
    - 全量复跑 `tests/unit/test_t0350_docker_desktop_migration.py`：39 passed（`uv` 环境缺 `docker` 模块时 conftest 直接报错，需用 gate venv 运行，属环境问题不属交付缺陷）。
- 总体判断：测试真实触达生产实现，打勾 AC 均有可信支撑；仅存覆盖扩展类 minor，无阻断项。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_migration_index_unknown_keys_are_rejected` 对两个索引分别注入未知键，经真实归档走 `migrate_to_desktop`，断言 `MigrationIntegrityError` 且消息含 `unknown fields`；移除实现后重跑该参数对均 DID NOT RAISE，证明非假绿；非修改性由 `docker_desktop_migration.py:449` 的校验先于 clone/switch 保证（f0001 建议补断言）。
- AC-0002：TICK-VALID，re_verified。`test_migration_index_field_type_errors_are_rejected` 覆盖字符串/负数类型错误并断言 `invalid field types`；移除实现后 `total_bytes=-1`、`size_bytes="12"`、`size_bytes=-1` 均 DID NOT RAISE；CLI 非零退出由 `scripts/migrate_docker_to_desktop.py:233-235` 的 `MigrationError -> 1` 及 `test_t0350_docker_migration_e2e.py` 的 CLI 退出码用例间接支撑（f0003 建议补 CLI 级用例）。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0350_docker_desktop_migration.py` 全量 39 passed，合法归档迁移与既有断言未改动。

coverage = 3 / 3

verdict: PASS

## Round 2 (2026-12-09T15:05:00+08:00)

reviewed_scope: e028876970694a8b

### Findings

本轮无新 finding。

### 结论

- 前轮 finding 复核：
    - f0001 已消除：`test_migration_index_unknown_keys_are_rejected`（`:1236-1237`）与 `test_migration_index_field_type_errors_are_rejected`（`:1274-1275`）新增 `assert not (tmp_path / "desktop").exists()` 与源归档 sha256 前后一致断言。
    - f0002 已消除：参数表扩到 11 条，覆盖 `file_count=True`、`file_count=-1`、`content_sha256=123`、`direction=["upload"]`、`sha256/created_at/filename=123`（`:1240-1253`）；`direction` 参数在移除新增 `isinstance(str)` 判定后报 `missing artifact file` 而非 `invalid field types`，证明该用例确实绑定新分支。
    - f0003 仍未修：无 CLI 级畸形索引用例，按实施侧处置并入 t0360。
- 改测方向复核：无。仅新增参数与断言，未改动既有用例预期。
- 本轮新发现：0 条。
- 未进表的提示：全量复跑 `tests/unit/test_t0350_docker_desktop_migration.py` 46 passed；`uv` 直跑因 conftest 缺 `docker` 模块报 setup error，须用 gate venv，属环境问题。
- 总体判断：前轮两条 minor 已按建议修好，测试可信；仅剩 CLI 级用例遗留。
- 系统性 follow-up：t0360（`t0355_code_f0002` 重构）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。未知键参数对真实归档断言 `MigrationIntegrityError` 含 `unknown fields`，并新增桌面数据根未创建与源归档 sha256 不变断言。
- AC-0002：TICK-VALID，re_verified。类型错误参数扩到 11 条（字符串、负数、bool、非法 direction、非字符串字段）全部断言 `invalid field types` 且目标根未创建；CLI 非零退出由 `scripts/migrate_docker_to_desktop.py:233-235` 的 `MigrationError -> 1` 与既有 e2e 退出码用例间接支撑。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0350_docker_desktop_migration.py` 全量 46 passed，合法归档回归未改动。

coverage = 3 / 3

verdict: PASS

## Round 3 (2026-12-09T15:08:59+08:00)

reviewed_scope: e028876970694a8b

### Findings

#### t0355_test_f0004 - `direction` 字符串非法值与 `total_bytes`/`size_bytes` 的 bool 分支仍无用例

- 严重度：minor
- 锚点：AC-0002「字段类型错误被拒绝」的实现面仍大于测试面（覆盖扩展）
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:309`（`item["direction"] not in {"upload", "download"}`）、`:230`（`isinstance(entry["total_bytes"], bool)`）、`:311`（`isinstance(item["size_bytes"], bool)`）；测试缺口在 `tests/unit/test_t0350_docker_desktop_migration.py:1250`
- 问题：`direction` 用例取 `["upload"]`，只触发 `:308` 的 `isinstance(str)` 判定，`upload`/`download` 之外的字符串（如 `sideways`）不会走到 `:309` 的成员判定；`total_bytes=True`、`size_bytes=True` 无用例。删除 `:309` 的成员判定或 `:230`/`:311` 的 bool 排除后，现有用例均不变红——前者会让 `sideways` 静默落到 `downloads` 子目录，后者让 bool 冒充整数通过。
- 建议：参数表各补一条 `("artifacts/artifacts_index.json", "items", "direction", "sideways")`、`("vault/sealed_index.json", "assets", "total_bytes", True)`、`("artifacts/artifacts_index.json", "items", "size_bytes", True)`。

### 结论

- 前轮 finding 复核：
    - f0001 已消除：两条新用例均含 `assert not (tmp_path / "desktop").exists()` 与源归档 sha256 不变断言（`tests/unit/test_t0350_docker_desktop_migration.py:1236-1237`、`:1274-1275`），断言内容与 AC-0001/AC-0002 的副作用要求一致，未被弱化为存在性断言。
    - f0002 已消除（主要缺口）：参数表 11 条覆盖 bool 与负数、非法 `direction` 容器值与非字符串字段（`:1240-1253`）；本轮红灯复验：仅移除 `direction` 字符串判定后该参数由 `invalid field types` 变为 `missing artifact file` 并失败，说明新分支被执行；其余参数依赖既有分支，回退后同样变红。残留两条分支缺口另记 f0004。
    - f0003 仍存在（minor）：仍无 CLI 级畸形索引用例（`scripts/migrate_docker_to_desktop.py migrate --source-archive` 的退出码与 stderr 文本）。`progress.md` Round 2 表把该 finding 并入 t0360，但 `docs/tasks/t0360_migration_index_validation_split/task.md` 仍是占位模板、`progress.md` note 只写「t0355 code review f0002」，未登记该 CLI 用例，遗留去向实际未落实。
- 改测方向复核：无。本轮 diff 中测试文件仍为纯新增（`+63/-0`）；既有断言未修改，新增断言比前轮更严。
- 本轮新发现：1 条（minor，f0004）。
- 未进表的提示：
    - `file_count="12"` 仍无区分度（改动前即被既有 `isinstance(..., int)` 拦下），保留作回归即可。
    - 全量复跑 `tests/unit/test_t0350_docker_desktop_migration.py`：46 passed（gate venv；`uv` 直跑因 conftest 缺 `docker` 模块报 setup error，属环境问题）。
    - 当前 worktree 无 reviewer 不可见的未跟踪交付文件（`git status --short` 仅列出已审的报告、t0360 草稿与已纳入 diff 的交付文件）。
- 总体判断：前轮 minor 已修，打勾 AC 均有可信测试支撑；仅余覆盖扩展类 minor，无阻断项。
- 系统性 follow-up：t0360 需在 spec 中补登 test f0003（CLI 畸形索引退出码用例）；f0004 可在同一 task 顺带补参数，无需新开任务。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_migration_index_unknown_keys_are_rejected` 对两个索引注入未知键，经真实归档断言 `MigrationIntegrityError` 含 `unknown fields`，并断言桌面数据根未创建与源归档 sha256 不变；移除实现后该参数对 DID NOT RAISE。
- AC-0002：TICK-VALID，re_verified。11 条类型错误参数全部断言 `invalid field types` 且目标根未创建、源归档不变；`direction` 参数在移除新增判定后失败；CLI 非零退出由 `scripts/migrate_docker_to_desktop.py:233-235` 的 `MigrationError -> 1` 与 `tests/integration/test_t0350_docker_migration_e2e.py:252` 的 `returncode == 1` 支撑（CLI+畸形索引组合仍缺，见 f0003）。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0350_docker_desktop_migration.py` 全量 46 passed，既有合法归档用例未修改。

coverage = 3 / 3

verdict: PASS

## Round 4 (2026-12-09T15:17:05+08:00)

reviewed_scope: b63a5ae960e7cf8e

### Findings

本轮无新 finding。

### 结论

- 前轮 finding 复核：
    - f0001 已消除（复核）：两条新用例仍保留 `assert not (tmp_path / "desktop").exists()` 与源归档 sha256 不变断言（`tests/unit/test_t0350_docker_desktop_migration.py:1236-1237`、`:1274-1275`），未在后续轮次被弱化或删除。
    - f0002 已消除（复核）：类型错误参数表由 11 条扩到 14 条（`:1241-1254`），bool、负数、非字符串字段与非法 `direction` 均有覆盖；断言仍为精确消息 `invalid field types`。
    - f0003 已按批准遗留处置：`docs/tasks/t0360_migration_index_validation_split/task.md:11` 已登记「CLI 吃畸形索引，断言退出码 1 / stderr 含 `unknown fields` / `invalid field types` / 桌面数据根未创建」，遗留去向落实；本 task 内仍无 CLI 级用例，属已批准遗留，不重复出 finding。
    - f0004 已消除：新增 `("vault/sealed_index.json", "assets", "total_bytes", True)`、`("artifacts/artifacts_index.json", "items", "size_bytes", True)`、`("artifacts/artifacts_index.json", "items", "direction", "sideways")`（`:1247`、`:1251`、`:1253`）。红灯复验：在实现副本中移除两处 bool 排除与 `direction` 成员判定后，这三条参数分别因 `DID NOT RAISE` / 实际消息变为 `missing artifact file` 而失败，证明用例确实绑定对应分支。
- 改测方向复核：无。测试文件相对 diff_anchor 仍为纯新增（`+66/-0`），既有用例的断言未被修改、删除或放宽。
- 本轮新发现：0 条。
- 未进表的提示：
    - Round 3 报告绑定的 `e028876970694a8b` 在终审前已被实施侧内容推进（f0004 修复与 t0360 登记），本轮按当前 `b63a5ae960e7cf8e` 重新绑定并全量复核，前轮结论不受影响。
    - 全量复跑 `tests/unit/test_t0350_docker_desktop_migration.py`：49 passed（gate venv）。
    - 校验仍在 `verify_vault_and_artifacts` 阶段先于 staging clone 与原子切换执行，因此 `not desktop.exists()` 断言与 AC 的「目标数据不被修改」一致。
- 总体判断：全部 finding 已消除或按批准遗留，测试真实触达生产实现，无阻断项。
- 系统性 follow-up：t0360 已同时登记 test f0003（CLI 用例）与 code f0002（校验拆分）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。未知键两个参数经真实归档断言 `MigrationIntegrityError` 含 `unknown fields`，并断言桌面数据根未创建、源归档 sha256 不变；移除实现后该参数对 DID NOT RAISE。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数覆盖字符串、负数、bool、非法 `direction`（容器值与字符串值）及非字符串字段，全部断言 `invalid field types` 且目标根未创建、源归档不变；CLI 非零退出由 `scripts/migrate_docker_to_desktop.py:233-235` 的 `MigrationError -> 1` 与 `tests/integration/test_t0350_docker_migration_e2e.py:252` 的 `returncode == 1` 支撑，CLI+畸形索引组合按 f0003 遗留至 t0360。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0350_docker_desktop_migration.py` 全量 49 passed，既有合法归档用例未修改。

coverage = 3 / 3

verdict: PASS

## Round 5 (2026-12-09T15:21:30+08:00)

reviewed_scope: 2c2fce8c58485534

### Findings

本轮无新 finding。

### 结论

- 前轮 finding 复核：
    - f0001 已消除（延续）：`tests/unit/test_t0350_docker_desktop_migration.py:1236-1237`、`:1274-1275` 的桌面数据根未创建与源归档 sha256 不变断言仍在，无弱化。
    - f0002 已消除（延续）：14 条类型错误参数（`:1241-1254`）与未知键参数（`:1215-1237`）原样保留，测试文件相对 anchor 仍为 `+66/-0`，本轮 delta 未触碰测试内容。
    - f0003 已按批准遗留：`docs/tasks/t0360_migration_index_validation_split/task.md:11` 仍登记 CLI 畸形索引用例，遗留去向未变。
    - f0004 已消除（延续）：`total_bytes=True`、`size_bytes=True`、`direction="sideways"` 参数（`:1247`、`:1251`、`:1253`）仍在。
- 本轮 diff 实质增量：仅 `docs/specs/standalone_desktop_app.md` front matter 登记 `t0355`、无主侧 progress 收尾文本与 t0360 草稿入库；`src/backend/cbrowser/next_core/docker_desktop_staging.py`（+24）与 `tests/unit/test_t0350_docker_desktop_migration.py`（+66）内容自 Round 4 未变，无新增测试缺口或危险模式。
- 改测方向复核：无。无既有断言被修改、删除或放宽。
- 本轮新发现：0 条。
- 未进表的提示：
    - 全量复跑 `tests/unit/test_t0350_docker_desktop_migration.py`：49 passed（gate venv）。
    - `git status --short` 中交付文件均已进暂存区（`git add -N` 已执行），reviewer 视角无隐藏未跟踪交付内容。
- 总体判断：交付增量仅为 spec 任务登记与收尾文本，测试与实现无变化，前轮结论成立，无阻断项。
- 系统性 follow-up：t0360（已含 code f0002 拆分与 test f0003 CLI 用例）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。未知键两参数经真实归档断言 `MigrationIntegrityError` 含 `unknown fields`，并断言桌面数据根未创建、源归档 sha256 不变；本轮测试内容与 Round 4 一致。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数覆盖字符串、负数、bool、非法 `direction` 与非字符串字段，全部断言 `invalid field types` 且目标根未创建、源归档不变；CLI 非零退出由 `scripts/migrate_docker_to_desktop.py:233-235` 与 `tests/integration/test_t0350_docker_migration_e2e.py:252` 支撑，CLI+畸形索引组合按 f0003 遗留至 t0360。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0350_docker_desktop_migration.py` 全量 49 passed，既有合法归档用例未修改。

coverage = 3 / 3

verdict: PASS

## Round 6 (2026-12-09T15:24:41+08:00)

reviewed_scope: 8301b576b3638ffd

### Findings

本轮无新 finding。

### 结论

- 前轮 finding 复核：
    - f0001、f0002、f0004 均已消除且本轮未回退：测试文件相对 anchor 仍为 `+66/-0`，断言（`:1236-1237`、`:1274-1275`）与 14 条类型错误参数（`:1241-1254`）内容自 Round 5 未变。
    - f0003 仍按批准遗留：follow-up 由 t0360 更名为 t0361，`docs/tasks/t0361_migration_index_validation_split/task.md:11` 正文保留 CLI 畸形索引用例登记，处置表 fix_ref 同步为 t0361，遗留去向仍有效。
- 本轮 diff 实质增量：`docs/tasks/t0360_*` 目录整体更名为 `docs/tasks/t0361_*`、处置表 fix_ref 改写、t0361 note 补记 test f0003；`src/backend/cbrowser/next_core/docker_desktop_staging.py`（+24）与 `tests/unit/test_t0350_docker_desktop_migration.py`（+66）未变，无测试内容改动或新增缺口。
- 改测方向复核：无。无既有断言被修改、删除或放宽。
- 本轮新发现：0 条。
- 未进表的提示：
    - 全量复跑 `tests/unit/test_t0350_docker_desktop_migration.py`：49 passed（gate venv）。
    - 本轮为 `review_limit=5` 之后的追加轮次，由用户显式指派；交付内容不变，结论与 Round 5 一致。
    - t0361 仍为 draft 且 `task.md` 除补充行外为占位模板，属 follow-up 正常起点，不影响本 task 收验。
- 总体判断：增量仅为 follow-up 改名与登记文本，测试与实现无变化，无阻断项。
- 系统性 follow-up：t0361（已含 code f0002 拆分与 test f0003 CLI 用例）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。未知键两参数经真实归档断言 `MigrationIntegrityError` 含 `unknown fields`，并断言桌面数据根未创建、源归档 sha256 不变；测试内容与 Round 5 相同。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数覆盖字符串、负数、bool、非法 `direction` 与非字符串字段，全部断言 `invalid field types` 且目标根未创建、源归档不变；CLI 非零退出由 `scripts/migrate_docker_to_desktop.py:233-235` 与 `tests/integration/test_t0350_docker_desktop_migration_e2e.py:252` 支撑，CLI+畸形索引组合按 f0003 遗留至 t0361。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0350_docker_desktop_migration.py` 全量 49 passed，既有合法归档用例未修改。

coverage = 3 / 3

verdict: PASS

## Round 7 (2026-12-09T15:29:17+08:00)

reviewed_scope: c5b1904a3f6aeace

### Findings

本轮无新 finding。

### 结论

- 前轮 finding 复核：
    - f0001、f0002、f0004 均已消除且本轮未回退：`tests/unit/test_t0350_docker_desktop_migration.py` 相对 anchor 仍为 `+66/-0`，断言（`:1236-1237`、`:1274-1275`）与 14 条类型错误参数（`:1241-1254`）内容自 Round 6 未变。
    - f0003 仍按批准遗留：`t0361` 草稿已移入主仓状态提交（本 worktree 不再出现 `docs/tasks/t0361_*`），主仓 `docs/tasks/t0361_migration_index_validation_split/task.md` 保留「t0355 遗留」CLI 畸形索引用例登记；处置表 fix_ref=t0361 仍指向存在的 draft task。
- 本轮 diff 实质增量：仅 `docs/tasks/t0361_*` 移出本 worktree 导致文件集合变化与 `progress.md` 文本微调；`src/backend/cbrowser/next_core/docker_desktop_staging.py`（+24）与 `tests/unit/test_t0350_docker_desktop_migration.py`（+66）未变，无测试内容改动或新增缺口。
- 改测方向复核：无。无既有断言被修改、删除或放宽。
- 本轮新发现：0 条。
- 未进表的提示：
    - 全量复跑 `tests/unit/test_t0350_docker_desktop_migration.py`：49 passed（gate venv）。
    - `git status --short` 中本 task 交付文件均已进暂存区，reviewer 视角无隐藏未跟踪交付内容。
    - 更正 Round 6 AC-0002 行路径笔误：e2e 用例正确路径为 `tests/integration/test_t0350_docker_migration_e2e.py:252`（本轮 AC 行已用正确路径）。
- 总体判断：增量仅为 follow-up 草稿移出与流程文本，测试与实现无变化，无阻断项。
- 系统性 follow-up：t0361（主仓 draft，已含 code f0002 拆分与 test f0003 CLI 用例）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。未知键两参数经真实归档断言 `MigrationIntegrityError` 含 `unknown fields`，并断言桌面数据根未创建、源归档 sha256 不变；测试内容与 Round 6 相同。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数覆盖字符串、负数、bool、非法 `direction` 与非字符串字段，全部断言 `invalid field types` 且目标根未创建、源归档不变；CLI 非零退出由 `scripts/migrate_docker_to_desktop.py:233-235` 与 `tests/integration/test_t0350_docker_migration_e2e.py:252` 支撑，CLI+畸形索引组合按 f0003 遗留至 t0361。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0350_docker_desktop_migration.py` 全量 49 passed，既有合法归档用例未修改。

coverage = 3 / 3

verdict: PASS

## Round 8 (2026-12-09T15:32:42+08:00)

reviewed_scope: c5b1904a3f6aeace

### Findings

本轮无新 finding。

### 结论

- 前轮 finding 复核：
    - f0001、f0002、f0004 均已消除且本轮未回退：`tests/unit/test_t0350_docker_desktop_migration.py` 相对 anchor 仍为 `+66/-0`，断言（`:1236-1237`、`:1274-1275`）与 14 条类型错误参数（`:1241-1254`）内容自 Round 7 未变。
    - f0003 仍按批准遗留：主仓 `docs/tasks/t0361_migration_index_validation_split/task.md` 保留「t0355 遗留」CLI 畸形索引用例登记，处置表 fix_ref=t0361 未变。
- 本轮 diff 实质增量：仅 `progress.md` 收尾报告结构补齐（验收与验证、结果摘要、长期文档闭环）；该文件正文属 review 指纹排除项，`src/backend/cbrowser/next_core/docker_desktop_staging.py`（+24）与 `tests/unit/test_t0350_docker_desktop_migration.py`（+66）未变，无测试内容改动或新增缺口。
- 改测方向复核：无。无既有断言被修改、删除或放宽。
- 本轮新发现：0 条。
- 未进表的提示：
    - 全量复跑 `tests/unit/test_t0350_docker_desktop_migration.py`：49 passed（gate venv）。
    - progress 收尾报告中的全量门禁数字是实施侧 claim，本轮只独立复验了负责的测试轴（目标测试文件 + AC 证据），未重跑完整 `scripts/run_gates.sh`。
- 总体判断：增量仅为流程文档补齐，测试与实现无变化，无阻断项。
- 系统性 follow-up：t0361（主仓 draft，已含 code f0002 拆分与 test f0003 CLI 用例）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。未知键两参数经真实归档断言 `MigrationIntegrityError` 含 `unknown fields`，并断言桌面数据根未创建、源归档 sha256 不变；测试内容与 Round 7 相同。
- AC-0002：TICK-VALID，re_verified。14 条类型错误参数覆盖字符串、负数、bool、非法 `direction` 与非字符串字段，全部断言 `invalid field types` 且目标根未创建、源归档不变；CLI 非零退出由 `scripts/migrate_docker_to_desktop.py:233-235` 与 `tests/integration/test_t0350_docker_migration_e2e.py:252` 支撑，CLI+畸形索引组合按 f0003 遗留至 t0361。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0350_docker_desktop_migration.py` 全量 49 passed，既有合法归档用例未修改。

coverage = 3 / 3

verdict: PASS
