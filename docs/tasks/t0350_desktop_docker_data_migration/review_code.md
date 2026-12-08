# Task review t0350（reviewer_focus: 代码）

- task：`t0350_desktop_docker_data_migration`
- spec：`docs/tasks/t0350_desktop_docker_data_migration/task.md`
- diff_anchor：`72953117f891fc2daf0a5494f091e0350f440fa1`
- target：`git diff 72953117f891fc2daf0a5494f091e0350f440fa1`
- round：5
- reviewed_at：2026-12-09T00:27:58+08:00

## Round 4 (2026-12-09T00:06:00+08:00)

reviewed_scope: c5c166b0a5c0a90a

## Findings

### t0350_code_f0020 - f0018 残留：扩展目录与 Artifact 索引条目仍未做必填字段校验，畸形源清单抛 TypeError

- 严重度：minor
- 锚点：AC-0002（源目录与清单校验、失败封闭）；行为缺陷：畸形 `extensions_catalog.json` / `artifacts_index.json` 使 CLI 输出 TypeError traceback，而非 `MigrationIntegrityError`
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:237-244`（扩展目录仅校验顶层 `dict` 与 `items` list）、`:246-274`（Artifact 条目只校验 `profile_id` / `artifact_id` / `filename` / `direction`）、`:378-386`；`src/backend/cbrowser/next_core/artifacts_and_extensions.py:382`（`ManagedExtensionAsset(**filtered)`）、`:80`（`ArtifactMetadata(**item)`）
- 问题：f0018 的封存索引部分已真实修复：`verify_vault_and_artifacts` 现在要求 `SealedAssetRecord` 全字段、字段类型与示例非空 `content_sha256`，`test_sealed_index_incomplete_or_unhashed_entry_is_rejected` 与 `test_sealed_asset_content_tampering_is_rejected` 通过。但同一 verify 对扩展目录条目只校验外层形状，`ManagedExtensionCatalog._load` 在条目缺 `chromium_extension_id` / `name` / `version` / `manifest_version` / `content_sha256` / `created_at` 时抛 `TypeError`；Artifact 索引只校验 4 个字段，`ProfileArtifactCatalog._load` 在缺 `size_bytes` / `sha256` / `created_at` 时同样抛 `TypeError`。独立探针（合法归档追加 `{"asset_id":"ext_broken"}`）运行 CLI 返回码 1，stderr 尾部为 `TypeError: ManagedExtensionAsset.__init__() missing 6 required positional arguments ...`；补齐 Artifact 文件但保留缺字段条目时得到 `TypeError: ArtifactMetadata.__init__() missing 3 required positional arguments ...`。两次探针下目标 `state` 均未生成、源归档未改动，属于失败封闭的可用性/诊断缺陷，不是数据丢失，故仍为 minor；但 f0018 声称已修的「扩展目录条目」部分未消除。
- 建议：在 `verify_vault_and_artifacts` 中按 `ManagedExtensionAsset` / `ArtifactMetadata` 的 dataclass 必填字段与类型逐条校验（含非空 `content_sha256` / `sha256`），把 `TypeError` / `KeyError` 统一映射为 `MigrationIntegrityError`；补两条畸形 catalog 回归用例。可选：交叉校验 catalog 的 `asset_id` 必须存在于源 `SealedAssetVault`。

### t0350_code_f0021 - Docker Popen 流错误已映射，但异常路径丢弃 stderr 且未并发排空 stderr 管道

- 严重度：minor
- 锚点：行为缺陷（错误处理与可观测）；不改变 AC-0002 的失败封闭与源零改动
- 位置：`src/backend/cbrowser/next_core/docker_desktop_source.py:499-511`
- 问题：f0019 的 tar 流映射已生效：Popen 与 `docker_runner` 两条路径都把 `tarfile.TarError` / `EOFError` 映射为 `MigrationError`，CLI 已捕获 `MigrationError`；独立 fake-Popen 探针（空 stdout）得到 `MigrationError: invalid tar stream from docker volume export: empty file`，不再出现 `tarfile.ReadError` traceback。但 Popen 的异常分支没有读取 `proc.stderr`，docker/tar 的真实失败原因（卷挂载失败、读取错误等）被丢弃；成功路径也要等 `tarfile` 消费完 stdout 后才执行 `proc.stderr.read()`，消费期间不排空 stderr 管道；若 tar 对大量文件写错误使 stderr 超过管道缓冲，子进程会阻塞写 stderr、父进程阻塞读 stdout，存在挂起风险。本次未在真实 Docker 上复现该极端场景，按低概率诊断/健壮性缺口记 minor。
- 建议：用后台线程或 `select` 持续排空 stderr，异常时将 stderr 内容并入 `MigrationError`；补一条走真实 `subprocess.Popen`（非 `docker_cmd_runner`）的空流/非零退出用例。

## 结论

- 前轮 finding 复核（Round 3，以当前 diff/代码/复跑为准）：
    - `t0350_code_f0018`：修不彻底。封存索引条目的必填字段、类型与非空 `content_sha256` 已补齐（`docker_desktop_staging.py:193-224`），空哈希/篡改用例通过；但扩展目录与 Artifact 索引条目仍未做同类校验，畸形条目仍以 `TypeError` 中断，见本轮 f0020。
    - `t0350_code_f0019`：核心已消除。`docker_desktop_source.py:502-506` 与 `:493-497` 均已把 tar 流异常映射为 `MigrationError`，`scripts/migrate_docker_to_desktop.py:233` 捕获；fake-Popen 与非法 tar 单测均通过，未再出现 `tarfile.ReadError` traceback。残留的 stderr 丢弃/管道排空问题记 f0021（minor），不改变原 finding 的核心结论。
- 本轮新发现：2 条（f0020、f0021，均 minor）。
- 未进表的提示：
    - 文件过大（物理行数，仅提示不阻断）：`src/backend/cbrowser/next_core/docker_desktop_source.py` 643 行、`docker_desktop_staging.py` 583 行、`docker_desktop_migration.py` 531 行（实现源码 ≥400 为 minor 阈值，均 \<800）；`tests/unit/test_t0350_docker_desktop_migration.py` 1171 行（测试源码 ≥600、\<1200）；`scripts/migrate_docker_to_desktop.py` 247 行、集成测试 339 行、前端测试 386 行未达阈值。生成物 `schemas/openapi/cbrowser_v1.json` / `cbrowser_v1.d.ts` 排除。
    - 圈复杂度（AST 近似 McCabe，仅提示）：`verify_vault_and_artifacts` 约 39、`_extract_tar_stream` 约 24、`_merge_state_and_profiles` 约 21、`migrate_to_desktop` 约 17、`copy_source_dir_to_staging` 约 18、`verify_archive_manifest` 约 18、`stream_docker_volumes_to_staging` / `export_docker_volumes_to_archive` 约 15；均为新增校验/解包函数，本 task 未因这些复杂度直接产出可观测缺陷，建议后续拆分。
    - 其它观察（不进表）：`ProfileDetailPage` 在 profile 尚未加载时 `profile?.unrunnable_on_host` 为 undefined，桌面 macOS 下可能短暂显示不可运行横幅并禁用按钮；`read_migration_status` 遇到非对象 provenance JSON 会抛 `AttributeError`；`verify_vault_and_artifacts` 的资产哈希读取 `OSError` 未包装为 `MigrationIntegrityError`；`_append_provenance` 对目标已损坏 provenance（非 dict 子结构）未做防御；`--source-dir` 是测试/调试输入但 guide 未记录，属 spec 之外的额外入口；生产 `subprocess.Popen` 流路径暂无回归用例。
- 总体判断：未发现未解决的 critical / important；AC-0001..AC-0004 的实现与当前验证证据成立，仅剩 f0018 的 catalog 校验残留与 f0019 的 stderr 诊断缺口两条 minor，verdict PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。31 条单元测试、4 条集成测试（含真实 Docker 命名卷）与 5 条前端用例通过；离线归档、目录、Docker 四卷路径均执行；UUID、名称、备注（含 WAL 回放）、分组 name/color、代理密码/用户名/notes/观测、seed/platform、字体集、扩展、import binding、用户目录、Artifact、恢复点、settings 与 `stopped` 归一均有真实断言，`auth/admin_sessions.json`、`cbat_` token 与 engine-cache 排除由含真实条目的归档用例验证。
- AC-0002：TICK-VALID，re_verified。checkpoint/WAL CRC32、封存索引全字段与资产哈希、损坏清单、越界软链、硬链接缺目标、磁盘预检、切换中断回滚、App 运行中拒绝、CLI SIGTERM 回滚均复跑通过；f0020 的畸形扩展/Artifact 清单只会更早失败且源/目标不变，不改变本 AC 的失败封闭主语义，但该条目的清单校验仍不完整。
- AC-0003：TICK-VALID，re_verified。`test_idempotent_rerun_and_conflict_convergence` 验证 `fail` 在写入目标前拒绝、`converge` 合并同名分组并重映射 `display_number`、本地环境文件保留；二次运行 `migrated_profiles=0` / `skipped_profiles=2`，目标保持 3 profiles / 1 group 且序号唯一；`settings_preserved_target` 冲突用例通过。
- AC-0004：TICK-VALID，re_verified。windows 的 seed/platform/notes/用户目录数据保留，报告 `unrunnable_profiles`、详情/列表/collection API 的 `unrunnable_on_host` / `unrunnable_reason`、422 拒启动与前端详情/表格/卡片提示均有实现与通过的用例；真实 Docker 源 state 卷迁后仍可读（profiles=2、tokens=1），归档哈希不变。

coverage = 4 / 4

verdict: PASS

## Round 5 (2026-12-09T00:27:58+08:00)

reviewed_scope: 638ed4fe72e8b6cb

## Findings

### t0350_code_f0022 - 索引条目只校验键存在：未知键仍抛 TypeError，错误类型字段静默迁入后在 Artifact 上传路径 500

- 严重度：minor
- 锚点：AC-0002（迁移前校验源完整性：目录与清单校验）；行为缺陷：源 `sealed_index.json` / `artifacts_index.json` 条目带未知键时迁移以 `TypeError` traceback 中断；Artifact `size_bytes` 等字段类型错误时迁移反而成功，目标数据根在后续 Artifact 上传时抛 `TypeError`
- 位置：`src/backend/cbrowser/next_core/docker_desktop_staging.py:193-216`（封存索引仅校验必填键与部分类型）、`:243-257`（扩展目录仅校验必填键）、`:270-284`（Artifact 索引仅校验必填键）；`src/backend/cbrowser/next_core/storage_cow.py:307-313`（`SealedAssetRecord(**entry)`）、`src/backend/cbrowser/next_core/artifacts_and_extensions.py:77-80`（`ArtifactMetadata(**item)`）、`:105-106`（`profile_used_bytes` 直接累加 `size_bytes`）；`src/backend/cbrowser/next_core/asgi_app.py:1252-1261`（上传路由仅捕获 `ValueError` / `RuntimeError`）
- 问题：本轮修复只把「缺必填键」映射为 `MigrationIntegrityError`，未按 dataclass 完整 schema 校验未知键与字段类型；扩展目录与 Artifact 索引也未对 `content_sha256` / `sha256` 做非空校验（封存索引已在 `:221-224` 校验）。独立探针（合法 rich 源上仅追加字段）：
    - `vault/sealed_index.json` 条目追加 `"future_field": "unknown"`：`verify_vault_and_artifacts` 通过，迁移在合并阶段抛 `TypeError: SealedAssetRecord.__init__() got an unexpected keyword argument 'future_field'`，CLI 输出 traceback；目标 `state` 未生成、源归档未改动，属可用性/诊断缺陷（与 f0018/f0020 同类，方向为「源格式演进新增字段」）。
    - `artifacts/artifacts_index.json` 条目追加 `"future_field": "unknown"`：同样在 `ProfileArtifactCatalog._load` 抛 `TypeError: ArtifactMetadata.__init__() got an unexpected keyword argument 'future_field'`。
    - Artifact 条目把 `size_bytes` 改为字符串 `"not-an-int"`：迁移报告 `completed`、`migrated_artifacts=2`，目标索引保留字符串；随后 `ProfileArtifactCatalog.profile_used_bytes` 抛 `TypeError: unsupported operand type(s) for +: 'int' and 'str'`。该调用位于 `store_artifact` 的配额检查（`artifacts_and_extensions.py:129`），上传路由只捕获 `ValueError` / `RuntimeError`，因此 API 会以未捕获异常结束而非 4xx。
    - 现有回归 `test_incomplete_extension_or_artifact_index_is_rejected` 只覆盖 `{"items":[{}]}` 的缺字段场景，未知键与错误类型均无覆盖。
- 建议：在 `verify_vault_and_artifacts` 中对三类索引按 dataclass 完整 schema 校验：未知键拒绝（或以 `MigrationIntegrityError` 明确拒绝/过滤）、`size_bytes` 为非负 `int`、`sha256` / `content_sha256` 为非空字符串、`manifest_version` / `file_count` / `total_bytes` 为 `int`、`direction` 属于 `{"upload","download"}`；可选按索引 `sha256` / `size_bytes` 校验 Artifact 文件本体。把 `TypeError` 统一包装为 `MigrationIntegrityError`，并补「未知键」与「错误类型」两条回归用例。
- 备注：该问题不改变正常源数据的迁移结果，Artifact 字节本身仍原样复制；未知键场景当前是失败封闭，错误类型场景需要畸形源输入，故按 minor 记录，不阻断 AC-0002 的原子切换/源零改动主语义。

## 结论

- 前轮 finding 复核（Round 4，以当前 diff/代码/复跑为准）：
    - `t0350_code_f0020`：核心已消除。`docker_desktop_staging.py:243-257` 与 `:270-284` 已对扩展目录与 Artifact 索引的必填键做集合校验，缺字段统一抛 `MigrationIntegrityError`；独立探针分别删除 `content_sha256` / `sha256`，得到 `corrupt extensions_catalog.json: extension item missing fields ['content_sha256']` 与 `corrupt artifacts_index.json: artifact item missing fields ['sha256']`，`test_incomplete_extension_or_artifact_index_is_rejected` 通过。残留的未知键/类型校验缺口记本轮 f0022（minor），不是原 finding 的「缺必填键」问题复发。
    - `t0350_code_f0021`：核心已消除。`docker_desktop_source.py:505-530` 将 stderr 落到 `tempfile.TemporaryFile()`，不再占用管道缓冲；tar 流异常会把 stderr 并入 `MigrationError`，非零退出也会报出 stderr；`test_streamed_docker_garbage_tar_includes_stderr` 通过。独立 fake-docker 探针（子进程先写 2 MiB stderr，再输出合法 tar，rc=0）在约 1.06s 内成功，旧实现会因管道写满而阻塞；rc=1 时错误信息包含 stderr，未出现挂起。
- 本轮新发现：1 条（f0022，minor）。
- 未进表的提示：
    - 文件过大（物理行数，仅提示不阻断）：`src/backend/cbrowser/next_core/docker_desktop_source.py` 654 行、`docker_desktop_staging.py` 610 行、`docker_desktop_migration.py` 531 行（实现源码 ≥400、\<800）；`tests/unit/test_t0350_docker_desktop_migration.py` 1228 行，已越过测试源码 ≥1200 的 important 提示线（本轮 +57 行为 f0020/f0021 回归用例），建议后续按迁移阶段拆分；`scripts/migrate_docker_to_desktop.py` 247 行、`tests/integration/test_t0350_docker_migration_e2e.py` 366 行、前端测试 386 行未达阈值。`src/backend/cbrowser/next_core/control_server.py` 1998 行（本 task +39 行为 `unrunnable_on_host` 投影与序列化收敛，属既有控制面单体文件）；生成物 `schemas/openapi/cbrowser_v1.json` / `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts` 排除。
    - 圈复杂度（AST 近似 McCabe，仅提示）：`verify_vault_and_artifacts` 约 46（比 Round 4 的约 39 又增，新增扩展/Artifact 条目录入校验）、`_extract_tar_stream` 约 24、`_merge_state_and_profiles` 约 21、`copy_source_dir_to_staging` 约 18、`verify_archive_manifest` 约 18、`migrate_to_desktop` 约 17、`stream_docker_volumes_to_staging` 约 15；新增分支未直接产生可观测缺陷，但 `verify_vault_and_artifacts` 已适合按 sealed / extensions / artifacts / restore-points 拆成独立校验函数。
    - 其它观察（不进表）：f0021 的成功路径在 `proc.wait()` 前执行 `_read_captured_text(stderr_file)`，而临时文件描述符与子进程共享文件偏移，子进程若在读取期间继续写 stderr，极端情况下诊断文本可能交错或尾部截断；不影响失败封闭，建议先 `wait` 再读取（临时文件不会阻塞）。`verify_vault_and_artifacts` 的 Artifact 分支中 `except ... if isinstance(exc, MigrationIntegrityError)` 不可达（`MigrationIntegrityError` 是 `RuntimeError`，不在捕获元组内），属死代码。扩展目录条目仍未交叉校验 `asset_id` 必须存在于源 `SealedAssetVault`（f0020 建议的可选项），健康源不会触发。`read_migration_status` 对非对象 provenance JSON 仍抛 `AttributeError`，`_append_provenance` 对非 dict 子结构仍未防御（Round 4 观察，未变）。`ProfileDetailPage` 在 profile 查询未完成时可能短暂显示不可运行横幅（`profile?.unrunnable_on_host` 为 undefined）；`--source-dir` 仍是 guide 未记录的测试/调试入口。生产 `subprocess.Popen` 流路径仍无真实回归用例（现有 fake-Popen 用例覆盖错误信息，独立 fake-docker 探针本轮覆盖了成功与 2 MiB stderr 场景）。
- 总体判断：未发现未解决的 critical / important；f0020 的缺必填键路径与 f0021 的 stderr 丢弃/管道排空风险均已真实消除，当前仅新增 f0022 一条同类的索引 schema 校验 minor；AC-0001..AC-0004 在完整交付内容上成立，verdict PASS。
- 系统性 follow-up：无（f0022 属本模块校验收口，建议本 task 内修复或按 minor 遗留；若遗留，建议标题「迁移索引 schema 完整校验（未知键/字段类型）」、slug `migration_index_schema_validation`）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑 `tests/unit/test_t0350_docker_desktop_migration.py`（33 passed）、`tests/integration/test_t0350_docker_migration_e2e.py`（5 passed，含真实 Docker 命名卷）与 `t0350_migration_unrunnable.test.tsx`（5 passed）；读取源码确认 UUID、名称、备注（含 WAL 回放）、分组 name/color、代理密码/用户名/notes/观测、seed/platform、字体集、扩展、`ImportSourceBinding`、用户目录、Artifact、恢复点、全局设置与 `stopped` 归一均有真实路径；`auth/admin_sessions.json`、`cbat_` token、`engine-cache` 在归档中真实存在但被排除；源树与归档哈希不变。
- AC-0002：TICK-VALID，re_verified。checkpoint/WAL CRC32、封存索引全字段/资产哈希、损坏清单、越界软链、硬链接缺目标、磁盘余量、staging 校验后原子切换、中断/App 运行中/CLI SIGTERM 回滚均通过；独立探针确认畸形索引（缺字段、未知键）在切换前失败、目标不生成、源归档不变。f0022 的错误类型场景仅在畸形源下产生目标索引类型不一致，属清单 schema 校验缺口，不改变本 AC 的失败封闭与原子切换主语义。
- AC-0003：TICK-VALID，re_verified。`test_idempotent_rerun_and_conflict_convergence` 验证 `--conflict-policy fail` 在写入目标前拒绝、`converge` 合并同名分组并按名称重映射 `display_number`，二次运行 `migrated_profiles=0` / `skipped_profiles=2`，目标保留 3 profiles / 1 group 且序号唯一；`settings_preserved_target` 冲突用例通过；源码 `_merge_state_and_profiles` 的跳过/合并/重映射逻辑与断言一致。
- AC-0004：TICK-VALID，re_verified。windows 的 `fingerprint_seed`、平台、notes 与用户目录数据保留，报告 `unrunnable_profiles`、详情/列表/collection 的 `unrunnable_on_host` / `unrunnable_reason`、启动 422 `unsupported_platform`、前端详情 banner/表格/卡片徽标与禁用动作均有实现和通过用例；真实 Docker 源 state 卷迁后仍可读（profiles=2、tokens=1），源卷/归档未被修改。

coverage = 4 / 4

verdict: PASS
