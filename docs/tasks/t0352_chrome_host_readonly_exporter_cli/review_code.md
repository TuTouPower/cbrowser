# Task review t0352（reviewer_focus: 代码）

- task：`t0352_chrome_host_readonly_exporter_cli`
- spec：`docs/tasks/t0352_chrome_host_readonly_exporter_cli/task.md`
- diff_anchor：`6a68ae5c4a8de726a7de934af82c4130136d7f62`
- target：`git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62`
- round：1
- reviewed_at：2026-12-09T05:01:16+08:00

## Findings

### t0352_code_f0001 - 交互式二次确认保存密码后提交参数缺失 `include_passwords=true`

- 严重度：important
- 锚点：行为缺陷（AC-0002 / AC-0003 端到端交互路径：以 `--include-passwords --interactive` 且未传 `--confirm-passwords` 运行并在终端二次确认后，导出包包含明文密码但控制面静默按 `not_requested` 跳过全部密码）
- 位置：`src/backend/cbrowser/chrome_exporter.py:511-522`、`src/backend/cbrowser/chrome_exporter.py:692-693`、`src/backend/cbrowser/chrome_exporter.py:748-765`
- 问题：`build_import_bundle` 通过局部变量 `confirmed_passwords` 记录 `--interactive` 提示得到的二次确认结果，并将解密后的 `passwords` 记录写入 `ImportBundle` 与本地摘要；但 `run_export` 调用 `submit_import_bundle(bundle_path, options)` 时未传递该动态确认状态，而 `submit_import_bundle` 第 692 行仅检查 `options.confirm_passwords`。当用户按指南通过交互 prompt 确认导出密码时，上传请求缺少 `include_passwords=true`，导致控制面 `ChromeImportEngine._type_skip_reason`（`src/backend/cbrowser/next_core/chrome_import.py:621-622`）将所有密码记为 `not_requested` 跳过，本地导出摘要却报告 `imported > 0`。
- 建议：在 `ExportBuildSummary` 增加 `passwords_confirmed: bool` 字段（或由 `run_export` 显式透传确认布尔值），使 `submit_import_bundle` 依据本次导出真实确认结果设置 `query_params["include_passwords"] = "true"`。

### t0352_code_f0002 - `build_import_bundle` 退出清理 `finally` 在信号删除目录后执行 `os.chmod` 触发 `FileNotFoundError`

- 严重度：important
- 锚点：行为缺陷（AC-0004 信号中断清理路径：在构建 `ImportBundle` 期间收到 `SIGINT` 或 `SIGTERM` 时，临时目录已被删除，但退栈进入 `finally` 抛出未捕获 `FileNotFoundError`，掩盖信号退出语义）
- 位置：`src/backend/cbrowser/chrome_exporter.py:607-609`、`src/backend/cbrowser/chrome_host_snapshot.py:207-211`
- 问题：`SecureSnapshotWorkspace._on_signal` 在收到 `SIGINT`/`SIGTERM` 时先调用 `self.cleanup()` 删除整个 `self.root`（包含 `bundle_path`），再抛出 `KeyboardInterrupt` / `SystemExit(128 + signum)`。若信号在 `build_import_bundle` 打开 `fd` 后抵达，退栈执行第 607-609 行 `finally` 在 `os.close(fd)` 之后无条件调用 `os.chmod(bundle_path, 0o600)`，实测对已删除路径抛出 `FileNotFoundError(2, 'No such file or directory')`，既掩盖原本的 `KeyboardInterrupt`/`SystemExit(143)`，也会逃逸 `src/backend/cbrowser/agent_executor/cli.py:824-827` 的 `except KeyboardInterrupt:` 捕获。
- 建议：移除第 609 行对路径的 `os.chmod`（`open_private_file` 创建时已设 `0o600`），或在 `os.close(fd)` 前改用 `os.fchmod(fd, 0o600)`。

### t0352_code_f0003 - 交互模式未传 `--profile` 且 Chrome 目录不可用时未捕获 `ChromeSnapshotError`

- 严重度：important
- 锚点：行为缺陷（错误处理与 CLI 错误契约不一致：在缺失/空/无权限 Chrome 目录执行 `cbrowser-agent chrome-import export --interactive` 且未传 `--profile` 时直接抛出堆栈崩溃，而非输出 JSON 错误码并退出 2）
- 位置：`src/backend/cbrowser/chrome_exporter.py:894-896`、`src/backend/cbrowser/chrome_exporter.py:920-928`、`src/backend/cbrowser/chrome_host_snapshot.py:122`
- 问题：`handle_cli_args` 在 `discover` 分支（第 880-883 行）与非交互 `export` 执行（第 920-928 行）均捕获 `ChromeSnapshotError` 并输出 `{"error": exc.reason, "detail": ...}` 返回 `2`；但第 894-896 行在 `--interactive` 提前调用 `discover_chrome_profiles` 位于 `try` 块之外，遇到缺失或空目录直接以未捕获异常崩溃。同时 `discover_chrome_profiles` 第 122 行调用 `root.iterdir()` 未捕获 `PermissionError`/`OSError`，目录无读权限时同样逃逸为裸异常。
- 建议：将第 894-896 行并入第 920-928 行的 `try ... except (ChromeSnapshotError, ExporterError)` 块（或提前同类捕获返回 `2`），并在 `discover_chrome_profiles` 中把 `root.iterdir()` 的 `OSError` 包装为 `ChromeSnapshotError(reason=REASON_INVALID_SOURCE)`。

### t0352_code_f0004 - `extract_local_storage` 未过滤非 `http(s)` 来源及分区 `StorageKey`

- 严重度：minor
- 锚点：`docs/specs/chrome_data_import.md:34`（扩展存储不在导入范围）及与 `CoordinatorCdpInjector` 协议兼容
- 位置：`src/backend/cbrowser/chrome_host_leveldb.py:290-305`、`src/backend/cbrowser/chrome_host_leveldb.py:323`
- 问题：IndexedDB 解析已通过 `origin_from_idb_dir_name` 限制仅保留 `http`/`https` 来源，但 `extract_local_storage` 对所有 `b"_<origin>\x00..."` 键不校验来源 scheme 即导出，真实 Chrome 中常见的 `devtools://devtools`、`chrome-extension://...` 或带 `^` 的第三方分区 `StorageKey` 会被原样打包并在控制面 `Page.navigate` 阶段触发 `inject_failed`。
- 建议：在 `extract_local_storage` 中校验 `origin` 仅接受合法 `http://`/`https://` 来源（排除含 `^` 分区后缀或非 `http(s)` scheme），对不支持的存储键跳过或归类为 `unsupported_type`。

### t0352_code_f0005 - `_extract_indexed_db` 对扩展等非 `http(s)` IndexedDB 目录先拷贝且记为 `invalid_source`

- 严重度：minor
- 锚点：可观测性与 `docs/specs/chrome_data_import.md:34`
- 位置：`src/backend/cbrowser/chrome_exporter.py:471-475`、`src/backend/cbrowser/chrome_host_leveldb.py:497-501`
- 问题：真实 Chrome Profile 常含内置或已装扩展的 `chrome-extension_<id>_0.indexeddb.leveldb` 目录；`_extract_indexed_db` 先无差别执行 `snapshot_leveldb_dir`（若扩展目录持有 `LOCK` 会中断导出），随后 `extract_indexed_db_dir` 因 `origin_from_idb_dir_name` 返回 `None` 计入 `invalid_source` 失败数，污染正常 profile 的导出统计。
- 建议：在 `_extract_indexed_db` 拷贝前先校验 `origin_from_idb_dir_name(child.name)`，对非 `http(s)` 扩展目录直接跳过（或按策略记 `unsupported_type`）。

### t0352_code_f0006 - 全部类型导出失败（`record_count == 0`）时仍向 `--target new` 提交空包

- 严重度：minor
- 锚点：AC-0002 / `docs/specs/chrome_data_import.md:73`（失败不得残留新建环境）
- 位置：`src/backend/cbrowser/chrome_exporter.py:748-765`、`src/backend/cbrowser/next_core/chrome_import.py:265-270`
- 问题：若仅选择加密类型（如 `cookies`）且遭遇 `key_denied` 或全部条目解密失败，`build_import_bundle` 会写出仅含 header、无任何记录的 `ImportBundle`（`record_count == 0`）。`run_export` 在 `submit=True` 时仍将其上传至控制面，由于导出侧失败统计不随包体传递，控制面将其视作 `complete` 并新建绑定一个空环境，同时消耗一次性 `cimp_` 令牌。
- 建议：当 `options.submit` 为真、`build_summary.record_count == 0` 且存在 `failed > 0` 的类型时，短路跳过上传并返回 `submitted=False`（CLI 返回非 0 退出码）。

### t0352_code_f0007 - 空 `--import-token-file` 静默回退到管理员登录路径

- 严重度：minor
- 锚点：CLI 凭据参数语义一致性
- 位置：`src/backend/cbrowser/chrome_exporter.py:631-636`、`src/backend/cbrowser/chrome_exporter.py:702-710`
- 问题：显式传入 `--import-token-file` 但文件内容为空时，`_resolve_import_token` 返回 `None`，`submit_import_bundle` 静默回退走 `_admin_login`，在非交互环境报出 `missing --import-token-file or --password-file` 而非指出 token 文件为空。
- 建议：当 `options.import_token_file is not None` 且读取内容为空串时直接抛出 `ExporterError("import token file is empty", reason=REASON_KEY_DENIED)`。

### t0352_code_f0008 - `SKILL.md` 与 `skill_guide.py` 的 `--target new` 示例缺少必填出口参数

- 严重度：minor
- 锚点：文档与实现/控制面契约一致性（`src/backend/cbrowser/next_core/chrome_import.py:418-422`）
- 位置：`assets/skills/cbrowser-agent/SKILL.md:125`、`src/backend/cbrowser/agent_executor/skill_guide.py:60`
- 问题：两处示例均以默认 `--target new`（`--name "Chrome-Default"`）导出却未传 `--direct-egress-confirmed` 或 `--proxy-id`，直接复制执行会被控制面以 `egress_choice_required` 拒绝（而 `docs/guides/chrome_import.md:39` 已正确包含 `--direct-egress-confirmed`）。
- 建议：在两处示例命令中补齐 `--direct-egress-confirmed`（或标注 `--proxy-id <id>`）。

### t0352_code_f0009 - 新增核心函数圈复杂度 `>= 15` 且存在未使用导入

- 严重度：minor
- 锚点：圈复杂度标准（`>= 15` 且本 task 新建/增分支）与死代码规范
- 位置：`src/backend/cbrowser/chrome_exporter.py:17,34,51,55,173,260,484,664`、`src/backend/cbrowser/chrome_host_leveldb.py:12,184,421,497`、`src/backend/cbrowser/chrome_host_snapshot.py:97,315,384`、`src/backend/cbrowser/agent_executor/cli.py:678`
- 问题：以下函数 AST McCabe 圈复杂度达到或超过 15：`extract_indexed_db_dir`（CC=39）、`build_import_bundle`（CC=30）、`_read_v8_item`（CC=26）、`_extract_cookies`（CC=25）、`submit_import_bundle`（CC=21）、`discover_chrome_profiles`（CC=19）、`_extract_passwords`（CC=18）、`snapshot_leveldb_dir`（CC=18）、`_read_wal_log_file`（CC=17）、`snapshot_sqlite_with_sidecars`（CC=17），以及本 task 新增分支的 `_run_control_subcommand`（CC=46）。此外存在 5 个未使用导入：`chrome_exporter.py` 的 `Iterable`（L17）、`default_chrome_user_data_dir`（L34）、`REASON_DB_LOCKED`（L51）、`REASON_SNAPSHOT_INCONSISTENT`（L55），以及 `chrome_host_leveldb.py` 的 `REASON_DECRYPT_FAILED`（L12）。
- 建议：按职责拆分子步骤辅助函数（例如将 `build_import_bundle` 的授权/Keychain 逻辑与提取循环分离，将 `extract_indexed_db_dir` 的元信息扫描与记录解析拆分），并清理 5 处未使用导入。

## 结论

- 本轮新发现：9 条（critical 0，important 3，minor 6）
- 未进表的提示：
    - 文件过大（已达阈值且由本 task 新建或净增，按规范不进 finding 表）：
        - `src/backend/cbrowser/chrome_exporter.py`：944 行（实现源码 ≥ 800 行，建议按提取器 / 提交器 / CLI 拆分）
        - `src/backend/cbrowser/agent_executor/cli.py`：831 行（实现源码 ≥ 800 行且本 task 净增 26 行）
        - `src/backend/cbrowser/chrome_host_leveldb.py`：601 行（实现源码 ≥ 400 行）
        - `src/backend/cbrowser/chrome_host_snapshot.py`：459 行（实现源码 ≥ 400 行）
        - `tests/unit/test_t0352_chrome_host_exporter.py`：800 行（测试源码 ≥ 600 行）
    - 圈复杂度 `>= 10` 且 `< 15` 提示：`_extract_history`（`chrome_exporter.py:318`, CC=14）、`handle_cli_args`（`chrome_exporter.py:871`, CC=13）、`snappy_decompress`（`chrome_host_leveldb.py:56`, CC=13）、`_extract_preferences`（`chrome_exporter.py:411`, CC=11）、`read_leveldb_live_entries`（`chrome_host_leveldb.py:241`, CC=10）、`_detect_chrome_version`（`chrome_host_snapshot.py:77`, CC=10）、`resolve_chrome_profile`（`chrome_host_snapshot.py:151`, CC=10）。
- 总体判断：主体只读快照、v10 解密、LevelDB/IndexedDB 解析与回环流式投递架构清晰且已通过真实 Chrome 158 与活 ASGI 服务端验证，但存在 3 条 `important` 阻塞缺陷（交互式密码确认未透传控制面、信号清理时 `os.chmod` 触发 `FileNotFoundError`、交互式发现未纳入错误捕获），修复并复审前不可合并。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `chrome_host_snapshot.py` 只读打开、`flock`/`fcntl` 探锁、sidecar 拷贝与 `PRAGMA integrity_check`，并在 `chmod 0555/0444` 树、WAL 库、持锁子进程与真实 Chrome 158 测试中复跑通过（仅交互模式缺少错误包装已单列为 `t0352_code_f0003`）。
- AC-0002：TICK-VALID，re_verified。核查 `build_import_bundle` 与 `chrome_host_crypto.py` 实现非加密类型零触碰 Keychain、单次读取即置零、`key_denied` 回退非加密导出及密码独立二次确认，并复跑相关单测通过（交互确认未透传至提交参数已单列为 `t0352_code_f0001`）。
- AC-0003：TICK-VALID，re_verified。核查 Cookie（v24 32B 域摘要、`v10`/`v11`/`v20` 判定）、密码、LocalStorage、IndexedDB（Snappy + V8 解码）、书签、历史与安全偏好提取逻辑及 `schema_newer`/单条失败统计，与 `next_core/chrome_import*` 契约对齐且集成测试通过。
- AC-0004：TICK-VALID，re_verified。核查 `0700`/`0600` 权限控制、进程内解密、无命令行/环境变量/日志明文回显、仅回环提交与幂等键/一次性令牌投递，且隐私与仓库卫生测试全通过（信号退栈 `finally` 误调 `os.chmod` 崩溃已单列为 `t0352_code_f0002`）。

coverage = 4 / 4

reviewed_scope: 0c6b6ea797654749

verdict: FAIL

## Round 2 (2026-12-09T05:16:02+08:00)

- diff_anchor：`6a68ae5c4a8de726a7de934af82c4130136d7f62`
- target：`git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62`

### Findings

无（本轮新发现 0 条；Round 1 全部阻塞与非阻塞 finding 均已通过代码实核消除）。

### 结论

- 前轮 finding 复核：
    - `t0352_code_f0001`：已消除。`ExportBuildSummary` 新增 `passwords_confirmed`（`src/backend/cbrowser/chrome_exporter.py:132, 536`），`run_export` 将其透传至 `submit_import_bundle(..., include_passwords=build_summary.passwords_confirmed)`（L847-851），`_build_import_query_params` 据此写入 `include_passwords=true`（L757-758）。
    - `t0352_code_f0002`：已消除。`build_import_bundle` 的 `finally` 块先安全关闭 `fd`，再以 `if bundle_path.exists():` 与 `except FileNotFoundError: pass` 保护 `os.chmod`（`src/backend/cbrowser/chrome_exporter.py:660-668`）；复核 `SIGTERM` 退栈返回干净退出码 `143` 且无残留。
    - `t0352_code_f0003`：已消除。`handle_cli_args` 已将交互式 `discover_chrome_profiles` 纳入 `try ... except (ChromeSnapshotError, ExporterError)` 块返回结构化 JSON 与退出码 `2`（`src/backend/cbrowser/chrome_exporter.py:981-1017`），`_collect_profile_candidates` 亦将 `root.iterdir()` 的 `OSError` 包装为 `ChromeSnapshotError(reason=REASON_INVALID_SOURCE)`（`src/backend/cbrowser/chrome_host_snapshot.py:104-110`）。
    - `t0352_code_f0004`：已消除。`extract_local_storage` 已跳过带 `^` 分区标记及非 `http://`/`https://` 的来源键（`src/backend/cbrowser/chrome_host_leveldb.py:304-306`）。
    - `t0352_code_f0005`：已消除。`_extract_indexed_db` 与 `extract_indexed_db_root` 均在快照/解析前按 `origin_from_idb_dir_name` 过滤非 `http(s)` 目录（`src/backend/cbrowser/chrome_exporter.py:489-490`、`src/backend/cbrowser/chrome_host_leveldb.py:639-640`）。
    - `t0352_code_f0006`：已消除。`run_export` 在 `record_count == 0` 且存在 `failed > 0` 时跳过上传并置 `submit_skipped_reason="no_records_exported"`（`src/backend/cbrowser/chrome_exporter.py:840-845`）。
    - `t0352_code_f0007`：已消除。`_resolve_import_token` 与 `_admin_login` 对空凭据文件显式抛出 `ExporterError(..., reason=REASON_KEY_DENIED)`（`src/backend/cbrowser/chrome_exporter.py:694-698, 707-711`）。
    - `t0352_code_f0008`：已消除。`assets/skills/cbrowser-agent/SKILL.md:125` 与 `src/backend/cbrowser/agent_executor/skill_guide.py:59` 已补充 `--direct-egress-confirmed`。
    - `t0352_code_f0009`：已消除。AST 实测 `chrome_exporter.py`、`chrome_host_crypto.py`、`chrome_host_leveldb.py`、`chrome_host_snapshot.py` 全部函数及 `src/backend/cbrowser/agent_executor/cli.py` 本 task 触及函数（`_dispatch_*`、`_run_control_subcommand`）圈复杂度均 `< 15`，且 5 个文件未使用导入均为 `0`（`cli.py` 中 `_run_step` CC=31、`_run_action_mode` CC=16 属未改动存量函数）。
- 本轮新发现：0 条
- 未进表的提示：
    - 文件过大（已达阈值且由本 task 新建或净增，按规范不进 finding 表）：
        - `src/backend/cbrowser/chrome_exporter.py`：1033 行（实现源码 ≥ 800 行，建议后续按提取/提交/CLI 拆模块）
        - `src/backend/cbrowser/agent_executor/cli.py`：845 行（实现源码 ≥ 800 行且本 task 净增）
        - `src/backend/cbrowser/chrome_host_leveldb.py`：644 行（实现源码 ≥ 400 行）
        - `src/backend/cbrowser/chrome_host_snapshot.py`：475 行（实现源码 ≥ 400 行）
        - `tests/unit/test_t0352_chrome_host_exporter.py`：1026 行（测试源码 ≥ 600 行）
    - 圈复杂度 `>= 10` 且 `< 15` 提示：`_extract_history`（`chrome_exporter.py:333`, CC=14）、`_authorize_encrypted_key`（`chrome_exporter.py:518`, CC=14）、`handle_cli_args`（`chrome_exporter.py:960`, CC=13）、`snappy_decompress`（`chrome_host_leveldb.py:55`, CC=13）、`_collect_idb_metadata`（`chrome_host_leveldb.py:550`, CC=12）、`_cookie_row_to_record`（`chrome_exporter.py:175`, CC=11）、`_extract_passwords`（`chrome_exporter.py:287`, CC=11）、`_extract_preferences`（`chrome_exporter.py:426`, CC=11）、`submit_import_bundle`（`chrome_exporter.py:764`, CC=11）、`discover_chrome_profiles`（`chrome_host_snapshot.py:119`, CC=11）、`_copy_leveldb_files_once`（`chrome_host_snapshot.py:396`, CC=11）、`_dispatch_profiles`（`cli.py:695`, CC=11），及 CC=10 辅助函数若干。
- 总体判断：Round 1 全部 9 条代码 finding 均已彻底修复，新拆分的辅助函数未引入回归且全部新增/改动函数圈复杂度均降至 15 以下，相关单元、真实 Chrome 158 集成、统一 CLI 与仓库卫生测试 26 项全部复跑通过，满足合入要求。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `chrome_host_snapshot.py` 只读探锁/sidecar 快照、`discover_chrome_profiles` 目录异常包装与 `handle_cli_args` 交互式错误捕获，且 `chmod 0555/0444`、WAL、锁争用与真实 Chrome 158 测试复跑通过。
- AC-0002：TICK-VALID，re_verified。核查 `_authorize_encrypted_key` 与 `run_export` 实现非加密零触碰 Keychain、单次读取置零、`key_denied` 降级与交互/参数双路径密码确认透传，复跑全部授权与确认单测通过。
- AC-0003：TICK-VALID，re_verified。核查 Cookie/密码/LocalStorage（含非 `http(s)` 与分区键过滤）/IndexedDB（前置目录过滤+Snappy/V8 解码）/书签/历史/偏好抽取及 `schema_newer`/单条失败统计，并通过 live ASGI 集成测试与真实 Chrome 158 抽取验证。
- AC-0004：TICK-VALID，re_verified。核查 `0700`/`0600` 沙箱、进程内解密、无明文回显/命令行泄漏、`finally` 信号退栈安全清理、回环/幂等键/一次性令牌投递及全失败短路逻辑，26 项单元/集成/仓库卫生测试全通过。

coverage = 4 / 4

reviewed_scope: bafb17bba89e4fa1

verdict: PASS

## Round 3 (2026-12-09T05:20:52+08:00)

- diff_anchor：`6a68ae5c4a8de726a7de934af82c4130136d7f62`
- target：`git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62`

### Findings

无（本轮仅核对测试与任务文档增补后的回归稳定性；新发现 0 条）。

### 结论

- 前轮 finding 复核：Round 1 全部 finding（`t0352_code_f0001`~`t0352_code_f0009`）已在 Round 2 实核消除；本轮对照 `git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62 -- src/ assets/ docs/guides/ docs/specs/` 确认实现代码与交付文档较 Round 2 零改动，全部修复保持完整有效，无回归引入。
- 本轮新发现：0 条
- 未进表的提示：
    - 文件过大（已达阈值且由本 task 新建或净增，按规范不进 finding 表）：
        - `src/backend/cbrowser/chrome_exporter.py`：1033 行（实现源码 ≥ 800 行）
        - `src/backend/cbrowser/agent_executor/cli.py`：845 行（实现源码 ≥ 800 行且本 task 净增）
        - `src/backend/cbrowser/chrome_host_leveldb.py`：644 行（实现源码 ≥ 400 行）
        - `src/backend/cbrowser/chrome_host_snapshot.py`：475 行（实现源码 ≥ 400 行）
        - `tests/unit/test_t0352_chrome_host_exporter.py`：1096 行（测试源码 ≥ 600 行）
    - 圈复杂度 `>= 10` 且 `< 15` 提示：同 Round 2，全部新增/改动函数均 `< 15`。
- 总体判断：Round 2 审查通过后的实现代码与规范/指南文档未发生任何回归变更，复跑全部 26 项相关单元、集成与仓库卫生测试全通过，满足合入要求。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `src/` 较 Round 2 零改动，`chrome_host_snapshot.py` 与 `handle_cli_args` 只读快照/锁检测/交互错误处理保持不变，只读 `chmod`、WAL、持锁与真实 Chrome 158 集成测试复跑全通过。
- AC-0002：TICK-VALID，re_verified。核查 `_authorize_encrypted_key` 与 `run_export` 保持不变，非加密零触碰 Keychain、单次读取置零、`key_denied` 降级与双路径密码确认透传复跑通过。
- AC-0003：TICK-VALID，re_verified。核查 Cookie/密码/LocalStorage/IndexedDB/书签/历史/偏好抽取、`v10`/`v11`/`v20` 与 `schema_newer` 逻辑保持不变，live ASGI 集成与真实 Chrome 158 测试复跑通过。
- AC-0004：TICK-VALID，re_verified。核查 `0700`/`0600` 沙箱、进程内解密、无明文泄漏、`finally` 信号安全退栈及回环/令牌/幂等投递逻辑保持不变，相关单测及仓库卫生测试复跑全通过。

coverage = 4 / 4

reviewed_scope: acb0fe2f547da542

verdict: PASS
