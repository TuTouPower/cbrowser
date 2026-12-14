# Task review t0395（reviewer_focus: 代码）

- task：`t0395_incremental_download_reconciliation`
- spec：`docs/tasks/t0395_incremental_download_reconciliation/task.md`
- diff_anchor：`094b221f451e67c5a55b10b88767ba81232fa4ce`
- target：`git diff 094b221f451e67c5a55b10b88767ba81232fa4ce`
- round：1
- reviewed_at：2026-12-14T22:25:11+08:00

reviewed_scope: a95b8b1e9525da51

## Findings

### t0395_code_f0001 - 同名同大小覆盖文件超配额暂缓后每次巡检仍重复全量读取并计算摘要

- 严重度：important
- 锚点：AC-0001（完成首次对账后，未变文件在周期巡检与自动化断开时仍触发文件内容读取与重复 SHA-256 计算）
- 位置：`src/backend/cbrowser/next_core/artifacts_and_extensions.py:508-516`、`553-570`
- 问题：当环境已登记某个下载文件 `(safe_name, size)` 且磁盘出现同名同大小但不同内容的新文件并超出配额时，首次对账在 `554-570` 行计算得 `sha256=digest` 后以 `status="quota_deferred"` 写入 `_sync_state`。但后续周期巡检（`_download_sync_loop` 每 1.0s）及 CDP 断开回调调用 `reconcile_profile_downloads` 时，`508-516` 行的跳过条件包含 `and (safe_name, st.st_size) not in existing_dl_name_sizes`；由于旧版本同尺寸记录存在于 `existing_dl_name_sizes`，该条件恒为假，控制流每次都落入 `553-554` 行对未变化的超配额文件重复执行 `_hash_file_if_unchanged` 全量读取与 SHA-256 计算。
- 建议：在 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:513` 处，若 `cached.sha256` 非空则改为判断 `(cached.safe_name, cached.sha256) not in existing_dl_keys`，仅在 `not cached.sha256` 时沿用 `(safe_name, st.st_size) not in existing_dl_name_sizes`。

### t0395_code_f0002 - 并发 `_sync_profile_downloads_async` 恢复顺序不受控可能回写陈旧 `active_downloads`

- 严重度：minor
- 锚点：行为缺陷（`_download_sync_loop` 与 CDP 断开/停机钩子并发对账同一环境时，`active_downloads` 可能被后回到事件循环的旧结果覆写）
- 位置：`src/backend/cbrowser/next_core/asgi_app.py:161-197`
- 问题：`ProfileArtifactCatalog.reconcile_profile_downloads` 内部按 `profile_id` 串行加锁，但 `_sync_profile_downloads_async` 在 `await asyncio.to_thread(...)` 返回后回到事件循环调用 `_apply_download_sync_result(pid, newly_added, active_dl)` 时未做单环境异步串行或单调序号保护。若后台同步先测得 `active_dl=1`，在线程返回与协程恢复之间 CDP 断开回调已完成下载并写入 `sig.active_downloads = 0`，前者随后恢复执行会把 `sig.active_downloads` 暂时写回 `1`（直至下个补偿周期修正）。
- 建议：在 `create_asgi_app` 内为 `_sync_profile_downloads_async` 增加按 `pid` 隔离的 `asyncio.Lock`（或单调结果代次校验），确保后发先至的结果不会覆盖更新的 `active_downloads` 状态。

### t0395_code_f0003 - `delete_artifact` 与对账存在跨锁并发状态窗口并在全局 `_items_lock` 内哈希磁盘文件

- 严重度：minor
- 锚点：行为缺陷（并发删除下载文件时 `_sync_state` / `_settling_candidates` 状态窗口不一致，且大文件删除会阻塞全局列表读锁）
- 位置：`src/backend/cbrowser/next_core/artifacts_and_extensions.py:544-585`、`665-690`、`693-747`
- 问题：(1) `reconcile_profile_downloads` 在释放 `_items_lock` 后读写 `_settling_candidates[profile_id]` 并在 `state_updates` 中暂存 `quota_deferred`/`synced` 状态，而 `delete_artifact` 未获取 `_profile_reconcile_lock(profile_id)`、仅在 `_items_lock` 下执行 `736-738` 行 `settling.pop(...)` 与 `743` 行 `has_quota_deferred_downloads`；若 `delete_artifact` 在对账扫描其他大文件期间删除占位文件，新发现的超配额文件尚未合入 `_sync_state`，会错过即时的 `on_quota_freed` 唤醒（需等最多 1s 补偿巡检），且对账末尾 `680` 行会把刚被删除的文件名短暂写回 `_sync_state`（不会复活 `_items`）。(2) `delete_artifact` 在持有全局 `_items_lock` 期间调用 `726` 行 `_hash_file_if_unchanged`，删除大下载文件期间会阻塞所有环境的 `list_for_profile`。
- 建议：在 `delete_artifact` 校验磁盘待删文件时优先命中 `_sync_state` 缓存签名或将磁盘哈希移出全局 `_items_lock`（在对账锁与二次校验下删除）；在 `reconcile_profile_downloads` 提交 `state_updates` 时校验对应记录与最新配额状态一致。

### t0395_code_f0004 - `_hash_file_if_unchanged` 与 `_stage_file_and_hash_if_unchanged` 重复实现流式读取与一致性格局校验

- 严重度：minor
- 锚点：代码质量（DRY）
- 位置：`src/backend/cbrowser/next_core/artifacts_and_extensions.py:325-413`
- 问题：两个方法重复实现了 `_open_regular_nofollow` 打开、按 `_DOWNLOAD_CHUNK_BYTES` 分块 `os.read` 计算 SHA-256、`os.fstat`/`os.lstat` 前后签名比对以及非常规文件/符号链接拦截逻辑。
- 建议：抽取单一流式读取校验私有 helper，通过可选输出描述符区分仅摘要与暂存复制两条路径。

### t0395_code_f0005 - 本次新增或扩写函数圈复杂度达 ≥ 15 阈值

- 严重度：minor
- 锚点：代码质量（圈复杂度标准：新建或本 task 增加分支且 CC ≥ 15）
- 位置：`src/backend/cbrowser/next_core/artifacts_and_extensions.py:423`（`reconcile_profile_downloads`，CC=71，原 13）、`693`（`delete_artifact`，CC=28，原 16）、`190`（`_load_sync_state`，CC=15，新建）；`src/backend/cbrowser/next_core/asgi_app.py:317`（`app`，CC=47，原 43）；`src/backend/cbrowser/next_core/sandbox_zygote.py:675`（`_stop_profile_unlocked`，CC=16，原 13）
- 问题：上述函数均达到 CC ≥ 15 并在本 task 中新建或新增分支/嵌套，其中 `reconcile_profile_downloads` 达 269 行、CC=71，单方法承载扫描、静默期判定、缓存命中、配额判定、暂存提交与状态落盘全部逻辑。
- 建议：将 `reconcile_profile_downloads` 拆分为静默窗口检查、单条目暂存校验与索引/缓存提交子方法；抽离 `delete_artifact` 的磁盘清理子步骤与 `app` 的 lifespan 启停辅助协程。

## 结论

- 本轮新发现：5 条（important 1 条，minor 4 条）
- 未进表的提示：
    - **文件过大（净增行数且超标准阈值）**：`src/backend/cbrowser/next_core/artifacts_and_extensions.py`（1127 行，净增 +524，超 800 行阈值）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（878 行，净增 +8，超 800 行阈值）、`src/backend/cbrowser/next_core/asgi_app.py`（568 行，净增 +157，超 400 行阈值）；建议后续拆出独立下载对账服务与后台 watcher 协调模块。
    - **圈复杂度 10–14 提示**：`src/backend/cbrowser/next_core/artifacts_and_extensions.py:359`（`_stage_file_and_hash_if_unchanged`，CC=14）与 `325`（`_hash_file_if_unchanged`，CC=10）；`src/backend/cbrowser/next_core/asgi_app.py:260`（`_download_sync_loop`，CC=13）。
    - **范围外观察**：既有环境删除路径 `src/backend/cbrowser/next_core/profile_routes.py:62-64` 与 `src/backend/cbrowser/next_core/sandbox_zygote.py:859-873` 未调用 `ProfileArtifactCatalog.purge_profile_artifacts(pid)`（既有遗留，非本 task 引入）；另 `artifacts_and_extensions.py:642-689` 在批量注册时若后续条目 `os.replace` 意外抛异常，前序已更新内存 `_items` 的条目会略过 `687` 行的 `self._save()`。
- 总体判断：核心增量对账、纯索引列表、SSE 推送、写保护与停机找回设计清晰且与 `storage_and_artifacts` / `runtime_lifecycle` 规约一致，但存在 1 条阻断性 `important` 缺陷（`t0395_code_f0001`：超配额同名同大小覆盖文件在后续巡检及自动化断开时仍重复全量读取和计算摘要），需修复后重审。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。核查 `src/backend/cbrowser/next_core/asgi_media_routes.py:305-309` 与 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:260-262,499-506` 确认列表查询仅读索引且已同步未变文件零读取，但 `artifacts_and_extensions.py:508-516` 对同 `(filename, size)` 的 `quota_deferred` 未变文件未跳过并会在 `554` 行持续重算 SHA-256（`t0395_code_f0001`）。
- AC-0002：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/asgi_app.py:161-178,214-315,347-350` 与 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:423-691` 确认后台事件监听与补偿同步自动发现、去重、独立保存同名同大小不同内容版本并推送单调 ID 的 `artifacts_changed` SSE。
- AC-0003：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:43-48,71-86,415-421,481-548,627-638,743-747`、`asgi_app.py:167-169,181,334` 与 `sandbox_zygote.py:377,795-796` 确认临时文件/符号链接排除、跨环境隔离、静默期/临时下载 `active_downloads` 休眠保护及超配额暂缓与 `on_quota_freed` 补登唤醒。
- AC-0004：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/asgi_app.py:193-197,275-277,344-345`、`sandbox_zygote.py:723-729` 与 `artifacts_and_extensions.py:325-413,595-660,693-747` 确认重启全量对账、1s 补偿巡检、读写前后 `stat_sig` 防改写竞态、并发删除联动清理及 `on_profile_stopped` 停机后最终对账。
- AC-0005：TICK-VALID，trust_prior。依据实施侧实测脚本 `.scratch/e2e_t0395/live_benchmark_ac0005.py` 与真实双镜像报告 `.scratch/e2e_t0395/ac0005_report.json`（6 个常驻沙箱 + 112 个共 503,776,000 B 文件下空闲 CPU 中位数 0.8228%、查询 CPU 中位数 1.0053%、1 MiB 新文件 0.3858 s 可见并下载校验通过；reviewer 规则禁止重跑 Docker E2E）。

coverage = 4 / 5

verdict: FAIL

## Round 2 (2026-12-14T22:53:54+08:00)

- task：`t0395_incremental_download_reconciliation`
- spec：`docs/tasks/t0395_incremental_download_reconciliation/task.md`
- diff_anchor：`094b221f451e67c5a55b10b88767ba81232fa4ce`
- target：`git diff 094b221f451e67c5a55b10b88767ba81232fa4ce`
- round：2
- reviewed_at：2026-12-14T22:53:54+08:00

reviewed_scope: e4f32dd4dbea750d

### Findings

### t0395_code_f0006 - `delete_artifact` 释放 `_items_lock` 后至删除源文件前存在并发对账窗口导致已删记录复活

- 严重度：important
- 锚点：AC-0004（并发删除或校验中再次改写后，最终列表与已完成下载一致，无半成品、重复条目或已删除记录复活）
- 位置：`src/backend/cbrowser/next_core/artifacts_and_extensions.py:651-693`、`253-268`、`350-392`
- 问题：Round 2 为把磁盘哈希移出全局 `_items_lock` 将 `delete_artifact` 拆为两段锁，但仍未获取 `_profile_reconcile_lock(profile_id)`，也未保留待删除标识：第一段锁（`654-673`）已先将 `artifact_id` 从 `self._items` 弹出并调用 `self._save()` 落盘，随后释放 `_items_lock`；此时 `/exchange/downloads` 中的对应原文件尚未 unlink（无论命中 `cached_hits` 还是需在锁外 `676-679` 哈希 `to_hash`，原文件均保留到第二段锁 `682-683` 的 `_unlink_deleted_download_files` 才删除）。在此窗口内，后台 `reconcile_profile_downloads` 若启动执行，`_snapshot_reconcile_context`（`253-268`）会看到 `self._items` 已无该条记录，扫描磁盘仍存在原文件（`is_safe_regular_file` 为真），`_commit_staged_download`（`350-392`）随即以新 `artifact_id` 重新暂存并写回 `self._items`；之后 `delete_artifact` 进入第二段锁删掉磁盘源文件，最终使已被删除的下载条目在索引和列表 API 中复活。
- 建议：在第一段 `_items_lock` 弹出待删下载条目时，将其 `(profile_id, meta.filename, meta.sha256)` 登记到内存中的待删保护集合（或引用计数）并在第二段 `_items_lock` 完成 `_unlink_deleted_download_files` 后于 `finally` 清除，同时在 `_snapshot_reconcile_context` 与 `_commit_staged_download` 排除/拒绝对待删集合内条目的重新登记（可同时在第一段锁内先 unlink `cached_hits`）；注意避免直接用不可重入 `_profile_reconcile_lock` 导致同线程测试回调死锁。

### t0395_code_f0007 - `run_download_sync_loop` 串行执行跨环境对账导致大文件校验复制阻塞其他环境的活跃信号与同步

- 严重度：important
- 锚点：AC-0003（下载期间持续阻止自动休眠，且 spec 契约范围要求「活跃下载信号独立于历史文件校验，避免大文件阻塞其他环境」）
- 位置：`src/backend/cbrowser/next_core/download_sync.py:361-364`（另见 `src/backend/cbrowser/next_core/asgi_app.py:250-251`）
- 问题：`ProfileArtifactCatalog` 内部已为每个环境配置独立的 `_profile_reconcile_lock` 并经 `asyncio.to_thread` 下沉 I/O，但后台协调器 `run_download_sync_loop` 仍以 `for pid in sorted(pids_to_sync): await sync_profile(pid, settle_seconds)` 逐环境串行等待。当某环境 A 刚完成超大下载文件（`stream_verify_and_copy` 需数秒读取、计算 SHA-256 并暂存复制），在 `await sync_profile(pid_A, ...)` 返回前，整个调度循环被阻塞：其他环境 B 新发起下载（`.crdownload`）的事件虽已写入 `dirty_profiles`，却无法刷新 `coordinator.activities[pid_B].active_downloads`，导致独立运行的 `_supervisor_loop` 在 `evaluate_idle_sleep` 中误判环境 B 空闲并触发休眠；同时环境 B 的小文件完成通知与列表可见性也会被延迟超过预期时间窗。启动阶段的 `asgi_app.py:250-251` 也存在同源跨环境串行等待。
- 建议：将 `run_download_sync_loop` 改为按 `pid` 维护并发任务表（每环境至多一个在途任务，可通过有界并发度或线程池上限控流），在 `asyncio.wait` 中同时监听 `stop_event`、`sync_wake` 与在途任务完成事件，使单环境大文件校验不阻塞其余环境的事件响应与 `active_downloads` 上报；启动全量对账亦可用有界并发执行。

### t0395_code_f0008 - 多事件循环 `sync_next_seq` 在进入对账线程锁前递增且 `sync_async_locks`/`art_sse_seq` 脱离锁保护

- 严重度：minor
- 锚点：行为缺陷（跨线程多事件循环并发调用同一 `app` 的 `_sync_profile_downloads_async` 时，序号门控与线程锁获得顺序可能倒挂并丢失更新的 `active_downloads`）
- 位置：`src/backend/cbrowser/next_core/asgi_app.py:160-204`、`245-247`
- 问题：(1) `_sync_profile_downloads_async`（`196-204`）在 `await asyncio.to_thread(artifacts.reconcile_profile_downloads, ...)` 之前就从 `sync_next_seq` 分配单调序号 `seq`。若两个不同事件循环分别在不同线程并发触发对同一 `pid` 的同步，循环 A 先领到 `seq=1` 并在线程池排队，循环 B 随后领到 `seq=2` 并抢先拿到 `artifacts._profile_reconcile_lock(pid)` 完成对账并提交 `sync_applied_seq[pid]=2`；当循环 A 随后进入 `_profile_reconcile_lock` 取得更新的磁盘状态后，`_apply_download_sync_result`（`175`）会因 `1 < 2` 而丢弃循环 A 的结果。(2) `sync_async_locks.setdefault(loop, {})`（`194`）与 `art_sse_seq += 1`/`hub._emit_sse`（`180-188`）未纳入 `sync_seq_lock`；另外 `_on_quota_freed`（`247`）调用 `loop.call_soon_threadsafe` 在停机竞态下未捕获已关闭循环的 `RuntimeError`。
- 建议：将单调序号生成放入 `artifacts._profile_reconcile_lock(pid)` 临界区内（或由对账结果一并返回），将 `sync_async_locks` 初始化与 `art_sse_seq` 递增纳入线程锁保护，并在 `_on_quota_freed` 中对 `loop.call_soon_threadsafe` 补充 `with suppress(RuntimeError):`。

### t0395_code_f0009 - `os.scandir` 触发 `OSError` 后 `finally` 分支仍将 `seen_names=set()` 传入 `_finalize_reconcile_state` 清空整环境元数据缓存

- 严重度：minor
- 锚点：行为缺陷（瞬时 `scandir` I/O 错误会清除已持久化缓存并导致下轮巡检重读全部历史文件）
- 位置：`src/backend/cbrowser/next_core/artifacts_and_extensions.py:530-545`、`584-594`
- 问题：`reconcile_profile_downloads` 在 `530` 行先调用 `_snapshot_reconcile_context`（标记 `_reconcile_active[pid]=True`），随后在 `try:` 块内执行 `os.scandir(dl_dir)`（`540-544`）；一旦 `os.scandir` 抛出瞬时 `OSError` 并直接 `return [], 0`，`finally:`（`584-594`）仍以 `seen_names=set()` 调用 `_finalize_reconcile_state`，将 `self._sync_state[profile_id]` 中所有已完成文件的缓存条目全部弹出并写回 `download_sync_state.json`。目录真正不存在已由 `520-528` 行处理，此处瞬时错误不应清空有效缓存。
- 建议：在调用 `_snapshot_reconcile_context` 之前完成 `os.scandir(dl_dir)`，或标记 `scan_ok = False` 并在 `finally:` 中仅清理 `_reconcile_active[pid]` 而不覆盖 `_sync_state` 与 `_settling_deadlines`。

### 结论

- 前轮 finding 复核：
    - `t0395_code_f0001`（important）：**已消除**。`src/backend/cbrowser/next_core/artifacts_and_extensions.py:282-287` 已对 `cached.status == "quota_deferred"` 且 `cached.sha256` 非空的条目改按 `(cached.safe_name, cached.sha256) in snap.existing_dl_keys` 判重并结合配额判断跳过，未变超配额同名同大小覆盖文件不再重复读取或计算 SHA-256。
    - `t0395_code_f0002`（minor）：**已消除**。`src/backend/cbrowser/next_core/asgi_app.py:160-204` 已通过按事件循环隔离的 `WeakKeyDictionary` + 单环境 `asyncio.Lock` 与单调 `sync_next_seq`/`sync_applied_seq` 消除单事件循环及顺序多循环复用下旧 `active_downloads` 回写问题（多循环跨线程竞态残余见 `t0395_code_f0008`）。
    - `t0395_code_f0003`（minor）：**已消除**。原 `_items_lock` 内磁盘哈希已移出锁外（`675-679`），`_reconcile_active` 与 `_mutation_epochs` 亦已补齐 `on_quota_freed` 唤醒与 `_sync_state` 竞态防回写（但拆锁过程中引入了新的 `_items` 复活窗口，见新 finding `t0395_code_f0006`）。
    - `t0395_code_f0004`（minor）：**已消除**。`src/backend/cbrowser/next_core/download_sync.py:82-136` 已合并只读校验与暂存复制为单一 `stream_verify_and_copy` helper，`artifacts_and_extensions.py:238-251` 统一委托调用。
    - `t0395_code_f0005`（minor）：**修不彻底**。`asgi_app.py:315`（`app`，CC 由 42 降至 34）、`sandbox_zygote.py:702`（`_stop_profile_unlocked`，CC 降至 \<10）及原 `_load_sync_state`（已拆为 `download_sync.py:188,201`，CC 均 \<10）已达标，但 `artifacts_and_extensions.py` 中仍有 `reconcile_profile_downloads`（`506`，CC=17，基线 12）、`delete_artifact`（`651`，CC=18，基线 16）与新建 `_finalize_reconcile_state`（`394`，CC=16）达到或超过 CC≥15 阈值。
- 本轮新发现：4 条（important 2 条：`t0395_code_f0006`、`t0395_code_f0007`；minor 2 条：`t0395_code_f0008`、`t0395_code_f0009`）
- 未进表的提示：
    - **文件过大（净增行数且超标准阈值）**：`src/backend/cbrowser/next_core/artifacts_and_extensions.py`（1074 行，基线 603，净增 +471，≥ 800 行阈值；已抽离 `download_sync.py` 但仍建议将下载对账编排进一步独立成服务类）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（890 行，基线 870，净增 +20，≥ 800 行阈值）、`src/backend/cbrowser/next_core/asgi_app.py`（490 行，基线 411，净增 +79，≥ 400 行阈值）；测试文件 `tests/unit/test_t0395_incremental_download_sync.py`（993 行，新建，≥ 600 行测试源码阈值）与 `tests/integration/test_next_core_asgi_lifecycle.py`（720 行，基线 687，净增 +33，≥ 600 行测试源码阈值）。（注：`download_sync.py` 377 行与 `asgi_media_routes.py` 382 行均未超阈值）。
    - **圈复杂度 10–14 提示**：`src/backend/cbrowser/next_core/download_sync.py:82`（`stream_verify_and_copy`，CC=14）与 `335`（`run_download_sync_loop`，CC=11）；`src/backend/cbrowser/next_core/artifacts_and_extensions.py:294`（`_prepare_download_stage`，CC=13）、`598`（`_collect_download_delete_candidates`，CC=13）与 `439`（`_reconcile_entry`，CC=10）。
    - **范围外观察**：既有环境删除路径 `src/backend/cbrowser/next_core/profile_routes.py:62-64` 与 `src/backend/cbrowser/next_core/sandbox_zygote.py:871-885` 未调用 `ProfileArtifactCatalog.purge_profile_artifacts(pid)`（既有遗留，非本 task 引入）。
- 总体判断：Round 1 阻断项 `t0395_code_f0001`（超配额未变覆盖文件零读取）与 `download_sync.py` 模块拆分已落实，独立验证套（`tests/unit/test_t0372_core_decouple_and_unified_cli.py`、`test_repo_hygiene.py`、`test_t051_generation_hygiene.py`、`test_t0370_legacy_cleanup_and_deps.py`，共 24 passed）与 AC-0005 真机基准（`.scratch/e2e_t0395/ac0005_report.json`）均通过，但存在 2 条新发现的 `important` 阻断缺陷（`t0395_code_f0006` 并发删除复活窗口与 `t0395_code_f0007` 跨环境串行同步阻塞），需修复后重审。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/asgi_media_routes.py:305-309` 与 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:166-168,270-292` 确认 `GET /artifacts` 仅读取内存索引不扫描目录或等待校验，`synced` 与有 `sha256` 的 `quota_deferred` 未变文件均跳过内容读取与哈希计算，且 `download_sync_state.json` 跨重启持久化生效。
- AC-0002：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/download_sync.py:278-308,335-377`、`src/backend/cbrowser/next_core/asgi_app.py:167-213` 与 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:294-392` 确认后台事件监听与 1.0s 补偿巡检无列表请求自动入库、合并重复/乱序事件并推送单调 SSE `artifacts_changed`，同名同大小不同内容覆盖及原子替换均以 `(filename, sha256)` 独立建档并按 `downloads/{artifact_id}_{safe_name}` 取回正确内容。
- AC-0003：TICK-VOID，re_verified。单环境临时文件/符号链接拦截、跨环境隔离、静默期保护及超配额暂缓后 `on_quota_freed` 补登均已实现（`artifacts_and_extensions.py:52-57,230-236,367-374,551-561,686-693`），但 `download_sync.py:361-364` 在 `run_download_sync_loop` 中跨环境串行 `await sync_profile(pid, settle_seconds)`，一环境处理大文件校验复制期间会阻塞其他环境的 `.crdownload` 与静默期 `active_downloads` 休眠保护信号更新（`t0395_code_f0007`）。
- AC-0004：TICK-VOID，re_verified。重启全量对账、1.0s 补偿巡检、读写前后 `stat_sig` 防改写与 `on_profile_stopped` 停机后最终对账已实现，但 `artifacts_and_extensions.py:654-691` 将 `self._items.pop` 与 `self._save()` 放在第一段锁，而将原文件 unlink 延迟到无 `_profile_reconcile_lock` 且无待删保护的第二段锁，期间并发对账会把已删除条目重新登记复活（`t0395_code_f0006`）。
- AC-0005：TICK-VALID，trust_prior。依据实施侧实测脚本 `.scratch/e2e_t0395/live_benchmark_ac0005.py` 与 Round 2 代码修改后重跑产出的报告 `.scratch/e2e_t0395/ac0005_report.json`（`run_id=e54d66ec`，6 个常驻沙箱 + 112 个共 503,776,000 B 文件下空闲 CPU 中位数 0.9309%、每秒查询 CPU 中位数 0.9167%、历史文件零内容读取、1 MiB 新文件 0.449 s 完成可见并下载校验通过；reviewer 规则禁止重跑 Docker E2E）。

coverage = 4 / 5

verdict: FAIL

## Round 3 (2026-12-14T23:19:57+08:00)

- task：`t0395_incremental_download_reconciliation`
- spec：`docs/tasks/t0395_incremental_download_reconciliation/task.md`
- diff_anchor：`094b221f451e67c5a55b10b88767ba81232fa4ce`
- target：`git diff 094b221f451e67c5a55b10b88767ba81232fa4ce`
- round：3
- reviewed_at：2026-12-14T23:19:57+08:00

reviewed_scope: 566262635d4caa2e

### Findings

### t0395_code_f0010 - `artifacts_and_extensions.py` 存在未使用的 `import stat`

- 严重度：minor
- 锚点：代码质量（死代码：未使用的 import）
- 位置：`src/backend/cbrowser/next_core/artifacts_and_extensions.py:18`
- 问题：本 task 在 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:18` 新增了 `import stat`，Round 3 将文件校验与删除扫描拆分至 `download_sync.py`、`download_reconciler.py` 与 `artifact_delete.py` 后，`stat` 在 `artifacts_and_extensions.py` 内已无任何引用且未出现在 `__all__` 中。
- 建议：删除 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:18` 的冗余 `import stat`（可转后续清理，无需破坏当前 `reviewed_scope`）。

### 结论

- 前轮 finding 复核：
    - `t0395_code_f0005`（minor）：**已消除**。Round 3 将对账、删除、调度拆分至 `download_sync.py`（281 行）、`download_reconciler.py`（379 行）、`artifact_delete.py`（155 行）与 `download_scheduler.py`（366 行），`artifacts_and_extensions.py` 净减至 587 行（基线 603），`asgi_app.py` 净减至 409 行（基线 411），`asgi_media_routes.py` 净减至 382 行（基线 385）；全部本 task 新建或扩写分支函数圈复杂度均降至 CC ≤ 13（未超 15 阈值）。
    - `t0395_code_f0006`（important）：**已消除**。`src/backend/cbrowser/next_core/artifact_delete.py:73-155` 在第一段 `_items_lock` 内移除 `_items` 记录、立即 unlink `cached_hits` 并对需锁外哈希的 `to_hash` 条目登记引用计数 `_pending_deletes[profile_id][(filename, sha256)]`，在 `finally:` 第二段 `_items_lock` 完成 `verified_hits` unlink 后清理 `_pending_deletes`；`src/backend/cbrowser/next_core/download_reconciler.py:168-176` 在 `_commit_staged_download` 的 `_items_lock` 内校验 `_pending_deletes` 与 `is_safe_regular_file(entry_path, sig)`，彻底消除并发删除复活窗口且不引入重入锁死锁。
    - `t0395_code_f0007`（important）：**已消除**。`src/backend/cbrowser/next_core/download_scheduler.py:169-232, 303-306` 将 `run_download_sync_loop` 改写为按环境维护独立 `in_flight[pid]` 并发任务（信号量上限 `MAX_CONCURRENT_PROFILE_SYNCS = 32`）配合 `asyncio.wait(..., return_when=FIRST_COMPLETED)` 与 `pending_rerun` 重跑标记，并将 `sync_all_startup` 改为 `asyncio.gather` 并发执行；单环境大文件校验复制不再阻塞其余环境的 `active_downloads` 信号更新与发现通知。
    - `t0395_code_f0008`（minor）：**已消除**。`src/backend/cbrowser/next_core/artifacts_and_extensions.py:195-204` 新增 `reconcile_profile_downloads_with_epoch` 在 `_profile_reconcile_lock(profile_id)` 临界区内分配单调 `_reconcile_epochs[profile_id]`，`src/backend/cbrowser/next_core/download_scheduler.py:269-290, 318-322` 将 `_loop_locks` 初始化、`_applied_seq` 门控与 `_art_sse_seq` / `_hub._emit_sse` 统一纳入 `self._seq_lock` 保护，并在 `_on_quota_freed` 检查 `loop.is_closed()` 且用 `with suppress(RuntimeError):` 兜底停机竞态。
    - `t0395_code_f0009`（minor）：**已消除**。`src/backend/cbrowser/next_core/download_reconciler.py:52-57, 356-360` 将 `_scan_download_entries(dl_dir)` 移至 `_snapshot_reconcile_context` 与 `try ... finally: _finalize_reconcile_state` 之前，瞬时 `os.scandir` `OSError` 直接返回 `[], 0`，保留已有 `_sync_state` 与 `_settling_deadlines`。
- 本轮新发现：1 条（minor 1 条：`t0395_code_f0010`）
- 未进表的提示：
    - **文件过大（净增行数且超标准阈值）**：`src/backend/cbrowser/next_core/sandbox_zygote.py`（890 行，基线 870，净增 +20，≥ 800 行阈值；已抽离 `_await_write_quiescence` 与 `_invoke_post_stop_hook`，后续如继续扩展可考虑拆出活动信号/休眠评估模块）。（注：`artifacts_and_extensions.py` 587 行净减、`asgi_app.py` 409 行净减、`asgi_media_routes.py` 382 行，以及新建 `artifact_delete.py` 155 行、`download_reconciler.py` 379 行、`download_scheduler.py` 366 行、`download_sync.py` 281 行均未触发文件过大；测试源码 `test_next_core_asgi_lifecycle.py` 687→638 行净减、新建测试源码 162~490 行均低于 600 行阈值。）
    - **圈复杂度 10–14 提示**：`src/backend/cbrowser/next_core/download_reconciler.py:228`（`_persist_sync_state_unlocked`，CC=13）、`314`（`_run_entries_loop`，CC=11）、`155`（`_commit_staged_download`，CC=10）、`263`（`_reconcile_entry`，CC=10）；`src/backend/cbrowser/next_core/artifact_delete.py:73`（`_begin_delete_unlocked`，CC=12）；`src/backend/cbrowser/next_core/download_sync.py:114`（`stream_verify_and_copy`，CC=10）。
    - **范围外观察**：既有环境删除路径 `src/backend/cbrowser/next_core/profile_routes.py:62-64` 与 `src/backend/cbrowser/next_core/sandbox_zygote.py:871-885` 未调用 `ProfileArtifactCatalog.purge_profile_artifacts(pid)`（既有遗留，非本 task 引入）。
- 总体判断：Round 2 全部 5 条 finding（含两条阻断项 `t0395_code_f0006`、`t0395_code_f0007`）均已在当前模块拆分与重构中彻底修复，独立验证套件（`tests/unit/test_t0372_core_decouple_and_unified_cli.py`、`test_repo_hygiene.py`、`test_t051_generation_hygiene.py`、`test_t0370_legacy_cleanup_and_deps.py`，24 passed）与 AC-0005 真机基准（`.scratch/e2e_t0395/ac0005_report.json`）均通过，仅余 1 条非阻断 `minor`（`t0395_code_f0010` 未使用 `import stat`），满足全部 AC 规格契约。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/asgi_media_routes.py:305-309` 与 `src/backend/cbrowser/next_core/download_reconciler.py:90-109` 确认 `GET /artifacts` 纯读索引、无目录扫描及校验阻塞，且 `synced` 与有/无 `sha256` 的 `quota_deferred` 未变文件在周期巡检、启动全量对账及自动化断开路径均零内容读取。
- AC-0002：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/download_scheduler.py:42-72, 169-232, 275-301` 与 `src/backend/cbrowser/next_core/download_reconciler.py:112-208` 确认 `watchfiles` 事件监听与 1.0s 补偿对账自动登记新完成下载并推送单调 `artifacts_changed` SSE，合并重复/乱序事件并支持同名同内容去重与同名同大小不同内容独立建档取回。
- AC-0003：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/download_sync.py:28-33, 50-86, 256-281`、`download_reconciler.py:42-71, 145-191, 326-341`、`download_scheduler.py:169-232, 318-322`、`artifact_delete.py:126-155` 与 `sandbox_zygote.py:377, 806-843` 确认临时文件/符号链接拦截、跨环境隔离、跨环境并发同步不阻塞休眠保护、静默期 `active_downloads` 阻止休眠并在完成或取消后解除，以及超配额暂缓后删档 `on_quota_freed` 自动补登。
- AC-0004：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/download_sync.py:114-157`、`download_reconciler.py:155-208, 228-260, 347-379`、`artifact_delete.py:73-155`、`download_scheduler.py:303-306` 与 `sandbox_zygote.py:692-741` 确认重启并发对账、1.0s 补偿对账、读写前后 `stat_sig` 防改写、`cached_hits` 即时清理与 `_pending_deletes` 防并发删除复活窗口，以及停机后 `on_profile_stopped` 最终对账找回。
- AC-0005：TICK-VALID，trust_prior。依据实施侧隔离容器基准脚本 `.scratch/e2e_t0395/live_benchmark_ac0005.py` 及最新产物（时间戳晚于 Round 3 源码改动）`.scratch/e2e_t0395/ac0005_report.json`（`run_id=b17282c9`，6 个常驻沙箱 + 112 个共 503,776,000 B 历史文件下空闲 CPU 中位数 1.3471%、每秒查询 CPU 中位数 1.4135%、两组 `total_rchar_delta` 均仅 17,568 B 即历史文件零读取、投放 1 MiB 新文件 0.3956 s 可见且 0.4037 s 完成下载校验通过；reviewer 规则禁止重跑 Docker E2E）。

coverage = 4 / 5

verdict: PASS
