# Task review t0177（reviewer_focus: 测试）

- task：`t0177_chrome_profile_import_binding`
- spec：`docs/specs/chrome_data_import.md`
- diff_anchor：`274b3bc108f619edba1c3cd21e6074b61542346d`
- target：`git diff 274b3bc108f619edba1c3cd21e6074b61542346d`
- round：1
- reviewed_at：2026-12-08T17:26:34+08:00

## Findings

### t0177_test_f0001 - existing 回滚测试无效：抑制 `_rollback` 后仍全绿

- 严重度：important
- 锚点：AC-0004「`existing` 回滚到导入前完整状态」
- 位置：`tests/unit/test_t0177_chrome_import.py:343`（`test_failure_injection_rolls_back_existing_profile`）、`tests/unit/test_t0177_chrome_import.py:520`（`test_cancel_during_injection_rolls_back_and_releases_fence`）
- 问题：把 `ChromeImportEngine._rollback` 运行时替换为 no-op 后，这两个测试仍全部通过（实测）。断言无法区分「已回滚」与「未回滚」：
    - `sentinel.txt` 在 stage 克隆里就存在，回滚前后都在；
    - existing 模式的 `Cookies` 走 CDP 注入，离线阶段不写，回滚与否都不存在该文件；
    - `fingerprint_seed`、binding、`active_sandboxes` 均不受回滚影响。
        失败用例的包实际向 stage 写入了 `Bookmarks`/`History`/`Preferences`/`Login Data`，但测试一条都没断言。当前实现回滚是正确的（正常运行后这些文件确实不存在，已实测），但 AC-0004 的回滚条款在本 task 中没有任何有效证据。取消用例的包只含 `local_storage`（CDP 类型），离线阶段根本不写数据，更加无法验证回滚。
- 建议：失败/取消后断言 stage 写入的 `Default/Bookmarks`、`Default/History`、`Default/Preferences`、`Default/Login Data` 不存在；或预置与原包不同的 `Bookmarks` 内容并断言恢复为原内容；同时断言 `report.restore_point_id` 非空。

### t0177_test_f0002 - `CoordinatorCdpInjector` 零覆盖，localStorage/IndexedDB 写入路径全靠 Fake

- 严重度：minor
- 锚点：AC-0003「目标引擎可读可用」
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:830`（`CoordinatorCdpInjector`）；`tests/unit/test_t0177_chrome_import.py:28`、`tests/integration/test_t0177_chrome_import_api.py:27`
- 问题：两套测试都用 FakeInjector 替换生产 `CoordinatorCdpInjector`，`Network.setCookie`、`DOMStorage.setDOMStorageItem`、`Runtime.evaluate` + `_indexed_db_script`、`Browser.close` 清理没有任何测试执行。真实引擎回读已按 task.md 可测试性声明交由 `t0353` AC-0004 [deploy] 覆盖，故不阻断；但 injector 的命令构造与错误映射完全可以用假 bridge（真正的系统边界）单测，当前为零覆盖，`d0058` 判定为最脆弱的 IndexedDB/localStorage 注入链在本 task 内无任何回归保护。
- 建议：用假 bridge 单测 `CoordinatorCdpInjector.apply` 三类记录，断言发出的 CDP 方法/参数与 `_indexed_db_script` 输出；`_close_browser` 断言 `Browser.close` 与 `stop_profile` 被调用。

### t0177_test_f0003 - 并发围栏只测 import-vs-import，未测启停/删除/reset

- 严重度：minor
- 锚点：AC-0004「与启停/删除/reset/重复导入并发时不并发写同一数据目录」
- 位置：`tests/unit/test_t0177_chrome_import.py:384`；`src/backend/cbrowser/next_core/control_server.py:1002`、`src/backend/cbrowser/next_core/control_server.py:1391`
- 问题：`test_concurrent_imports_are_fenced_per_environment` 只验证导入进行中第二次导入返回 `target_not_stopped`。新增的 `profile_lifecycle_lock` 被 import、delete、reset 共用（start/stop 也走同一 `_profile_lock`），但没有测试验证 import 进行中 delete/reset/start/stop 被串行化或被拒。AC 明确列了这些并发对象。
- 建议：增加一个测试：导入阻塞在注入阶段时调用 delete/reset/start，断言其等待锁或按预期拒绝，且数据目录不被并发写。

### t0177_test_f0004 - `binding_policy=create` 与导入后 `type_counts` 未覆盖

- 严重度：minor
- 锚点：AC-0005「仅显式参数允许另建」「各类型计数」
- 位置：`tests/unit/test_t0177_chrome_import.py:308`、`tests/unit/test_t0177_chrome_import.py:561`
- 问题：只测了 `binding_policy="rebind"`（`:326`），同源另建的 `create` 分支无任何测试。binding 的 `type_counts`/`last_imported_at` 只在手工构造的 `ImportSourceBinding`（`:574`）中断言，没有验证一次真实 import 后 binding 记录的类型计数与最后导入时间。
- 建议：加 `binding_policy="create"` 用例断言同源生成第二个环境；导入成功后断言 `get_import_binding(pid).type_counts` 与报告一致。

### t0177_test_f0005 - existing 用例请求 history/passwords 却不断言结果

- 严重度：minor
- 锚点：AC-0003「历史追加」「可选密码正确写入」
- 位置：`tests/unit/test_t0177_chrome_import.py:210`
- 问题：`test_existing_import_preserves_identity_and_type_semantics` 传入 `include_history=True`、`include_passwords=True`，但只断言 bookmarks/identity/未包含类型；没有断言 `Default/History` 追加了 bundle 行、`Default/Login Data` 存在。历史追加语义在整个 task 中无测试（新环境只断言 `count(*)==1`，不涉及追加）。
- 建议：预置一条历史，导入后断言原行 + bundle 行共存；断言 `Default/Login Data` 有对应 login 行。

### t0177_test_f0006 - 脱敏测试未覆盖日志、错误响应与 Artifact

- 严重度：minor
- 锚点：AC-0007「明文 Cookie、密码与密钥不出现在日志、错误响应、API 响应、状态检查点/WAL 与 Artifact」
- 位置：`tests/unit/test_t0177_chrome_import.py:413`
- 问题：`test_redaction_keeps_secrets_out_of_state_wal_and_reports` 只检查 job dict、binding、checkpoint、WAL。日志、失败路径的错误响应体、Artifact 均未扫描。AC-0007 明确列出这些面，且失败路径（`logger.exception`）是更可能泄露的路径。
- 建议：用 `caplog` 捕获一次失败导入并断言无 secret；断言错误响应体与 Artifact catalog 不含 secret。

### t0177_test_f0007 - CSRF 负向用例缺失

- 严重度：minor
- 锚点：AC-0007「管理员鉴权/CSRF」
- 位置：`tests/integration/test_t0177_chrome_import_api.py:181`
- 问题：未认证只用「无 cookie」验证，未验证「有效会话但缺失/错误 `x-csrf-token`」被拒。AC-0007 单独列了 CSRF。
- 建议：带有效 session cookie、不带 `x-csrf-token` 提交导入，断言 403。

## 结论

- 前轮 finding 复核：Round 1，无前轮。
- 改测方向复核：无。diff 只新增 `tests/unit/test_t0177_chrome_import.py` 与 `tests/integration/test_t0177_chrome_import_api.py`，未修改任何既有测试，不存在「迁就实现」的改测。
- 本轮新发现：7 条（1 important + 6 minor）。
- 未进表的提示：桌面模式（`container_mode=False`，macOS 密码路径）无测试，按 spec 由 `t0353` 真机覆盖；`test_large_bundle_is_streamed_in_chunks` 约 450KB/4000 条，属「分块上传」而非真正大包，未证明不 OOM；缺失 `format` 字段的包未测（只测 version=99）。
- 总体判断：FAIL。`t0177_test_f0001` 使 AC-0004 的 existing 回滚条款无有效测试证据（抑制 `_rollback` 仍全绿），属未解决的 important。
- 系统性 follow-up：无，可在本 task 内修复测试。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言新环境 ID 与独立目录；`test_existing_import_preserves_identity_and_type_semantics` 断言 ID/名称/seed/平台保留；`test_running_target_is_rejected` 拒绝 running；`test_bundle_header_rejects_unsupported_version_without_side_effects` 拒绝 version 99 且无副作用。
- AC-0002：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言 seed 区间/来源注入、平台=源、字体集绑定、默认 stopped 与风险码；`test_new_import_requires_egress_choice_and_font_set` 断言缺出口确认与同平台字体集缺失拒绝；`test_unsupported_target_platform_is_rejected` 拒绝不支持平台。
- AC-0003：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言 cookie 去重 source-wins、bookmarks/history/preferences 落盘、injector 分派；`test_existing_import_preserves_identity_and_type_semantics` 断言 identity 保留、bookmarks 去重、未包含类型保持；「目标引擎可读可用」按 task.md 可测试性声明由 `t0353` AC-0004 [deploy] 覆盖，接受该拆分。
- AC-0004：TICK-VOID，blocked_by f0001。幂等、import-vs-import 围栏、取消清理有测试，但 existing 回滚条款的两个测试在 `_rollback` 置空后仍通过，无有效证据。
- AC-0005：TICK-VALID，re_verified。`test_binding_conflict_rebind_and_unbind`、`test_repeat_import_same_source_into_same_profile_is_allowed`、`test_import_binding_checkpoint_roundtrip_and_backward_compat` 覆盖冲突/改绑/解绑保留/重复导入/持久化。
- AC-0006：TICK-VALID，re_verified。`test_schema_newer_does_not_block_other_types`（partial + `schema_newer`）、`test_all_types_failing_reports_failed_overall`（failed）、`test_new_import_generates_independent_seed_and_offline_data`（complete + `unsupported_preference`）断言整体态与稳定原因码。
- AC-0007：TICK-VALID，re_verified。集成 `test_streamed_token_import_and_one_time_replay_rejection`（令牌一次性）、`test_non_loopback_and_unauthenticated_are_rejected`、`test_large_bundle_is_streamed_in_chunks`（分块直写临时文件、上传目录清空）；单测 `test_redaction_keeps_secrets_out_of_state_wal_and_reports` 断言 checkpoint/WAL/报告无明文。

coverage = 6 / 7

reviewed_scope: 5c055624d6acd293
verdict: FAIL

## Round 2 (2026-12-08T17:57:12+08:00)

- reviewed_at：2026-12-08T17:57:12+08:00
- reviewed_scope：0b9e8a3c0b3a75ba
- diff_anchor：`274b3bc108f619edba1c3cd21e6074b61542346d`
- 测试执行：unit `-k t0177` 30 passed；integration `-k t0177` 7 passed；全量 `tests/unit` 661 passed / 34 subtests，`tests/integration` 18 passed。

### Findings

#### t0177_test_f0008 - 旧回滚测试仍无区分力，留在套件里会误导

- 严重度：minor
- 锚点：AC-0004「`existing` 回滚到导入前完整状态」
- 位置：`tests/unit/test_t0177_chrome_import.py:382`（`test_failure_injection_rolls_back_existing_profile`）、`tests/unit/test_t0177_chrome_import.py:536`（`test_cancel_during_injection_rolls_back_and_releases_fence`）
- 问题：Round 1 f0001 的有效证据已由新测试 `test_rollback_restores_only_target_and_preserves_unrelated_changes` 提供（实测：把 `_rollback_existing` 置为 no-op、以及改回旧的全量 `restore_from_point`+`load_checkpoint_bytes`，该测试都失败，确认有区分力）。但这两个旧测试原样保留，且把 `_rollback_existing` 置为 no-op 后仍全绿：`sentinel.txt` 在 stage 克隆里就存在，existing 模式 `Cookies` 走 CDP 不写盘，断言无法区分回滚与否。它们不阻断（AC 已由新测试覆盖），但名字宣称 rollback，保留会误导后续回归。
- 建议：收紧这两个旧测试（断言 bundle 写入的 `History`/`Preferences`/`Login Data` 在失败/取消后不存在），或删除并注明由新回滚测试覆盖。

#### t0177_test_f0009 - 磁盘满/写入中断/损坏快照/切换失败等失败注入未覆盖

- 严重度：minor
- 锚点：AC-0004「读包、校验、staging 或切换任一阶段失败时回滚」；task.md 测试策略「失败注入（磁盘满、写入中断、损坏快照）」
- 位置：`tests/unit/test_t0177_chrome_import_rollback.py`（无对应用例）
- 问题：现有失败注入只覆盖注入阶段 `RuntimeError` 与取消。测试策略明确列出的磁盘满、写入中断、损坏快照、`os.replace` 切换失败，以及 spool 阶段 malformed NDJSON 都没有用例。实现把 `OSError` 映射到 `disk_full`，但没有测试触发该映射；`_spool_bundle` 对 malformed 记录抛 `invalid_bundle` 也无测试。
- 建议：monkeypatch `physical_copy_tree`/`write_history_offline` 抛 `OSError`，断言 `job.error == "disk_full"` 且目标目录字节不变；加一条 malformed NDJSON 记录断言 `invalid_bundle` 且无副作用。

### 前轮 finding 复核

- f0001：已修。新测试 `test_rollback_restores_only_target_and_preserves_unrelated_changes` 断言目标目录字节一致、bundle 写入的 `History`/`Preferences`/`Login Data` 不存在、无关环境/新建环境/设置改动保留；两种突变（no-op、旧全量回滚）下均失败，确认有区分力。旧测试仍弱 → 见 f0008。
- f0002：已修。`test_cdp_send_unwraps_genuine_envelope_and_maps_closed` 用真实信封 `{"event":"cdp_message","data":...}`（与 `host_macos_backend.py:595`、`guest_daemon.py:1124` 一致），`test_cdp_result_failures_are_counted_not_reported_complete` 覆盖 `success=false`、`exceptionDetails`、缺 keyPath；`test_real_injector_existing_import_completes_without_lock_deadlock` 用真实 `CoordinatorCdpInjector`+真实 coordinator+stub backend 走通 existing 三类注入且 6s 内返回，能捕获同锁重入死锁。
- f0003：已修。`test_external_start_and_stop_are_rejected_while_import_fenced`（start/stop 抛 `profile_import_locked`）与集成 `test_delete_and_reset_rejected_while_import_fenced`（reset/delete/batch 409）覆盖 AC 列出的并发对象。
- f0004：已修。`test_binding_create_policy_and_type_counts_after_import` 断言 `binding_policy=create` 生成第二个环境、导入后 binding `type_counts` 与 `last_imported_at` 有值。
- f0005：已修。`test_existing_import_preserves_identity_and_type_semantics` 预置历史行并断言原行+bundle 行共存，且断言 `Login Data` 的 login 行。
- f0006：已修。`test_redaction_covers_logs_and_failure_reports` 用 `caplog` 捕获失败路径日志；集成 `test_streamed_token_import...` 断言 Artifact catalog 为空；报告/checkpoint/WAL 扫描保留。
- f0007：已修。`test_csrf_negative_and_token_scope` 断言有效会话缺 CSRF 返回 403，并补令牌仅提交端点、失败即消费、并发重放仅一次成功。

### 改测方向复核

无。diff 只新增 `tests/unit/t0177_helpers.py`、`test_t0177_chrome_import_injector.py`、`test_t0177_chrome_import_rollback.py` 并加强 `test_t0177_chrome_import.py` / 集成测试；未发现把断言改成迁就实现的改动，既有测试未被弱化。

### 本轮新发现

2 条（均为 minor）。

### 未进表的提示

- `test_fresh_history_and_login_db_are_migration_ready` 断言的是实现自选的 `meta.version=0` 哨兵与 schema 自洽，不是真实引擎迁移结果；真实迁移仍由 `t0353` 覆盖。
- `test_container_topology_host_guard_and_peer_modes` 在 `CBROWSER_BIND_ADDR=0.0.0.0` 下接受非回环 peer（Host 回环 + 管理员会话）；Host 头可被伪造，残余风险属 code reviewer 域。
- `test_event_loop_ticks_while_large_import_runs` 的 `ticks > 8` 是代理阈值；本地连续 5 次稳定通过，极快机器上仍有理论抖动。
- AC-0001 的 `starting`/`stopping` 状态未单列用例，但 `_require_existing_target` 用同一集合成员判断，`running`+`runtime_instance_id` 已覆盖该分支。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言新环境 ID 与独立目录；`test_existing_import_preserves_identity_and_type_semantics` 断言 ID/名称/seed/平台保留；`test_running_target_is_rejected` 拒绝 running；`test_bundle_header_rejects_unsupported_version_without_side_effects` 与新增 `test_bundle_missing_format_is_rejected_without_side_effects` 拒绝不支持/缺失格式且无副作用。
- AC-0002：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言 seed 区间/来源注入、平台=源、字体集绑定、默认 stopped 与风险码；`test_new_import_requires_egress_choice_and_font_set` 断言缺出口确认与同平台字体集缺失拒绝；`test_unsupported_target_platform_is_rejected` 拒绝不支持平台。
- AC-0003：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言 cookie 去重 source-wins、bookmarks/history/preferences 落盘、injector 分派；`test_existing_import_preserves_identity_and_type_semantics` 断言 bookmarks 去重、历史追加、Login Data、未包含类型保持；`test_real_injector_existing_import_completes_without_lock_deadlock` + injector 单测覆盖真实 CDP 命令路径；真实引擎回读按 task.md 可测试性声明由 `t0353` AC-0004 [deploy] 覆盖。
- AC-0004：TICK-VALID，re_verified。`test_rollback_restores_only_target_and_preserves_unrelated_changes` 有区分力地验证 existing 回滚只还原目标且保留无关改动；`test_idempotency_survives_store_restart_and_rejects_fingerprint_mismatch` 从磁盘重建后重放同一 job 并拒绝指纹不符；`test_external_start_and_stop...`、`test_delete_and_reset...`、`test_concurrent_imports_are_fenced_per_environment` 覆盖运行态围栏；`test_cancel_during_injection...` 覆盖取消清理锁与 staging。
- AC-0005：TICK-VALID，re_verified。`test_binding_conflict_rebind_and_unbind`、`test_repeat_import_same_source_into_same_profile_is_allowed`、`test_binding_create_policy_and_type_counts_after_import`、`test_import_binding_checkpoint_roundtrip_and_backward_compat` 覆盖冲突/改绑/另建/解绑保留/重复导入/计数持久化。
- AC-0006：TICK-VALID，re_verified。`test_schema_newer_does_not_block_other_types`（partial + `schema_newer` + 同类型其余记录仍导入）、`test_all_types_failing_reports_failed_overall`（failed）、`test_type_coercion_failure_is_counted_not_whole_job_abort`（单条失败计数不中断）、`test_new_import...`（complete + `unsupported_preference`）断言整体态与稳定原因码。
- AC-0007：TICK-VALID，re_verified。`test_container_topology_host_guard_and_peer_modes` 覆盖 Host 围栏与 peer 模式（bind 回环时非回环 peer 403、局域网 Host 403）、`test_csrf_negative_and_token_scope` 覆盖缺 CSRF 403、令牌仅提交端点、失败即消费与并发重放、`test_streamed_token_import_and_one_time_replay_rejection` 覆盖令牌一次性、`test_large_bundle_is_streamed_in_chunks` 覆盖分块直写与上传目录清空、`test_redaction_covers_logs_and_failure_reports` + Artifact catalog 断言覆盖日志/报告/checkpoint/WAL/Artifact 脱敏。

coverage = 7 / 7

reviewed_scope: 0b9e8a3c0b3a75ba
verdict: PASS

## Round 3 (2026-12-08T18:44:15+08:00)

- reviewed_at：2026-12-08T18:44:15+08:00
- reviewed_scope：669e8e03ab947e1e
- diff_anchor：`274b3bc108f619edba1c3cd21e6074b61542346d`
- 测试执行：unit `-k t0177` 37 passed；integration `-k t0177` 8 passed；全量 `tests/unit` 668 passed / 34 subtests，`tests/integration` 19 passed。

### Findings

#### t0177_test_f0010 - 真实 Chrome History 测试是自证：没有 Chrome 也通过

- 严重度：important
- 锚点：AC-0003「目标引擎可读可用」/ code_f0014 回归
- 位置：`tests/unit/test_t0177_chrome_import_rollback.py:437`（`test_generated_history_survives_real_chrome_startup`）
- 问题：测试先用 `write_history_offline` 写入 `meta.version=70` 与 `urls`/`visits` 各 1 行，然后 `subprocess.run(chrome, ..., check=False)`（返回值未赋值、退出码未断言），最后只断言 `version == "70"`、`urls == 1`、`visits == 1`——这三个值全部由 writer 自己产生。实测把 `_find_chrome_binary` 替换为 `/usr/bin/true`（什么都不做）该测试仍然通过；`check=False` 还会吞掉 Chrome 崩溃/启动失败。因此它没有证明 Chrome 真的启动并打开了该 History DB，docstring「prove a real Chromium engine keeps the generated rows」不成立，属「存在即通过」+ 静默错误。
- 建议：断言 `subprocess.run(...).returncode == 0`，并断言 Chrome 在 profile 目录产生的副作用（如 `Local State`/`Default/Preferences` 出现）；或写 `meta.version=0` 后启动 Chrome，断言迁移到 70 且 `urls`/`visits` 保留（这才是 code_f0014 的回归场景）。

### 前轮 finding 复核

- f0008：仍存在（minor）。`test_failure_injection_rolls_back_existing_profile`（`tests/unit/test_t0177_chrome_import.py:382`）与 `test_cancel_during_injection_rolls_back_and_releases_fence`（`:536`）原样保留；实测把 `_rollback_existing` 置为 no-op 后仍全绿（`sentinel.txt` 在 stage 克隆里、existing 模式 `Cookies` 走 CDP 不写盘）。AC-0004 已由新回滚测试覆盖，故不阻断；建议收紧或删除。
- f0009：部分修复（minor）。`test_disk_headroom_preflight_fails_before_staging` 覆盖磁盘满（`disk_full`），`test_failed_import_without_prior_dir_leaves_no_residue` 覆盖无旧目录残留；写入中断、损坏快照、malformed NDJSON 记录仍无用例。
- Round 2 code findings 的新增回归测试复核：
    - f0013：`test_cdp_page_session_routing_uses_storage_set_cookies` 用严格 bridge（`Network.setCookie`/`DOMStorage.*` 一律 -32601、无 session 的 `Runtime.evaluate` 也 -32601）。实测把 `_inject_cookies` 改回 `Network.setCookie` 后该测试与 `test_cookies_only_existing_import_completes_with_strict_bridge` 都失败；把 localStorage 改成无 session `Runtime.evaluate` 也失败，确认有区分力。
    - f0016：`test_start_landing_between_check_and_swap_aborts_import` 实测 `_require_existing_target` 两次观测到 `stopped`→`running`，确实注入 race；去掉锁内复验后测试失败（job 变 `complete`），确认有区分力。
    - f0017：`test_failed_import_without_prior_dir_leaves_no_residue` 在旧回滚（`previous is None` 时不删除）下失败，确认有区分力。
    - f0018：`test_crashed_running_idempotency_record_returns_job_interrupted` 在旧 replay（返回 running）下失败，确认有区分力。
    - f0015：`test_import_listener_port_and_missing_host_rejected` 用 `scope["server"]` 主端口 56661 → 403、缺 Host → 403、LAN Host → 403、回环 bind + 非回环 peer → 403、导入端口 56662 + 回环 → 201；确实覆盖本地端口与缺失 Host。
    - f0019：`test_disk_headroom_preflight_fails_before_staging` 用 10^13 稀疏文件触发 staging preflight，断言 `disk_full`、sentinel/sparse 不变、workspace 空。
    - f0014：见 f0010（测试本身自证）。

### 改测方向复核

无。`tests/unit/test_t126_http_deploy_and_cookie_security.py` 的改动只是适配 `_serve_dual`（断言 `ssl_certfile is None`、`import_port == DEFAULT_IMPORT_PORT`），原有覆盖语义未削弱；其余为新增测试。

### 本轮新发现

1 条 important（f0010）。

### 未进表的提示

- `test_start_landing_between_check_and_swap_aborts_import` 的 `await asyncio.sleep(0.05)` 是时序启发式；本次实测确实走到锁内复验，但高负载下可能在 pre-check 就 abort 而不再验证复验路径，建议用事件确认 import 已阻塞在锁上。
- Chrome 门控 skip 是显式 `pytest.skip`（无 Chrome 时可见），不是静默跳过；问题在 f0010 的 `check=False`/自证，而非 skip 本身。
- `test_fresh_history_and_login_db_are_migration_ready` 仍只断言 writer 的 `meta.version=70` 与 schema 自洽，不是引擎迁移结果；真实迁移由 `t0353` 覆盖。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言新环境 ID 与独立目录；`test_existing_import_preserves_identity_and_type_semantics` 断言 ID/名称/seed/平台保留；`test_running_target_is_rejected` 拒绝 running；`test_bundle_header_rejects_unsupported_version_without_side_effects` 与 `test_bundle_missing_format_is_rejected_without_side_effects` 拒绝不支持/缺失格式且无副作用。
- AC-0002：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言 seed 区间/来源注入、平台=源、字体集绑定、默认 stopped 与风险码；`test_new_import_requires_egress_choice_and_font_set` 断言缺出口确认与同平台字体集缺失拒绝；`test_unsupported_target_platform_is_rejected` 拒绝不支持平台。
- AC-0003：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言 cookie 去重 source-wins、bookmarks/history/preferences 落盘；`test_existing_import_preserves_identity_and_type_semantics` 断言 bookmarks 去重、历史追加、Login Data、未包含类型保持；`test_cdp_page_session_routing_uses_storage_set_cookies` 与 `test_cookies_only_existing_import_completes_with_strict_bridge` 用严格 bridge 覆盖真实 CDP 路由；真实引擎回读按 task.md 可测试性声明由 `t0353` AC-0004 [deploy] 覆盖。注意 `test_generated_history_survives_real_chrome_startup` 自证（f0010），不作为有效引擎证据。
- AC-0004：TICK-VALID，re_verified。`test_rollback_restores_only_target_and_preserves_unrelated_changes` 有区分力地验证 existing 回滚只还原目标且保留无关改动；`test_idempotency_survives_store_restart_and_rejects_fingerprint_mismatch` 从磁盘重建后重放同一 job 并拒绝指纹不符；`test_start_landing_between_check_and_swap_aborts_import` 覆盖 start/import TOCTOU；`test_crashed_running_idempotency_record_returns_job_interrupted` 覆盖崩溃 RUNNING 记录；`test_failed_import_without_prior_dir_leaves_no_residue` 覆盖无旧目录残留；`test_disk_headroom_preflight_fails_before_staging` 覆盖磁盘满；`test_external_start_and_stop...`、`test_delete_and_reset...`、`test_concurrent_imports_are_fenced_per_environment`、`test_cancel_during_injection...` 覆盖围栏与取消清理。
- AC-0005：TICK-VALID，re_verified。`test_binding_conflict_rebind_and_unbind`、`test_repeat_import_same_source_into_same_profile_is_allowed`、`test_binding_create_policy_and_type_counts_after_import`、`test_import_binding_checkpoint_roundtrip_and_backward_compat` 覆盖冲突/改绑/另建/解绑保留/重复导入/计数持久化。
- AC-0006：TICK-VALID，re_verified。`test_schema_newer_does_not_block_other_types`（partial + `schema_newer` + 同类型其余记录仍导入）、`test_all_types_failing_reports_failed_overall`（failed）、`test_type_coercion_failure_is_counted_not_whole_job_abort`（单条失败计数不中断）、`test_new_import...`（complete + `unsupported_preference`）断言整体态与稳定原因码。
- AC-0007：TICK-VALID，re_verified。`test_import_listener_port_and_missing_host_rejected` 覆盖专用导入端口、缺失 Host、LAN Host、回环 bind 下非回环 peer；`test_container_topology_host_guard_and_peer_modes` 覆盖发布端口拓扑；`test_csrf_negative_and_token_scope` 覆盖缺 CSRF 403、令牌仅提交端点、失败即消费与并发重放；`test_streamed_token_import_and_one_time_replay_rejection` 覆盖令牌一次性；`test_large_bundle_is_streamed_in_chunks` 覆盖分块直写与上传目录清空；`test_redaction_covers_logs_and_failure_reports` + Artifact catalog 断言覆盖日志/报告/checkpoint/WAL/Artifact 脱敏。

coverage = 7 / 7

reviewed_scope: 669e8e03ab947e1e
verdict: FAIL

## Round 4 (2026-12-08T19:31:55+08:00)

- reviewed_at：2026-12-08T19:31:55+08:00
- reviewed_scope：d56697e89740a6ca
- diff_anchor：`274b3bc108f619edba1c3cd21e6074b61542346d`
- 测试执行：unit `-k t0177` 38 passed；integration `-k t0177` 10 passed；全量 `tests/unit` 670 passed / 34 subtests，`tests/integration` 21 passed。

### Findings

本轮 0 条新 finding。

### 前轮 finding 复核

- f0010：已修。`test_generated_history_survives_real_chrome_startup`（`tests/unit/test_t0177_chrome_import_rollback.py:480`）现在：
    - 启动前断言 `Local State` 不存在；
    - 以 `--headless=new` + 固定空闲 `--remote-debugging-port` 启动真实 Chrome，轮询 `/json/version` 取 `webSocketDebuggerUrl`，握手成功才继续；握手失败 `proc.kill()` + `pytest.fail`；
    - 经 CDP `Browser.close` 收尾，`proc.wait(timeout=30)`，超时则 kill；
    - 断言引擎生成的 `Local State` 与 `Default/Preferences` 存在（writer 不写这两个文件）；
    - 再读回 `meta.version == "70"`、`urls == 1`、`visits == 1`。
        实测把 `_find_chrome_binary` 替换为 `/usr/bin/true` 后，`/json/version` 始终 `ConnectionRefused`，测试以 `pytest.fail("chrome did not boot (no DevTools endpoint)")` 失败；不再是自证。`DEVNULL` + `proc.wait` 不隐藏失败：未启动→握手失败；启动后崩溃在副作用前→`Local State`/`Preferences` 断言失败；挂起→30s 后 kill 再走副作用/DB 断言。未断言返回码是合理的：DevTools 握手 + 引擎副作用已证明真实引擎启动，而 macOS Chrome 158 收尾看门狗可能 rc=2，强断言 rc 反而引入抖动。
- f0008：遗留（minor，`fix_ref: t0354`）。两个旧回滚用例仍原样保留；实测把 `_rollback_existing` 置为 no-op 后仍全绿。AC-0004 由新回滚/围栏/幂等/磁盘用例覆盖，不阻断。
- f0009：遗留（minor，`fix_ref: t0354`）。磁盘满（`test_disk_headroom_preflight_fails_before_staging`）与无旧目录残留（`test_failed_import_without_prior_dir_leaves_no_residue`）已覆盖；写入中断、损坏快照、malformed NDJSON 仍缺用例。
- 遗留承接核对：`docs/tasks/t0354_chrome_import_failure_injection_tests/` 存在（`task.md` status=draft，背景明确引用 f0008/f0009；`progress.md` 为新建 task 模板）；`docs/tasks/t0177_chrome_profile_import_binding/progress.md` 的 Round 3 表列为 `finding_id|status|fix_ref|处理`，f0008/f0009 均 `遗留` + `fix_ref=t0354`，格式完整。

### 改测方向复核

无。`tests/unit/test_t126_http_deploy_and_cookie_security.py` 适配 `_serve_dual` 后仍断言原 TLS/端口/origin 语义；`test_container_topology_host_guard_and_peer_modes` 更名为 `test_container_topology_loopback_host_contract` 并随 f0021 把「非回环 peer」从拒绝改为接受（可达性由 compose 仅发布宿主 `127.0.0.1` + 回环 Host 保证），属设计变更而非迁就实现的弱化；其余为新增测试。

### 新增测试扫描（f0020–f0025）

- `test_admin_import_control_plane_lives_on_main_origin`（integration）：主 origin 未认证签发令牌 401/403、管理员签发 201、作业/绑定列表 200 且为空、令牌不能读管理视图；覆盖 f0020 的路由拆分与绑定列表路由修复。
- `test_compose_publishes_import_port_on_host_loopback_only`（integration）：读取 `compose.core.yaml`，断言导入端口仅 `127.0.0.1` 发布、不再注入 `CBROWSER_BIND_ADDR`；属配置回归守卫（字符串断言略脆，见未进表）。
- `test_cookie_param_preserves_host_only_scope`（unit）：无前导点 host_key 走 `url` 且无 `domain`，有前导点走 `domain` 且无 `url`；覆盖 f0023。
- `test_serve_dual_returns_nonzero_when_a_listener_fails`（unit）：任一听众 `SystemExit(3)` 时 `_serve_dual` 返回 1，正常退出返回 0；覆盖 f0024，且失败用例不挂起说明对端被收束。
- `test_import_listener_port_and_missing_host_rejected` / `test_container_topology_loopback_host_contract`：主监听端口 56661 → 403、缺 Host → 403、LAN Host → 403、导入端口 + 回环 Host（非回环 peer）→ 201；覆盖 f0021 的端口/Host 边界。
- 未发现 skip/only/恒真断言/mock 被测逻辑；Chrome 的 `pytest.skip` 是显式环境门控。

### 未进表的提示

- `test_compose_publishes_import_port_on_host_loopback_only` 以精确字符串匹配 compose，若改为等价的其它回环写法会误报；可放宽为正则/解析 YAML。
- `test_start_landing_between_check_and_swap_aborts_import` 的 `asyncio.sleep(0.05)` 仍是时序启发式（Round 3 已实测走到锁内复验）。
- `test_generated_history_survives_real_chrome_startup` 是本机 Chrome 158 回归守卫，不构成 CloakBrowser 145/146 引擎证据（仍归 `t0353`）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言新环境 ID 与独立目录；`test_existing_import_preserves_identity_and_type_semantics` 断言 ID/名称/seed/平台保留；`test_running_target_is_rejected` 拒绝 running；`test_bundle_header_rejects_unsupported_version_without_side_effects` 与 `test_bundle_missing_format_is_rejected_without_side_effects` 拒绝不支持/缺失格式且无副作用。
- AC-0002：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言 seed 区间/来源注入、平台=源、字体集绑定、默认 stopped 与风险码；`test_new_import_requires_egress_choice_and_font_set` 断言缺出口确认与同平台字体集缺失拒绝；`test_unsupported_target_platform_is_rejected` 拒绝不支持平台。
- AC-0003：TICK-VALID，re_verified。`test_new_import_generates_independent_seed_and_offline_data` 断言 cookie 去重 source-wins、bookmarks/history/preferences 落盘；`test_existing_import_preserves_identity_and_type_semantics` 断言 bookmarks 去重、历史追加、Login Data、未包含类型保持；`test_cdp_page_session_routing_uses_storage_set_cookies`、`test_cookies_only_existing_import_completes_with_strict_bridge`、`test_cookie_param_preserves_host_only_scope` 覆盖 CDP 路由与 host-only Cookie 作用域；`test_generated_history_survives_real_chrome_startup` 以 DevTools 握手 + 引擎副作用 + DB 读回证明本机 Chrome 158 保留 History 行（f0010 已修）；CloakBrowser 145/146 引擎回读仍由 `t0353` 覆盖。
- AC-0004：TICK-VALID，re_verified。`test_rollback_restores_only_target_and_preserves_unrelated_changes` 有区分力地验证 existing 回滚只还原目标且保留无关改动；`test_idempotency_survives_store_restart_and_rejects_fingerprint_mismatch` 从磁盘重建后重放同一 job 并拒绝指纹不符；`test_start_landing_between_check_and_swap_aborts_import` 覆盖 start/import TOCTOU；`test_crashed_running_idempotency_record_returns_job_interrupted` 覆盖崩溃 RUNNING 记录；`test_failed_import_without_prior_dir_leaves_no_residue` 覆盖无旧目录残留；`test_disk_headroom_preflight_fails_before_staging` 覆盖磁盘满；`test_external_start_and_stop...`、`test_delete_and_reset...`、`test_concurrent_imports_are_fenced_per_environment`、`test_cancel_during_injection...` 覆盖围栏与取消清理。f0008/f0009 为 minor 遗留（`t0354`），不阻断。
- AC-0005：TICK-VALID，re_verified。`test_binding_conflict_rebind_and_unbind`、`test_repeat_import_same_source_into_same_profile_is_allowed`、`test_binding_create_policy_and_type_counts_after_import`、`test_import_binding_checkpoint_roundtrip_and_backward_compat` 覆盖冲突/改绑/另建/解绑保留/重复导入/计数持久化。
- AC-0006：TICK-VALID，re_verified。`test_schema_newer_does_not_block_other_types`（partial + `schema_newer` + 同类型其余记录仍导入）、`test_all_types_failing_reports_failed_overall`（failed）、`test_type_coercion_failure_is_counted_not_whole_job_abort`（单条失败计数不中断）、`test_new_import...`（complete + `unsupported_preference`）断言整体态与稳定原因码。
- AC-0007：TICK-VALID，re_verified。`test_import_listener_port_and_missing_host_rejected` 与 `test_container_topology_loopback_host_contract` 覆盖专用导入端口、主监听端口 403、缺失 Host 403、LAN Host 403；`test_compose_publishes_import_port_on_host_loopback_only` 证明导入端口仅发布宿主回环；`test_admin_import_control_plane_lives_on_main_origin` 覆盖主 origin 管理员鉴权与令牌只读拒绝；`test_csrf_negative_and_token_scope` 覆盖缺 CSRF 403、令牌仅提交端点、失败即消费与并发重放；`test_streamed_token_import_and_one_time_replay_rejection` 覆盖令牌一次性；`test_large_bundle_is_streamed_in_chunks` 覆盖分块直写与上传目录清空；`test_redaction_covers_logs_and_failure_reports` + Artifact catalog 断言覆盖日志/报告/checkpoint/WAL/Artifact 脱敏。peer-IP 校验已按 f0021 移除，可达性由仅回环发布 + 回环 Host 保证。

coverage = 7 / 7

reviewed_scope: d56697e89740a6ca
verdict: PASS
