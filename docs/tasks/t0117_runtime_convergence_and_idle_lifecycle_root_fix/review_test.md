# Task review t117（reviewer_focus: 测试）

- task：`t117_runtime_convergence_and_idle_lifecycle_root_fix`
- spec：`docs/tasks/t117_runtime_convergence_and_idle_lifecycle_root_fix/task.md`
- diff_anchor：`5432fc9287826d0973f662ada3bad3589d410097`
- target：`git diff 5432fc9287826d0973f662ada3bad3589d410097`
- round：8
- reviewed_at：2026-12-01T19:58:20+08:00
- 说明：前轮报告见 `.scratch/review_r7/review_test.md`（更早轮次见 `review_r2`–`review_r6`）；finding_id 跨轮续编。本轮为 md_format 排版后的最终复核：实现与 final16 真实栈证据未变，测试文件自 Round 7 起无改动。

reviewed_scope: c17f36ba4f508136

## Round 8 (2026-12-01T19:58:20+08:00)

reviewed_scope: c17f36ba4f508136

### 复验记录

- 交付变化核对：相对 Round 7（19:41 复核）仅有文档时间戳变化——`docs/specs/runtime_lifecycle.md`、`docs/specs/profile_preview.md`、`docs/specs/webrtc_remote_display.md`（19:49:34）、`docs/pending/p191_t117_review_test_residual_gaps.md`（19:48:23）、`progress.md`（19:50:17）；全部实现与测试文件最新 mtime 为 18:26，早于 Round 7 且本轮未变；`.scratch/gate_e2e_final16/manifest.json`/`junit/e2e.xml` mtime 19:25:04–06，同样早于 Round 7 且未变。
- `python3 .repo_template/scripts/md_format.py --check` → `格式一致`，本轮排版未引入格式漂移。
- 定向重跑：`PYTHONPATH=src/backend pytest tests/unit/test_t117_lifecycle_regressions.py tests/unit/test_t113_idle_sleep_behavior.py tests/unit/test_runtime_agent_preview.py tests/unit/test_t113_consumer_interest.py -q` → 51 passed。
- 集成重跑：`PYTHONPATH=src/backend pytest tests/integration/test_t113_lifecycle_integration.py tests/integration/test_t115_intent_bound_error.py tests/integration/test_gateway_control.py -q` → 22 passed。
- final16 证据核对：`all_passed=true`，run_id `07437c2bf44549139ac9bd5a95de5d95`；JUnit unit 2625 cases/0 failures/13 skipped、integration 265/0/18、e2e 114 cases/0 failures/2 skipped；e2e 含 `test_t117_zero_viewer_media_network_loss_and_gateway_reattach`（92.117s）与 `test_t117_idle_wake_first_frame_three_samples`（113.641s）。
- `git status --short --untracked-files=all` 无 reviewer 不可见未跟踪交付文件；指纹重算为 `c17f36ba4f508136`，与 prompt 一致。

### 前轮 finding 复核

- t0117_test_f0011（minor）：仍存在。`tests/unit/test_t117_lifecycle_regressions.py:64-98`、`:218-266` 的零 Viewer 拓扑修复用例仍只断言 rebuild/attach 与不启动 Stream，未断言 `_stream_replace_attempts` 不变；p191 跟踪。
- t0117_test_f0012（minor）：仍存在。`tests/unit/test_runtime_agent_preview.py:355-401` 仍直接调用 `rebuild_preview_policies_from_authority()`，未经过 `start()` 创建的 `_preview_rebuild_task`；`:494-526` 的投递重注册仍直接清 delivery 后重发，未驱动观察循环 pending 分支；p191 跟踪。
- t0117_test_f0017（minor）：仍存在。`tests/integration/test_t113_lifecycle_integration.py:446-459` 仍只断言 `observer_id` 为真值（`interest_calls[-1][3]`），未用双认证会话验证观察者隔离；p191 跟踪。
- t0117_test_f0020（minor）：仍存在。`X-Cbrowser-Idle-Decision-At` 的 Supervisor 发送（`src/backend/cbrowser/supervisor/core.py:3091-3096`）与 `src/backend/cbrowser/api/internal_supervisor.py:120-146` 解析仍无测试；预览获取、viewer active 与 automation 的 `note_consumer_demand` 接线仍未逐项断言；p191 跟踪。
- t0117_test_f0023（minor）：仍存在。`tests/unit/test_t117_lifecycle_regressions.py:153-212` 的“real replace path”用例 `ActiveSession.stream_container_id` 仍为 `None`（`:181-183`），走 fresh 失败扣额分支，未执行 `src/backend/cbrowser/supervisor/core.py:1252-1263` 的 `replacing_existing=True` 分支；p191 跟踪。
- t0117_test_f0024（minor）：仍存在。`tests/unit/test_t113_idle_sleep_behavior.py:363-385` 仍直接写 `core._preview_interest_expiry["p1"] = 105.0`，未经过 `set_preview_interest(ttl_seconds=...)` 覆盖或 control 路由；p191 跟踪。
- t0117_test_f0025（minor）：仍存在。`tests/unit/test_t117_lifecycle_regressions.py:366-397` 慢写在途用例仍用 `asyncio.sleep(0.01)` 排序，未用 `asyncio.Event` 做阶段同步；p191 跟踪。
- t0117_test_f0022：前轮 critical 已消除且无回归；慢写用例仍传 `expected_intent_generation`（`tests/unit/test_t117_lifecycle_regressions.py:380-397`），Repository 缺失代次 no-op 另有 `tests/integration/test_t113_lifecycle_integration.py:316-335` 独立覆盖。
- 危险模式扫描：本轮测试文件无新增 diff；复核现有新增测试无恒真断言、无删/反转 expect、无注释断言、无 `.skip`/`.only`、无条件跳过、无阈值放大；新增文件中的 `# type: ignore[method-assign]`（如 `tests/unit/test_t117_lifecycle_regressions.py:39`、`:1596` 等）为仓库既有（全仓 tests 118 处）动态替换方法的类型检查抑制，不掩盖运行期失败，不按静默错误处理。
- 改测方向复核：本轮无测试改动。前轮测试适配（`tests/e2e/test_profile_preview_e2e.py:209-214` 异步捕获竞态重取 ETag、`tests/e2e/test_workbench_layout.py:54-67` 按需解析 Stream、`tests/integration/test_t113_lifecycle_integration.py` 补 `expected_intent_generation` header）均未变，仍与 Round 7 判定一致，非迁就实现弱化断言。

## Findings

无新增 finding。前轮遗留 minor：t0117_test_f0011、f012、f017、f020、f023、f024、f025，均由 `docs/pending/p191_t117_review_test_residual_gaps.md` 跟踪，不阻断。

## 结论

- 前轮 finding 复核：f011、f012、f017、f020、f023、f024、f025 仍存在（minor，p191 跟踪）；f022 已消除且本轮重跑无回归；其余前轮 finding 无回归。
- 改测方向复核：无。本轮无测试改动；实现与 final16 证据未变。
- 本轮新发现：0 条。
- 未进表的提示：AC-0003 的“下一次扫描 ≤30s”仍无独立计时断言（E2E 以 30/45/90s poll 间接约束）；AC-0004 E2E 未直接断言 Stream 端点 IP（断言媒体网 subnet/IPRange/Gateway 固定 IP）；AC-0005 “文件新 epoch enable 覆盖旧内存 disable”已有用例但相反方向的 disable 覆盖覆盖仍可扩展；AC-0006 手动重启后的空闲计时重算无独立计时用例。均为可选覆盖扩展。
- 总体判断：PASS。本轮仅 markdown 排版变化，测试与实现未变；定向 unit 51 passed、integration 22 passed，final16 全门禁 `all_passed=true` 且两条 t117 真实栈 E2E 通过；剩余均为 p191 跟踪的 minor。
- 系统性 follow-up：p188、p189、p190、p191 已登记；无需新增。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_t117_viewer_release_clears_handshaking_from_presence`、`test_t117_unknown_presence_keeps_consumer_alive`、`test_t117_late_release_does_not_clear_newer_viewer`、`test_t117_inflight_presence_snapshot_does_not_clear_new_demand`、`test_t117_presence_foreground_and_gateway_epoch` 与 `tests/integration/test_gateway_control.py` 的 presence/实例围栏断言本轮重跑通过。
- AC-0002：TICK-VALID，re_verified。真实 fresh 失败扣额、成功启动不扣额、窗口后续跑、并发额度门与替换失败扣额用例本轮重跑通过；真实替换分支逐次扣额覆盖缺口仍为 minor（f023）。
- AC-0003：TICK-VALID，re_verified。`test_t117_scan_repairs_zero_viewer_media_topology` 经 `scan_and_reconcile_existing()` 断言 rebuild/attach 且不启动 Stream，`test_t117_zero_viewer_repairs_media_without_stream`、`test_t117_attached_media_skips_redundant_attach`、`test_t117_topology_repair_skips_when_stream_lock_is_held` 本轮重跑通过；30 秒上界未独立计时。
- AC-0004：TICK-VALID，trust_prior。`tests/e2e/test_t117_media_topology_recovery_e2e.py` 断言 Gateway 脱离、媒体网缺失、配置漂移三故障先被证明，修复后固定 subnet/IPRange/Gateway IP、Browser PID/容器 ID 保持、每故障请求到首帧 ≤20s、3 个健康 Viewer 中位数 ≤5s、3 次唤醒中位数 ≤20s（p189）、单 Stream 与 IPC/X11/Pulse；`.scratch/gate_e2e_final16/junit/e2e.xml` 记录两条用例 92.117s/113.641s 通过，final16 证据本轮未变且未重跑真实栈。
- AC-0005：TICK-VALID，re_verified。coordinator observer-scoped release/expiry、策略 epoch/重启重建、投递重注册与租约续期用例本轮重跑通过；Supervisor 绝对租约到期由 `test_t117_supervisor_expires_preview_interest_lease` 覆盖；ttl 覆盖与 control 路由接线缺口见 f024（minor）。
- AC-0006：TICK-VALID，re_verified。慢写在途消费者用例已传 `expected_intent_generation` 并断言最终 running；同代次合法休眠、缺失/陈旧代次 HTTP 200 状态不变与 wake 代次栅栏由 t113 单元/集成用例覆盖，本轮重跑通过；慢写阶段同步残余见 f025（minor）。
- AC-0007：TICK-VALID，re_verified。`test_t113_consumer_interest` 与新增 presence/release 用例覆盖未知信号 fail-safe、幂等释放、后台 viewer 不算零；源码扫描未发现绕过 `update_consumer_interest` 的独立 `handshaking`/`wants_media` 写入路径。
- AC-0008：TICK-VALID，trust_prior。`.scratch/gate_e2e_final16/manifest.json` `all_passed=true`，run_id `07437c2bf44549139ac9bd5a95de5d95`；unit 2625/0、integration 265/0、e2e 114 cases/0 failures（2 个既有 skip）；唯一排除项 `test_supervisor_real_container_retry_e2e` 与 p188 的主仓基线一致；本轮未重跑完整 E2E。

coverage = 6 / 8

verdict: PASS
