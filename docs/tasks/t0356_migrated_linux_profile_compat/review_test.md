# Task review t0356（reviewer_focus: 测试）

- task：`t0356_migrated_linux_profile_compat`
- spec：`docs/tasks/t0356_migrated_linux_profile_compat/task.md`
- diff_anchor：`6a68ae5c4a8de726a7de934af82c4130136d7f62`
- target：`git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62`
- round：1
- reviewed_at：2026-12-09T02:20:53+08:00

reviewed_scope: c6b543bb8d2b8d0a

## Findings

### t0356_test_f0001 - 新增测试与 AC-0003 证据未纳入被审 diff

- 严重度：minor
- 锚点：交付完整性（非行为 AC）：只按 `git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62` 审查时，本 task 表现为零测试改动、零证据
- 位置：`tests/unit/test_t0356_migrated_profile_compat.py`、`docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt`（`git status --short` 均为 `??`，不是 `git add -N` 的 intent-to-add）
- 问题：本 task 的全部 5 个测试和 AC-0003 的真机证据都是未跟踪文件，未出现在被审 diff 中。worktree 可直接读取，我已按完整交付内容复核（5 passed），因此不构成无法审查；但派审流程要求新交付文件先 `git add -N`。若后续实现 commit 漏加这两个文件，AC-0001/0002 的测试与 AC-0003 的证据会从交付中消失。
- 建议：派审/提交前对 `tests/unit/test_t0356_migrated_profile_compat.py` 与 `docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt` 执行 `git add -N`，让它们进入 `git diff` 与最终实现 commit。

### t0356_test_f0002 - `Default/IndexedDB` 未参与保留哈希校验

- 严重度：minor
- 锚点：AC-0001（列举的保留项 `Default/IndexedDB`）
- 位置：`tests/unit/test_t0356_migrated_profile_compat.py:52-67`（seed 见 `tests/unit/test_t0356_migrated_profile_compat.py:41-42`）
- 问题：`_seed_profile` 在 `Default/IndexedDB` 下只创建目录、不写文件，`retained` 字典又用 `if (profile_dir / rel).is_file()` 过滤，导致 AC-0001 明列的 `Default/IndexedDB` 从未被任何哈希断言覆盖。若 `sanitize_migrated_profile_tree` 将来误删 IndexedDB（站点存储丢失），`test_sanitize_removes_only_sync_data_and_marks_profile` 与迁移测试仍会全绿。我独立构造 `Default/IndexedDB/origin.indexeddb.leveldb/000001.log` 验证当前实现确实保留该文件；测试没有锁住该行为。
- 建议：在 `Default/IndexedDB` 下写入实际文件并纳入 `retained` 哈希，或对 profile 目录做树级哈希对比。

### t0356_test_f0003 - AC-0002「完全不受影响 / 不再改动」只验证了 `Default/Sync Data`

- 严重度：minor
- 锚点：AC-0002
- 位置：`tests/unit/test_t0356_migrated_profile_compat.py:124-129`
- 问题：`unlisted_profile` 只断言 `Default/Sync Data` 仍在，未断言未登记 profile 没有被新增 `.cbrowser_migration_profile.json`；`marked_profile` 只断言 Sync Data 仍在，未断言已标记 profile 的 marker 未被重写。当前 repair 实现正确（只遍历 provenance，marker 命中即跳过），但测试不足以证明「完全不受影响」和「不再改动」——例如 repair 若给未登记 profile 写一个空 marker，这些断言仍会通过。
- 建议：对未登记 profile 断言 marker 不存在并对整棵 profile 树做哈希；对已标记 profile 断言 marker 内容或字节不变。

### t0356_test_f0004 - 迁移分支遗漏：目标已有孤儿 profile 目录或源 profile 从未启动时，未清洗且无标记

- 严重度：important
- 锚点：AC-0001（「每个新迁移 profile 的 `Default/Sync Data` 不存在，profile 目录内有清洗标记」）
- 位置：`src/backend/cbrowser/next_core/docker_desktop_migration.py:287-293`、`tests/unit/test_t0356_migrated_profile_compat.py:150-168`
- 问题：`sanitize_migrated_profile_tree` 只在 `src_pdir.is_dir() and not dst_pdir.exists()` 分支调用，`else` 分支只 `mkdir`。两条可达路径未被测试覆盖，且都会违反 AC-0001：
    1. 目标桌面根已存在同名孤儿 profile 目录（state 无记录），源 profile 有数据。实测：源 `Default/Sync Data` + `Cookies`，目标 `storage/profiles/<id>` 已存在且含 `Default/Sync Data`；`migrate_to_desktop(source_dir=...)` 返回 `status=completed, migrated_profiles=1`，迁移后目标 `Default/Sync Data` 仍在、无 `.cbrowser_migration_profile.json`，且 `Cookies` 仍是目标孤儿目录的旧内容（源 profile 数据未被复制）。该 profile 首次在 macOS 启动仍会 SIGTRAP。
    2. 源 state 有 profile 记录但 `storage/profiles/<id>` 不存在（环境创建后从未启动）。实测：迁移后目标目录存在但无清洗标记；无 Sync Data 时不影响启动，但 AC-0001 的「每个新迁移 profile ... 写标记」在迁移完成时点不成立（首次应用启动的 repair 才会补）。
        测试的 `_seed_profile` 总是创建源目录且目标根是干净的，两个分支都覆盖不到；5 个测试全绿掩盖了 AC-0001 的可达缺口。
- 建议：把清洗调用移到 if/else 之后，对每个新迁移 profile 无条件执行（目录不存在时创建并写空 `removed: []` 标记）；目标已有目录时明确是保留孤儿内容还是用源数据覆盖，并补两条对应迁移测试。

## 结论

- 前轮 finding 复核：不适用（Round 1）。
- 改测方向复核：无既有测试修改，diff 未出现迁就当前实现的测试预期改写。
- 本轮新发现：4 条（1 important、3 minor）。
- 未进表的提示：
    - AC-0001 的 Docker 卷/冷备归档源未端到端重跑；`sanitize_migrated_profile_tree` 位于三种源共享的 `_merge_state_and_profiles`，风险低，可选参数化补 archive 用例。
    - `repair_migrated_profiles` 的 provenance 是手写 JSON 夹具，未验证「真实迁移写出的 provenance → 应用启动 repair」整链；建议补 `migrate → 删除 marker → bootstrap` 的集成用例。
    - 迁移恢复点（`storage/snapshots/<id>/profiles`）内的 profile 树未清洗，`restore_from_point` 会将其换入活动目录；若在下次 bootstrap 前启动该 profile，仍可能 SIGTRAP。AC 未显式点名恢复点，测试策略也未覆盖；建议随 code reviewer 的恢复点 finding 一并补测。
    - `_rmtree_logged` 在 `docker_desktop_staging.py:93-102` 吞掉 `OSError`，而 `sanitize_migrated_profile_tree` 仍把路径记入 `removed` 并写 marker；删除失败会产生「标记已清洗但 Sync Data 仍在」的持久假阳性，后续 repair 永久跳过。属实现健壮性问题，已由 code reviewer 覆盖；测试侧需补故障注入用例。
    - AC-0003 证据文件的 `timestamp`（02:10:00+08:00）晚于文件 mtime（02:01:24），且未附原始 stderr 记录；`.scratch/verify` 的 marker（18:00:39Z）、History（`https://example.com/` 18:00:41Z，标题 `Example Domain`）与 `Local State`（02:04）可独立佐证真实运行。建议后续证据直接附命令与原始输出。
    - 审查期间 worktree 继续变化：`src/backend/cbrowser/next_core/migrated_profile_repair.py`、`cli.py`、`control_server.py`、`desktop_runtime.py` 与 `tests/unit/test_t0356_migrated_profile_compat.py` 在 02:20–02:22 被修改，`review-status` 当前报 `review_scope=stale`。本报告只对应 `c6b543bb8d2b8d0a` 快照；这些改动必须走下一轮完整复核，不能沿用本轮 verdict。
- 总体判断：主路径测试真实触达生产逻辑，但 f0004（important）复现了迁移完成仍保留 `Default/Sync Data` 且无标记的可达分支，测试全绿掩盖 AC-0001 缺口，故 FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。主路径 `test_sanitize_removes_only_sync_data_and_marks_profile` 与 `test_migration_sanitizes_copied_profile_but_keeps_user_data` 通过（三文件合计 52 passed），但 f0004 复现目标已有孤儿 profile 目录时迁移返回成功、`Default/Sync Data` 仍在且无 marker；测试未覆盖该分支，AC-0001 的「每个新迁移 profile」不成立。
- AC-0002：TICK-VALID，re_verified。`test_repair_only_touches_unmarked_provenance_profiles` 与 `test_repair_runs_during_desktop_bootstrap` 通过；`src/backend/cbrowser/next_core/cli.py:262` 的 `serve --desktop` 调用 `bootstrap_desktop`，后者在 `src/backend/cbrowser/next_core/desktop_runtime.py:370` 调用 repair。
- AC-0003：TICK-VALID，trust_prior。依赖 `docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt` 与 `.scratch/verify` 运行产物（marker、History、Local State）；本会话无法重放原始 Linux profile 的真实 macOS 启动。

coverage = 2 / 3
建议合并前人工抽查 trust_prior 项

verdict: FAIL

## Round 2 (2026-12-09T02:33:10+08:00)

- round：2
- reviewed_at：2026-12-09T02:33:10+08:00

reviewed_scope: 0a0297629c61f118

## Findings

### t0356_test_f0005 - 证据文件含开发者主目录绝对路径，完整 unit 门禁的 hygiene 用例失败

- 严重度：important
- 锚点：行为缺陷（无对应 AC）：交付状态下运行 `tests/unit` 会红，任务无法通过门禁
- 位置：`docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt:7-8`、`tests/unit/test_repo_hygiene.py:110`
- 问题：新增证据文件的 raw output 原样保留了两条 `<frozen site>` RuntimeWarning，展开值含宿主 gate venv 的开发者主目录绝对路径（每行 2 处，共 4 处命中 `tests/unit/test_repo_hygiene.py` 的 `POSIX_HOME_PATH`）。`tests/unit/test_repo_hygiene.py:92-96` 的 `tracked_files()` 使用 `git ls-files --cached --others --exclude-standard`，该文件已 `git add -N` 进入扫描范围。reviewer 实跑：完整 `PYTHONPATH=src/backend pytest tests/unit -q` → `1 failed, 749 passed, 34 subtests passed`；单独 `pytest tests/unit/test_repo_hygiene.py -q` → `1 failed, 5 passed`，失败清单全部指向该证据文件。实施侧只回了 task 相关回归（12 + 69 passed），未跑完整 unit suite，所以未发现。
- 建议：把 raw output 中两条环境警告的宿主绝对路径替换为 `$HOME` / `<gate-venv>` 等占位（或直接删掉这两条与 AC-0003 无关的警告），保留 `removed ...`、`page Example Domain|example.com`、`ALIVE_15S`；改后重跑该 hygiene 用例与完整 unit suite。

## 结论

- 前轮 finding 复核：
    - t0356_test_f0001（minor，新增测试与证据未入 diff）：已消除。`git status --short` 显示 `tests/unit/test_t0356_migrated_profile_compat.py` 与 `docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt` 均为 `A`，两者已出现在 `git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62` 中。
    - t0356_test_f0002（minor，IndexedDB 未参与保留哈希）：已消除。`tests/unit/test_t0356_migrated_profile_compat.py:53-56` 在 `Default/IndexedDB/origin.indexeddb.leveldb/` 写入 `000001.log`，`:76` 纳入 `retained`，`:92-93` 逐文件哈希断言；`:186-189` 在真实迁移结果上复验。
    - t0356_test_f0003（minor，AC-0002 只验 Sync Data 存在性）：已消除。`:138-139` 对已标记与未登记 profile 取整树哈希，`:147-149` 断言整树不变且未登记目录无 marker；`:110-150` 同时模拟 macOS 重新生成 Sync Data，锁定「marker 存在即跳过」。
    - t0356_test_f0004（important，迁移分支遗漏清洗）：已消除。`src/backend/cbrowser/next_core/docker_desktop_migration.py:293` 的清洗调用已移到 if/else 之后，无条件覆盖两条分支；新增 `:278-292`（源 profile 从未启动、目标无目录，断言 `removed == []` 与 marker）与 `:295-316`（目标已有孤儿目录，断言 Sync Data 删除、孤儿 Cookies 保留、marker 写入）两条用例，均随 12 passed 实跑通过。
- 改测方向复核：无。测试文件是全新增加，未修改任何既有测试断言；无迁就实现的预期改写，也未删测试或弱化断言。
- 危险模式扫描：对完整 diff 逐项扫描恒真断言、删/反转 expect、注释断言、`.skip`/`.only`/`pytest.mark.skip`、`eslint-disable`/`@ts-ignore`/`# type: ignore`、mock 误用、阈值放宽、条件跳过断言、`.value =` 替代真实交互——未命中。chmod 500 的两条故障注入用例在权限不足时报错方向正确（非 root 下 pytest.raises 或 failed 列表命中；若环境以 root 运行会直接失败而非假绿），不构成阈值掩盖。`tests/unit/test_t0356_migrated_profile_compat.py` 全部走真实文件系统、真实 `migrate_to_desktop`、真实 `bootstrap_desktop` 与真实 `SingleCoreControlHub` 路由，无自有模块 mock。
- 本轮新发现：1 条（1 important）。
- 未进表的提示：
    - `Default/Sync Data` 清洗挂在三种迁移源共享的 `_merge_state_and_profiles`，但端到端只跑了目录源；archive / COW 卷可参数化补一条（同 Round 1 提示，未恶化）。
    - `migration_provenance.json` 仍是手写夹具；建议补 `migrate_to_desktop → 删除 marker → bootstrap_desktop` 整链，验证真实 provenance 形状被 repair 读取。
    - `_seed_profile` 的 `if (profile_dir / rel).is_file()` 过滤器在未来 seed 变更时会静默缩小保留哈希集合；本轮 10 条路径全部存在，无当前漏测，建议改为缺文件即失败。
    - provenance 中非法 / 越界 profile id 无测试；实现 `validate_profile_id` 已拦截，可作为安全边界的补充用例。
- 总体判断：前轮 1 important + 3 minor 均经 diff 与实跑核实真修，新用例真实触达生产路径；但新增证据文件使仓库 hygiene 守卫失败（完整 unit gate 1 failed），存在未解决 important，故 FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/unit/test_t0356_migrated_profile_compat.py:84-97` 验证只移除 `Default/Sync Data`、marker 记录 `removed` 与 `sanitized_at`、10 条保留路径哈希不变；`:171-189` 在真实 `migrate_to_desktop` 上复验哈希；`:278-292`、`:295-316` 覆盖此前遗漏的两条迁移分支；本轮实测该文件 12 passed。
- AC-0002：TICK-VALID，re_verified。`:110-150` 断言仅 provenance 内未标记 profile 被修复、已标记（含 macOS 重新生成的 Sync Data）与未登记 profile 整树哈希不变、未登记无 marker、二次调用无新增修复；`:153-168` 经真实 `bootstrap_desktop` 触发；`:243-275` 与 `:319-373` 覆盖恢复点与恢复路由后的补清洗；本轮实测均通过。
- AC-0003：TICK-VALID，trust_prior。依赖 `docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt` 的原始输出（removed/marker、`Example Domain|example.com`、`ALIVE_15S`）与 `.scratch/verify` 运行产物（marker `sanitized_at` 18:22:44Z、History 记录 example.com、Local State 02:23）；只读会话无法重放 macOS Chromium 15 秒启动。该证据文件当前触发 f0005，脱敏不影响启动结论。

coverage = 2 / 3
建议合并前人工抽查 trust_prior 项

verdict: FAIL

## Round 3 (2026-12-09T03:04:57+08:00)

- round：3
- reviewed_at：2026-12-09T03:04:57+08:00

reviewed_scope: 7edc8218d4b85ea5

## Findings

本轮无新 finding。

## 结论

- 前轮 finding 复核：
    - t0356_test_f0001（minor，新增测试与证据未入 diff）：仍保持已修。`git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62 --name-status` 中 `tests/unit/test_t0356_migrated_profile_compat.py` 与 `docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt` 均为 `A`；`git status --short` 无其他未跟踪交付文件（`review_code.md` / `review_test.md` 属 reviewer 流程文件，不入 scope 指纹）。
    - t0356_test_f0002（minor，IndexedDB 未参与保留哈希）：仍保持已修。`tests/unit/test_t0356_migrated_profile_compat.py:53-56` 在 `Default/IndexedDB/origin.indexeddb.leveldb/` 写入 `000001.log`，`:76` 纳入 `retained`，`:92-93`、`:188-189` 逐文件哈希断言。
    - t0356_test_f0003（minor，AC-0002 未验证整树不变）：仍保持已修。`:138-149` 对已标记与未登记 profile 取整树哈希并断言未登记目录无 marker、已标记目录内容不变；`:150` 二次调用无新增修复。
    - t0356_test_f0004（important，迁移分支遗漏清洗）：仍保持已修。`src/backend/cbrowser/next_core/docker_desktop_migration.py:293-297` 的清洗位于 if/else 之后，失败包装为 `MigrationIntegrityError`（属 `MigrationError`，CLI 可捕获）；`:278-292`（源 profile 从未启动）与 `:295-316`（目标已有孤儿目录）两条用例存在且本轮实跑通过。
    - t0356_test_f0005（important，证据文件泄漏宿主路径致 hygiene 失败）：已消除。`docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt:1-12` 已无宿主主目录（`find_developer_path_leaks` 返回空），`tests/unit/test_repo_hygiene.py` 6 passed；全量 `PYTHONPATH=src/backend pytest tests/unit -q` 实测 `751 passed, 34 subtests passed`。证据文件 mtime 与 `timestamp` 同为 02:53:49，raw output 与 `.scratch/verify_t0356.out` 的 `removed`/`pid`/`page`/`ALIVE_15S` 行逐字一致，仅删除了与 AC-0003 无关的两条 `<frozen site>` 警告。
- 改测方向复核：无。测试文件为新建，本轮仅追加 `test_inaccessible_parent_is_not_treated_as_absent`（`:376-387`），既有 12 条用例的行号与断言未变，未删测试、未改写预期。
- 本轮新发现：0 条。
- 未进表的提示：
    - 新回归测试在 `sanitize_migrated_profile_tree` 层锁定「父目录不可遍历不得写假标记」。我用临时目录与旧 `Path.exists()` 语义做变异探针：旧语义下该函数返回 `[]`、写入 `removed: []` 的 marker 且不抛错，新用例会因此失败；当前实现抛 `ProfileSanitizeError`、无 marker、`Sync Data` 保留。该用例是真实回归锁，非恒真断言。
    - repair 层未进断言：当前 `repair_migrated_profiles` 对同一权限状态返回 `repaired=()`、`failed=(('prf_perm', ...),)`，恢复权限后第二次调用正常修复。现有用例只覆盖 sanitize 入口，可在后续故障注入用例中把 `repaired`/`failed` 与重试一并锁住（可选扩展）。
    - 三条权限故障注入用例（`:192-203`、`:206-227`、`:376-387`）依赖 POSIX 权限语义；若门禁以 root 运行会显式失败而非假绿，本机非 root 实跑通过。
    - 沿用前轮提示：Archive / COW 卷迁移源未端到端参数化；`migration_provenance.json` 仍为手写夹具；迁移级 `ProfileSanitizeError` → `MigrationIntegrityError` 包装无专门用例。均属可选覆盖扩展，不阻断。
- 总体判断：新权限回归测试与证据/卫生修复均经独立复验成立，前轮全部 finding 已消除，本轮无新 finding，测试轴无未解决 critical / important。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/unit/test_t0356_migrated_profile_compat.py:84-97` 断言仅移除 `Default/Sync Data`、marker 记录 `removed` 与 `sanitized_at`、10 条保留路径（含 `Default/IndexedDB`）哈希不变；`:171-189` 在真实 `migrate_to_desktop` 上复验哈希；`:278-292`、`:295-316` 覆盖源 profile 从未启动与目标已有孤儿目录两条迁移分支；本轮该文件 13 passed。
- AC-0002：TICK-VALID，re_verified。`:110-150` 断言仅 provenance 内未标记 profile 被修复、已标记与未登记 profile 整树哈希不变且未登记无 marker、二次调用无新增修复；`:153-168` 经真实 `bootstrap_desktop` 触发；`:243-275`、`:319-373` 覆盖恢复点与恢复路由后的补清洗；`:376-387` 锁定父目录不可遍历时不写假标记；13 passed，repair 权限失败与恢复后重试经手工探针复验。
- AC-0003：TICK-VALID，trust_prior。依赖 `evidence/verification.txt` 的 `removed ['Default/Sync Data'] marker True`、`page Example Domain|example.com`、`ALIVE_15S` 与 `.scratch/verify` 产物（marker `sanitized_at` 18:53:28Z、History 记录 example.com、目录 mtime 与证据 timestamp 一致）；worktree 冻结且只读评审，未重放 macOS Chromium 15 秒启动。

coverage = 2 / 3
建议合并前人工抽查 trust_prior 项

verdict: PASS
