# Task review t0396（reviewer_focus: 代码）

- task：`t0396_flow_wait_rendering_cpu`
- spec：`docs/tasks/t0396_flow_wait_rendering_cpu/task.md`
- diff_anchor：`094b221f451e67c5a55b10b88767ba81232fa4ce`
- target：`git diff 094b221f451e67c5a55b10b88767ba81232fa4ce`
- round：1
- reviewed_at：2026-12-15T00:20:34+08:00

reviewed_scope: aa218e0cf75a3539

## Findings

### t0396_code_f0001 - guest_daemon `capture_preview` 回退路径重遮蔽未保留 `wait_mode` 导致核端与沙箱等待态失步

- 严重度：important
- 锚点：行为缺陷（与 AC-0001 / AC-0005 相关：预览回退重遮蔽丢失 `_background_wait_mode` 后，后续等待期安全轮询立即把窗口拉回可见，而核心仍以为窗口已遮蔽）
- 位置：`src/backend/cbrowser/next_core/guest_daemon.py:2006-2013`（关联 `1685-1701`、`1972`）
- 问题：`capture_preview` 在 `self._browser_occluded` 为真且 `Page.captureScreenshot` 返回空或失败进入回退路径时，只保存了 `was_occluded = self._browser_occluded`，未保存 `self._background_wait_mode`；`2007` 行调用 `self._restore_browser_window()`（会在 `1693` 行将 `_background_wait_mode` 清零为 `False`），随后 `2013` 行直接调用 `self._set_browser_occluded(True)`（默认 `wait_mode=False`）。若此时正处于 Flow `wait_mode` 等待期，下一次到达的只读轮询（如 `Runtime.evaluate`/`DOM.getDocument`）会在 `1972` 行因 `_background_wait_mode=False` 触发 `_restore_browser_window()` 恢复可见，而核端 `RenderWaitTracker.rendered_mode` 仍维持 `(True, True)`，导致核心后续 `sync_background_rendering` 因期望与缓存一致而跳过下发，等待降耗失效。
- 建议：在 `2006` 行同步保存 `was_wait_mode = self._background_wait_mode`，并在 `2013` 行恢复遮蔽时传入 `wait_mode=was_wait_mode`（`self._set_browser_occluded(True, wait_mode=was_wait_mode)`）。

### t0396_code_f0002 - `open_cdp_tunnel` 在 `cdp_open` 恢复窗口后建连失败会造成核心与沙箱遮蔽状态永久失步

- 严重度：important
- 锚点：违反 AC-0001 / AC-0004（与行为缺陷：隧道建连失败后既不恢复其余等待会话/空闲环境的遮蔽，也让核心误判窗口仍处于遮蔽态）
- 位置：`src/backend/cbrowser/next_core/sandbox_zygote.py:461-476`（关联 `src/backend/cbrowser/next_core/guest_daemon.py:1924-1936`、`src/backend/cbrowser/next_core/render_wait_policy.py:159-162`）
- 问题：`ZygoteSandboxCoordinator.open_cdp_tunnel` 在 `461` 行登记隧道后直接进入 `self.backend.open_cdp_tunnel(...)`，直到 `469` 行成功进入上下文后才调用 `await self.sync_background_rendering(profile_id)`，而外层 `476` 行 `finally` 只调用 `unregister_tunnel` 未再同步。与此同时，`guest_daemon.py:1926` 在收到 `cdp_open` 后会先执行 `self._restore_browser_window()`（把沙箱窗口恢复可见并清零 `_browser_occluded` / `_background_wait_mode`），再解析 `/json/version` 并连接浏览器 CDP WebSocket。若另一会话正在 `wait_mode`（或环境处于空闲遮蔽）且新建隧道在 `cdp_open` 恢复窗口后连接 CDP 失败抛出异常，沙箱窗口已变成可见态，而核端 `RenderWaitTracker.rendered` 仍保持 `True`，后续 `sync_background_rendering` 会在 `render_wait_policy.py:161` 因状态相等而直接返回，导致无法重新遮蔽或错误保持核端遮蔽缓存。
- 建议：在 `461` 行 `register_tunnel` 之后、`self.backend.open_cdp_tunnel` 之前先执行 `await self.sync_background_rendering(profile_id)`，并在外层 `finally` 注销隧道后补充同步（避免内层与外层重复同步）。

### t0396_code_f0003 - `run_wait_new_tile` 在 `timed_out=True` 时于 `finally` 吞掉 `CancelledError` 与恢复失败异常

- 严重度：important
- 锚点：违反 AC-0004（取消与超时清理路径未确保退出等待态且吞并取消/恢复异常）
- 位置：`src/backend/cbrowser/agent_executor/sites/flow_wait.py:128-145`
- 问题：`run_wait_new_tile` 超时跳出循环置 `timed_out = True` 后进入 `finally`，在 `131` 行调用 `await _set_wait_mode(ctx, False, phase="generation")` 退出等待。`133-135` 行使用 `except BaseException:` 并以 `if body_exc is None and not timed_out: raise` 兜底，导致 `timed_out=True` 期间若收到 `asyncio.CancelledError` 或退出等待返回 `CdpError("restore_failed")`，两者都会被静默吞掉；随后代码继续向下执行 `140-166` 行的 `read_tiles(ctx)`、`_sleep` 与 `_check_page_errors`，既破坏了异步任务取消语义，也会在窗口实际未恢复可见时继续做所谓的“可见期超时兜底复查”。
- 建议：不得吞掉 `asyncio.CancelledError`（`except asyncio.CancelledError: raise`）；对于非取消的退出等待异常，若 `timed_out=True` 时恢复失败，应记录明确状态或拒绝将后续检查视为可见恢复成功（同时保持不自动重试提交）。

### t0396_code_f0004 - `ExecutorSession.set_render_wait` 在 `applied=False` 时误置本地态，且非安全路径覆盖不全

- 严重度：minor
- 锚点：行为缺陷（stub 或 `stale` 返回 `applied=False` 时污染 `_render_wait_active`，造成同会话后续等待被误短路）
- 位置：`src/backend/cbrowser/agent_executor/session.py:123-147`（关联 `795-808`、`856-875`）
- 问题：`set_render_wait` 在 `146` 行无条件将 `self._render_wait_active` 设为 `target`，再在 `147` 行返回 `bool(res.get("applied", True))`。当遇到 `_serve_stub_cdp`（`asgi_ws_streams.py:262` 返回 `applied: False`）或 `stale: True` 响应时，方法返回 `False` 令调用方（`flow_wait.py:102`、`runtime.py:657`）跳过退出清理，但 `self._render_wait_active` 却已翻为 `True`，导致后续同会话再次调用 `set_render_wait(True)` 在 `127` 行被提前短路。此外，`extract_in_child_frames`（发 `Page.createIsolatedWorld`）与 `dialog_answer`（发 `Page.handleJavaScriptDialog`）未在入口调用 `_exit_render_wait()`，虽由服务端被动退出但会使客户端 `_render_wait_active` 残留为 `True`。
- 建议：仅在 `applied` 为真（或响应为 `stale` 且 `enabled` 明确一致）时更新 `self._render_wait_active`，并在 `extract_in_child_frames` 与 `dialog_answer` 入口补全 `await self._exit_render_wait()`。

### t0396_code_f0005 - `RenderWaitTracker.clear_tunnel_wait_if_active` 未兜底非 `wait_mode` 的残留遮蔽状态

- 严重度：minor
- 锚点：行为缺陷（防御性门控不完整：核端缓存仍为 `(True, False)` 时放行了非等待安全 CDP）
- 位置：`src/backend/cbrowser/next_core/render_wait_policy.py:271-284`
- 问题：`clear_tunnel_wait_if_active` 在 `272` 行以 `self.rendered_mode.get(profile_id, (False, False)) == (True, True)` 判断是否处于遮蔽态。若环境因初始同步失败仍滞留在普通遮蔽 `(True, False)`（`rendered[profile_id] == True`）且该隧道尚未进入等待（`was_waiting=False`），`275` 行会直接返回 `True`，使 `asgi_ws_streams.py:186` 未经核端再次同步即放行交互 CDP 指令（目前依赖 `guest_daemon` `cdp_send` 二次兜底）。
- 建议：将 `272` 行判定改为 `bool(self.rendered.get(profile_id, False))`，确保任意核端记录的遮蔽态在派发非等待安全指令前都经过恢复确认。

### t0396_code_f0006 - `asgi_app.py` 下载对账回调存在 verbatim 重复逻辑

- 严重度：minor
- 锚点：代码质量（DRY：`_sync_profile_downloads` 与 `_refresh_profile_activity` 主体重复）
- 位置：`src/backend/cbrowser/next_core/asgi_app.py:152-180`
- 问题：`_sync_profile_downloads`（`152-167`）与 `_refresh_profile_activity`（`169-180`）重复实现了 `artifacts.reconcile_profile_downloads`、`coordinator.activities` 更新以及 `artifacts_changed` SSE 广播，唯一差异仅在于是否在 `prev_dl != active_dl` 时调度 `_schedule_background_sync`。
- 建议：合并为单一 helper，通过关键字参数 `schedule_sync: bool = True` 控制是否调度异步同步。

### t0396_code_f0007 - `_schedule_background_sync` 创建异步任务未保留强引用

- 严重度：minor
- 锚点：健壮性（fire-and-forget `create_task` 未留引用集合）
- 位置：`src/backend/cbrowser/next_core/sandbox_zygote.py:316-321`
- 问题：`_schedule_background_sync` 调用 `loop.create_task(self.sync_background_rendering(profile_id))` 后未将任务保存到集合（如 `_background_sync_tasks` 并配合 `add_done_callback(discard)`），在部分 Python 运行时或高频触发场景下存在任务对象提前失去强引用或缺少生命周期追踪的风险。
- 建议：参考同文件 `_capture_reclaim_tasks` 模式登记并自动清理后台同步任务引用。

### t0396_code_f0008 - 多个新建或修改函数的圈复杂度超过 15

- 严重度：minor
- 锚点：圈复杂度标准（新建或本 task 新增分支的公开/核心函数 CC ≥ 15）
- 位置：`src/backend/cbrowser/agent_executor/sites/flow_wait.py:213`、`src/backend/cbrowser/agent_executor/sites/flow_wait.py:23`、`src/backend/cbrowser/next_core/asgi_ws_streams.py:48`、`src/backend/cbrowser/next_core/asgi_ws_streams.py:155`、`src/backend/cbrowser/next_core/asgi_app.py:206`、`src/backend/cbrowser/next_core/guest_daemon.py:1885`
- 问题：实测 McCabe 圈复杂度命中阈值：`flow_wait.py:run_download_via_viewer`（新建，CC=69）、`flow_wait.py:_match_fresh_tile`（新建，CC=16）、`asgi_ws_streams.py:_handle_set_render_wait`（新建，CC=15）、`asgi_ws_streams.py:_client_to_browser`（新增等待拦截分支，CC=15）、`asgi_app.py:app`（新增 `upload_pid` 分支，CC=46）与 `guest_daemon.py:_handle_client`（修改 `cdp_send` 条件分支，CC=57）。其中 `run_download_via_viewer` 将打开查看器、选格式、等 toast、下载拉取与超时兜底全部揉在一个轮询状态机内，后续维护成本高。
- 建议：将 `run_download_via_viewer` 拆分为查看器打开、菜单选择、等待轮询与结果拉取子步骤，并将 `_handle_set_render_wait` 参数校验抽为独立小函数。

## 结论

- 本轮新发现：8 条（`important` 3 条：`t0396_code_f0001`–`t0396_code_f0003`；`minor` 5 条：`t0396_code_f0004`–`t0396_code_f0008`）。
- 未进表的提示：
    - **文件过大提示（命中阈值且新建或净增行数）**：`src/backend/cbrowser/agent_executor/sites/flow_wait.py`（新建 412 行，≥ 400）、`src/backend/cbrowser/agent_executor/sites/runtime.py`（1191 → 1215 行，+24，≥ 800）、`src/backend/cbrowser/next_core/asgi_app.py`（411 → 434 行，+23，≥ 400）、`src/backend/cbrowser/next_core/asgi_ws_streams.py`（530 → 636 行，+106，≥ 400）、`src/backend/cbrowser/next_core/cdp_automation.py`（418 → 420 行，+2，≥ 400）、`src/backend/cbrowser/next_core/docker_backend.py`（769 → 785 行，+16，≥ 400）、`src/backend/cbrowser/next_core/guest_daemon.py`（2300 → 2306 行，+6，≥ 800）。另 `session.py`（-2）、`flow.py`（-202）、`sandbox_zygote.py`（-1）均有净减；新增测试文件（381 / 530 / 476 行）均低于 600 行阈值；`docs/spikes/s0036_flow_background_wait_contract/code/incontainer_probe.py`（619 行）为 spike 探针脚本已排除。
    - **圈复杂度 10–14 提示**：`src/backend/cbrowser/agent_executor/sites/flow_wait.py:85`（`run_wait_new_tile`，CC=14）、`src/backend/cbrowser/agent_executor/sites/flow_wait.py:177`（`_fresh_download_names`，CC=12）、`src/backend/cbrowser/next_core/asgi_ws_streams.py:236`（`_serve_stub_cdp`，CC=12）、`src/backend/cbrowser/next_core/render_wait_policy.py:14`（`compute_background_render_target`，CC=10）、`src/backend/cbrowser/next_core/render_wait_policy.py:189`（`set_tunnel_wait`，CC=10）；`session.py:516`（`click`，CC=11）与 `647`（`press_key`，CC=16）未新增分支。
    - **7 视角正交体检**：安全（WS Bearer/Host/Origin 与 `CdpTunnelFilter` 保留、参数校验与跨环境隔离无越权）、契约·Breaking（`wait_mode` 对旧测试替身兼容，`agent_executor` / `runtime_lifecycle` 原有契约未破坏）与文档·规格（`agent_executor.md`、`runtime_lifecycle.md`、`architecture.md`、`d0065`、`s0036`、`task.md` 未知契约已消除）均已核过，其余命中共 8 条记入上表。
    - **关联提示**：`t0393`（`todo`）计划整体退役 `capture_preview`，但在其落地前当前树仍保留 `capture_preview` 路由与守护进程实现，故 `t0396_code_f0001` 在当前分支仍需修复。
- 总体判断：核心等待降耗仲裁与 Flow 生命周期拆解整体结构清晰，但存在 `capture_preview` 回退丢失 `wait_mode`、`open_cdp_tunnel` 建连失败致核端/沙箱状态失步及 `run_wait_new_tile` 超时 `finally` 吞并 `CancelledError` / 恢复失败三项 `important` 缺陷，阻断合入，判 FAIL。
- 系统性 follow-up：无（已有 `t0393` 负责退役 `capture_preview`，其余均属本次交付内局部修复）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `render_wait_policy.py:14-40`、`sandbox_zygote.py:456-477,780-815` 与 `guest_daemon.py:1971-1985` 确认仅当查看器、音频、下载、上传均为空且全部活跃自动化隧道显式进入等待时才切入 `wait_mode`，未知态保持正常渲染且等待期间 `automation_sessions > 0` 仍阻止空闲休眠。
- AC-0002：TICK-VALID，re_verified。核查 `sandbox_zygote.py:316-326,425-434`、`asgi_app.py:152-160,350-364`、`asgi_ws_streams.py:170-198`、`render_wait_policy.py:213-257,259-284`、`session.py:123-152,516-749` 与 `guest_daemon.py:611-624` 确认查看器/并发会话/音频/上传/下载到达及非安全 CDP/交互操作前先恢复可见并在 `IsViewable` 后设焦点，且按连接与单调 `seq` 隔离并发与迟到信号。
- AC-0003：TICK-VALID，re_verified。核查 `cdp_rpc.py:291-334`、`flow_wait.py:23-125,293-402` 与 `asgi_app.py:152-160` 确认等待期放行 `DOM`/`AX`/`Runtime` 轮询、`candidate_seen >= 2` 规则完整保留、超时恢复可见后再复查并仅在选定格式闭单后等待且点击 Toast 下载前退出，传输期由 `active_downloads` 阻止遮蔽。
- AC-0004：TICK-VOID，re_verified。`flow_wait.py:128-145` 在 `timed_out=True` 路径的 `finally` 捕获 `BaseException` 吞并 `asyncio.CancelledError` 与 `restore_failed`，并在未确保恢复可见时继续执行后续轮询；且 `sandbox_zygote.py:461-476` 在 `cdp_open` 恢复窗口后若建连失败会造成核端与沙箱遮蔽状态失步（`t0396_code_f0002`、`t0396_code_f0003`）。
- AC-0005：TICK-VALID，trust_prior。审阅期按只读边界不重跑 Docker 基准；已核查 `.scratch/e2e_t0396/live_benchmark_ac0005.py` 确以隔离 `cbrowser-zygote:2.0.0` 容器驱动真实 `ExecutorSession` 与 `flow._wait_new_tile`/`_download_via_viewer`，配合 `.scratch/e2e_t0396/ac0005_report.json` 记录 generation wait（Chrome CPU -99.68%，软件渲染 -100%）与 download_ready wait（Chrome CPU -99.60%，软件渲染 -100%）及延迟/首点/截图/超时/断线恢复通过。

coverage = 4/5

verdict: FAIL

## Round 2 (2026-12-15T00:47:43+08:00)

- round：2
- reviewed_at：2026-12-15T00:47:43+08:00

reviewed_scope: 24a6445671bbc021

## Findings

### t0396_code_f0009 - `guest_daemon.X11FramebufferReader.set_browser_occluded` 在既有高复杂度函数内新增分支

- 严重度：minor
- 锚点：圈复杂度标准（函数 CC ≥ 15 且本 task 新增分支）
- 位置：`src/backend/cbrowser/next_core/guest_daemon.py:520-627`（新增分支位于 `615` 行）
- 问题：`set_browser_occluded` 基线 McCabe 圈复杂度已达 16，本 task 在 `615` 行新增 `if viewable:` 条件分支以延迟 `XSetInputFocus` 至窗口 `IsViewable`，使该函数圈复杂度增至 17（≥ 15 阈值）。该改动本身正确且不引发功能缺陷，但继续堆高超阈值函数分支。
- 建议：将 `occluded=False` 的恢复与 `IsViewable` 后设焦点等待循环拆为独立私有辅助方法（如 `_restore_and_focus_window`），把单函数圈复杂度降至 15 以下。

## 结论

- 前轮 finding 复核：
    - `t0396_code_f0001`：**已消除**。`src/backend/cbrowser/next_core/guest_daemon.py:2016-2024` 已在回退路径先保存 `was_wait_mode = self._background_wait_mode`，重遮蔽时通过 `self._set_browser_occluded(True, wait_mode=was_wait_mode)` 保留等待模式标志。
    - `t0396_code_f0002`：**已消除**。`src/backend/cbrowser/next_core/sandbox_zygote.py:464-476` 已在 `register_tunnel` 后、`self.backend.open_cdp_tunnel` 前先执行 `await self.sync_background_rendering(profile_id)`，并在外层 `finally` 注销隧道后补执行同步，消除 `cdp_open` 建连失败导致的核端与沙箱遮蔽状态失步。
    - `t0396_code_f0003`：**已消除**。`src/backend/cbrowser/agent_executor/sites/flow_wait.py:103-121,211-249` 已改为在 `_exit_wait_safely` 中显式 `except asyncio.CancelledError: raise` 保留取消语义；当 `timed_out=True` 且退出等待恢复失败时返回 `False`，`run_wait_new_tile:220-228` 立即抛出 `submitted_outcome_unknown`（`restore_failed=True`、`charge_status="unknown"`、不自动重试），不再伪装可见继续执行 `_post_restore_recheck`。`src/backend/cbrowser/agent_executor/sites/flow_viewer_wait.py:322-338` 与 `src/backend/cbrowser/agent_executor/sites/runtime.py:656-672` 亦保持同样不吞并 `CancelledError` 语义。
    - `t0396_code_f0004`：**已消除**。`src/backend/cbrowser/agent_executor/session.py:146-151` 仅在 `applied` 为真或 `stale` 携带布尔 `enabled` 时更新 `_render_wait_active`，且 `811` 行（`extract_in_child_frames`）与 `867` 行（`dialog_answer`）已补齐 `await self._exit_render_wait()`。
    - `t0396_code_f0005`：**已消除**。`src/backend/cbrowser/next_core/render_wait_policy.py:272-284` 的 `clear_tunnel_wait_if_active` 已按 `bool(self.rendered.get(profile_id, False))` 判定残余遮蔽，覆盖普通遮蔽 `(True, False)` 场景并校验同步后 `rendered` 已归 `False`。
    - `t0396_code_f0006`：**已消除**。`src/backend/cbrowser/next_core/asgi_app.py:186-203` 已合并为单 `_sync_profile_downloads(pid, *, schedule_sync=True)`，消除重复逻辑。
    - `t0396_code_f0007`：**已消除**。`src/backend/cbrowser/next_core/sandbox_zygote.py:147,317-324` 已通过 `_background_sync_tasks` 与 `add_done_callback(discard)` 保留后台同步任务强引用。
    - `t0396_code_f0008`：**已消除（注记残余项见 `t0396_code_f0009`）**。已拆出 `src/backend/cbrowser/agent_executor/sites/flow_viewer_wait.py` 与 `flow_wait.py` 辅助函数（`run_download_via_viewer` CC=10、`_match_fresh_tile` CC\<10），`asgi_ws_streams.py` 拆出 `_parse_render_wait_params`/`_dispatch_client_cdp_message`/`_pump_cdp_client_to_browser`（`_handle_set_render_wait` 与泵函数 CC 均 \<10），`asgi_app.py:app`（CC 43→36）与 `guest_daemon.py:_handle_client`（CC 56→51）圈复杂度均净下降；仅余 `guest_daemon.py:set_browser_occluded` 因本 task 新增 `if viewable:` 由 16 增至 17，单列为 `t0396_code_f0009`（`minor`）。
- 本轮新发现：1 条（`minor` 1 条：`t0396_code_f0009`；`critical` / `important` 0 条）。
- 未进表的提示：
    - **文件过大提示（命中阈值且新建或净增行数）**：`src/backend/cbrowser/agent_executor/session.py`（1068 → 1072 行，+4，≥ 800）、`src/backend/cbrowser/agent_executor/sites/runtime.py`（1191 → 1217 行，+26，≥ 800）、`src/backend/cbrowser/next_core/asgi_app.py`（411 → 431 行，+20，≥ 400）、`src/backend/cbrowser/next_core/asgi_ws_streams.py`（530 → 679 行，+149，≥ 400）、`src/backend/cbrowser/next_core/cdp_automation.py`（418 → 420 行，+2，≥ 400）、`src/backend/cbrowser/next_core/docker_backend.py`（769 → 785 行，+16，≥ 400）、`src/backend/cbrowser/next_core/guest_daemon.py`（2300 → 2317 行，+17，≥ 800）。拆分后新建实现文件 `flow_wait.py`（249 行）、`flow_viewer_wait.py`（338 行）与 `render_wait_policy.py`（284 行）均低于 400 行，`flow.py`（-201 行）与 `sandbox_zygote.py`（-1 行）净减；新增 4 个测试文件（424 / 530 / 529 / 263 行）均低于 600 行；`docs/spikes/s0036_flow_background_wait_contract/code/incontainer_probe.py`（619 行）为 spike 探针脚本已排除。
    - **圈复杂度 10–14 提示**：`src/backend/cbrowser/agent_executor/sites/flow_viewer_wait.py:13`（`_fresh_download_names`，CC=12）、`flow_viewer_wait.py:98`（`_pick_download_menuitem`，CC=10）、`flow_viewer_wait.py:217`（`_process_viewer_nodes`，CC=14）、`flow_viewer_wait.py:287`（`run_download_via_viewer`，CC=10）、`src/backend/cbrowser/next_core/asgi_ws_streams.py:279`（`_serve_stub_cdp`，10→12）、`src/backend/cbrowser/next_core/render_wait_policy.py:14`（`compute_background_render_target`，CC=10）；`asgi_app.py:app`（43→36）与 `guest_daemon.py:_handle_client`（56→51）均已下降。
    - **7 视角正交体检**：安全（Bearer/Host/Origin 与 `CdpTunnelFilter` 留存、参数校验与按环境/隧道隔离，无家目录或硬编码凭据泄露）、契约·Breaking（`wait_mode` 对旧测试替身签名向后兼容，`agent_executor`/`runtime_lifecycle` 既有契约未破坏）、性能与资源（`_background_sync_tasks` 持有强引用、无新增阻塞同步 IO 或 N+1）、健壮性与文档规格均已复核无阻塞缺陷。
- 总体判断：Round 1 全部 8 条代码 finding 均已修复验证，仅余 1 条非阻塞 `minor` 复杂度提示（`t0396_code_f0009`），全部 5 条 AC 实现完整且与规格一致，判 PASS。
- 系统性 follow-up：无（`t0396_code_f0009` 为非阻塞 `minor`，可按流程在 `progress.md` 处置表处理）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `render_wait_policy.py:14-40`、`sandbox_zygote.py:459-476,780-810` 与 `guest_daemon.py:1685-1695,2145-2152` 确认仅当查看器、音频、上传、下载均为空且全部活跃自动化会话对应隧道均显式进入等待时才切入 `wait_mode`，未知态保持正常渲染且等待期间 `automation_sessions > 0` 仍阻止空闲休眠。
- AC-0002：TICK-VALID，re_verified。核查 `sandbox_zygote.py:317-328,421-437,459-476`、`asgi_app.py:52-83,186-209`、`asgi_ws_streams.py:48-138`、`render_wait_policy.py:189-284`、`session.py:123-155,347-1058` 与 `guest_daemon.py:614-620,1885-1906` 确认查看器/并发会话/音频/上传/下载及非安全 CDP/交互操作前均同步恢复正常渲染并在 `IsViewable` 后设焦点，单调 `seq` 与按连接/环境隔离防迟到和跨环境误降频。
- AC-0003：TICK-VALID，re_verified。核查 `cdp_rpc.py:407-450`、`flow_wait.py:50-81,124-249`、`flow_viewer_wait.py:13-46,217-338` 与 `asgi_app.py:186-209` 确认等待期放行只读轮询、保留 `candidate_seen >= 2` 与超时恢复后可见复查，格式点击闭单后方进入等待且点击 Toast 下载前先退出，实际传输期由 `active_downloads` 阻止遮蔽。
- AC-0004：TICK-VALID，re_verified。核查 `flow_wait.py:103-121,212-249`、`flow_viewer_wait.py:260-284,322-338`、`runtime.py:656-672`、`sandbox_zygote.py:459-476` 与 `session.py:123-155,209-224` 确认成功、取消（不吞并 `CancelledError`）、异常、断线与超时恢复失败均清理等待状态并保留预检、错误分类、扣费状态与无自动重试，且 `open_cdp_tunnel` 建连失败不致状态失步。
- AC-0005：TICK-VALID，trust_prior。审阅期按只读边界不重跑 Docker 基准；已核查 `.scratch/e2e_t0396/live_benchmark_ac0005.py:516-740` 与 `.scratch/e2e_t0396/ac0005_report.json`（`run_id=be65c6ee`）在同机隔离 `cbrowser-zygote:2.0.0` 容器对称结果注入时序下记录 generation wait（Chrome CPU -99.32%，软件渲染 -100.0%，发现延迟 +1.454s \<= 2.0s）与 download_ready wait（Chrome CPU -98.79%，软件渲染 -100.0%，Toast 延迟 +0.297s \<= 1.0s）及首点/截图/超时/断线恢复通过。

coverage = 4/5

verdict: PASS
