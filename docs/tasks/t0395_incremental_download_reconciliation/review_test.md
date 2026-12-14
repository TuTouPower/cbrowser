# Task review t0395（reviewer_focus: 测试）

- task：`t0395_incremental_download_reconciliation`
- spec：`docs/tasks/t0395_incremental_download_reconciliation/task.md`
- diff_anchor：`094b221f451e67c5a55b10b88767ba81232fa4ce`
- target：`git diff 094b221f451e67c5a55b10b88767ba81232fa4ce`
- round：1
- reviewed_at：2026-12-14T22:23:05+08:00

reviewed_scope: a95b8b1e9525da51

## Findings

### t0395_test_f0001 - 休眠保护解除测试仅覆盖取消分支且未在静默期写入阶段校验休眠拦截

- 严重度：minor
- 锚点：AC-0003（下载期间持续阻止自动休眠，完成或取消后解除相应保护）
- 位置：`tests/unit/test_t0395_incremental_download_sync.py:601-650`、`tests/unit/test_t0395_incremental_download_sync.py:394-417`
- 问题：`test_idle_sleep_guard_blocks_during_temp_download_and_unblocks_on_complete_or_cancel` 仅通过 `part.unlink()` 验证了取消分支后 `evaluate_idle_sleep` 的放行，未在同一测试中串行验证 `.crdownload` 重命名为正式文件完成并入库后 `evaluate_idle_sleep` 解除拦截（完成分支清零 `active_downloads = 0` 目前由 `tests/unit/test_p194_download_auto_sync.py:240-254` 单独覆盖）；此外 `test_unsettled_growing_file_not_registered_until_finished_and_quota_recovery_works` 在持续写入静默期未顺带断言 `active_downloads >= 1`。
- 建议：在 `test_idle_sleep_guard_blocks_during_temp_download_and_unblocks_on_complete_or_cancel` 补充 `.crdownload` 重命名为正式文件后的 `evaluate_idle_sleep` 放行用例，并在静默期写入测试中补充 `active_downloads` 断言。

### t0395_test_f0002 - 缺乏显式的乱序 watcher 批次注入与暂态读取 OSError 重试测试

- 严重度：minor
- 锚点：AC-0002（重复或乱序事件不产生重复条目或重复通知）、测试策略（事件溢出、短暂读取失败）
- 位置：`tests/unit/test_t0395_incremental_download_sync.py:245-367`、`tests/unit/test_t0395_incremental_download_sync.py:444-584`
- 问题：现有测试通过空闲轮询与同内容重写验证了重复事件不产生重复条目/SSE，并通过 `_silent_awatch` 验证了事件遗漏补偿，但未显式向 `watchfiles.awatch` 注入乱序批次（如已存在文件的滞后 `Change.deleted` 或已删文件的滞后 `Change.added`）以及异常抛错后的降级恢复路径；短暂读取失败当前仅靠并发改写使 `_stage_file_and_hash_if_unchanged` 返回 `None` 间接覆盖，未直接注入单次 `os.open`/`os.read` `OSError` 以验证不误写 `download_sync_state.json` 且后续可补登。
- 建议：新增针对 `watchfiles.awatch` 乱序/异常降级与单次 `OSError` 读取失败后重试恢复的用例。

## 结论

- 改测方向复核：无「迁就实现」的弱化改测。`tests/unit/test_p194_download_auto_sync.py:156-278` 与 `tests/integration/test_next_core_asgi_lifecycle.py:458-544` 各退役 1 个依赖已废止契约（未启动 ASGI lifespan 时由 `GET /artifacts` 同步扫描 `/exchange/downloads`）的旧测试，均在原位保留退役说明注释并替换为启动 lifespan 后台同步、等待 SSE `artifacts_changed` 后校验结果的等价且更严测试，原有断言（`.crdownload` 过滤、`active_downloads`、内容字节下载、`DELETE` 同步删除）全部保留。
- 本轮新发现：2 条（0 critical、0 important、2 minor）。
- 未进表的提示：`test_unchanged_downloads_zero_reads_across_reconcile_ticks_queries_disconnect_and_restart`（`tests/unit/test_t0395_incremental_download_sync.py:109-181`）名称覆盖 ticks/queries/disconnect，实际函数体内仅直接调用 `reconcile_profile_downloads`，ASGI 巡检周期、列表查询与 CDP 断开路径则分别在 `test_list_artifacts_reads_index_only_without_scanning_or_waiting_for_verification`、`test_automation_disconnect_reconciles_new_without_reading_unchanged_and_ignores_stray_dirs` 与 `.scratch/e2e_t0395/live_benchmark_ac0005.py` 中覆盖；此外所有 `monkeypatch` 除外部边界 `watchfiles.awatch`（模拟事件遗漏）外均为保留真实调用链的 spy 或并发竞态注入钩子，未 mock 被测逻辑本身，危险模式扫描未发现 blocking 问题。
- 总体判断：全部 5 条 AC 均有直接触达生产代码或真实容器/浏览器运行载体的可信测试与实测证据支撑，无未解决 critical/important finding，结论为 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。静态复核 `tests/unit/test_t0395_incremental_download_sync.py:109-242` 与 `653-776` 及生产路由 `src/backend/cbrowser/next_core/asgi_media_routes.py:305-309`，通过透传 spy 证实重复对账/重启/CDP 断开对未变文件零 `open` 零 `sha256`，且 `GET /artifacts` 在持有 `_profile_reconcile_lock` 时零 `os.scandir` 并在 `< 0.2s` 返回。
- AC-0002：TICK-VALID，re_verified。静态复核 `tests/unit/test_t0395_incremental_download_sync.py:245-367`、`tests/unit/test_p194_download_auto_sync.py:151-278` 与 `tests/integration/test_next_core_asgi_lifecycle.py:463-544`，无列表请求下自动推送 `artifacts_changed` SSE、空闲轮询与同内容重写去重，同名同大小原地覆盖与 `os.replace` 均独立登记并取回三份不同载荷，且有真实 Chrome UI 截图 `.scratch/e2e_t0395/live_files_ui.png` 佐证。
- AC-0003：TICK-VALID，re_verified。静态复核 `tests/unit/test_t0395_incremental_download_sync.py:370-441`、`586-650` 与 `tests/unit/test_p194_download_auto_sync.py:37-91`，真实覆盖 `.crdownload`/`.tmp`/CDP GUID 与未写完增长文件不入库、`active_downloads` 拦截与取消/完成后清零、符号链接忽略、跨环境与游离目录隔离及 `DELETE` 释放配额后自动补登。
- AC-0004：TICK-VALID，re_verified。静态复核 `tests/unit/test_t0395_incremental_download_sync.py:444-584` 确认服务重启（`while_down.bin`）、`_silent_awatch` 事件遗漏（`missed_evt.bin`）、`stop_profile` 停机找回（`just_before_stop.bin`）、`os.read` 改写竞态中止及并发删除不复活（`vanishing.bin`、`resurrect_check.bin`）均有真实生产路径验证。
- AC-0005：TICK-VALID，trust_prior。依赖隔离 Docker 基准脚本 `.scratch/e2e_t0395/live_benchmark_ac0005.py`、输出报告 `.scratch/e2e_t0395/ac0005_report.json` 及真实 Chrome UI 脚本 `.scratch/e2e_t0395/live_ui_and_sse_e2e.py` 与 `.scratch/e2e_t0395/live_files_ui.png`（已核对脚本挂载 `/app/src/backend/cbrowser`、6 沙箱运行检查、112 文件 503,776,000 B 预置及三窗口指标：空闲 CPU 中位数 0.8228% < 3%、60s 空闲 `rchar_delta` 17,568 B、60s 1/s 查询 `rchar_delta` 17,280 B / 中位延迟 2.769 ms、1 MiB 新文件 0.3858 s 可见并校验通过、`rchar_delta` 2,099,344 B）。

coverage = 4 / 5

verdict: PASS

## Round 2 (2026-12-14T22:50:34+08:00)

- task：`t0395_incremental_download_reconciliation`
- spec：`docs/tasks/t0395_incremental_download_reconciliation/task.md`
- diff_anchor：`094b221f451e67c5a55b10b88767ba81232fa4ce`
- target：`git diff 094b221f451e67c5a55b10b88767ba81232fa4ce`
- round：2
- reviewed_at：2026-12-14T22:50:34+08:00

reviewed_scope: e4f32dd4dbea750d

### Findings

#### t0395_test_f0003 - 乱序 watcher 测试的模拟批次早于文件落盘与 SSE 订阅，且残留未使用的 `_chaotic_awatch`

- 严重度：minor
- 锚点：AC-0002（重复或乱序事件不产生重复条目或重复通知）、测试代码质量
- 位置：`tests/unit/test_t0395_incremental_download_sync.py:884-943`
- 问题：Round 2 新增的 `test_out_of_order_watcher_events_watcher_exception_fallback_and_transient_oserror_retry` 中：(1) `884-896` 行的异步生成器 `_chaotic_awatch` 定义后从未被引用，随后在 `909-925` 行由 `_targeted_awatch` 取代；(2) `_targeted_awatch`（`calls == 1`）在 `_running_asgi_app(app)` 启动 lifespan 阶段即立刻 yield `{deleted, added, modified, ghost_missing.bin}` 批次并触发 `0.15s` 后抛错，早于 `929` 行 `app.hub.subscribe_sse()` 与 `931` 行 `ordered.bin` 写入（实测时序为 `awatch_yield` 先于 `before_write`），因此该乱序批次实际处理的是空目录，随后 `ordered.bin` 由 `0.1s` 补偿循环发现，未能实测「已存在或已同步文件在 SSE 订阅后收到滞后 `Change.deleted` 批次仍零重复/不删档」的场景。
- 建议：删除未使用的 `_chaotic_awatch`，并通过 `asyncio.Event` 门控 `_targeted_awatch` 在 `subscribe_sse()` 与 `ordered.bin` 写入（或首轮同步）之后再 yield 乱序/幽灵批次并触发崩溃。

### 结论

- 前轮 finding 复核：
    - `t0395_test_f0001`：**已消除**。`tests/unit/test_t0395_incremental_download_sync.py:406,420` 已在持续写入静默期校验 `active_downloads >= 1` 及入库后清零；`638-656` 行已在 `movie.mp4.crdownload` 重命名完成入库分支串行校验 `active_downloads == 0` 与 `evaluate_idle_sleep` 放行，并在重启后保留 `658-683` 行 `unlink()` 取消分支校验。
    - `t0395_test_f0002`：**修不彻底**。`tests/unit/test_t0395_incremental_download_sync.py:859-880` 已真实补齐单次 `os.read` `OSError` 失败不污染 `_sync_state` 且后续重试补登，`909-955` 行已补齐 `watchfiles.awatch` 多事件集合投递与抛出 `RuntimeError` 后由补偿循环恢复 `post_crash.bin`；但新增 `_targeted_awatch` 批次投递时机早于 `ordered.bin` 落盘与 SSE 订阅，且残留未使用的 `_chaotic_awatch`（已记入本轮 `t0395_test_f0003`）。
- 改测方向复核：无「迁就实现」的弱化改测。Round 2 新增的 `test_quota_deferred_same_name_same_size_overwrite_zero_reads_until_space_freed`（`tests/unit/test_t0395_incremental_download_sync.py:807-852`）与 `test_delete_artifact_does_not_hold_items_lock_while_hashing_disk_file`（`959-993`）分别用透传 `os.open` spy 与阻塞屏障直接验证 `t0395_code_f0001` 与 `t0395_code_f0003` 修复效果，未 mock 被测逻辑本身；Round 1 退役的两处旧同步扫描测试（`tests/unit/test_p194_download_auto_sync.py:151-278`、`tests/integration/test_next_core_asgi_lifecycle.py:463-544`）继续完整保留所有原断言并改走 lifespan 后台同步与 SSE。独立复跑 `test_t0395_incremental_download_sync.py`、`test_p194_download_auto_sync.py`、`test_next_core_asgi_lifecycle.py` 与 `test_t0372_core_decouple_and_unified_cli.py` 共 27 项全部通过（含 Zygote 隔离导入与全部 Markdown 链接校验）。
- 本轮新发现：1 条（0 critical、0 important、1 minor：`t0395_test_f0003`）。
- 未进表的提示：Round 2 在 `src/backend/cbrowser/next_core/asgi_app.py:160-204` 新增跨事件循环隔离锁（`WeakKeyDictionary`）与单调序号门控（`sync_next_seq` / `sync_applied_seq`）以防止并发对账回写陈旧 `active_downloads`；当前自动化测试覆盖了单 loop 启停与 `stop_profile` 流程，可选后续补充显式双协程乱序返回及同一 `app` 实例跨两次 `asyncio.run` 复用的并发单测。
- 总体判断：前轮阻断为零，Round 2 新增单测与真机隔离 E2E 证据真实支撑全部 5 条 AC，仅余 1 条非阻断 `minor`（`t0395_test_f0003`），结论为 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0395_incremental_download_sync.py:109-242,688-852` 并静态核对透传 spy 证实：历史未变文件及同名同大小超配额暂缓文件在重复对账、重启、CDP 断开路径均零 `open` 零 `sha256`，`GET /artifacts` 在持有 `_profile_reconcile_lock` 时零 `os.scandir` 且 `< 0.2s` 返回。
- AC-0002：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0395_incremental_download_sync.py:245-367,854-957`、`tests/unit/test_p194_download_auto_sync.py:151-278` 与 `tests/integration/test_next_core_asgi_lifecycle.py:463-544` 证实无列表请求下自动推送 `artifacts_changed` SSE、空闲/同内容去重、同名同大小原地覆盖与 `os.replace` 独立入库并取回全部载荷，并有 `.scratch/e2e_t0395/live_ui_and_sse_e2e.py` 与 `.scratch/e2e_t0395/live_files_ui.png` 实景佐证。
- AC-0003：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0395_incremental_download_sync.py:370-444,589-685,807-852` 与 `tests/unit/test_p194_download_auto_sync.py:37-91` 证实临时文件与增长写入不入库且静默期持续维持 `active_downloads >= 1`，重命名完成与 `unlink()` 取消后均解除 `evaluate_idle_sleep` 拦截，符号链接与跨环境/游离目录隔离，超配额暂缓并在删档释放空间后补登。
- AC-0004：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0395_incremental_download_sync.py:447-586,854-993` 证实事件遗漏（`_silent_awatch`）、watcher 崩溃降级、`stop_profile` 停机后找回、服务重启补登、单次 `os.read` `OSError` 重试、校验期改写中止及并发 `delete_artifact` 不复活且不阻塞 `list_for_profile`。
- AC-0005：TICK-VALID，trust_prior。核查 Round 2 实测产出 `.scratch/e2e_t0395/live_benchmark_ac0005.py`、`.scratch/e2e_t0395/ac0005_report.json`（`run_id=e54d66ec`，生成于代码修改之后）及 `.scratch/e2e_t0395/live_ui_and_sse_e2e.py` / `.scratch/e2e_t0395/live_files_ui.png`：6 个常驻沙箱与 112 个共 `503,776,000` B 历史文件下，60s 空闲 CPU 中位数 `0.9309%`（< 3%）、`rchar_delta=17,568` B，60s 每秒查询 CPU 中位数 `0.9167%`、中位延迟 `2.36` ms、`rchar_delta=17,568` B，1 MiB 新文件 `0.4461` s 列表可见、`0.449` s 下载且 SHA-256 一致（`rchar_delta=2,099,344` B）。

coverage = 4 / 5

verdict: PASS

## Round 3 (2026-12-14T23:17:13+08:00)

- task：`t0395_incremental_download_reconciliation`
- spec：`docs/tasks/t0395_incremental_download_reconciliation/task.md`
- diff_anchor：`094b221f451e67c5a55b10b88767ba81232fa4ce`
- target：`git diff 094b221f451e67c5a55b10b88767ba81232fa4ce`
- round：3
- reviewed_at：2026-12-14T23:17:13+08:00

reviewed_scope: 566262635d4caa2e

### Findings

（本轮 0 条 finding）

### 结论

- 前轮 finding 复核：
    - `t0395_test_f0003`：**已消除**。`tests/unit/test_t0395_download_watch_and_sleep_guard.py:351-433`（由 Round 2 单测文件分拆迁入）已删除未使用的 `_chaotic_awatch`，并通过 `ready_to_corrupt` 与 `crash_done` 两个 `asyncio.Event` 门控 `_targeted_awatch` 在 `ordered.bin` 完成同步、`subscribe_sse()` 收到首次 `artifacts_changed` 并校验列表 `["ordered.bin"]` 之后（`408-416` 行），再向已登记文件投递包含滞后 `Change.deleted`/`Change.added`/`Change.modified` 与 `ghost_missing.bin` 的乱序批次并触发 `RuntimeError` 崩溃，随后确认零重复条目/零重复 SSE 通知且 `1.0s` 补偿循环继续发现 `post_crash.bin`（`sse_count == 2`）。
- 改测方向复核：无「迁就实现」的弱化改测。Round 3 将单测分拆为 `tests/unit/test_t0395_incremental_download_sync.py`、`tests/unit/test_t0395_download_watch_and_sleep_guard.py` 与 `tests/unit/test_t0395_download_concurrency_and_disconnect.py`，新增覆盖全为真实行为与竞态验证（`test_concurrent_delete_and_reconcile_gap_never_resurrects_artifact` 用线程屏障在 `delete_artifact` 两段锁窗口实测并发 `reconcile` 不复活；`test_transient_os_read_and_scandir_oserror_preserve_sync_state_and_retry` 补齐 `os.scandir` 瞬时 `OSError` 后保留同步指纹缓存且后续零 `os.open` 读取；`test_slow_profile_reconcile_does_not_block_other_profile_sleep_guard_or_discovery` 用线程阻塞慢环境实测快环境实时 `active_downloads` 防休眠、SSE 与列表发现；`test_multi_loop_out_of_order_sync_epoch_and_closed_loop_quota_cb` 实测跨线程 `asyncio.run` 乱序 epoch 不覆写及 loop 关闭后 `on_quota_freed` 回调安全）；`tests/unit/test_p194_download_auto_sync.py:146-278` 与 `tests/integration/test_next_core_asgi_lifecycle.py:458-462` 及 `tests/integration/test_t0395_download_lifecycle_integration.py:83-162` 完整保留原有全部断言并运行在真实 ASGI lifespan + SSE 路径；所有 `monkeypatch` 仅用于只读透传 spy、并发时序屏障、单次底层 I/O 故障注入或外部 `watchfiles.awatch` 边界模拟，未 mock 被测逻辑本身。独立重跑上述 6 个测试文件共 23 项全部通过（23 passed in 14.46s）。
- 本轮新发现：0 条。
- 未进表的提示：`tests/unit/test_t0395_incremental_download_sync.py:22-27` 中 `expected_files` 局部字典赋值后未被断言引用，且 `test_unchanged_downloads_zero_reads_across_reconcile_ticks_queries_disconnect_and_restart`（`17-84` 行）与 `tests/unit/test_t0395_download_concurrency_and_disconnect.py` 中的 `test_missed_watcher_event_concurrent_delete_mid_read_rewrite_and_stop_profile_recovery`（`174-227` 行）保留了分拆前涵盖已拆出场景的旧函数名（对应场景均已在同批拆出用例中完整覆盖，属命名清理项，不阻断）。
- 总体判断：前轮 finding 均已实质消除，Round 3 分拆与补齐的单测/集成测试与代码后产出的真机 Docker 基准及 Chrome UI 实景证据真实支撑全部 5 条 AC，0 条未解决 finding，结论为 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑并静态核对 `tests/unit/test_t0395_incremental_download_sync.py:17-84,179-221`、`tests/unit/test_t0395_download_watch_and_sleep_guard.py:101-156`、`tests/unit/test_t0395_download_concurrency_and_disconnect.py:230-341` 及 `src/backend/cbrowser/next_core/asgi_media_routes.py:305-309`，通过透传 `os.open`/`builtins.open`/`os.scandir`/`hashlib.sha256` spy 证实未变历史文件与超配额暂缓文件在周期对账、重启及 CDP 断开路径均零读取零重算，`GET /artifacts` 持有 `_profile_reconcile_lock` 时零 `os.scandir` 且 `< 0.2s` 返回。
- AC-0002：TICK-VALID，re_verified。独立重跑并核对 `tests/unit/test_t0395_download_watch_and_sleep_guard.py:159-271,351-433`、`tests/unit/test_p194_download_auto_sync.py:151-278` 与 `tests/integration/test_t0395_download_lifecycle_integration.py:83-162`，证实无列表请求下自动推送 `artifacts_changed` SSE、空闲及 `ready_to_corrupt` 门控的乱序批次零重复登记/通知、同内容重写去重、同名同大小覆盖与 `os.replace` 分别登记并取回三份载荷，且有代码后生成的 `.scratch/e2e_t0395/live_ui_and_sse_e2e.py` 与 `.scratch/e2e_t0395/live_files_ui.png` 真实 Chrome UI 截图佐证。
- AC-0003：TICK-VALID，re_verified。独立重跑并核对 `tests/unit/test_t0395_incremental_download_sync.py:164-221`、`tests/unit/test_t0395_download_watch_and_sleep_guard.py:274-348`、`tests/unit/test_t0395_download_concurrency_and_disconnect.py:101-171,247-490` 与 `tests/unit/test_p194_download_auto_sync.py:37-90`，证实临时文件与静默期增长写入不入库且维持 `active_downloads >= 1`，完成与取消双分支均解除 `evaluate_idle_sleep` 拦截，多环境并发与跨 loop epoch 不阻塞或串扰防休眠信号，符号链接及跨环境/游离目录隔离，超配额暂缓并在删除释放后自动补登。
- AC-0004：TICK-VALID，re_verified。独立重跑并核对 `tests/unit/test_t0395_incremental_download_sync.py:86-162,224-364`、`tests/unit/test_t0395_download_watch_and_sleep_guard.py:351-433` 与 `tests/unit/test_t0395_download_concurrency_and_disconnect.py:174-227`，证实服务重启、`stop_profile` 停机找回、`_silent_awatch` 遗漏、watcher 崩溃降级、`os.read`/`os.scandir` 瞬时 `OSError` 保留缓存重试、校验期改写中止及 `delete_artifact` 两段锁窗口与 `reconcile` 并发不阻塞 `list_for_profile` 且不复活已删记录。
- AC-0005：TICK-VALID，trust_prior。核查代码最后修改之后产出的隔离 Docker 基准 `.scratch/e2e_t0395/live_benchmark_ac0005.py`、`.scratch/e2e_t0395/ac0005_report.json`（`run_id=b17282c9`）与 Chrome UI 实测 `.scratch/e2e_t0395/live_ui_and_sse_e2e.py` / `.scratch/e2e_t0395/live_files_ui.png`：6 个常驻 `cbrowser-zygote:2.0.0` 沙箱与 112 个共 `503,776,000` B 历史文件下，60s 空闲 cgroup CPU 中位数 `1.3471%`（< 3%）、`total_rchar_delta=17,568` B，60s 每秒查询 CPU 中位数 `1.4135%`、中位延迟 `3.708` ms、`total_rchar_delta=17,568` B，1 MiB 新文件 `0.3956` s 可见、`0.4037` s 完成下载且 SHA-256 一致（`rchar_delta=2,099,344` B）。

coverage = 4 / 5

verdict: PASS
