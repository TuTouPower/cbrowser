# Task review t0350（reviewer_focus: 测试）

- task：`t0350_desktop_docker_data_migration`
- spec：`docs/tasks/t0350_desktop_docker_data_migration/task.md`
- diff_anchor：`72953117f891fc2daf0a5494f091e0350f440fa1`
- target：`git diff 72953117f891fc2daf0a5494f091e0350f440fa1`
- round：1
- reviewed_at：2026-12-08T22:04:20+08:00

reviewed_scope: d75f5c587d9cced9

## Findings

### t0350_test_f0001 - 归档测试未真正覆盖 admin_sessions 与 engine-cache 排除

- 严重度：important
- 锚点：AC-0001（`不迁移管理员登录会话（admin_sessions.json）…不迁移…Docker Linux 引擎缓存`）
- 位置：`tests/unit/test_t0350_docker_desktop_migration.py:262-268,303-304`
- 问题：fixture 在源树中创建了 `auth/admin_sessions.json`（第 69 行）和 `engine-cache/linux-x64/chrome`（第 74-75 行），但 `_pack_tar_gz` 只打包 `state/storage/vault/artifacts` 四个子目录。迁移输入归档里根本没有 `auth/` 与 `engine-cache/`，因此第 303-304 行的 `assert not (desktop_root / "auth" / "admin_sessions.json").exists()` 与 `engine-cache` 断言对任何实现都成立，无法发现「迁移把管理员会话或 Linux 引擎缓存复制进桌面数据根」的回归。该用例名为 `excludes_secrets`，实际保护的安全边界未被验证。
- 建议：让 `_pack_tar_gz` 或独立用例把 `auth` 与 `engine-cache` 一并打入归档，并在迁移前断言归档内确实存在 `auth/admin_sessions.json`（防止再次空验证）；迁移后断言目标不含该文件、`engine-cache/linux-x64` 未被复制，且源归档哈希不变。`source_dir` 输入同理补一条排除断言。

### t0350_test_f0002 - 中途切换失败后的残留物断言检查了错误目录与前缀

- 严重度：important
- 锚点：AC-0002（`任一阶段失败或中断回滚到迁移前状态且…源数据字节零改动`）
- 位置：`tests/unit/test_t0350_docker_desktop_migration.py:471`
- 问题：`switch_staging_atomically` 把 journal 写到 `desktop_root.parent / f".{desktop_root.name}.migration.journal.json"`（`src/backend/cbrowser/next_core/docker_desktop_staging.py:320-321`），backup 目录也在 `desktop_root.parent`（同文件 `:362`），staging 目录同样在 parent（`src/backend/cbrowser/next_core/docker_desktop_migration.py:359-361`）。测试却遍历 `desktop_root.iterdir()` 并匹配 `.migration.` 前缀；实际名称是 `.desktop.migration.journal.json`、`.desktop.mig_backup.<run>`、`.desktop.mig_raw/target/scratch.<run>`，且都在 parent。该断言无论残留是否存在都通过，无法验证回滚清理。若回归留下 journal/backup，下一次迁移启动时的 `rollback_interrupted_migration` 可能按旧 journal 再次回滚或删除已切换数据，属于数据安全风险。
- 建议：改为检查 `desktop_root.parent` 下不存在 `.desktop.migration.journal.json`、`.desktop.mig_backup.*`、`.desktop.mig_raw.*`、`.desktop.mig_target.*`、`.desktop.mig_scratch.*`（保留持久的 `.desktop.migration.lock`）；再加一步 `rollback_interrupted_migration(desktop_root) is False` 或再次执行迁移，证明不会误回滚。当前实现手工运行确认会清理（parent 仅剩 lock 文件），但提交的测试未锁定该行为。

### t0350_test_f0003 - 前端用例未覆盖新增的 unrunnable_on_host 字段路径

- 严重度：minor
- 锚点：AC-0004（`准确标记为不可在 macOS 本机运行…前端可读说明`）
- 位置：`src/frontend/src/features/desktop/t0350_migration_unrunnable.test.tsx:80-116,146-183`
- 问题：两个 fixture 都没有设置本次新增的 `unrunnable_on_host`（`ProfileResponse` 中为可选字段）；banner 出现/消失完全由 `runnable_platforms: ["macos"]` 推导。若 `ProfileDetailPage` 新加的 `!profile?.unrunnable_on_host` 条件被删除或写反，这两个用例仍会通过。`EnvironmentTable`/`EnvironmentCard` 的新字段门控也没有用例覆盖（既有 t0349 用例只验证 `runnablePlatforms`）。后端集成用例验证了字段值，但前端消费路径未锁定。
- 建议：增加一个 caps 包含 `"windows"` 且 `unrunnable_on_host: true` 的用例，断言 banner 出现且 start/activate 禁用；再补一个字段为 true 的表格行断言徽标。

## 结论

- 前轮 finding 复核：不适用（Round 1）。
- 改测方向复核：无；diff 未修改既有测试断言，仅新增三个测试文件（`tests/unit/test_t0350_docker_desktop_migration.py`、`tests/integration/test_t0350_docker_migration_e2e.py`、`src/frontend/src/features/desktop/t0350_migration_unrunnable.test.tsx`）。
- 验证记录：`pytest tests/unit/test_t0350_docker_desktop_migration.py -q` → 9 passed；`pytest tests/integration/test_t0350_docker_migration_e2e.py -q` → 2 passed（本机 Docker + `cbrowser-core:2.0.0`，未跳过）；`npx vitest run src/features/desktop/t0350_migration_unrunnable.test.tsx` → 2 passed。另手工构造含 `auth/engine-cache` 的归档验证排除行为，并手工触发切换中断检查 parent 残留（仅剩 lock 文件）。
- 本轮新发现：3 条（f0001、f0002 为 important，f0003 为 minor）。
- 未进表的提示：测试策略要求「多分组」与「逐项哈希与状态」，fixture 只有单个分组，且多数 profile 配置字段保持默认值，未断言非默认的 screen/clipboard/session 字段、分组颜色与代理 username/notes；`source_dir` 成功路径、`export-archive` 的真实 Docker 路径与 `--progress` 也未覆盖。这些属于可选覆盖扩展，不阻断。集成测试的 `pytest.skip` 仅在外置 Docker/镜像不可用时触发，符合测试策略；本次本机 Docker 与 `cbrowser-core:2.0.0` 可用，该用例实际执行并通过（2 passed），不记为跳过弱化。
- 总体判断：主链路实现与 4 条 AC 的现有测试/手工复验均通过；但 f0001/f0002 是两处使安全排除与回滚清理不可回归验证的空断言，按 important 阻断 PASS。
- 系统性 follow-up：无（本 task 内修复 f0001/f0002 即可，不涉及跨 task 测试基础设施）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。离线归档与真实 Docker 命名卷端到端测试均通过（2 passed），UUID/名称/代理/seed/font/extension/import binding/artifact/restore point/settings 与 `stopped` 归一均有断言；管理员会话与 engine-cache 排除由手工含 `auth` 归档复验通过，但提交用例的对应断言为空断言（f0001）。
- AC-0002：TICK-VALID，re_verified。损坏 checkpoint/WAL、越界软链、磁盘满、切换中断用例均通过；目标树哈希与源归档哈希在失败后不变；残留清理断言为空断言（f0002），但实现手工复验会清理。
- AC-0003：TICK-VALID，re_verified。首次 converge 合并同名分组、重映射 `display_number`；二次执行 `migrated_profiles=0`/`skipped_profiles=2`，目标保持 3 profiles/1 group 且序号唯一。
- AC-0004：TICK-VALID，re_verified。报告 `unrunnable_profiles`、桌面 ASGI 接口 `unrunnable_on_host`/`unrunnable_reason`、前端 banner 与禁用按钮均有测试；真实 Docker 测试确认源卷可读且 profiles/tokens 保持。前端 `unrunnable_on_host` 字段消费路径仅 minor 覆盖缺口（f0003）。

coverage = 4 / 4

verdict: FAIL

## Round 2 (2026-12-08T22:53:03+08:00)

- round：2
- reviewed_at：2026-12-08T22:53:03+08:00

reviewed_scope: d8e60de1234cd865

## Findings

### t0350_test_f0004 - AC-0001 的名称、分组、代理用户名与部分配置字段仍无断言

- 严重度：minor
- 锚点：AC-0001（`逐项保留环境 UUID、名称、备注、分组、代理…全部运行/策略配置`）
- 位置：`tests/unit/test_t0350_docker_desktop_migration.py:138-184`、`:345-371`、`:724-733`
- 问题：fixture 写入了非默认值——分组 `Accounts`/`blue`、profile 名称 `Win Account`/`Mac Account`、代理 `alice`/`us exit`、`win.locale="zh-CN"`、`timezone="America/New_York"`、`allow_extensions=True`；迁移后只断言了 UUID、备注、seed、平台、font、extension、display_number、代理密码与 observation，未比较名称、分组 name/color、代理 username/notes，也未比较 locale/timezone/allow_extensions。实现直接复制 `ProfileRecord`/`GroupRecord`，当前行为正确；但若回归丢弃名称或分组字段，18 条单测仍全绿。Round 1 的 AC-0001 证据把「名称/分组」记为已断言，实际没有对应断言。
- 建议：在 `test_lossless_migration_preserves_all_entities_and_excludes_secrets` 中补 `win.name`、`mac.name`、`store.groups[...].name/color`、proxy `username`/`notes`、`win.locale`/`timezone`/`allow_extensions` 的断言，或对源/目标 `asdict` 的选择字段逐项比对。

#### t0350_test_f0005 - 环境列表 API 投影与 EnvironmentCard 的 unrunnable 消费路径未端到端覆盖

- 严重度：minor
- 锚点：AC-0004（`准确标记为不可在 macOS 本机运行，报告与前端可读说明`）
- 位置：`tests/integration/test_t0350_docker_migration_e2e.py:86-100`、`src/frontend/src/features/desktop/t0350_migration_unrunnable.test.tsx:280-332`、`src/frontend/src/features/profiles/EnvironmentCard.tsx:41`
- 问题：后端集成只请求 `GET /api/v1/profiles/{id}`，没有断言 `/api/v1/profiles` 或 `/api/v1/profiles/collection` 的行也带 `unrunnable_on_host`；前端表格用例直接把该字段塞进 stub profile。若列表端点回退为 `_serialize_profile_detail(p, store)`（默认 `runnable_platforms=("windows","macos")`），windows 行会被当成可运行，表格/卡片徽标消失，但现有后端与前端用例仍全绿。`EnvironmentCard` 的 `effectiveRunnable = runnable && !row.profile.unrunnable_on_host` 也没有专门用例。
- 建议：在集成测试中请求 `/api/v1/profiles/collection` 并断言 win 行 `unrunnable_on_host is True`、mac 行 False；补一个 `EnvironmentCard` 用例，传 `runnable=true` 且 `unrunnable_on_host=true`，断言徽标出现且行操作按不可运行处理。

### 前轮 finding 复核

- t0350_test_f0001：已消除。`_pack_tar_gz` 现在把 `auth` 与 `engine-cache` 打入归档（`tests/unit/test_t0350_docker_desktop_migration.py:278-285`），迁移前显式断言归档内存在 `auth/admin_sessions.json` 与 `engine-cache/linux-x64/chrome/chrome`（`:292-297`），迁移后断言桌面 `auth`/`engine-cache` 为空且源树、归档哈希不变（`:316-330`）；`test_source_dir_migration_excludes_auth_and_engine_cache` 覆盖目录输入（`:424-439`）。输入侧不再是空断言，18 条单测通过。最终目标为空还受「只切换 state/storage/vault/artifacts 四目录」结构保护，但该用例已能覆盖「把 secret 复制进桌面数据根」的回归。
- t0350_test_f0002：已消除。`_assert_no_migration_residue` 改为检查 `desktop_root.parent` 下 `.{name}.mig_` 前缀与 `.{name}.migration.journal.json`（`tests/unit/test_t0350_docker_desktop_migration.py:58-67`），与实际 `.desktop.mig_raw/target/scratch/backup.<run>`、journal 命名一致（`src/backend/cbrowser/next_core/docker_desktop_migration.py:349-351`、`src/backend/cbrowser/next_core/docker_desktop_staging.py:361,416`）。三处失败用例均调用该 helper（`:479`、`:531`、`:683`），中途切换用例还断言 `rollback_interrupted_migration(desktop_root) is False`（`:684`）。独立构造残留探测：helper 能捕获四类 `.mig_*` 目录与 journal，且不误报持久的 `.desktop.migration.lock`；18 条单测通过。
- t0350_test_f0003：已消除（核心风险）。新增用例把 `runnable_platforms` 设为包含 `windows` 且 `unrunnable_on_host=true`（`src/frontend/src/features/desktop/t0350_migration_unrunnable.test.tsx:211-278`），因此删除或写反 `!profile?.unrunnable_on_host` 会导致 banner/禁用断言失败；表格徽标用例（`:280-332`）同样由字段驱动。`npx vitest run src/features/desktop/t0350_migration_unrunnable.test.tsx` → 4 passed。`EnvironmentCard` 路径仍未覆盖，作为 f0005 的残留 minor，不影响原 finding 的核心结论。

### 改测方向复核

无。diff 中三个测试文件均为新增，没有修改既有测试断言；f0001/f0002 的修复是补足真实输入与校正残留检查路径，不是把断言改成迁就当前实现。

### 本轮新发现

2 条 minor（f0004、f0005），无 critical / important。

### 验证记录

- `pytest tests/unit/test_t0350_docker_desktop_migration.py -q` → 18 passed。
- `pytest tests/integration/test_t0350_docker_migration_e2e.py -q` → 3 passed（本机 Docker 29.4.0、`cbrowser-core:2.0.0` 可用，真实命名卷用例未 skip）。
- `npx vitest run src/features/desktop/t0350_migration_unrunnable.test.tsx` → 4 passed。
- `npx tsc -p tsconfig.test.json --noEmit` → 通过。
- 手工探测 `_assert_no_migration_residue`：四类 `.desktop.mig_*` 残留与 journal 均触发 AssertionError，仅 lock 文件时通过。

### 未进表的提示

- `test_source_dir_migration_excludes_auth_and_engine_cache` 依赖 fixture 保证源目录含 `auth`/`engine-cache`，但用例自身没有迁移前 guard；fixture 变更后可能再次变成空验证。可选：像归档用例一样先断言源目录存在这两个子树。
- 集成测试 `_docker_ready_image` 会回退到 `alpine:latest`/`busybox:latest`，但源卷校验步骤在容器内执行 `python3` + `cbrowser`；只找到 alpine/busybox 的环境会变成失败而非 skip。属测试基础设施健壮性问题，不影响本机 PASS。
- `test_cli_sigterm_mid_migration_cancels_and_rolls_back` 依赖 20k 文件把迁移拖过信号窗口；若迁移在 `send_signal` 前完成会断言失败而非假绿，当前环境稳定。
- AC-0002 的读取/staging 失败用例只断言目标树不变，未像中途切换用例那样同时断言源归档哈希；源侧只读实现下风险低，可选补强。

## 结论

- 前轮 finding 复核：f0001、f0002 已消除；f0003 核心风险已消除，`EnvironmentCard`/列表投影残留见 f0005。
- 改测方向复核：无。
- 本轮新发现：2 条 minor。
- 未进表的提示：见上。
- 总体判断：三条前轮 blocker 均已按要求修复且断言可失败；本轮无 critical / important，仅两条覆盖扩展 minor，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。18 条单测与 3 条集成通过；离线归档、目录与真实 Docker 命名卷路径均执行，UUID/备注/代理密码与观测快照/seed/font/extension/import binding/user data/artifact/restore point/settings/stopped 归一均有断言；名称、分组与部分配置字段的断言缺口记 f0004（minor）。
- AC-0002：TICK-VALID，re_verified。损坏 checkpoint/WAL、manifest 篡改、越界软链、硬链接缺目标、磁盘余量、取消、切换中断、App 运行中与 CLI SIGTERM 用例通过；失败后目标树/归档哈希与 `_assert_no_migration_residue` 均验证，源归档字节不变。
- AC-0003：TICK-VALID，re_verified。`fail` 策略在写入前拒绝且本地文件保留，`converge` 合并同名分组并重映射 `display_number`；二次执行 `migrated_profiles=0`/`skipped_profiles=2`，目标保持 3 profiles、1 group。
- AC-0004：TICK-VALID，re_verified。windows 的 seed/platform/notes/用户目录数据保留，报告 `unrunnable_profiles`、详情 API `unrunnable_on_host`/`unrunnable_reason`、422 拒启动、前端详情 banner 与表格徽标均有测试；真实 Docker 测试确认源卷仍可读且 tokens 保留。列表投影与 `EnvironmentCard` 路径缺口记 f0005（minor）。

coverage = 4 / 4

verdict: PASS

## Round 3 (2026-12-08T23:28:32+08:00)

- round：3
- reviewed_at：2026-12-08T23:28:32+08:00

reviewed_scope: 8505c53df63b95bd

## Findings

### t0350_test_f0006 - ENOSPC 用例 mock 掉真实归档解包，生产归档路径不会抛出断言的错误类型

- 严重度：important
- 锚点：AC-0002（`迁移前校验…目标磁盘余量；…在读取、staging 或切换任一阶段注入失败或中断时回滚`）；对应 Round 2 code f0010
- 位置：`tests/unit/test_t0350_docker_desktop_migration.py:937-948`；`src/backend/cbrowser/next_core/docker_desktop_source.py:211-217`；`src/backend/cbrowser/next_core/docker_desktop_migration.py:422-429`
- 问题：用例用 `patch.setattr("cbrowser.next_core.docker_desktop_migration.extract_archive_to_staging", _no_space)` 把真实解包函数整体替换成抛 `OSError(ENOSPC)` 的 stub，因此完全未执行生产解包逻辑。真实 `extract_archive_to_staging` 的 `except (tarfile.TarError, EOFError, OSError)` 会把解包中途的 `ENOSPC` 包装为 `MigrationIntegrityError("corrupt or unreadable archive …")`（`docker_desktop_source.py:211-217`），`migrate_to_desktop` 的 `InsufficientDiskHeadroomError` 映射分支（`docker_desktop_migration.py:422-429`）在 `--source-archive` 路径上不可达。独立探针：仅把 `_extract_tar_stream` 替换为抛 `OSError(errno.ENOSPC)`、保留真实 `extract_archive_to_staging`，`migrate_to_desktop(source_archive=…)` 实际抛出 `MigrationIntegrityError`，不是用例断言的 `InsufficientDiskHeadroomError`；同一探针对 `source_dir` 才得到 `InsufficientDiskHeadroomError`。该用例既没有触达生产实现，也没有验证失败后的目标树回滚、源零改动或残留清理，属于 mock 掉被测逻辑制造的假绿。
- 建议：在 `extract_archive_to_staging` 内把 `errno.ENOSPC` 显式转抛 `InsufficientDiskHeadroomError`（或不在此层吞 `OSError`），并保留真实 `extract_archive_to_staging`；或用 `source_dir` + mock `shutil.copy2` 抛 `ENOSPC` 走真实 `copy_source_dir_to_staging`，断言目标树哈希不变、源不变、`_assert_no_migration_residue` 通过且 CLI 返回 1。补一条真实归档解包的 ENOSPC 回归用例。

### t0350_test_f0007 - 封存资产越界用例的哨兵不在危险删除路径上，且未触达 merge containment

- 严重度：minor
- 锚点：AC-0002（失败封闭、绝不破坏迁移前状态）；对应 Round 2 code f0011
- 位置：`tests/unit/test_t0350_docker_desktop_migration.py:951-971`；`src/backend/cbrowser/next_core/docker_desktop_staging.py:341-347`
- 问题：用例构造的恶意索引条目只有 `asset_kind`、`asset_id`、`content_sha256` 三个字段；`SealedAssetRecord` 还要求 `platform`、`file_count`、`total_bytes`、`sealed_at`（`storage_cow.py:287-293`），所以若 verify 层的 `validate_sealed_asset_ref` 被移除，迁移在 merge 的 `SealedAssetVault` 构造处会先因 `TypeError: missing arguments` 失败，根本到不了 `shutil.rmtree(dest_asset)`。同时哨兵 `victim/important.txt` 不在危险路径上：case 1 的 `dest_asset` 是 `victim/precious`，case 2 是 `vault/victim`，删除 `victim/precious` 或 `vault/victim` 不会碰到 `victim/important.txt`。独立探针在补全记录字段并创建 `victim/precious/important.txt` 后移除 verify/merge 校验，迁移直接完成且哨兵被删除；当前提交用例只能锁住 verify 层的错误字符串，不能锁住 merge 双重 containment 和真实宿主数据不丢。
- 建议：为恶意条目填全 `SealedAssetRecord` 字段，创建 `victim/precious/important.txt`（case 1）和 `desktop_root/vault/victim/important.txt`（case 2）作为哨兵，断言迁移拒绝后哨兵仍存在；另用一个能通过 verify 但路径解析越界的记录单独覆盖 `merge_vault_and_extensions` 的 containment。

### t0350_test_f0008 - CLI rollback 的 flock 修复没有测试，集成测试注释声称验证 rollback 却只跑了 status

- 严重度：minor
- 锚点：Round 2 code f0016；AC-0002 回滚安全
- 位置：`tests/integration/test_t0350_docker_migration_e2e.py:288-297`；`scripts/migrate_docker_to_desktop.py:134-142`
- 问题：集成测试注释写「Verify CLI status and rollback subcommands」，实际只执行 `status`；`rollback` 子命令新增的 `<root>.migration.lock` 独占锁、`cleanup_stale_migration_dirs` 调用和 `ensure_desktop_app_not_running` 均无测试。若后续删掉 `flock` 或清理调用，现有套件仍全绿，而该分支会与进行中的切换并发操作 live 目录。
- 建议：用子进程执行 `migrate_docker_to_desktop.py rollback --desktop-data-root …`，构造中断 journal，断言恢复结果与残留清理；再持锁启动一个迁移或直接占锁，验证 rollback 阻塞或按既定策略拒绝。

### 前轮 finding 复核

- t0350_test_f0001：已消除。归档用例先把 `auth`/`engine-cache` 打入归档并在迁移前断言归档内存在 `auth/admin_sessions.json` 与 `engine-cache/linux-x64/chrome/chrome`（`tests/unit/test_t0350_docker_desktop_migration.py:279-298`），迁移后断言目标为空且源树/归档哈希不变。
- t0350_test_f0002：已消除。`_assert_no_migration_residue` 按 parent 下 `.desktop.mig_*` 与 journal 检查（`tests/unit/test_t0350_docker_desktop_migration.py:59-68`），三处失败/中断用例均调用；独立构造 journal/backup/raw/target/scratch 残留可被该 helper 捕获。
- t0350_test_f0003：已消除（核心）。`unrunnable_on_host=true` 且 caps 含 `windows` 的详情/表格用例（`src/frontend/src/features/desktop/t0350_migration_unrunnable.test.tsx:212-333`）能锁住字段消费；`EnvironmentCard` 也已有字段驱动用例。
- t0350_test_f0004：已消除。名称、分组 name/color、代理 username/notes、locale/timezone/allow_extensions 均已在 `test_lossless_migration_preserves_all_entities_and_excludes_secrets` 中断言（`tests/unit/test_t0350_docker_desktop_migration.py:346-380`）。
- t0350_test_f0005：已消除（列表投影与卡片）。集成测试断言 `/api/v1/profiles` 与 `/collection` 的 `unrunnable_on_host`（`tests/integration/test_t0350_docker_migration_e2e.py:102-115`），前端卡片用例断言徽标与开始按钮禁用（`t0350_migration_unrunnable.test.tsx:335-385`）；表格行操作仍未单独断言，见提示。

### 改测方向复核

无。本轮 diff 的三份测试文件均为新增（`git diff --name-status` 显示 `A`），没有修改既有测试断言；Round 2 code 修复的伴随测试是补足真实输入、路径与错误类型，不是把旧断言迁就当前实现。

### 本轮新发现

3 条：f0006（important）、f0007（minor）、f0008（minor）。

### 验证记录

- `pytest tests/unit/test_t0350_docker_desktop_migration.py -q` → 25 passed。
- `pytest tests/integration/test_t0350_docker_migration_e2e.py -q` → 3 passed（本机 Docker 29.4.0、`cbrowser-core:2.0.0` 可用，真实命名卷用例未 skip）。
- `npx vitest run src/features/desktop/t0350_migration_unrunnable.test.tsx` → 5 passed。
- 独立 mutation 复核：移除 `InsufficientDiskHeadroomError` 导入、移除 `validate_profile_id`、移除 `settings_preserved_target` 冲突、移除 `cleanup_stale_migration_dirs`、移除索引对象形状校验，对应 f0010/f0012/f0013/f0014/f0017 新用例分别失败，说明这些用例能锁住各自修复；f0011 用例在移除 verify 校验后失败，但失败原因是错误字符串不匹配或 `TypeError`，不是哨兵见证了删除（f0007）；f0010 用例在 mock 下通过，真实归档路径探针得到 `MigrationIntegrityError`（f0006）。
- `task.py review-status --task-dir docs/tasks/t0350_desktop_docker_data_migration` 复核报告 scope 与 AC 门禁。

### 未进表的提示

- `test_source_dir_migration_excludes_auth_and_engine_cache` 仍依赖 `_build_rich_docker_source` 保证源目录含 `auth`/`engine-cache`，用例自身没有迁移前 guard；fixture 变更后可能再次退化为空验证（f0001 的归档用例已有 guard，目录用例建议同样补）。
- `EnvironmentTable` 行操作（开始/激活禁用）没有专门断言；当前只断言徽标，表格的 `EnvironmentRowActions` 回归仍可能漏掉，属可选覆盖扩展。
- 真实 Docker 集成只读取 `state` 卷验证源保留（profiles/tokens），未对 `storage`/`vault`/`artifacts` 卷做逐项可读或哈希检查；归档路径已有哈希断言，Docker 路径可在后续补强。
- `test_malicious_checkpoint_profile_id_is_rejected_without_escape` 只覆盖绝对路径 `profile_id`，未覆盖 `..`/`a/b` 等相对穿越；`validate_path_component` 当前覆盖，但用例可再参数化。
- `test_lossless…` 的 `cleaned_singleton_files >= 6` 与 `len(progress_events) >= 3` 属弱下限断言；它们不是 AC 主证据，但可改成精确计数或至少断言每类 Singleton 都被移除。
- `test_existing_target_settings_conflict_is_reported` 只断言冲突 `kind`，未断言 `action`/`reason` 与目标设置保留的具体字段；属可选收紧。
- f0016 的 `rollback` CLI 锁行为见 f0008；f0015 为死代码清理，无行为测试需求。

## 结论

- 前轮 finding 复核（Round 2）：f0001、f0002、f0003、f0004、f0005 均已消除或核心风险已消除；前轮无遗留 blocker。
- 改测方向复核：无。
- 本轮新发现：3 条（f0006 important，f0007/f0008 minor）。
- 未进表的提示：见上。
- 总体判断：AC-0001/0003/0004 的测试与实现一致且可失败；但 f0006 把真实归档解包替换为 stub，生产归档 ENOSPC 实际抛 `MigrationIntegrityError` 而非用例断言的 `InsufficientDiskHeadroomError`，AC-0002 的磁盘满读取分支没有可信测试，按 blocking 规则判 FAIL。
- 系统性 follow-up：无（f0006/f0007/f0008 均在本 task 内修复；若需要通用 ENOSPC 故障注入工具，可另立测试基础设施任务，但本 task 用现有 fixture 即可闭环）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。25 条单测、3 条集成与 5 条前端通过；离线归档、目录、真实 Docker 四卷路径均执行；UUID、名称、备注（含 WAL 回放）、分组 name/color、代理密码/用户名/notes/观测、seed/platform、字体集、扩展、import binding、用户目录、artifact、恢复点、settings 与 `stopped` 归一均有真实断言，`auth/admin_sessions.json`、`cbat_` token 与 engine-cache 排除由含真实条目的归档用例验证。
- AC-0002：TICK-VOID，re_verified。checkpoint/WAL CRC32、损坏清单、越界软链、硬链接缺目标、磁盘预检、取消、切换中断、App 运行中与 CLI SIGTERM 用例均通过；但 f0006 中 ENOSPC 用例 mock 掉真实 `extract_archive_to_staging`，真实归档路径把 ENOSPC 包装为 `MigrationIntegrityError`，未验证该分支的回滚/源零改动，故该 AC 的磁盘满读取证据不成立；f0011/f0012 的修复测试另见 f0007 的覆盖缺口。
- AC-0003：TICK-VALID，re_verified。`test_idempotent_rerun_and_conflict_convergence` 验证 `fail` 在写目标前拒绝、`converge` 合并同名分组并重映射 `display_number`、本地环境文件保留；二次运行 `migrated_profiles=0`/`skipped_profiles=2`，目标保持 3 profiles/1 group 且序号唯一；`settings_preserved_target` 冲突用例通过。
- AC-0004：TICK-VALID，re_verified。windows 的 seed/platform/notes/用户目录数据保留，报告 `unrunnable_profiles`、详情/列表/collection API 的 `unrunnable_on_host`/`unrunnable_reason`、422 拒启动、前端详情 banner/表格/卡片徽标与禁用动作均有测试；归档哈希不变、真实 Docker 源 state 卷迁后仍可读（profiles=2、tokens=1）。

coverage = 3 / 4

verdict: FAIL

## Round 4 (2026-12-09T00:04:34+08:00)

- round：4
- reviewed_at：2026-12-09T00:04:34+08:00

reviewed_scope: c5c166b0a5c0a90a

## Findings

### t0350_test_f0009 - ENOSPC 真实归档用例只断言错误类型，未锁定回滚、源零改动与残留清理

- 严重度：minor
- 锚点：AC-0002（`在读取、staging 或切换任一阶段注入失败或中断时回滚至迁移前完整状态且源数据字节零改动`）
- 位置：`tests/unit/test_t0350_docker_desktop_migration.py:953-968`
- 问题：该用例已改成真实归档路径：`_build_rich_docker_source` 构造源，`_pack_tar_gz` 打包，`monkeypatch` 只把 `Path.open("wb")` 变成 ENOSPC，真实 `extract_archive_to_staging`/`_extract_tar_stream` 在 `target.open("wb")` 处命中，最终断言 `InsufficientDiskHeadroomError("no space left")`，不再是 f0006 的 stub 假绿。但用例在异常后立即结束，没有像 f0006 建议那样断言目标树哈希不变、源归档 SHA-256 不变、`_assert_no_migration_residue` 通过；若后续在解包失败路径漏掉清理或误写 live 目标，该用例仍会通过。独立探针（同一注入）显示当前实现只留下 `.desktop.migration.lock`、`desktop` 不存在、归档仍在，说明实现当前正确，但提交用例没有把该行为锁住。
- 建议：在该用例中先创建带哨兵的既有 `desktop_root` 并记录 `_tree_sha256(desktop_root)` 与 `archive` 的 SHA-256；触发 ENOSPC 后断言树哈希与归档哈希不变、`_assert_no_migration_residue(desktop_root)` 通过（或断言 `desktop_root` 不存在、parent 仅有 lock）。这样才完整覆盖 AC-0002 的失败回滚语义。

### t0350_test_f0010 - CLI rollback 的 `ensure_desktop_app_not_running` 调用仍无直接用例

- 严重度：minor
- 锚点：f0008 中未覆盖的第三项；AC-0002 回滚安全
- 位置：`tests/integration/test_t0350_docker_migration_e2e.py:192-227`；`scripts/migrate_docker_to_desktop.py:140`
- 问题：新增集成用例已覆盖 `rollback` 的 flock 持锁阻塞与 `.mig_*` 陈旧目录回收，但没有构造 `desktop_data/runtime.json` 指向活进程。若 `_cmd_rollback` 中的 `ensure_desktop_app_not_running(root)` 被删除或顺序挪到 rollback/cleanup 之后，现有用例仍全绿；此时 rollback 可能与运行中的桌面 App 并发操作 live 目录。`test_migration_refuses_when_desktop_app_pid_is_alive` 只覆盖 `migrate_to_desktop` 入口，未覆盖 rollback 子命令。
- 建议：在集成用例中写入 `desktop_data/runtime.json`（pid 使用当前存活的父进程），执行 `rollback`，断言非零退出、stderr 含 running，且 stale 目录/中断 journal 未被清理；或对 `_cmd_rollback` 的守卫调用做参数化用例。

### 前轮 finding 复核

- t0350_test_f0006：核心已消除。`extract_archive_to_staging` 现在对 `OSError(errno.ENOSPC)` 原样抛出（`src/backend/cbrowser/next_core/docker_desktop_source.py:211-219`），迁移层在 `src/backend/cbrowser/next_core/docker_desktop_migration.py:400-429` 映射为 `InsufficientDiskHeadroomError`；`test_archive_enospc_during_extraction_maps_to_disk_headroom_error`（`:953-968`）用真实归档走真实解包写盘，独立 traceback 确认异常起源于 `_extract_tar_stream` 的 `target.open("wb")` 并最终映射，31 条单测通过。`test_archive_extractor_reraises_enospc_instead_of_integrity_error`（`:937-950`）补了 extractor 的重新抛出契约。剩余回滚/源/残留断言缺口记 f0009（minor），不改变“真实路径已命中、错误类型已真实”的结论。
- t0350_test_f0007：核心已消除。`test_malicious_sealed_index_cannot_escape_vault`（`:984-1011`）的恶意记录已填全 `platform`/`file_count`/`total_bytes`/`sealed_at`，`asset_kind` 为 `str(victim)`、`asset_id=precious`，哨兵位于真实危险目录 `victim/precious/important.txt`；迁移在 `verify_vault_and_artifacts` 的 `validate_sealed_asset_ref`（`src/backend/cbrowser/next_core/docker_desktop_staging.py:219`）拒绝，哨兵保留。另补 `test_sealed_index_incomplete_or_unhashed_entry_is_rejected`（`:1014-1043`）、`test_sealed_asset_content_tampering_is_rejected`（`:1046-1055`）、`test_sealed_asset_ref_rejects_traversal_segments`（`:1080-1085`）覆盖缺失字段、空哈希、内容篡改、绝对/相对穿越。merge 的第二层 containment（`docker_desktop_staging.py:368-369`）仍未用能通过 verify 的越界记录单独覆盖，属防御纵深提示。
- t0350_test_f0008：核心已消除。`test_cli_rollback_takes_lock_and_reclaims_stale_staging`（`:192-227`）先以 `fcntl.flock` 占住 `.desktop_data.migration.lock`，启动 `rollback` 子进程，0.8s 后仍存活；解锁后 `rc=0`、`recovered_interrupted_switch=False`、`.desktop_data.mig_raw.stale` 被清理。无竞争时本地 rollback 约 0.108s，0.8s 窗口足以区分“未持锁直接退出”，该断言可失败。CLI `scripts/migrate_docker_to_desktop.py:134-142` 的锁、运行中 App 守卫、journal 回滚与 stale 清理调用与用例行为一致；`ensure_desktop_app_not_running` 的 rollback 调用点仍未直接覆盖，见 f0010（minor）。

### 改测方向复核

无。diff 中三份测试文件仍为新增（`git diff --name-status` 显示 `A`），没有修改既有测试断言；本轮新增用例是补真实归档写盘、完整恶意记录、CLI 持锁/回收行为，不是把旧断言迁就当前实现。

### 本轮新发现

2 条 minor（f0009、f0010），无 critical / important。

### 验证记录

- `PYTHONPATH=.:tests/fixtures:src/backend .scratch/gate_venv/bin/python -m pytest tests/unit/test_t0350_docker_desktop_migration.py -q` → 31 passed。
- `PYTHONPATH=.:tests/fixtures:src/backend .scratch/gate_venv/bin/python -m pytest tests/integration/test_t0350_docker_migration_e2e.py -q` → 4 passed（本机 Docker 可用，真实命名卷用例未 skip）。
- `npx vitest run src/features/desktop/t0350_migration_unrunnable.test.tsx` → 5 passed。
- 独立 ENOSPC 探针：真实归档 + `Path.open("wb")` 注入后得到 `InsufficientDiskHeadroomError`，traceback 落在 `_extract_tar_stream` 的 `target.open("wb")`；失败后 parent 仅剩 `.desktop.migration.lock`，`desktop` 不存在，归档保留。
- 独立恶意封存资产探针：迁移在 `validate_sealed_asset_ref` 处抛 `MigrationIntegrityError: invalid sealed asset_kind`，`victim/precious/important.txt` 保留；补全字段后不再出现 f0007 所述的 `TypeError`。
- 独立 rollback 计时：无竞争时 `rollback` 约 0.108s，持锁用例的 0.8s 存活断言窗口充足。
- `task.py review-status --task-dir docs/tasks/t0350_desktop_docker_data_migration`（写报告后复跑）→ `test_verdict=PASS`、`review_scope=ok`、`ac_review=ok`、`round=4`；`overall=INCOMPLETE` 仅因 `missing_disposition=t0350_code_f0020,t0350_code_f0021,t0350_test_f0009,t0350_test_f0010`，需实施侧在 `progress.md` 处置表登记（reviewer 不写处置表）。

### 未进表的提示

- `test_malicious_sealed_index_cannot_escape_vault` 只触达 verify 层；merge 的第二层 containment 仍未用能通过 verify 的越界记录单独覆盖，属防御纵深，可选补强。
- `test_source_dir_enospc_maps_to_disk_headroom_error`（`:971-981`）仍以 stub 替换 `copy_source_dir_to_staging`，没有走真实目录复制写盘；归档路径已有真实用例，目录路径可选补强为 mock `shutil.copy2` 或 `Path.open("wb")`。
- `test_archive_manifest_tampering_and_interrupted_journal_rollback` 恢复后只断言数据恢复与 `new_partial` 移除，未断言 journal/backup/staging 被删除；`test_committed_journal_recovery_reclaims_leftovers` 只覆盖 committed 分支。
- 真实 Docker 集成仍只对 `state` 卷做迁后可读与 profiles/tokens 校验，`storage`/`vault`/`artifacts` 卷未逐项校验（Round 3 已提示，属可选扩展）。
- `test_lossless…` 的 `cleaned_singleton_files >= 6` 与 `len(progress_events) >= 3` 仍是弱下限断言；不是 AC 主证据，可选改精确计数。

## 结论

- 前轮 finding 复核：f0006、f0007、f0008 的核心问题均已真实消除；f0006 的回滚断言残留、f0008 的 rollback 运行中 App 守卫分别记为 f0009/f0010（均 minor）。
- 改测方向复核：无。
- 本轮新发现：2 条 minor。
- 未进表的提示：见上。
- 总体判断：无 critical/important；前轮 important 的 ENOSPC 假绿已由真实归档写盘用例消除，恶意资产用例已触达危险目录且记录完整，CLI rollback 已锁住持锁与残留回收；仅剩两条可选收紧 minor，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。31 条单测、4 条集成（含真实 Docker 命名卷）与 5 条前端用例通过；离线归档、目录、真实 Docker 四卷路径均执行；UUID、名称、备注（含 WAL 回放）、分组 name/color、代理密码/用户名/notes/观测、seed/platform、字体集、扩展、import binding、用户目录、artifact、恢复点、settings 与 `stopped` 归一均有真实断言；`auth/admin_sessions.json`、`cbat_` token 与 engine-cache 排除由含真实条目的归档用例验证。
- AC-0002：TICK-VALID，re_verified。checkpoint/WAL CRC32、损坏清单、越界软链、硬链接缺目标、磁盘预检、真实归档 ENOSPC、取消、切换中断、App 运行中与 CLI SIGTERM 用例均通过；失败后目标树/归档哈希与 `_assert_no_migration_residue` 在切换/取消/App 中断用例中验证，CLI rollback 的 flock 与 `.mig_*` 回收已覆盖；ENOSPC 用例本身未断言回滚，见 f0009 minor，独立探针确认当前实现清理正确。
- AC-0003：TICK-VALID，re_verified。`test_idempotent_rerun_and_conflict_convergence` 验证 `fail` 在写目标前拒绝、`converge` 合并同名分组并重映射 `display_number`、本地环境文件保留；二次运行 `migrated_profiles=0`/`skipped_profiles=2`，目标保持 3 profiles/1 group 且序号唯一；`settings_preserved_target` 冲突用例通过。
- AC-0004：TICK-VALID，re_verified。windows 的 seed/platform/notes/用户目录数据保留，报告 `unrunnable_profiles`、详情/列表/collection API 的 `unrunnable_on_host`/`unrunnable_reason`、422 拒启动、前端详情 banner/表格/卡片徽标与禁用动作均有测试；归档哈希不变、真实 Docker 源 state 卷迁后仍可读（profiles=2、tokens=1）。

coverage = 4 / 4

verdict: PASS

## Round 5 (2026-12-09T00:23:52+08:00)

- round：5
- reviewed_at：2026-12-09T00:23:52+08:00

reviewed_scope: 638ed4fe72e8b6cb

## Findings

本轮无新增 finding；f0009、f0010 的复核结论见下。

### 前轮 finding 复核

- t0350_test_f0009：已消除（核心）。`test_archive_enospc_during_extraction_maps_to_disk_headroom_error`（`tests/unit/test_t0350_docker_desktop_migration.py:953-973`）用真实归档走真实 `extract_archive_to_staging`，只把 `Path.open("wb")` 注入 `errno.ENOSPC`；异常后新增了归档 SHA-256 不变、目标 `state` 不存在与 `_assert_no_migration_residue` 三条断言。独立探针复现：抛 `InsufficientDiskHeadroomError`，归档哈希不变，`desktop` 不存在，parent 仅剩 `.desktop.migration.lock`；把 `shutil.rmtree` 置空模拟清理回归时，`_assert_no_migration_residue` 立即 `AssertionError`，证明新增断言有失败能力。残余可选收紧：未预置带哨兵的既有目标树，目标零写入仅断言 `desktop/state` 不存在，未覆盖 `storage`/`vault`/`artifacts` 的意外写入；非阻断。
- t0350_test_f0010：已消除（核心）。`test_cli_rollback_refuses_running_desktop_app`（`tests/integration/test_t0350_docker_migration_e2e.py:230-254`）写入指向存活父进程 `os.getppid()` 的 `runtime.json`，以子进程执行 CLI `rollback`，断言退出码 1、stderr 含 `running` 且 `runtime.json` 保留。删除 `ensure_desktop_app_not_running` 会使该子进程返回 0，用例即失败。独立探针：存活 pid 时 rc=1 且陈旧的 `.desktop_data.mig_raw.stale` 未被清理；换成不存在 pid 后 rc=0 且陈旧目录被清理，确认当前实现确实先拒绝再清理。残余可选收紧：未构造 stale 目录或中断 journal 来锁定 `ensure_desktop_app_not_running` 必须先于 `rollback_interrupted_migration`/`cleanup_stale_migration_dirs` 的顺序；非阻断。
- t0350_test_f0001、f0002：前轮已消除，本轮抽查锚点仍未退化。归档用例仍先断言 `auth/admin_sessions.json` 与 `engine-cache/linux-x64/chrome/chrome` 在输入归档内（`tests/unit/test_t0350_docker_desktop_migration.py:293-298`），`_assert_no_migration_residue` 仍按 parent 下 `.desktop.mig_*` 与 journal 检查（`:59-68`），失败/中断用例均调用。
- t0350_test_f0003、f0004、f0005：前轮已消除。`unrunnable_on_host=true` 且平台可运行的前端详情/表格/卡片用例仍存在（`src/frontend/src/features/desktop/t0350_migration_unrunnable.test.tsx:212-385`）；名称、分组、代理 username/notes、locale/timezone/allow_extensions 断言仍在 `test_lossless_migration_preserves_all_entities_and_excludes_secrets`（`tests/unit/test_t0350_docker_desktop_migration.py:346-384`）；列表/collection 投影断言仍在 `tests/integration/test_t0350_docker_migration_e2e.py:103-116`。`EnvironmentTable` 行操作禁用仍只有徽标断言，作为可选扩展保留在「未进表的提示」。
- t0350_test_f0006、f0007、f0008：前轮已消除。真实归档 ENOSPC 用例与 extractor 重抛契约用例仍在（`tests/unit/test_t0350_docker_desktop_migration.py:937-950`）；恶意封存资产用例仍使用完整记录并把哨兵放在 `victim/precious/important.txt`（`:989-1016`）；CLI rollback 持锁与陈旧 `.mig_*` 回收用例仍在（`tests/integration/test_t0350_docker_migration_e2e.py:192-227`）。

### 改测方向复核

无。相对 diff_anchor 三份测试文件均为新增（`A`），没有修改既有测试断言；Round 4-5 的测试变更只是补足 ENOSPC 回滚/零改动/残留断言、新增 CLI rollback 运行中 App 用例，以及补足索引字段与 stderr 用例，均为补真实行为，不是把断言迁就当前实现。

### 本轮新发现

0 条（无 critical / important / minor）。

### 验证记录

- `PYTHONPATH=.:tests/fixtures:src/backend .scratch/gate_venv/bin/python -m pytest tests/unit/test_t0350_docker_desktop_migration.py -q` → 33 passed。
- `PYTHONPATH=.:tests/fixtures:src/backend .scratch/gate_venv/bin/python -m pytest tests/integration/test_t0350_docker_migration_e2e.py -q -rs` → 5 passed，无 skip；本机 Docker 29.4.0、`cbrowser-core:2.0.0` 可用，真实命名卷用例实际执行。
- `npx vitest run src/features/desktop/t0350_migration_unrunnable.test.tsx`（在 `src/frontend`）→ 5 passed。
- 独立 ENOSPC 探针：真实归档 + `Path.open("wb")` 注入后抛 `InsufficientDiskHeadroomError`，归档哈希不变，`desktop` 不存在，parent 仅剩 lock；模拟清理回归时 `_assert_no_migration_residue` 失败。
- 独立 rollback 探针：存活 pid 时 rc=1、stderr 含 `running`、陈旧 `.mig_*` 保留；不存在 pid 时 rc=0 且陈旧目录被清理。
- `task.py review-status --task-dir docs/tasks/t0350_desktop_docker_data_migration`（写报告后复跑）：test 侧 `test_verdict=PASS`、`ac_review=ok`、`round=5`；全局 `review_scope` 另受 `review_code.md` 旧轮次影响，按各报告最后一轮重新渲染后复核。

### 未进表的提示

- f0009 的目标零写入断言可再收紧：创建带哨兵的既有 `desktop_root`，记录 `_tree_sha256(desktop_root)`，或至少断言 `desktop_root` 整体不存在而非只断言 `state` 子目录；属可选扩展。
- f0010 可在 `rollback` 用例中同时构造 `.desktop_data.mig_raw.stale` 或中断 journal，断言 App 运行中拒绝时这些残留未被清理，以锁定守卫与清理的先后顺序；属可选扩展。
- 真实 Docker 集成仍只对 `state` 卷做迁后可读与 profiles/tokens 校验；`storage`/`vault`/`artifacts` 卷的逐项可读或哈希校验可作为后续扩展（Round 3 已提示）。
- `test_source_dir_enospc_maps_to_disk_headroom_error`（`tests/unit/test_t0350_docker_desktop_migration.py:976-986`）仍以 stub 替换 `copy_source_dir_to_staging`，目录源的真实复制写盘未覆盖；归档路径已有真实用例，属可选补强。
- `test_lossless_migration_preserves_all_entities_and_excludes_secrets` 的 `cleaned_singleton_files >= 6` 与 `len(progress_events) >= 3` 仍是弱下限断言；不是 AC 主证据，可选改精确计数。
- `EnvironmentTable` 行操作（开始/激活禁用）仍无专门断言，当前只锁徽标与卡片动作；属可选覆盖扩展。

## 结论

- 前轮 finding 复核（本轮）：f0009、f0010 的核心问题均已真实消除，新增断言/用例可失败；仅保留“目标整体不存在”与“守卫先于清理”两条可选收紧提示，不构成遗留 blocker。f0001-f0008 抽查无回归。
- 改测方向复核：无。
- 本轮新发现：0 条。
- 未进表的提示：见上。
- 总体判断：当前交付的 33 条单测、5 条集成（含真实 Docker 命名卷）与 5 条前端用例全部通过，AC-0001..AC-0004 均有真实断言支撑，无 critical / important；f0009/f0010 已消除，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。33 条单测、5 条集成（含真实 Docker 命名卷）与 5 条前端用例通过；`test_lossless_migration_preserves_all_entities_and_excludes_secrets` 对 UUID、名称、备注（含 WAL 回放）、分组 name/color、代理密码/用户名/notes/观测、seed/platform、字体集、扩展、import binding、用户目录、artifact、恢复点、settings 与 `stopped` 归一均有断言，`auth/admin_sessions.json`、`cbat_` token 与 engine-cache 排除由含真实条目的归档守卫验证。
- AC-0002：TICK-VALID，re_verified。损坏 checkpoint/WAL、清单篡改、越界软链、硬链接缺目标、磁盘预检、真实归档 ENOSPC、取消、切换中断、App 运行中与 CLI SIGTERM 用例均通过；失败后目标树/归档哈希与 `_assert_no_migration_residue` 在切换/取消/App 中断及本轮 ENOSPC 用例中验证，CLI rollback 的 flock、陈旧 `.mig_*` 回收与运行中 App 拒绝均有直接用例。
- AC-0003：TICK-VALID，re_verified。`test_idempotent_rerun_and_conflict_convergence` 验证 `fail` 在写目标前拒绝、`converge` 合并同名分组并重映射 `display_number`、本地环境文件保留；二次运行 `migrated_profiles=0`/`skipped_profiles=2`，目标保持 3 profiles/1 group 且序号唯一；`settings_preserved_target` 冲突用例通过。
- AC-0004：TICK-VALID，re_verified。windows 的 seed/platform/notes/用户目录数据保留，报告 `unrunnable_profiles`、详情/列表/collection API 的 `unrunnable_on_host`/`unrunnable_reason`、422 拒启动、前端详情 banner/表格/卡片徽标与禁用动作均有测试；归档哈希不变、真实 Docker 源 state 卷迁后仍可读（profiles=2、tokens=1）。

coverage = 4 / 4

verdict: PASS
