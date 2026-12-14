# Task review t0400（reviewer_focus: 通用）

- task：`t0400_flow_wait_review_followups`
- spec：`docs/tasks/t0400_flow_wait_review_followups/task.md`
- diff_anchor：`bf5cf820fd3c740eb6d2ba4228a89286cf35bfd7`
- target：`git diff bf5cf820fd3c740eb6d2ba4228a89286cf35bfd7`
- round：1
- reviewed_at：2026-12-15T02:02:00+08:00

reviewed_scope: 889c44a0f2de64df

## Findings

### t0400_gen_f0001 - `test_t0396_wait_error_recovery.py` 仍残留基线未用导入 `SessionError`

- 严重度：minor
- 锚点：AC-0003 周边清理遗漏（规范「范围」明确指明清理 `_image`，本条为同文件基线未用导入，无行为缺陷）
- 位置：`tests/unit/test_t0396_wait_error_recovery.py:14`
- 问题：`from cbrowser.agent_executor.session import ExecutorSession, SessionError` 中的 `SessionError` 在全文件 572 行内零引用（AST 导入扫描确认未使用），本轮移除 `_image` 时未顺手清理。
- 建议：将第 14 行收窄为 `from cbrowser.agent_executor.session import ExecutorSession`。

### t0400_gen_f0002 - `_make_fake_x11_reader` 使用可重入 `RLock` 而非生产态 `Lock`

- 严重度：minor
- 锚点：测试桩保真度（`src/backend/cbrowser/next_core/guest_daemon.py:366` 使用 `threading.Lock()`）
- 位置：`tests/unit/test_t0396_render_wait_arbitration.py:485`
- 问题：`X11FramebufferReader.__init__` 中 `self._read_lock` 为非重入 `threading.Lock()`，而新增辅助桩 `_make_fake_x11_reader` 构造的是 `threading.RLock()`。若未来改动误在持锁区间内重入 `_read_lock`（如在 `with self._read_lock:` 内调用 `_await_window_iconify` 或 `_restore_and_focus_window`），单测会通过而生产环境死锁（当前实现已核对无重入，且 `.scratch/e2e_t0400/probe_inside.py` 使用真实 `X11FramebufferReader` 的 `threading.Lock()` 运行通过）。
- 建议：将 `tests/unit/test_t0396_render_wait_arbitration.py:485` 改为 `threading.Lock()` 以与生产锁语义对齐。

### t0400_gen_f0003 - `_download_via_viewer` 超时用例依赖 2ms 真实墙钟预算进入等待态

- 严重度：minor
- 锚点：测试时序稳定性（`tests/unit/test_t0396_wait_error_recovery.py:274,299`）
- 位置：`tests/unit/test_t0396_wait_error_recovery.py:274`
- 问题：`test_download_via_viewer_format_clicked_timeout_exits_wait_and_raises_transient_error` 将 `_download_budget_sec` 桩为 `0.002` 且未桩 `time.monotonic`。在 `flow_viewer_wait.py:268-284` 中，第 0 次轮询点击菜单项后 `menuitems` 仍非空（`should_wait=False`），需第 1 次轮询在 `2ms` 期限内到达 `_sync_viewer_wait` 才会进入 `download_ready` 等待态；若宿主机高负载导致前两次轮询间隔超过 `2ms`，将在 `flow_viewer_wait.py:274` 提前超时退出并触发第 299 行 `assert (True, "download_ready") in s.wait_events` 偶发失败（本次实跑通过）。
- 建议：在该用例中同步桩定 `flow_viewer_wait.time.monotonic` 序列（或使用稍宽裕的预算如 `0.05` 并结合确定性时钟）消除墙钟抖动。

## 结论

- 本轮新发现：3 条（0 critical / 0 important / 3 minor）
- 未进表的提示：
    - `tests/unit/test_t0396_flow_wait_client.py:13` 存在基线遗留未用导入 `flow_mod`（本 task 未触及该行）。
    - `src/backend/cbrowser/next_core/guest_daemon.py` 全文件 2312 行属存量较大文件；本次拆分将 `set_browser_occluded` 及 5 个相关辅助方法（`_collect_matching_windows_locked`、`_find_pid_windows_locked`、`_map_and_activate_locked`、`_await_window_iconify`、`_restore_and_focus_window`）的 McCabe 圈复杂度均控制在 2–7（`< 15`），且保持 `_read_lock` 持锁边界、重发节拍与 `IsViewable` 后聚焦顺序不变。
    - `tests/unit/test_t0396_wait_error_recovery.py:478-572` 已在 `FLOW_ADAPTER` 动作级验证 `_image`、`_video`（含 `--max-cost` 拒批与合规单次提交）与 `_upscale` 配合 `set_render_wait` 的完整执行与等待态清理；等待期异常退出清理已由同文件 `_wait_new_tile` 与 `_download_via_viewer` 专项用例覆盖。
- 总体判断：3 条 AC 均已由实现代码、105 项定向单测/集成与真实 Zygote 容器 X11 遮蔽/恢复实景证据真实支撑，无 blocking finding（仅 3 条 non-blocking `minor`），判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对 `src/backend/cbrowser/next_core/guest_daemon.py:520-622` 保持 `_read_lock` 范围与 `IsViewable`（`map_state == 2`）后设焦点/重映射/0.5s 遮蔽与 2.0s 恢复超时契约不变，独立 AST 测得 6 个方法 McCabe 复杂度为 2–7（均 `< 15`），`test_t0396_render_wait_arbitration.py` 覆盖重试/超时/异常释锁路径，且核验 `.scratch/e2e_t0400/probe_inside.py`、`report.json`（`ok_engage=true`、`occluded_frame_map_state=0`、`ok_restore=true`、`restored_client_map_state=2`、`restored_center_rgba=[18, 89, 195, 255]`）及 `restored.png` 实景还原正确。
- AC-0002：TICK-VALID，re_verified。核对 `src/backend/cbrowser/agent_executor/sites/flow_viewer_wait.py:178-189,274-282` 与 `tests/unit/test_t0396_wait_error_recovery.py:268-572`，独立重跑确认 `test_download_via_viewer_format_clicked_timeout_exits_wait_and_raises_transient_error` 与 `test_flow_actions_with_set_render_wait_max_cost_and_single_submit` 真实覆盖超时退等抛 `transient_error`（保留 `charge_status`/`format_clicked`/`picked_name`/`body_tail`）及 `_image`/`_video`/`_upscale` 的 `--max-cost` 预检、单次提交与等待态清理。
- AC-0003：TICK-VALID，re_verified。核对 `tests/unit/test_t0396_wait_error_recovery.py:17,114-115,221-228` 已移除 `_image` 未用导入、占位断言与死字段并显式断言 `s4.evals_after_exit_attempt == 0`，`tests/unit/test_t0396_flow_wait_client.py:441` 注释准确对齐覆盖位置；独立重跑 `test_t0391_background_rendering.py`、`test_t0396*.py`、`tests/integration/test_t0396*.py`、`test_t0385_google_flow_generation_cli.py`、`test_repo_hygiene.py`、`test_t0370_legacy_cleanup_and_deps.py` 共 105 passed（53.95s），且 `py_compile` 与 `git diff --check` 零告警通过。

coverage = 3 / 3

verdict: PASS
