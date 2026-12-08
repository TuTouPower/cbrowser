# Task review t0352（reviewer_focus: 测试）

- task：`t0352_chrome_host_readonly_exporter_cli`
- spec：`docs/tasks/t0352_chrome_host_readonly_exporter_cli/task.md`
- diff_anchor：`6a68ae5c4a8de726a7de934af82c4130136d7f62`
- target：`git diff 6a68ae5c4a8de726a7de934af82c4130136d7f62`
- round：1
- reviewed_at：2026-12-09T04:58:42+08:00

reviewed_scope: 0c6b6ea797654749

## Findings

### t0352_test_f0001 - WAL 与运行中 Chrome 一致性快照未真测（`_create_chrome_profile` 提前关闭连接自动清除了 `-wal`/`-shm`）

- 严重度：important
- 锚点：AC-0001（"对只读权限或运行中 Chrome 采用临时一致性快照（含 WAL），源 Chrome 目录内容、mtime 与锁文件全程零写入；无法取得一致性快照时中止并报 `db_locked` 或 `snapshot_inconsistent`"）
- 位置：`tests/unit/test_t0352_chrome_host_exporter.py:246-266`、`tests/unit/test_t0352_chrome_host_exporter.py:443-490`（`test_discovery_and_readonly_chmod_preserves_source_and_wal`，第 475 行 `# main + WAL row`）、`tests/integration/test_t0352_chrome_exporter_e2e.py:109, 370-396`
- 问题：`_create_chrome_profile(..., with_wal=True)` 在执行 `PRAGMA journal_mode=WAL` 并写入 `wal_ck` 后立即调用 `c_conn.close()`（第 266 行）。经实测复核，关闭最后一个 SQLite 连接会自动执行 WAL checkpoint 并删除 `Cookies-wal` 与 `Cookies-shm` 文件（`Before close: ['Cookies-shm', 'Cookies-wal', 'Cookies']` → `After close: ['Cookies']`）。因此单元测试 `test_discovery_and_readonly_chmod_preserves_source_and_wal`（声称 `# main + WAL row`）与集成测试 `test_exporter_submits_full_chrome158_bundle_to_live_import_port` 调用 `snapshot_sqlite_with_sidecars` 时，源目录中根本不存在任何 `-wal` / `-shm`（或 `-journal`）文件。同理，`test_real_chrome158_isolated_profile_discovery_and_extraction` 在调用 `run_export` 前已将两个 Chrome 进程终止退出。若 `snapshot_sqlite_with_sidecars` 遗漏 `-wal`/`-shm` 拷贝或损坏 sidecar 拼接逻辑，现行测试仍全部假绿通过。
- 建议：在单测中保持 WAL 写连接打开（或显式保留含未 checkpoint 事务的 `Cookies-wal`/`Cookies-shm` 与 `0555`/`0444` 只读目录），并在快照前断言源目录确实存在 `-wal`/`-shm`（且主库单独读取不含新写入行），快照后断言 WAL 行成功合并导出且源目录及锁文件零改动；集成测试补充 Chrome/SQLite 活跃 WAL 场景的一致性快照用例。

### t0352_test_f0002 - 缺失「未显式确认绝不静默读取 Keychain」用例（含加密类型的测试全数传入 `confirm_keychain=True`）

- 严重度：important
- 锚点：AC-0002（"系统钥匙串仅在导入加密类型（Cookie/密码）且用户显式确认后读取，不静默读取或后台重试；用户拒绝或钥匙串不可用时按类型报 `key_denied` 并可继续导出非加密类型；若勾选保存密码须有独立显式确认"）
- 位置：`tests/unit/test_t0352_chrome_host_exporter.py:467, 558-621, 674`、`tests/integration/test_t0352_chrome_exporter_e2e.py:172, 401`
- 问题：单元测试与集成测试中凡 `selected_types` 包含 `cookies` 或 `passwords` 的所有调用均显式传入了 `confirm_keychain=True`。`test_keychain_zero_default_single_read_denial_fallback_and_password_confirmation` 仅验证了「无加密类型时不读 Keychain」「`confirm_keychain=True` 且 provider 拒绝（`deny=True`）」「`confirm_keychain=True` + `confirm_passwords=False`」，完全未覆盖「包含 `cookies`/`passwords` 但 `confirm_keychain=False`」以及 `interactive=True` 下 `prompt_confirm` 拒绝或分别二次确认的场景。若 `build_import_bundle` 移除 `kc_confirmed` 门控并静默读取 Keychain，现行 13 条用例仍全部通过。
- 建议：在 `test_keychain_zero_default_single_read_denial_fallback_and_password_confirmation` 增加：（1）`selected_types=("cookies", "bookmarks", "local_storage")` 且 `confirm_keychain=False, interactive=False` 用例，断言 `kc.calls == 0`、`keychain_accessed is False`、`key_denied is True`、`cookies` 计为 `key_denied` 且非加密类型继续成功；（2）`interactive=True` 配合 `prompt_confirm` 桩覆盖同意/拒绝及密码独立二次确认提示分支。

### t0352_test_f0003 - 危险模式命中（纯存在性/计数断言与弱化断言）：除 Cookie 外 6 类导出数据类型未校验解码/解密载荷

- 严重度：important
- 锚点：AC-0003（"支持识别并按能力解密 Chrome Cookie 与保存密码，并提取 `localStorage`、`IndexedDB`、书签、可选历史与安全偏好生成带格式版本的 `ImportBundle`"）与危险模式（纯存在性断言、弱化断言）
- 位置：`tests/unit/test_t0352_chrome_host_exporter.py:475-488, 686-700`、`tests/integration/test_t0352_chrome_exporter_e2e.py:204-220, 407-412`
- 问题：
    1. 单元导出测试 `test_discovery_and_readonly_chmod_preserves_source_and_wal` 读取 `bundle.ndjson` 后仅校验了 `cookies` 键值和排除 `sync.sensitive_token`，对其余 6 类（`passwords`、`local_storage`、`indexed_db`、`bookmarks`、`history`、`preferences`）只断言 `imported` 计数（第 476-481 行）。尽管 `_create_chrome_profile` 构造了 `.log` 覆盖 `light -> dark`、tombstone 删除 `removed`、UTF-16LE `"标签": "中文🚀"`、V8 对象 `{"id": "k1", "tags": ["a"], "n": 42, "ok": True}` 及 `blacklisted_by_user=1` 密码过滤，但测试从未从 `bundle.ndjson` 验证任何解码后的键/值/用户名/明文密码；`test_snappy_v8_decoding_and_indexeddb_origin_helpers` 也仅对 `decode_blink_v8_value` 测了 NaN 报错而未验证任何正常 V8 对象解码结果。
    2. 集成测试 `test_exporter_submits_full_chrome158_bundle_to_live_import_port`（第 205、208-209、217-219 行）对 `local_storage`/`indexed_db` 仅断言 `len(injector.items[...]) == N`，对 `Login Data`/`History`/`Bookmarks` 仅做 `.is_file()` 存在性断言，且在所有投递记录均合法时仍将 `final_job.status` 弱化为 `in {COMPLETE, PARTIAL}`；`test_real_chrome158_isolated_profile_discovery_and_extraction`（第 409-412 行）仅断言 `imported >= 1 / >= 2` 而不验证实际提取出的 `real_ck`、LocalStorage 或 IndexedDB 内容。若实现写错解码字符串、漏掉墓碑覆盖或导出被拉黑密码，所有测试仍会通过。
- 建议：在单测解析 `bundle.ndjson` 逐类断言 `passwords`（`username` / `password == "pw_s3cr3t_!99"` 且排除 `should_not_appear`）、`local_storage`（`theme == "dark"`、`"removed"` 不存在、`"标签" == "中文🚀"`）、`indexed_db`（`name == "app_db"`、`store == "items"`、`key_path == "id"`、`records` 内容）、`bookmarks`、`history` 与安全偏好精确值；在集成测试收紧 `final_job.status == ImportJobStatus.COMPLETE` 并校验 `injector.items` 与目标库实际内容，同时在真实 Chrome 158 测试读取导出 `ImportBundle` 核对 `real_ck=v158_cookie_ok`、`theme=obsidian`、`zh=真实测试🚀` 与 `live_db` 记录。

### t0352_test_f0004 - 临时工作区内部子目录 `0700` 与临时明文文件 `0600` 权限完全无断言

- 严重度：important
- 锚点：AC-0004（"临时目录严格 `0700`、临时文件 `0600`，作业完成、失败或取消中断后自动清理"）与测试策略（"`0700`/`0600` 权限与信号取消清理断言"）
- 位置：`tests/unit/test_t0352_chrome_host_exporter.py:459-489, 719-745`、`tests/integration/test_t0352_chrome_exporter_e2e.py:150, 225, 252`
- 问题：全套新增测试仅在 `test_workspace_signal_cleanup_and_non_loopback_rejection` 第 741 行校验了顶层 `ws_root` 目录权限为 `0o700`；对于暂存过程中生成并存放明文敏感数据的 `bundle.ndjson` / `import_bundle.ndjson`、拷贝到暂存区的 `Cookies` / `Login Data` / `History` / `Bookmarks` / `Preferences` / LevelDB 文件，以及 `snapshot` / `local_storage_leveldb` / `indexed_db` 子目录，没有任何一处断言临时文件为 `0o600` 或内部子目录为 `0o700`（集成测试第 150、252 行的 `0o600` 仅为测试夹具自身的 `os.chmod` 准备）。若生产代码以默认 umask 写出 `0o644` 临时明文包或数据库副本，现行全部测试均无法捕获。
- 建议：在 `SecureSnapshotWorkspace` 上下文清理前遍历校验所有暂存子目录权限均为 `0o700`、所有快照副本与 `bundle.ndjson` 权限均为 `0o600`。

### t0352_test_f0005 - 错误路径脱敏、幂等键透传、并发漂移 `snapshot_inconsistent` 及部分 CLI 入口/参数覆盖缺口

- 严重度：minor
- 锚点：AC-0001 / AC-0003 / AC-0004 边界覆盖扩展（非阻断）
- 位置：`tests/unit/test_t0352_chrome_host_exporter.py:661-684, 697, 720-800`、`tests/integration/test_t0352_chrome_exporter_e2e.py:174, 246-247`、`tests/unit/test_cbrowser_agent_unified_cli.py:270-294`
- 问题：
    1. AC-0004 错误报告脱敏与边界覆盖：`test_cli_and_cbrowser_agent_chrome_import_no_secret_leak` 仅检验 `rc == 0` 成功路径，未验证 `decrypt_failed`、凭据登录失败或第 246-247 行令牌重放拒绝响应中不含明文密钥与 `raw_token`；未断言 `final_job.idempotency_key == "idemp_t0352_001"` 或同幂等键重复提交；`SIGTERM` 中断清理用例工作区内无已写出的 `0600` 暂存文件且未覆盖 `SIGINT`。
    2. AC-0001 / AC-0002 / AC-0003 异常组合与边界：`snapshot_sqlite_with_sidecars` / `snapshot_leveldb_dir` / `snapshot_optional_file` 在复制窗口文件并发变更（`pre != post`）触发 `snapshot_inconsistent` 未测；`build_import_bundle` 中 `decrypt_failed` 与有效记录混排计数、`schema_newer` 时非加密类型继续成功、以及 `MacosSecurityKeychainProvider` 包装 `/usr/bin/security` 失败/空输出边界尚未覆盖；`tests/unit/test_t0352_chrome_host_exporter.py:697` 使用 `pytest.raises(Exception)` 偏宽。
    3. CLI 参数与文档契约：`--target existing --profile-id`、省略 `--profile`（默认选 `last_used` / 重名歧义报错）、`--no-*` 排除参数及直接 `python3 -m cbrowser.chrome_exporter` 入口未显式覆盖；`tests/unit/test_cbrowser_agent_unified_cli.py` 未补充检查 `chrome-import` 在 `cbrowser-agent skill` 与 `SKILL.md` 中的契约输出。
- 建议：在修复上述 4 项阻断发现时顺带补齐错误路径脱敏校验、幂等键与非空工作区 `SIGINT` 清理、并发漂移 `snapshot_inconsistent`、`--target existing`、`LevelDbParseError` 精确异常断言及 `test_cbrowser_agent_unified_cli.py` 对 `chrome-import` 指南文本的断言。

## 结论

- 改测方向复核：无（本 task 仅新增 `tests/unit/test_t0352_chrome_host_exporter.py` 与 `tests/integration/test_t0352_chrome_exporter_e2e.py`，未修改既有测试文件中的断言或预期）。
- 本轮新发现：5 条（`t0352_test_f0001`~`f0004` 为 important，`t0352_test_f0005` 为 minor）。
- 实跑验证记录：在目标 worktree 根目录执行 `.scratch/gate_venv/bin/pytest -v tests/unit/test_t0352_chrome_host_exporter.py tests/integration/test_t0352_chrome_exporter_e2e.py tests/unit/test_cbrowser_agent_unified_cli.py`（13 passed）以及 `test_repo_hygiene.py` / `test_evidence_redaction.py` / `test_t0177_chrome_import*.py`（55 passed）；另独立以 Python `sqlite3` 验证 `_create_chrome_profile(..., with_wal=True)` 在 `close()` 后确会删除 `-wal`/`-shm`，并以真实 macOS Chrome `158.0.8127.108` 核对了 `build_import_bundle` 输出载荷。
- 未进表的提示：`tests/integration/test_t0352_chrome_exporter_e2e.py:308-311` 使用 `@pytest.mark.skipif` 判断 `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` 是否存在；经核对属于 macOS 宿主机外部应用可用性守卫，且本机 Chrome 158 存在并已实际执行通过，不记为跳过弱化。测试中对 Keychain 弹窗使用 `_FakeKeychainProvider` 桩替代，符合 spec「可测试性声明」。实施侧补充的 `docs/tasks/t0352_chrome_host_readonly_exporter_cli/evidence/verification.txt` 已查阅，仅覆盖非加密类型导出与非回环拒绝，未涵盖 WAL 或密码/Cookie 解密验收。
- 总体判断：存在 4 条阻断性测试缺口与假绿/弱化断言（假 WAL 覆盖、`confirm_keychain=False` 缺失、除 Cookie 外 6 类数据类型仅测计数/存在性、`0600` 临时文件权限无断言），4 条 AC 的测试侧打勾均不能成立，判定 FAIL。
- 系统性 follow-up：无（以上缺口均属 `t0352` 测试套件自身待补全项；真实 Keychain GUI 交互已由 spec 登记至 `t0353` `[deploy]`）。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。`chmod a-w` 零修改及 `lockf`/`flock` 锁检测与损坏库 `snapshot_inconsistent` 已实跑复验，但 `with_wal=True` 因提前 `close()` 自动清除了 `-wal`/`-shm` 导致 WAL 快照为假绿（`t0352_test_f0001`）。
- AC-0002：TICK-VOID，re_verified。非加密类型零读取与 `confirm_passwords=False` 独立确认（桩替代 Keychain 符合可测试性声明）已复验，但含加密类型的用例均传入 `confirm_keychain=True`，未验证无显式确认时不静默读取 Keychain（`t0352_test_f0002`）。
- AC-0003：TICK-VOID，re_verified。Cookie 加解密与 `v11`/`v20`/`schema_newer` 错误码有真实载荷验证，但其余 6 类（密码、localStorage、IndexedDB、书签、历史、偏好）仅断言计数或 `.is_file()`，未核验解密/解码内容（`t0352_test_f0003`）。
- AC-0004：TICK-VOID，re_verified。成功输出脱敏、工作区 `ws_root` 的 `0700`、SIGTERM 清理与单次令牌回环投递重放拒绝已复验，但全套件没有任何针对临时快照/bundle 文件 `0600` 权限的断言（`t0352_test_f0004`）。

coverage = 4 / 4

verdict: FAIL

## Round 2 (2026-12-09T05:15:01+08:00)

- round：2
- reviewed_at：2026-12-09T05:15:01+08:00

reviewed_scope: bafb17bba89e4fa1

## Findings

### t0352_test_f0006 - Round 2 重写 Keychain 用例时删失了「`confirm_keychain=True` 但 `confirm_passwords=False`」的独立密码确认负向测试

- 严重度：important
- 锚点：AC-0002（"若勾选保存密码须有独立显式确认"）与危险模式（删测试）
- 位置：`tests/unit/test_t0352_chrome_host_exporter.py:655-770`（`test_keychain_zero_default_explicit_confirmation_interactive_and_subprocess_provider`）
- 问题：Round 2 重写 `test_keychain_zero_default_explicit_confirmation_interactive_and_subprocess_provider` 时，将 Round 1 原有的「`selected_types=("cookies", "passwords"), confirm_keychain=True, confirm_passwords=False` 时仅导出 `cookies`、将 `passwords` 拒为 `key_denied`」子用例替换为了全部返回 `True` 的 `interactive=True, prompt_confirm=_prompt_yes_yes` 用例（第 707-734 行）。经扫描 `tests/unit/test_t0352_chrome_host_exporter.py` 与 `tests/integration/test_t0352_chrome_exporter_e2e.py`，当前所有选择 `passwords` 的用例均传入了 `confirm_passwords=True` 或恒返 `True` 的 `prompt_confirm`（没有任何用例传入 `confirm_passwords=False` 或在交互模式下拒绝密码二次确认）。若生产代码把保存密码确认逻辑误改为复用 `confirm_keychain`（跳过独立二次确认），现行全部测试仍会通过。
- 建议：在 `test_keychain_zero_default_explicit_confirmation_interactive_and_subprocess_provider` 中恢复 `selected_types=("cookies", "passwords"), confirm_keychain=True, confirm_passwords=False` 用例（断言 `kc.calls == 1`、`passwords_confirmed is False`、`cookies.imported == 1`、`passwords.reasons == {REASON_KEY_DENIED: 1}` 且导出 bundle 中不含 `passwords` 记录），并补充 `interactive=True` 下 `prompt_confirm` 同意 Keychain 但拒绝密码二次确认的场景。

### 前轮 finding 复核

- `t0352_test_f0001`：已消除。`_create_chrome_profile(..., with_live_wal=open_wal)` 现在保持连接打开并禁止 `wal_autocheckpoint`（`tests/unit/test_t0352_chrome_host_exporter.py:238-260`），单测与集成测试均显式断言源 `Cookies-wal` 非空存在并在 `chmod 0555/0444` 只读期间完整合并导出 `wal_ck` 与 `v20.example`；独立以 Python `sqlite3` 验证未关闭连接前主库 `Cookies` 仅含 `sid`，`wal_ck` 仅存于 `Cookies-wal`，确认 WAL 拷贝路径真可失败且真实有效。另已新增 `test_snapshot_inconsistent_on_concurrent_mutation_and_locked_leveldb`（第 601-653 行）覆盖并发修改漂移触发 `snapshot_inconsistent`。
- `t0352_test_f0002`：核心缺口已消除，但触发回归删测（见 `t0352_test_f0006`）。`test_keychain_zero_default_explicit_confirmation_interactive_and_subprocess_provider`（第 680-734 行）已补齐 `confirm_keychain=False, interactive=False` 请求 `cookies` 时 `kc_no_confirm.calls == 0`、`key_denied` 及继续导出非加密类型，并覆盖了 `interactive=True` 双重 `prompt_confirm` 与 `MacosSecurityKeychainProvider` 的 `subprocess.run` 边界桩测；但重写过程误删了 Round 1 原有的 `confirm_keychain=True, confirm_passwords=False` 负向保护，已在 `t0352_test_f0006` 单独阻断。
- `t0352_test_f0003`：已消除。`test_discovery_live_wal_readonly_chmod_full_7_types_and_permissions`（第 497-557 行）现在逐条比对 `bundle.ndjson` 中全部 7 类导出载荷（含密码明文/用户名及排除黑名单记录、LocalStorage 的 `.log` 覆写与墓碑删除与 UTF-16LE `"标签":"中文🚀"` 与扩展/分区过滤、IndexedDB V8 解码对象、书签、历史与偏好）；集成测试（第 189-240 行）收紧为 `ImportJobStatus.COMPLETE` 并逐项校验 `injector.items` 与落盘 SQLite/JSON；真实 Chrome 158 用例（第 464-481 行）亦改为解析 `real_bundle.ndjson` 断言精确 `real_ck`、LocalStorage、IndexedDB 与历史记录。
- `t0352_test_f0004`：已消除。`test_discovery_live_wal_readonly_chmod_full_7_types_and_permissions`（第 489-495 行）在清理前遍历 `ws.root.rglob("*")` 逐项断言全部目录权限 `0o700`、全部暂存快照文件及 `bundle.ndjson` 权限 `0o600`。
- `t0352_test_f0005`：核心项已补齐（`minor`）。已补充：`test_t0352_chrome_exporter_e2e.py:190, 252-274, 296, 345-349` 覆盖 `--target existing`、令牌重放 403 响应不含 `raw_token`、`idempotency_key` 与 CLI 重复幂等返回同 `job_id`；`test_t0352_chrome_host_exporter.py:601-626, 754-769, 805-831, 872-973` 覆盖并发变更 `snapshot_inconsistent`、混合 `decrypt_failed` 计数、非空工作区 `SIGINT`/`SIGTERM` 清理、`all_failed` 跳过上传、空令牌与交互缺失目录报错、`MacosSecurityKeychainProvider` 边界测；`tests/unit/test_cbrowser_agent_unified_cli.py:278, 290` 已同步断言 `cbrowser-agent chrome-import` 契约。残留低优先扩展：`test_t0352_chrome_host_exporter.py:867` 仍用 `pytest.raises(Exception)`、错误输出未针对口令/解密 Canary 做失败路径扫描、以及 `--no-*` / 省略 `--profile` / 直接 `python3 -m cbrowser.chrome_exporter` 入口可再补细（均属可选扩展，不阻断）。

### 改测方向复核

无；`tests/unit/test_cbrowser_agent_unified_cli.py:278, 290` 为新增两条对新子命令 `chrome-import` 在 `skill` 与 `SKILL.md` 中的契约断言，未修改任何既有断言或迁就实现。`tests/unit/test_t0352_chrome_host_exporter.py` 中对 Round 1 `confirm_passwords=False` 子用例的删失已作为 `t0352_test_f0006` 指出。

### 本轮新发现

1 条 important（`t0352_test_f0006`）。

### 实跑验证记录

- `.scratch/gate_venv/bin/pytest -v tests/unit/test_t0352_chrome_host_exporter.py tests/integration/test_t0352_chrome_exporter_e2e.py tests/unit/test_cbrowser_agent_unified_cli.py tests/unit/test_repo_hygiene.py` → 21 passed（含真实 macOS Google Chrome `158.0.8127.108` 提取测试，未跳过）。
- 独立以 Python `sqlite3` 验证 `_create_chrome_profile(..., with_live_wal=conns)` 保持连接时主库 `Cookies` 仅含 `['sid']`，`wal_ck` 仅在 `Cookies-wal` 中。
- `docs/tasks/t0352_chrome_host_readonly_exporter_cli/evidence/verification.txt` 已核对：记录 Round 2 黑盒实跑结果（`INJECTED_VERIFIED` 含完整 `local_storage` 与 `indexed_db` 载荷、`READONLY_CHMOD_555_PRESERVED=True`、`KEYCHAIN_ZERO_DEFAULT`、`NON_LOOPBACK_REJECT`）。

## 结论

- 前轮 finding 复核：`t0352_test_f0001`、`t0352_test_f0003`、`t0352_test_f0004` 已消除；`t0352_test_f0002` 原报告点已修补但重写过程误删 `confirm_passwords=False` 独立密码确认负向测试（转记 `t0352_test_f0006`）；`t0352_test_f0005` 核心项已补齐。
- 改测方向复核：无迁就实现的改测；`tests/unit/test_cbrowser_agent_unified_cli.py` 仅增补 `chrome-import` 指南断言；Round 2 删失 `confirm_passwords=False` 子用例记为 `t0352_test_f0006`。
- 本轮新发现：1 条 important（`t0352_test_f0006`）。
- 未进表的提示：`test_t0352_chrome_exporter_e2e.py:360-363` 的 `@pytest.mark.skipif` 仅在宿主缺失 Google Chrome 时触发，本机 Chrome 158 存在并实跑通过；`test_t0352_chrome_host_exporter.py:867` 的 `pytest.raises(Exception)` 可顺带收敛为 `LevelDbParseError`；`--no-*` 排除参数、省略 `--profile` 自动选择与直接 `python3 -m cbrowser.chrome_exporter` 入口仍属可选覆盖扩展。
- 总体判断：Round 1 四项重大缺口中 WAL、全 7 类载荷校验及 `0700`/`0600` 权限均已高质量修复并通过实跑，但因重写 Keychain 测试时删失了「勾选密码未独立确认被拒」测试（`t0352_test_f0006`），AC-0002 测试保护不完整，本轮判定 FAIL。
- 系统性 follow-up：无（恢复 `confirm_passwords=False` 与交互拒绝密码二次确认用例即可）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。单测与集成测试均保持活跃 WAL 连接验证 `Cookies-wal` 未合并前即只读快照提取 `wal_ck` 且源目录 `0555/0444` 零改动，并覆盖 `lockf`/`flock` `db_locked` 与并发变更/损坏库 `snapshot_inconsistent`。
- AC-0002：TICK-VOID，re_verified。已验证 `confirm_keychain=False` 不静默读 Keychain（真实弹窗按可测试性声明由桩替代）及交互双重同意，但 Round 2 删除了 `confirm_keychain=True, confirm_passwords=False` 与拒绝密码二次确认的负向用例，无法验证密码独立显式确认约束（`t0352_test_f0006`）。
- AC-0003：TICK-VALID，re_verified。单测、回环 ASGI 集成测试与真实 Chrome 158 用例均逐项断言全部 7 类解密/解码精确载荷及 `schema_newer`、`decrypt_failed`、`unsupported_type` 混排计数。
- AC-0004：TICK-VALID，re_verified。清理前校验全量暂存目录 `0700` 与快照/bundle 文件 `0600`，验证非空工作区 `SIGINT`/`SIGTERM` 清理、输出/失败回执脱敏、非回环拒绝及一次性令牌/幂等键重复投递。

coverage = 4 / 4

verdict: FAIL

## Round 3 (2026-12-09T05:20:51+08:00)

- round：3
- reviewed_at：2026-12-09T05:20:51+08:00

reviewed_scope: acb0fe2f547da542

## Findings

本轮无新增 finding。

### 前轮 finding 复核

- `t0352_test_f0006`：已消除。`tests/unit/test_t0352_chrome_host_exporter.py:736-803` 已恢复并强化 3 组密码独立确认负向用例：
    1. 用例 `3b`（第 736-760 行）：`selected_types=("cookies", "passwords")`、`confirm_keychain=True, confirm_passwords=False, interactive=False`，断言 `kc_pw_off.calls == 1`、`s_off.passwords_confirmed is False`、`cookies` 导出 1 条而 `passwords` 计为 `{REASON_KEY_DENIED: 1}`，且读取 `bpath_off` 确认包含 `cookie_s3cr3t_val` 但不含 `pw_s3cr3t_!99`。
    2. 用例 `3c`（第 762-780 行）：仅选 `("passwords",)` 且 `confirm_keychain=True, confirm_passwords=False`，断言 `kc_pw_only_deny.calls == 0`、`keychain_accessed is False` 及 `passwords` 计为 `{REASON_KEY_DENIED: 1}`。
    3. 用例 `3d`（第 782-803 行）：`interactive=True` 下 `prompt_confirm` 依次返回 `[False, True]`（拒绝密码二次确认但允许读取 Keychain），断言 `kc_inter_partial.calls == 1`、`passwords_confirmed is False`、`cookies` 导出 1 条、`passwords` 拒为 `key_denied` 且 `pw_s3cr3t_!99` 未写入 `bpath_ip`。
- 前轮其余发现状态维持不变：`t0352_test_f0001`、`t0352_test_f0002`（含本次闭环）、`t0352_test_f0003`、`t0352_test_f0004` 均已消除；`t0352_test_f0005`（`minor`）核心项已补齐且 `tests/unit/test_t0352_chrome_host_exporter.py:937` 已同步收敛为 `pytest.raises(LevelDbParseError)`。

### 改测方向复核

无；本轮仅在 `tests/unit/test_t0352_chrome_host_exporter.py` 增补 AC-0002 独立密码确认负向用例并收敛第 937 行异常断言类型，未修改任何既有断言或迁就实现。

### 本轮新发现

0 条。

### 实跑验证记录

- `.scratch/gate_venv/bin/pytest -v tests/unit/test_t0352_chrome_host_exporter.py tests/integration/test_t0352_chrome_exporter_e2e.py tests/unit/test_cbrowser_agent_unified_cli.py tests/unit/test_repo_hygiene.py` → 21 passed（含真实 macOS Google Chrome `158.0.8127.108` 提取测试及路径卫生守卫，全部通过）。

## 结论

- 前轮 finding 复核：`t0352_test_f0001`、`t0352_test_f0002`、`t0352_test_f0003`、`t0352_test_f0004`、`t0352_test_f0006` 全部已消除；`t0352_test_f0005`（`minor`）核心项已补齐且第 937 行已收敛为 `LevelDbParseError`。
- 改测方向复核：无。
- 本轮新发现：0 条。
- 未进表的提示：仅留少量可选覆盖扩展（错误输出针对口令/解密 Canary 的失败路径扫描、`--no-*` 排除参数、省略 `--profile` 自动选择与直接 `python3 -m cbrowser.chrome_exporter` 入口），均不阻断。
- 总体判断：所有 blocking finding 已消除，4 条 AC 的测试覆盖与断言真实可信且全量复跑通过，本轮判定 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。单测与集成测试保持活跃 WAL 连接验证 `Cookies-wal` 未合并前即只读快照提取 `wal_ck` 且源目录 `0555/0444` 零改动，覆盖 `lockf`/`flock` `db_locked` 与并发变更/损坏库 `snapshot_inconsistent`。
- AC-0002：TICK-VALID，re_verified。已验证非加密类型零读取、`confirm_keychain=False` 不静默读 Keychain（真实弹窗按可测试性声明由桩替代）、交互双重确认以及 `confirm_passwords=False`/交互拒绝密码二次确认时仅导出 `cookies` 并将 `passwords` 拒为 `key_denied`。
- AC-0003：TICK-VALID，re_verified。单测、回环 ASGI 集成测试与真实 Chrome 158 用例均逐项断言全部 7 类解密/解码精确载荷及 `schema_newer`、`decrypt_failed`、`unsupported_type` 混排计数。
- AC-0004：TICK-VALID，re_verified。清理前校验全量暂存目录 `0700` 与快照/bundle 文件 `0600`，验证非空工作区 `SIGINT`/`SIGTERM` 清理、输出/失败回执脱敏、非回环拒绝及一次性令牌/幂等键重复投递。

coverage = 4 / 4

verdict: PASS
