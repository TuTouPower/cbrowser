---
tid: "t0350"
slug: "desktop_docker_data_migration"
title: "Docker 容器数据无损迁移至桌面数据根（含恢复点、扩展与回退）"
kind: "entry"
created_at: "2026-12-08T13:55:38+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0350_desktop_docker_data_migration"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "72953117f891fc2daf0a5494f091e0350f440fa1"
spec_source_sha: "54c01c8846bc1d45421914bffe27d9276835fa85"
depends_on: "t0177,t0349"
conflicts_with: ""
spec: "standalone_desktop_app"
note: "从 t0175 拆出：Docker 六卷/离线归档迁移、staging 原子切换、跨平台标记与回退"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- **源读取与安全解包（AC-0001/AC-0002）**：新增 `src/backend/cbrowser/next_core/docker_desktop_source.py`，支持离线冷备归档/目录与 Docker 四卷（`<prefix>-{state,storage,vault,artifacts}`）只读流式导出（`docker run --rm --user 0 --entrypoint tar -v ...:ro`，避开镜像默认 entrypoint 与非 root 权限阻塞；先校验容器未挂载源卷再导出）。解包/拷贝全程校验相对路径与符号链接 Containment，拦截越界软链并清理 `Singleton{Lock,Cookie,Socket}`，同时跳过 `auth/`、`engine-cache/` 与 `runtime/`。
- **完整性校验、原子分套切换与冲突收敛（AC-0001/AC-0002/AC-0003）**：新增 `src/backend/cbrowser/next_core/docker_desktop_staging.py` 与 `src/backend/cbrowser/next_core/docker_desktop_migration.py`。校验可选 `archive_manifest.json` SHA-256、`state_checkpoint.json` 与 `state_wal.jsonl` 逐行 CRC32（容忍 0B 空 `authoritative_state.sqlite3` 与最后一行断电半截尾帧，中间损坏立即拒绝）、`vault` 资产哈希与恢复点/Artifact 索引及目标磁盘余量；在目标父目录锁保护下于同文件系统临时目录组装并校验 staging，全部 `profiles` 运行态归一 `stopped` 且排除 `cbat_` 自动化令牌，记录 `migration_provenance.json`；默认 `--conflict-policy converge` 幂等跳过同 UUID、按名称合并分组并重分配冲突 `display_number`（`fail` 策略零写入拒绝）；通过 `.migration.journal.json` 四目录原子切换并在任何异常/信号/中断残留时完整回滚。
- **CLI、不可运行投影与文档（AC-0004）**：新增 `scripts/migrate_docker_to_desktop.py`（`migrate`/`export-archive`/`status`/`rollback`/`cleanup-source`，含 `--progress` 与 Docker 回退指引）；`control_server.py` 与 `schemas/openapi/cbrowser_v1.json` 新增 `unrunnable_on_host` / `unrunnable_reason` 可选字段并同步生成 `cbrowser_v1.d.ts`；`ProfileDetailPage.tsx` 新增 `profile-detail-platform-unrunnable` 警告横幅，`EnvironmentTable.tsx` 与 `EnvironmentCard.tsx` 同步消费该投影，保留 `windows` 环境的 `fingerprint_seed` 与全部数据不改写。
- **TDD 与门禁发现**：先红后绿编写单元测试、集成测试（含真实 `cbrowser-core:2.0.0` Docker 命名卷读写）与前端 Vitest 用例；全量门禁捕获一处 `test_t054_no_default_port_literal` 违例，已改为引用 `DEFAULT_HTTPS_PORT` 后复跑全绿。
- **Round 5 复审**：代码 PASS（1 minor `t0350_code_f0022` 转 t0355）、测试 PASS（零新增 finding）。索引未知键/类型校验属加固项，修复会使最终 PASS scope 失效且超出 review 轮次上限，故按规范立 draft follow-up。
- **Round 4 复审修复**：扩展目录与 Artifact 索引条目补必填字段校验，畸形清单统一 `MigrationIntegrityError`；Docker 卷流式导出的 stderr 改落临时文件并在 tar 流错误时并入异常信息，消除管道未排空的挂起风险；ENOSPC 用例补目标/归档零改动与残留断言；补 CLI `rollback` 运行中桌面 App 拒绝用例。
- **Round 3 复审修复**：`extract_archive_to_staging` 对 ENOSPC 不再包装为 `MigrationIntegrityError`，改为原样抛出让迁移层映射；补真实归档写入 ENOSPC 与目录源 ENOSPC 两条路径测试。恶意封存资产用例改用完整 `SealedAssetRecord` 并把哨兵放到真实危险路径，新增 `validate_sealed_asset_ref` 绝对/相对穿越单测；补 CLI `rollback` 持锁阻塞与陈旧 `.mig_*` 回收集成测试。
- **Round 2 复审修复**：封存资产索引只接受 `font_set`/`extension` 与单段安全 `asset_id`，verify 与 merge 双重 containment 校验，恶意索引无法 `rmtree` 宿主目录；checkpoint 的 `profile_id` 统一按安全单段校验并补恶意穿越回滚测试；解包 ENOSPC 分支补导入 `InsufficientDiskHeadroomError`；持锁启动时按 `.mig_*` 前缀回收 SIGKILL 残留；`rollback` 子命令与迁移共用 `flock`；索引 JSON 非对象形状统一映射 `MigrationIntegrityError`；目标已有实体时源全局设置差异写入 `settings_preserved_target` 冲突并在 guide 说明；清理源模块死 import、未用 logger 与 `excluded_paths` 字段。测试侧补名称/分组/代理 username/notes/locale/timezone/allow_extensions 断言、列表 `collection` 投影与 `EnvironmentCard` 徽标断言。
- **Round 1 复审修复**：代码复审 9 条、测试复审 3 条全部修复。迁移改为工作线程内轮询 `threading.Event` 取消并在切换前/切换中复核桌面 `runtime.json`，SIGTERM 实测返回 130 且零落盘；恢复点校验只认含 `manifest.json` 的 `rp-*`，`pre-reset-*` 不透明迁移；归档/目录/Docker 卷三路在解压前按逻辑体积预检磁盘余量并把 ENOSPC 映射为 `InsufficientDiskHeadroomError`；`export-archive` 临时目录落在输出同盘并预检 2 倍体积；journal `committed` 遗留由恢复路径回收；硬链接缺目标失败封闭；`cleanup-source` 拒绝仍被停止容器引用的卷。测试侧把 `auth`/`engine-cache` 真正打入归档、按 parent 与 `.desktop.mig_*` 前缀校验零残留，并补 `unrunnable_on_host` 字段驱动的前端详情与表格断言。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-08T22:40:27+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0350_code_f0001|important|已修|工作线程轮询取消事件，切换前与切换中复核；SIGTERM 实测 130 且未落盘|docker_desktop_source.py:57 / docker_desktop_migration.py:361 / tests/integration/test_t0350_docker_migration_e2e.py:192|
|t0350_code_f0002|critical|已修|仅校验含 manifest 的恢复点，`pre-reset-*` 作为不透明快照迁移|docker_desktop_staging.py:201 / tests/unit/test_t0350_docker_desktop_migration.py:403|
|t0350_code_f0003|important|已修|解压前按归档/目录/Docker 卷逻辑体积预检，ENOSPC 映射为磁盘余量错误|docker_desktop_source.py:362 / docker_desktop_migration.py:361|
|t0350_code_f0004|important|已修|切换前、逐目录切换后与提交前复核 runtime.json；rollback 同样拒绝运行中 App|docker_desktop_staging.py:405 / tests/unit/test_t0350_docker_desktop_migration.py:506|
|t0350_code_f0005|minor|已修|export 临时目录移至输出同盘并按 2 倍逻辑体积预检|docker_desktop_source.py:524|
|t0350_code_f0006|minor|已修|committed 遗留由恢复路径回收并记录 warning|docker_desktop_staging.py:378 / tests/unit/test_t0350_docker_desktop_migration.py:894|
|t0350_code_f0007|minor|已修|硬链接目标缺失改为 `MigrationIntegrityError`|docker_desktop_source.py:175 / tests/unit/test_t0350_docker_desktop_migration.py:442|
|t0350_code_f0008|minor|已修|cleanup-source 检测仍引用卷的停止容器并给出 `compose down` 指引|docker_desktop_source.py:605 / tests/unit/test_t0350_docker_desktop_migration.py:534|
|t0350_code_f0009|minor|已修|删除未使用的 `ensure_desktop_layout` import|docker_desktop_migration.py:17|
|t0350_test_f0001|important|已修|归档真实包含 auth/engine-cache，迁移前断言其在归档内；source-dir 同样覆盖|tests/unit/test_t0350_docker_desktop_migration.py:296|
|t0350_test_f0002|important|已修|按 parent 的 `.desktop.mig_*` 与 journal 校验零残留，并断言重复 rollback 为 False|tests/unit/test_t0350_docker_desktop_migration.py:652|
|t0350_test_f0003|minor|已修|新增 `unrunnable_on_host=true` 但平台可运行的前端详情与表格徽标断言|src/frontend/src/features/desktop/t0350_migration_unrunnable.test.tsx:211|

### Round 2 (2026-12-08T23:14:42+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0350_code_f0010|important|已修|补导入 `InsufficientDiskHeadroomError`，ENOSPC 分支映射为友好磁盘余量错误|docker_desktop_migration.py:427 / tests/unit/test_t0350_docker_desktop_migration.py:937|
|t0350_code_f0011|critical|已修|封存资产 kind 白名单、asset_id 单段校验与 verify/merge 双重 containment|docker_desktop_staging.py:63 / tests/unit/test_t0350_docker_desktop_migration.py:951|
|t0350_code_f0012|important|已修|checkpoint `profile_id` 统一安全校验，非法即失败封闭|docker_desktop_staging.py:43 / docker_desktop_migration.py:248 / tests/unit/test_t0350_docker_desktop_migration.py:974|
|t0350_code_f0013|minor|已修|目标已有实体时源设置差异记入 `settings_preserved_target` 冲突并在 guide 说明|docker_desktop_migration.py:306 / tests/unit/test_t0350_docker_desktop_migration.py:994|
|t0350_code_f0014|minor|已修|持锁启动时按 `.mig_*` 前缀回收 SIGKILL 残留 staging 目录|docker_desktop_staging.py:456 / tests/unit/test_t0350_docker_desktop_migration.py:1014|
|t0350_code_f0015|minor|已修|删除未用 import、logger 与 `excluded_paths` 字段|docker_desktop_source.py:1-24|
|t0350_code_f0016|minor|已修|`rollback` 子命令获取与迁移相同的 flock|scripts/migrate_docker_to_desktop.py:134|
|t0350_code_f0017|minor|已修|索引 JSON 顶层/条目形状校验统一抛 `MigrationIntegrityError`|docker_desktop_staging.py:190 / tests/unit/test_t0350_docker_desktop_migration.py:1034|
|t0350_test_f0004|minor|已修|补名称、分组 name/color、代理 username/notes、locale/timezone/allow_extensions 断言|tests/unit/test_t0350_docker_desktop_migration.py:289|
|t0350_test_f0005|minor|已修|补列表/collection 投影与 `EnvironmentCard` 徽标、禁用动作断言|tests/integration/test_t0350_docker_migration_e2e.py:102 / src/frontend/src/features/desktop/t0350_migration_unrunnable.test.tsx:335|

### Round 3 (2026-12-08T23:41:08+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0350_test_f0006|important|已修|归档提取器 ENOSPC 原样抛出，迁移层映射；补真实归档写入与目录源两条路径测试|docker_desktop_source.py:201 / tests/unit/test_t0350_docker_desktop_migration.py:937|
|t0350_test_f0007|minor|已修|恶意索引用例使用完整记录并指向真实危险目录，补资产引用穿越单测|tests/unit/test_t0350_docker_desktop_migration.py:984|
|t0350_test_f0008|minor|已修|补 CLI rollback 持锁阻塞与陈旧 `.mig_*` 回收集成测试|tests/integration/test_t0350_docker_migration_e2e.py:192|
|t0350_code_f0018|minor|已修|封存索引强制完整字段与非空 `content_sha256`，资产内容篡改必报哈希错误|docker_desktop_staging.py:193 / tests/unit/test_t0350_docker_desktop_migration.py:1014|
|t0350_code_f0019|minor|已修|Docker 卷 tar 流损坏/为空映射为 `MigrationError`，CLI 不再 traceback|docker_desktop_source.py:497 / tests/unit/test_t0350_docker_desktop_migration.py:1058|

### Round 4 (2026-12-09T00:11:41+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0350_code_f0020|minor|已修|扩展目录与 Artifact 索引强制必填字段，畸形清单统一 `MigrationIntegrityError`|docker_desktop_staging.py:243 / tests/unit/test_t0350_docker_desktop_migration.py:1201|
|t0350_code_f0021|minor|已修|Docker stderr 改落临时文件，tar 流错误携带 stderr 且不再有管道排空挂起|docker_desktop_source.py:38 / tests/unit/test_t0350_docker_desktop_migration.py:1085|
|t0350_test_f0009|minor|已修|ENOSPC 用例补归档哈希、目标零改动与残留断言|tests/unit/test_t0350_docker_desktop_migration.py:953|
|t0350_test_f0010|minor|已修|补 CLI rollback 运行中桌面 App 拒绝用例|tests/integration/test_t0350_docker_migration_e2e.py:230|

### Round 5 (2026-12-09T00:31:46+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0350_code_f0022|minor|遗留|索引条目未知键与字段类型校验加固转交 t0355（修复会改变 review scope，超出本轮上限）|t0355|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：AC-0001..AC-0004 全部满足，含离线归档与真实 Docker 命名卷端到端验证。
- 测试：`scripts/run_gates.sh` 全量门禁全绿通过（`check:api` 与 `requirements_check` 一致；`contract` 408 passed / 1 skipped；`unit` 738 cases = 737 parallel + 1 serial / 34 subtests；`integration` 28 passed；`design:lint` 0 error / 0 warning、`design:check` 一致；`frontend_test` 107 files / 830 passed；`frontend_build` + `verify_frontend_dist.py` 通过）；专项 `tests/unit/test_t0350_docker_desktop_migration.py` 33 passed、`tests/integration/test_t0350_docker_migration_e2e.py` 5 passed（含真实 Docker 命名卷迁移、CLI SIGTERM 中断回滚）及 `t0350_migration_unrunnable.test.tsx` 5 passed。
- 黑盒：通过 CLI `scripts/migrate_docker_to_desktop.py` 执行离线归档与真实 Docker 命名卷（`cbrowser-core:2.0.0`）迁移后直接以 `create_asgi_app(..., desktop_mode=True)` 启动桌面控制面，校验 HTTP 接口 `unrunnable_on_host`、`422 unsupported_platform` 与迁移恢复点可用，验证源卷容器读取完整一致；另以真实子进程验证迁移中 SIGTERM 返回 130 且目标零落盘。
- review：Round 1 代码 FAIL（1 critical + 3 important + 5 minor）与测试 FAIL（2 important + 1 minor）共 12 条、Round 2 代码 FAIL（1 critical + 2 important + 5 minor）与测试 PASS（2 minor）共 10 条、Round 3 代码 PASS（2 minor）与测试 FAIL（1 important + 2 minor）共 5 条、Round 4 代码 PASS（2 minor）与测试 PASS（2 minor）共 4 条全部修复；Round 5 代码 PASS（1 minor 遗留 t0355）与测试 PASS（零新增 finding），终检通过后收尾。
- AC 判定：见 `task.md` 行内打勾。

### 结果摘要

- 交付 Docker 单核四卷/离线冷备归档无损迁移至桌面数据根能力（含 `scripts/migrate_docker_to_desktop.py`、`docker_desktop_migration.py`、OpenAPI/控制面 `unrunnable_on_host` 投影及前端详情横幅），保持源卷只读不动并提供切回 Docker 指引。
- specs_index：`docs/specs/standalone_desktop_app.md` front matter `tasks` 已含 `t0350`。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。

- `docs/blueprint/domain.md`：记录 `unrunnable_on_host` / `unrunnable_reason` 投影规则与 `migration_provenance.json`。
- `docs/guides/desktop_app.md`：增补 Docker 迁移、并存隔离、回滚与切回 Docker 步骤。
- `docs/specs/standalone_desktop_app.md`：登记 `t0350` 迁移入口与 `unrunnable_on_host` 说明。
