---
tid: "t0356"
slug: "migrated_linux_profile_compat"
title: "修复 Linux Chrome Profile 迁移后的启动崩溃与 Cookie 登录态丢失"
kind: "bug"
created_at: "2026-12-09T01:06:53+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0356_migrated_linux_profile_compat"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "6a68ae5c4a8de726a7de934af82c4130136d7f62"
spec_source_sha: "6a68ae5c4a8de726a7de934af82c4130136d7f62"
depends_on: "t0350"
conflicts_with: ""
spec: "standalone_desktop_app"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-09T01:57:56+08:00 | promoted: draft -> todo (review_level=full)
- 复现修正：逐项删除 `Local State`、`Preferences`、`Secure Preferences`、`Sessions`、`Session Storage` 仍复现 SIGTRAP；二分到 `Default/Sync Data`，仅删除该目录后完整 Linux profile（含上述文件、扩展与站点数据）在 macOS Chromium 稳定运行。此前“最小集合仅 Cookies+Bookmarks”的结论是误判。
- 实现：`sanitize_migrated_profile_tree` 只移除 `Default/Sync Data` 并写入 `.cbrowser_migration_profile.json`；迁移复制 profile 后调用；`repair_migrated_profiles` 在桌面 bootstrap 按 `state/migration_provenance.json` 对未标记 profile 一次性修复，已标记/未登记 profile 不动。
- 真机：原始 Linux profile 备份经清洗后以宿主 macOS 启动参数运行，加载 `example.com`，进程存活 15 秒以上，无 SIGTRAP。证据 `evidence/verification.txt`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-09T02:20:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0356_code_f0001|important|已修|删除失败抛错且不写标记，避免假阳性永久跳过|src/backend/cbrowser/next_core/migrated_profile_repair.py:55|
|t0356_code_f0002|important|已修|逐 profile 捕获失败并返回 repaired/failed/skipped 报告|src/backend/cbrowser/next_core/migrated_profile_repair.py:135|
|t0356_code_f0003|important|已修|恢复点落盘后按 provenance 再次清洗活动 profile|src/backend/cbrowser/next_core/control_server.py:1944|
|t0356_code_f0004|important|已修|清洗移到复制分支之后，所有新迁移 profile 无条件写标记|src/backend/cbrowser/next_core/docker_desktop_migration.py:288|
|t0356_code_f0005|minor|已修|provenance 非对象时直接返回空报告|src/backend/cbrowser/next_core/migrated_profile_repair.py:106|
|t0356_code_f0006|minor|已修|桌面日志在 bootstrap 前初始化，修复日志落盘|src/backend/cbrowser/next_core/cli.py:262|
|t0356_code_f0007|minor|已修|清洗/修复抽到中性模块，消除 bootstrap 与 staging 延迟循环依赖|src/backend/cbrowser/next_core/migrated_profile_repair.py:1|
|t0356_test_f0001|minor|已修|新增测试与证据文件执行 git add -N|tests/unit/test_t0356_migrated_profile_compat.py|
|t0356_test_f0002|minor|已修|IndexedDB 写入真实文件并纳入保留哈希|tests/unit/test_t0356_migrated_profile_compat.py:42|
|t0356_test_f0003|minor|已修|未登记/已标记 profile 改为整树哈希与 marker 断言|tests/unit/test_t0356_migrated_profile_compat.py:124|
|t0356_test_f0004|important|已修|补孤儿目标目录与源 profile 从未启动两条迁移测试|tests/unit/test_t0356_migrated_profile_compat.py:150|

Round 1 共 11 finding，全部已修并重跑单测与真机验证；旧 AC 打勾先撤回后重新勾选。

### Round 2 (2026-12-09T02:35:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0356_test_f0005|important|已修|证据文件去除开发者家目录绝对路径，仓库卫生扫描恢复通过|docs/tasks/t0356_migrated_linux_profile_compat/evidence/verification.txt|

Round 2 测试复核其余 4 条旧 finding 均确认已修；全量 `tests/unit` 750 passed / 34 subtests passed。

### Round 3 (2026-12-09T02:58:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0356_code_f0008|important|已修|存在性改用 lstat，父目录不可读时抛错而非当作“不存在”，不写假标记|src/backend/cbrowser/next_core/migrated_profile_repair.py:55|
|t0356_code_f0009|minor|已修|删除未用的 `_Marker`/导入，profile id 校验复用单一实现|src/backend/cbrowser/next_core/docker_desktop_staging.py:52|
|t0356_code_f0010|minor|已修|迁移路径把 `ProfileSanitizeError` 包装为 `MigrationIntegrityError`，CLI 不再输出裸 traceback|src/backend/cbrowser/next_core/docker_desktop_migration.py:293|

Round 3 修复后：`test_t0356` 13 passed，全量 `tests/unit` 751 passed / 34 subtests passed；真机 probe 重跑通过。

Round 3 复核结论：代码 PASS、测试 PASS，`review_scope=ok`，`ac_review=ok`。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`test_t0356_migrated_profile_compat.py` 13 passed；`tests/unit` 全量 751 passed / 34 subtests passed
- 黑盒：真实 macOS Chromium `145.0.7632.109.2` 加载原始 Linux profile 副本，`example.com` 标题正确，进程存活 ≥15s 无 SIGTRAP；原始输出见 `evidence/verification.txt`
- review：Round 1–3 共 14 finding 全部已修；Round 3 代码/测试复核 PASS（0 新 finding）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
