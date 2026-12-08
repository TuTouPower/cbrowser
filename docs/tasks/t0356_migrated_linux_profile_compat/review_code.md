# Task review t0356（reviewer_focus: 代码）

- task：`t0356_migrated_linux_profile_compat`
- spec：`docs/tasks/t0356_migrated_linux_profile_compat/task.md`
- diff_anchor：`6a68ae5c4a8de726a7de934af82c4130136d7f62`
- target：`git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62`
- round：1
- reviewed_at：2026-12-09T02:15:12+08:00

reviewed_scope: c6b543bb8d2b8d0a

## Findings

### t0356_code_f0001 - 删除失败仍写「已清理」标记，后续启动修复永久跳过

- 严重度：important
- 锚点：AC-0001 / 行为缺陷：`Default/Sync Data` 删除失败时标记仍声称已移除，该 profile 再也不会被启动修复重试，macOS Chromium 继续 SIGTRAP。
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:371-374`（配合 `:93-102`）
- 问题：`_rmtree_logged` 吞掉 `OSError` 只记 warning，`sanitize_migrated_profile_tree` 无论删除是否成功都 `removed.append(rel)` 并原子写标记。reviewer 复现：把 `Default/Sync Data/LevelDB` chmod 500 后调用，返回 `['Default/Sync Data']`，标记写入 `removed: ["Default/Sync Data"]`，目录内容仍在；随后 `repair_migrated_profiles` 因标记存在返回 `[]`，永不重试。触发条件为权限错误、只读卷或磁盘异常，属于迁移/修复路径的真实失败面。
- 建议：删除失败必须抛出（不要复用 best-effort 的 `_rmtree_logged`），只在删除成功后记录 `removed` 并写标记；让「无内容可删」与「删除失败」在状态上可区分。

### t0356_code_f0002 - 启动修复无逐 profile 错误隔离，单个失败阻断其余 profile

- 严重度：important
- 锚点：行为缺陷：一个 profile 写标记失败会中断整轮启动修复，其余未标记迁移 profile 保持不兼容状态并被 `bootstrap_desktop` 静默跳过（AC-0002 正常路径成立，缺陷在异常路径）。
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:409-427`，`src/backend/cbrowser/next_core/desktop_runtime.py:369-374`
- 问题：循环体内 `sanitize_migrated_profile_tree` 无 try/except，`atomic_write_bytes` 抛错立即中止后续 profile。reviewer 复现：`prf_a` 目录 chmod 500（标记写失败）时 `repair_migrated_profiles` 抛 `PermissionError`，`prf_b` 未清理、无标记；真实启动路径由 `except Exception` 捕获，只留一条日志。若 `prf_a` 的失败持续，`prf_b` 每次启动都被跳过，其浏览器继续崩溃。
- 建议：逐 profile 捕获并记录失败后继续，返回失败清单或在末尾汇总抛出；bootstrap 记录 repaired/failed 计数。

### t0356_code_f0003 - 迁移带入的恢复点未清洗，restore 后原崩溃复现

- 严重度：important
- 锚点：spec 范围第一条（迁移写入的 profile 目录都要清洗）+ `docs/specs/standalone_desktop_app.md:31`（恢复点属于迁移内容）：Docker 版恢复点内的 profile 树原样进入桌面根，未被 `sanitize_migrated_profile_tree` 处理。
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:523-538`，`src/backend/cbrowser/next_core/storage_cow.py:247-252`
- 问题：reviewer 复现：构造 `storage/snapshots/rp-linux-1/profiles/prf_linux/Default/Sync Data/LevelDB/...`，`merge_restore_points` 后快照内 Sync Data 仍在且无标记；`CowSnapshotStore.restore_from_point` 直接把快照 `profiles` 换成活动目录，活动 profile 仍含 `Default/Sync Data`、无标记。启动修复只在下次 bootstrap 生效，本会话内启动该 profile 即再次 SIGTRAP。桌面前端可经 `TimeMachineRestorePanel`（`src/frontend/src/next_workbench/CleanSlateApp.tsx:580`）直接触发恢复。
- 建议：迁移恢复点时清洗快照内的迁移 profile 目录并写标记，或在 `restore_from_point` 落盘后对 provenance 内 profile 执行同一清洗；二者择一即可，避免恢复后回归。

### t0356_code_f0004 - 清洗调用挂在复制分支下，部分新迁移 profile 无清理也无标记

- 严重度：important
- 锚点：AC-0001（每个新迁移 profile 的 `Default/Sync Data` 不存在且必须有清洗标记）
- 位置：`src/backend/cbrowser/next_core/docker_desktop_migration.py:289-293`
- 问题：`sanitize_migrated_profile_tree` 仅在 `src_pdir.is_dir() and not dst_pdir.exists()` 分支调用，else 分支只 `mkdir`。reviewer 复现：目标根已存在同名孤儿 profile 目录（state 无记录）时，`migrate_to_desktop` 报告 `migrated: 1`，活动 profile 仍含 `Default/Sync Data` 且无标记；源 profile 从未启动（Docker 侧无 profile 目录）时同样只建空目录、不写标记，仅靠下次应用启动修复补写。两种情形都使「迁移完成后每个新迁移 profile 都有标记」不成立。
- 建议：把清洗调用移到 if/else 之后，对每个新迁移 profile 无条件执行（目录不存在时创建并写标记）。

### t0356_code_f0005 - provenance 非对象时抛 AttributeError，修复被整体放弃

- 严重度：minor
- 锚点：行为缺陷（损坏/异形 provenance 时静默不修复）
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:401-407`
- 问题：`json.loads` 后直接 `provenance.get("migrated_profiles")`；内容为 JSON 数组或字符串时抛 `AttributeError`，被 `bootstrap_desktop` 的泛捕获掩盖，修复永不执行。同仓 `_append_provenance`（`src/backend/cbrowser/next_core/docker_desktop_migration.py:148-154`）已有 `isinstance(loaded, dict)` 守卫，此处不一致。
- 建议：读取后加 `if not isinstance(provenance, dict): return []`。

### t0356_code_f0006 - 修复日志早于文件日志初始化，删除动作无持久日志

- 严重度：minor
- 锚点：可观测性：数据删除事件不落 `desktop.log`
- 位置：`src/backend/cbrowser/next_core/desktop_runtime.py:369-374`，`src/backend/cbrowser/next_core/cli.py:262-277`
- 问题：`bootstrap_desktop` 在 `configure_desktop_logging(bootstrap.root)` 之前执行；`repair_migrated_profiles` 的 `logger.info`（`src/backend/cbrowser/next_core/docker_desktop_staging.py:421-425`）只进 CLI 的 stderr `basicConfig`（`src/backend/cbrowser/next_core/cli.py:192`），而 `.app` 的 stderr 仅保留在 `src/desktop/shell/main.swift` 的 32KB 内存尾部，不落盘。失败路径 `logger.exception` 同理只在 backend 退出时展示。profile 内标记记录了 removed/time，但桌面日志缺少这次用户数据删除的记录。
- 建议：在 bootstrap 前用已解析的 root 初始化文件日志，或在修复完成后补记一次汇总（数量、profile id）。

### t0356_code_f0007 - bootstrap 与迁移 staging 形成延迟循环依赖

- 严重度：minor
- 锚点：架构/隐藏耦合：运行引导层反向依赖迁移实现层
- 位置：`src/backend/cbrowser/next_core/desktop_runtime.py:370`，`src/backend/cbrowser/next_core/docker_desktop_staging.py:24`
- 问题：`docker_desktop_staging` 模块级导入 `desktop_runtime`（`FILE_MODE`、`ensure_desktop_layout` 等），`bootstrap_desktop` 又函数内反向导入 `docker_desktop_staging`，靠延迟导入规避循环。功能可用，但分层方向混浊，后续替换 sanitize/repair 归属时容易再次产生双向耦合。
- 建议：把 marker/sanitize/repair（及所需的 `validate_profile_id`）抽到中立模块，由 staging 与 runtime 同向导入。

## 结论

- 本轮新发现：7 条（4 important，3 minor）
- 未进表的提示：
    - 文件过大（不计 finding）：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 687 行（实现源码阈值 400/800，本 task +77），`src/backend/cbrowser/next_core/docker_desktop_migration.py` 533 行（+2），`src/backend/cbrowser/next_core/desktop_runtime.py` 385 行（+6）。staging 的清洗/修复逻辑建议随 f0007 一并迁出，避免继续堆大。
    - 圈复杂度：`repair_migrated_profiles` 约 8、`sanitize_migrated_profile_tree` 约 4，均低于 10，无提示。
    - 已扫安全/契约/性能：删除路径为常量相对路径且 `validate_profile_id` 拦截越界；无公开签名、配置键或依赖变更；无循环内查库或阻塞 IO 新增，未发现相应问题。
    - 流程：新交付 `tests/unit/test_t0356_migrated_profile_compat.py` 与 `docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt` 未执行 `git add -N`，不在 `git diff` 中；本轮已直接读取工作区文件，`reviewed_scope` 指纹仍与当前 worktree 一致。spec 上下文提到的 `.scratch/sanitize/` 记录不存在（现存 `.scratch/verify/`、`.scratch/verify_t0356.py`），AC-0003 已由 reviewer 独立复跑替代。
- 总体判断：主路径实现成立（目录/归档迁移清洗、启动修复、真机启动均复验通过），但标记诚实性、修复批处理隔离、恢复点清洗与迁移分支覆盖存在 4 条未解决 important，AC-0001 打勾不成立。
- 系统性 follow-up：无既有 tid；若决定把恢复点清洗排除在本 task 外，须同步 spec 范围并新建 follow-up「迁移恢复点 profile 清洗」/`migrated_restore_point_profile_sanitize`。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。独立跑通 `source_dir` 与 tar 归档迁移：Sync Data 删除、标记含 `removed`/`sanitized_at`、保留文件哈希不变；但复现删除失败仍写「已移除」（f0001）与迁移完成却无标记（f0004），AC 语义不成立。
- AC-0002：TICK-VALID，re_verified。合成桌面根连跑两次 `bootstrap_desktop`：未标记迁移 profile 被清理并写标记，已标记（含 macOS 重新生成 Sync Data）与未登记 profile 未改动，二次启动无变化；f0002 属异常路径，见 finding。
- AC-0003：TICK-VALID，re_verified。用 t0351 scratch 中原始 Linux profile 备份（保 `Local State`、`Preferences`、`Sessions`）执行同一清洗后，以宿主 Chromium `145.0.7632.109.2` 启动：页面 `Example Domain|example.com`，进程存活 15s，无 SIGTRAP。

coverage = 3/3

verdict: FAIL

## Round 2 (2026-12-09T02:38:25+08:00)

- round：2
- reviewed_at：2026-12-09T02:38:25+08:00

reviewed_scope: 0a0297629c61f118

> 审查期间 worktree 变化：派审快照 `0a0297629c61f118` 之后，实施侧在 02:36 修改了 `evidence/verification.txt`、02:38 修改了 `progress.md`；当前重算指纹为 `21d57605e98e7e50`。代码文件 mtime 02:20–02:21 未变；证据路径泄漏已按当前内容复验消除（hygiene 6 passed；完整 unit 750 passed）。本报告仍以派审快照指纹记录，`review-status` 会判 stale，需冻结 worktree 后重派 code/test review。

## Findings

### t0356_code_f0008 - 不可遍历目录被当成不存在，启动修复仍会写假「已清理」标记

- 严重度：important
- 锚点：AC-0002（启动修复按 provenance 清理 `Default/Sync Data` 并写标记）；同一 helper 也服务迁移清洗
- 位置：`src/backend/cbrowser/next_core/migrated_profile_repair.py:60-73`（`_remove_path`）
- 问题：`Path.exists()` 与 `Path.is_symlink()` 在 Python 3.8+ 对 `PermissionError` 返回 False。profile 的 `Default` 不可遍历（例如 mode 000）时，实际存在的 `Default/Sync Data` 被当作不存在：`_remove_path` 返回 False，`sanitize_migrated_profile_tree` 继续写 `removed: []` 的 marker，随后 `repair_migrated_profiles` 因 marker 跳过该 profile，永不重试。reviewer 复现：provenance 登记 `prf_perm`，`chmod 000 Default` 后 repair 返回 `repaired=('prf_perm',)`、`failed=()`，marker 写 `removed: []`；恢复权限后 `Sync Data/LevelDB/CURRENT` 仍在，第二次 repair 返回 `skipped=('prf_perm',)`。这与 f0001 的假「已清理」同类，现修复只覆盖了 `Sync Data` 自身的权限错误，没有覆盖父目录不可遍历。
- 建议：用 `os.lstat` 判定存在性，只把 `FileNotFoundError` 当作不存在，其他 `OSError` 转 `ProfileSanitizeError`；删除后同样用 `lstat` 验证。补一条 `Default` 不可遍历的故障注入测试。

### t0356_code_f0009 - 抽取后残留未使用导入、死代码与重复校验

- 严重度：minor
- 锚点：代码质量（死代码 / DRY）
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:35-43`；`src/backend/cbrowser/next_core/migrated_profile_repair.py:47-51`；`migrated_profile_repair.py:54-57` 与 `docker_desktop_staging.py:59-60`
- 问题：抽取后 staging 仍 import 7 个未使用名称（`INCOMPATIBLE_PROFILE_STATE`、`MIGRATION_PROFILE_MARKER`、`MIGRATION_PROFILE_MARKER_VERSION`、`ProfileRepairReport`、`ProfileSanitizeError`、`repair_migrated_profiles`、`sanitize_migrated_profile_tree`）；`_Marker` dataclass 零引用；profile id 校验正则与逻辑在 repair 与 staging 各一份，未来放宽一处会让另一处静默拒绝。`desktop_runtime.py:370` 的函数内导入已无循环依赖理由。
- 建议：删除未使用 import 与 `_Marker`；若 staging 保留 re-export 请在注释中说明意图；统一 profile id 校验（staging 侧把异常映射为 `MigrationIntegrityError`）；`desktop_runtime` 可改为顶层导入。

### t0356_code_f0010 - 迁移 CLI 未捕获新的 `ProfileSanitizeError`，权限失败打印 traceback

- 严重度：minor
- 锚点：错误处理 / CLI 契约（无对应 AC）
- 位置：`scripts/migrate_docker_to_desktop.py:227-237`；`src/backend/cbrowser/next_core/migrated_profile_repair.py:32`
- 问题：新异常 `ProfileSanitizeError` 继承 `RuntimeError`，不在迁移 CLI `main` 的捕获列表。目标已有孤儿 profile 且 `Default/Sync Data` 不可删时，`migrate_to_desktop` 在 `docker_desktop_migration.py:293` 抛出该异常，CLI 直接打印 traceback 并以 1 退出，而不是既有的 `error: ...` 与稳定退出码。reviewer 用 `--source-dir` 加只读 `Sync Data` 复现；迁移本身安全中止，但错误呈现与既有契约不一致。
- 建议：在 `main` 捕获 `ProfileSanitizeError` 并输出 `error:`/返回 1，或在迁移边界把它包装为 `MigrationError`。

## 结论

- 前轮 finding 复核：
    - t0356_code_f0001（important，删除失败仍写标记）：修不彻底。`Sync Data` 自身 chmod 500 时已抛 `ProfileSanitizeError` 且不写 marker（实测），但父目录 `Default` 不可遍历时仍走 `Path.exists()==False` 分支写假 marker，见 f0008。
    - t0356_code_f0002（important，逐 profile 隔离）：已消除。实测 `prf_a` 不可写时 `failed=('prf_a',)`，`prf_b` 正常 repaired 且写 marker。
    - t0356_code_f0003（important，恢复点未清洗）：已消除。采用「restore 后按 provenance 再清洗」方案；`control_server.py:1949` 在 `restore_from_point` 与 checkpoint 载入后调用 repair，`test_restore_route_repairs_migrated_profile` 实测通过。
    - t0356_code_f0004（important，清洗只在复制分支）：已消除。清洗调用已移到 if/else 之后；`test_migration_marks_profile_without_source_directory` 与 `test_migration_sanitizes_existing_orphan_target_directory` 通过。
    - t0356_code_f0005（minor，非对象 provenance）：已消除。`_load_provenance` 对非 dict 返回 None；实测 JSON 数组与 `migrated_profiles` 非 dict 均返回空报告。
    - t0356_code_f0006（minor，修复日志早于文件日志）：已消除。CLI 在 bootstrap 前配置桌面日志；实测 repair 日志写入 `<root>/logs/desktop.log`。
    - t0356_code_f0007（minor，延迟循环依赖）：主循环已消除。`migrated_profile_repair` 只依赖 `storage_cow`，staging 不再反向依赖 bootstrap；残留未使用导入见 f0009。
- 本轮新发现：3 条（1 important，2 minor）。
- 未进表的提示：
    - 文件过大（物理行数，仅提示）：`src/backend/cbrowser/next_core/control_server.py` 2015 行（本 task +17）、`src/backend/cbrowser/next_core/docker_desktop_staging.py` 619 行（+9，均为未使用导入，见 f0009）、`src/backend/cbrowser/next_core/docker_desktop_migration.py` 533 行（+2）；`desktop_runtime.py` 392 行、`cli.py` 359 行、新模块 166 行、测试 373 行未达阈值。
    - 圈复杂度：`repair_migrated_profiles` 约 8、`sanitize_migrated_profile_tree` 约 4，均低于 10，无提示。
    - 安全/契约/性能扫描：profile id 经正则校验；删除与标记路径无外部输入直接拼接；marker 为 0600；无新增查询、外部调用或阻塞 IO；审查期间实施侧已删除证据文件中的宿主路径警告，当前未发现其他敏感信息落盘。
    - 测试实跑：`tests/unit/test_t0356_migrated_profile_compat.py` 12 passed；审查期间修复 evidence 后完整 `tests/unit` 为 750 passed / 34 subtests passed；`test_t0349_desktop_runtime.py`、`test_t0350_docker_desktop_migration.py`、`test_next_core.py` 共 57 passed；`.repo_template/tests -m contract` 408 passed / 1 skipped。
    - 流程：派审快照指纹 `0a0297629c61f118` 已因 02:36 的 `evidence/verification.txt` 与 02:38 的 `progress.md` 修改而失效；当前重算为 `21d57605e98e7e50`。代码文件未变，f0008 仍成立；但按门禁该报告为 stale，需冻结 worktree 后重派 code/test review。
- 总体判断：主路径与前轮多数修复真实成立，证据路径泄漏已在审查期间修复；但启动修复仍可在不可遍历目录上写假「已清理」标记（f0008），存在未解决 important，故 FAIL。
- 系统性 follow-up：无既有 tid；f0008 属本 task 实现缺陷，建议随本轮修复，不新建 follow-up。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`docker_desktop_migration.py:293` 对复制与 else 两条分支无条件清洗；`test_migration_sanitizes_copied_profile_but_keeps_user_data`、`test_migration_marks_profile_without_source_directory`、`test_migration_sanitizes_existing_orphan_target_directory` 实测通过，保留文件哈希不变；迁移侧删除失败会抛 `ProfileSanitizeError` 中止，不会以「完成迁移」返回。f0008 的权限假阳性在启动 repair 入口，迁移前 clone 已失败，未在本轴复现为迁移完成路径。
- AC-0002：TICK-VOID，re_verified。正常 repair、已标记/未登记隔离与二次幂等均实测通过；但 f0008 复现 `Default` 不可遍历时 repair 返回 `repaired=('prf_perm',)`、marker `removed: []`，恢复权限后 `Sync Data` 仍在且后续 repair 跳过，AC 的「清理并写标记」语义不成立。
- AC-0003：TICK-VALID，trust_prior。依赖 `evidence/verification.txt` 的 `removed`/`marker True`、`page Example Domain|example.com`、`ALIVE_15S` 与 `.scratch/verify` 运行产物（marker、History、Local State）；只读 review 会话未重放 15 秒 macOS Chromium 启动。证据文件已在审查期间脱敏，启动结论不变。

coverage = 2 / 3
建议合并前人工抽查 trust_prior 项

verdict: FAIL

## Round 3 (2026-12-09T03:13:15+08:00)

- round：3
- reviewed_at：2026-12-09T03:13:15+08:00

reviewed_scope: 7edc8218d4b85ea5

## Findings

本轮未发现新的 finding。

## 结论

- 前轮 finding 复核：
    - t0356_code_f0001（important，删除失败仍写标记）：已消除。`migrated_profile_repair.py:69-83` 在 `lstat` 非 `FileNotFoundError`、删除失败或删除后仍存在时抛 `ProfileSanitizeError`；`migrated_profile_repair.py:86-112` 仅在全部删除成功后写 marker。独立复现 `Default` chmod 000：`failed=('prf_perm',)`、无 marker；恢复权限后下一次 repair 删除 `Default/Sync Data` 并写 marker。
    - t0356_code_f0002（important，逐 profile 隔离）：已消除。`migrated_profile_repair.py:143-171` 对每个 profile 单独捕获并计入 `failed`；独立运行 `prf_perm`（不可读）与正常 profile 共存时正常 profile 仍 repaired。
    - t0356_code_f0003（important，恢复点未清洗）：已消除。`control_server.py:1949` 在 `restore_from_point` 与 checkpoint 载入后调用 `repair_migrated_profiles`；`test_restore_route_repairs_migrated_profile` 实跑通过。
    - t0356_code_f0004（important，清洗只在复制分支）：已消除。`docker_desktop_migration.py:293-298` 的清洗位于 if/else 之后，孤儿目标目录与无源 profile 两条测试通过。
    - t0356_code_f0005（minor，非对象 provenance）：已消除。`migrated_profile_repair.py:124-130` 对非 dict 返回空报告；`test_non_object_provenance_is_ignored` 通过。
    - t0356_code_f0006（minor，修复日志早于文件日志）：已消除。`cli.py:260-265` 在 bootstrap 前配置桌面日志；独立按该顺序执行后 `logs/desktop.log` 出现 `repaired migrated profile prf_log`。
    - t0356_code_f0007（minor，延迟循环依赖）：已消除（主循环）。`migrated_profile_repair` 不再依赖 bootstrap 或 migration 编排；`desktop_runtime.py:370` 的函数内导入仍保留，属 f0009 残留建议，无正确性影响。
    - t0356_code_f0008（important，不可遍历目录写假标记）：已消除。`migrated_profile_repair.py:54-66` 用 `lstat` 区分不存在与权限错误；独立复现 `Default` chmod 000：repair 返回 `failed`、`removed: []` marker 不存在、`Sync Data` 保留，恢复权限后下一次 repair 成功。`test_inaccessible_parent_is_not_treated_as_absent` 通过。
    - t0356_code_f0009（minor，未用导入/死代码/重复校验）：已消除主体。`docker_desktop_staging.py:35-38` 只导入实际使用的两个名称，`_Marker` 与 7 个未用导入已删除，`validate_profile_id` 复用 `migrated_profile_repair` 实现；`desktop_runtime.py:370` 的懒导入仍在（无循环依赖理由），属风格残留，见「未进表的提示」。
    - t0356_code_f0010（minor，迁移 CLI 未捕获 `ProfileSanitizeError`）：已消除。`docker_desktop_migration.py:293-298` 把 `ProfileSanitizeError` 包装为 `MigrationIntegrityError`；`scripts/migrate_docker_to_desktop.py:233` 捕获 `MigrationError`。独立用只读孤儿 `Sync Data` 复现：CLI 退出 1，stderr 为 `error: cannot sanitize ...`，无 traceback。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大（物理行数，仅提示）：`src/backend/cbrowser/next_core/control_server.py` 2015 行（本 task 净增 17，超实现源码 800 行阈值）、`src/backend/cbrowser/next_core/docker_desktop_staging.py` 619 行（净增 9，超 400 行 minor 阈值）、`src/backend/cbrowser/next_core/docker_desktop_migration.py` 538 行（净增 5）；新模块 `migrated_profile_repair.py` 176 行、`desktop_runtime.py` 392 行、`cli.py` 359 行、测试 387 行均未达阈值。未发现不可拆硬约束；建议后续把恢复点/修复编排从 control_server 拆出。
    - 圈复杂度（手算近似）：`repair_migrated_profiles` 约 8、`sanitize_migrated_profile_tree` 约 4，均低于 10，无提示。
    - 低置信度观察：`migrated_profile_repair.py:117` 的 `provenance_path.is_file()` 与 `:154` 的 `profile_dir.is_dir()` 仍会吞 `PermissionError`（父目录不可读时分别静默返回空报告/记为 `skipped`）。不产生假 marker、不删除数据，权限恢复后下次启动可重试，未达 finding 门槛；如需可改用同一 `lstat` 判定并记 `failed`。
    - 死代码提示：`ProfileRepairReport.ok`（`migrated_profile_repair.py:43-45`）仓内零引用；该便捷属性非 AC 要求，建议下轮清理或补测试用法。`src/backend/cbrowser/next_core/docker_desktop_migration.py:9` 的 `import os` 为基线既有未使用导入，非本 diff 引入。
    - 安全/契约/性能扫描：profile id 经 `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$` 校验后才拼路径；删除目标为常量相对路径且按 `lstat` 不跟随叶子符号链接；marker 0600、原子写；无新增外部输入直达执行/拼接、无凭证落日志、无公开签名/配置键/依赖变更；无循环内查库或新增外部调用。恢复路由在事件循环内同步执行 repair，与既有 `restore_from_point` 的同步文件操作一致，未见新增独立缺陷。
    - 测试实跑：`PYTHONPATH=src/backend .venv/bin/python -m pytest tests/unit/test_t0356_migrated_profile_compat.py -q` → 13 passed；`PYTHONPATH=src/backend .venv/bin/python -m pytest tests/unit -q` → 751 passed / 34 subtests passed。未设 `PYTHONPATH` 直接跑全量时 4 个 `test_t054_network_config_cli` 子进程因找不到 `cbrowser` 失败，属环境注入差异，与本 diff 无关。
    - 流程：按 `task.py review-status` 重算的当前 worktree 指纹与派审值 `7edc8218d4b85ea5` 一致，无派审后改动；`review_code.md` / `review_test.md` 为流程文件，不计入指纹。
- 总体判断：主路径、AC-0001/0002 的正常与权限异常路径、f0008 及两条 minor 修复均独立复验通过；无未解决 critical / important，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立以 `source_dir` 迁移含 `Cookies`、`Bookmarks`、`History`、`Login Data`、`Preferences`、`Local Storage`、`IndexedDB`、`Sessions`、`Local State` 与 `Sync Data` 的 profile：`Default/Sync Data` 不存在，marker 含 `removed=['Default/Sync Data']` 与 `sanitized_at`，其余文件哈希不变；另以 tar 冷备归档迁移复验同一结果，源码三条入口共用 `_merge_state_and_profiles` 的清洗。
- AC-0002：TICK-VALID，re_verified。独立构造 provenance（未标记 `prf_unmarked`、已标记 `prf_marked` 且其 `Sync Data` 被 macOS 重新生成、未登记 `prf_user`）：首次 `bootstrap_desktop` 仅清理并标记 `prf_unmarked`，已标记与未登记整树哈希不变，二次启动整根哈希不变；`Default` chmod 000 时 repair 记 `failed` 且不写 marker，恢复权限后下次启动清理成功。f0008 复验即为该异常路径。
- AC-0003：TICK-VALID，trust_prior。依赖 `evidence/verification.txt`（时间 2026-12-09T02:53:49+08:00，晚于本轮的 `migrated_profile_repair.py` 修改）：`removed ['Default/Sync Data'] marker True`、`page Example Domain|example.com`、`ALIVE_15S`；只读 review 会话未重放 15 秒 macOS Chromium 启动，宿主 Chromium 145.0.7632.109.2 的存活结论依赖该真机证据。

coverage = 2 / 3
建议合并前人工抽查 trust_prior 项

verdict: PASS
