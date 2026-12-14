---
tid: "t0352"
slug: "chrome_host_readonly_exporter_cli"
title: "macOS 宿主 Chrome Profile 只读快照与解密导出 CLI"
kind: "entry"
created_at: "2026-12-08T13:55:39+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0352_chrome_host_readonly_exporter_cli"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "6a68ae5c4a8de726a7de934af82c4130136d7f62"
spec_source_sha: "6a68ae5c4a8de726a7de934af82c4130136d7f62"
depends_on: "t0177"
conflicts_with: ""
spec: "chrome_data_import"
note: "从 t0177 拆出：宿主侧 Chrome profile 发现、钥匙串授权、只读快照、解密与导入包构建"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 新增宿主机只读导出与解析模块：
    - `src/backend/cbrowser/chrome_host_crypto.py`：单次 Keychain 读取接口（`MacosSecurityKeychainProvider`）、PBKDF2-HMAC-SHA1（`saltysalt` / `1003` 次）派生及进程内 AES-128-CBC 解密（`cryptography.hazmat` 与 macOS `libSystem.dylib` `CCCrypt`），原生缓冲使用后原地 `wipe_bytearray` / `ctypes.memset` 清零；显式校验 `v10` 前缀与 `Cookies` v24 的 32 字节 `SHA256(host_key)` 域摘要，拒绝 `v11`/`v20` 为 `unsupported_type`，摘要/填充失败报 `decrypt_failed`。
    - `src/backend/cbrowser/chrome_host_leveldb.py`：纯 Python 只读 LevelDB 读取器，完整支持 `.ldb` SSTable（含 Snappy 字面量与回指解压）、`.log` WAL 分片事务及序列号墓碑覆盖；解析 `Local Storage/leveldb` 与 `IndexedDB/*.indexeddb.leveldb`（含 Blink/V8 `0xFE` 12 字节尾部偏移头、对齐填充、对象与数组）。
    - `src/backend/cbrowser/chrome_host_snapshot.py`：只读发现 macOS Chrome Profiles，建立 `0700` 隔离临时工作区与 `0600` 私密文件（退出及 `SIGINT`/`SIGTERM` 自动清理，含 `atexit.unregister`），检测跨进程 `flock(LOCK_EX)` 与 POSIX `fcntl(F_WRLCK)` 写锁，同步拷贝 SQLite 附属文件（`-wal`/`-shm`/`-journal`）与 LevelDB 目录并执行 `PRAGMA integrity_check`，锁争用或并发漂移返回明确 `db_locked`/`snapshot_inconsistent` 与关闭 Chrome 重试提示。
    - `src/backend/cbrowser/chrome_exporter.py`：统一 CLI 逻辑与回环投递器（通过 `DEFAULT_HTTPS_PORT` / `DEFAULT_IMPORT_PORT` 引用单源端口并强校验仅允许回环目标），实现「未选择加密类型零触碰 Keychain、仅选加密类型后显式确认读 1 次 Keychain、密码须额外二次确认」契约，产出带版本 `ImportBundle` v1 NDJSON 并以 `X-Import-Token` 文件或管理员口令文件提交，同时接入 `cbrowser-agent chrome-import {discover,export}`。
- 同步更新 `docs/specs/chrome_data_import.md`、`docs/guides/chrome_import.md`、`src/backend/cbrowser/agent_executor/cli.py`、`src/backend/cbrowser/agent_executor/skill_guide.py` 与 `assets/skills/cbrowser-agent/SKILL.md`，补充单测 `tests/unit/test_t0352_chrome_host_exporter.py`、集成与真实 Chrome 158 测试 `tests/integration/test_t0352_chrome_exporter_e2e.py` 及黑盒证据 `docs/tasks/t0352_chrome_host_readonly_exporter_cli/evidence/verification.txt`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-09T05:05:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0352_code_f0001|important|已修|通过 `ExportBuildSummary.passwords_confirmed` 将 `--interactive` 密码二次确认传至 `submit_import_bundle`|`src/backend/cbrowser/chrome_exporter.py` `_authorize_encrypted_key` / `run_export`|
|t0352_code_f0002|important|已修|信号中断清理后跳过不存在的 `bundle_path` 末尾 `chmod`，避免 `FileNotFoundError` 遮蔽信号退出|`src/backend/cbrowser/chrome_exporter.py` `build_import_bundle`|
|t0352_code_f0003|important|已修|`discover_chrome_profiles` 捕获 `OSError` 并纳入 `handle_cli_args` 统一结构化 JSON 退出|`src/backend/cbrowser/chrome_host_snapshot.py` / `chrome_exporter.py`|
|t0352_code_f0004|minor|已修|`extract_local_storage` 过滤非 `http(s)` 与带 `^` 分区 StorageKey 条目|`src/backend/cbrowser/chrome_host_leveldb.py` `extract_local_storage`|
|t0352_code_f0005|minor|已修|`_extract_indexed_db` 与 `extract_indexed_db_root` 先校验 web origin 目录名再快照解析|`src/backend/cbrowser/chrome_exporter.py` / `chrome_host_leveldb.py`|
|t0352_code_f0006|minor|已修|零记录且存在失败时中止投递并标记 `submit_skipped_reason=no_records_exported`|`src/backend/cbrowser/chrome_exporter.py` `run_export`|
|t0352_code_f0007|minor|已修|空 `--import-token-file` / `--password-file` 显式报 `key_denied`，不隐式回退|`src/backend/cbrowser/chrome_exporter.py` `_resolve_import_token`|
|t0352_code_f0008|minor|已修|CLI 文档与 `SKILL.md` 的 `--target new` 示例补充 `--direct-egress-confirmed`|`skill_guide.py` / `SKILL.md`|
|t0352_code_f0009|minor|已修|删除 5 处未用导入并拆分全部 CC ≥ 15 新增/修改函数|`chrome_host_leveldb.py` / `chrome_host_snapshot.py` / `chrome_exporter.py` / `agent_executor/cli.py`|
|t0352_test_f0001|important|已修|改用未关闭 WAL 连接保持 `-wal`/`-shm` 在盘并核验 `wal_ck` 抽取与源文件零修改|`tests/unit/test_t0352_chrome_host_exporter.py` / `tests/integration/test_t0352_chrome_exporter_e2e.py`|
|t0352_test_f0002|important|已修|补齐 `confirm_keychain=False` 零触碰、`key_denied` 降级及 `interactive=True` 双次确认用例|`tests/unit/test_t0352_chrome_host_exporter.py` / `tests/integration/test_t0352_chrome_exporter_e2e.py`|
|t0352_test_f0003|important|已修|全部 7 类数据类型均精确断言明文值与结构，去除 `in {COMPLETE, PARTIAL}` 及 `>=` 弱化断言|`tests/unit/test_t0352_chrome_host_exporter.py` / `tests/integration/test_t0352_chrome_exporter_e2e.py`|
|t0352_test_f0004|important|已修|在工作区销毁前遍历断言全部子目录 `0o700` 与全部暂存/`bundle.ndjson` 文件 `0o600`|`tests/unit/test_t0352_chrome_host_exporter.py`|
|t0352_test_f0005|minor|已修|补齐并发漂移、非空工作区 `SIGINT`/`SIGTERM`、混合失败计数、`KeychainProvider` 桩测、幂等重放与 `SKILL.md` 契约断言|`tests/unit/test_t0352_chrome_host_exporter.py` / `test_t0352_chrome_exporter_e2e.py` / `test_cbrowser_agent_unified_cli.py`|

### Round 2 (2026-12-09T05:19:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0352_test_f0006|important|已修|补回 `confirm_keychain=True, confirm_passwords=False`、仅密码未确认零读 Keychain 及交互二次确认拒绝路径，并收紧 `LevelDbParseError` 断言|`tests/unit/test_t0352_chrome_host_exporter.py`|

### Round 3 (2026-12-09T05:22:00+08:00)

Round 3 零 finding（`review_code.md` 与 `review_test.md` 均已 `verdict: PASS`，`reviewed_scope: acb0fe2f547da542`）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`bash scripts/run_gates.sh` 全部退出码 0（`contract` 408 passed / 1 skipped；`unit` 748 parallel + 1 serial passed；`integration` 30 passed；`design:lint` / `design:check` / `check:api` / `frontend_test` 107 files 830 passed / `frontend:build` / `verify:dist` 通过）
- 黑盒：见 [`evidence/verification.txt`](evidence/verification.txt)（隔离 Chrome `158.0.8127.108` `chmod 0555/0444` 源目录 270 文件零修改，非加密导出零读取 Keychain，`cbrowser-agent chrome-import export` 成功回环投递且 `local_storage` / `indexed_db` 载荷精确一致，非回环 URL 显式拒绝 `invalid_source`）
- review：`full` 级独立双路评审 Round 3 通过（[`review_code.md`](review_code.md) 与 [`review_test.md`](review_test.md) 均为 `PASS`，`reviewed_scope: acb0fe2f547da542`）
- AC 判定：见 `task.md` 行内打勾（`AC-0001..AC-0004` 全部 `TICK-VALID`）

### 结果摘要

- 交付宿主机 Chrome 只读导出模块、统一 `cbrowser-agent chrome-import` 入口及 `docs/guides/chrome_import.md` 指南，全量门禁与 Chrome 158 黑盒自验通过。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。

- `docs/specs/chrome_data_import.md` 已登记 `t0352` 并在本次更新导出器 CLI 契约；`docs/guides/chrome_import.md` 已新增操作与兼容性说明。
