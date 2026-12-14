# Task review t0396（reviewer_focus: 测试）

- task：`t0396_flow_wait_rendering_cpu`
- spec：`docs/tasks/t0396_flow_wait_rendering_cpu/task.md`
- diff_anchor：`094b221f451e67c5a55b10b88767ba81232fa4ce`
- target：`git diff 094b221f451e67c5a55b10b88767ba81232fa4ce`
- round：1
- reviewed_at：2026-12-15T00:19:03+08:00

reviewed_scope: aa218e0cf75a3539

## Findings

### t0396_test_f0001 - AC-0005 下载就绪等待缺少同口径同注入时序的发现延迟基线对照与门禁断言（且生成等待两组注入时序不一致）

- 严重度：important
- 锚点：违反 `[deploy] AC-0005`（"在同机隔离环境对生成等待和下载就绪等待分别对照。……相同结果注入时序下，发现延迟相对基线增加不超过一次原有轮询间隔"）及上下文区「测试策略」（"固定两组结果时序、轮询频率及下载数据集"）。
- 位置：`.scratch/e2e_t0396/live_benchmark_ac0005.py:525-570,601-668,750-760`；`.scratch/e2e_t0396/ac0005_report.json:164-165,329-330`
- 问题：
    1. 在 `download_ready_wait` 组，基线 `normal_discovery_sec`（`0.091s`，`.scratch/e2e_t0396/live_benchmark_ac0005.py:601-610`）未运行 `flow_mod._download_via_viewer`，而是先写入 `toast_ready=True` 后直接执行 `ctx.locate_ref(text="Download", role="button")`；降耗侧（`646-667` 行）运行完整 `flow_mod._download_via_viewer` 并将 `reduced_download_e2e_sec`（`2.623s`）计至点击下载、1.0s 轮询间隔等待、artifact 对账与 `pull_artifact` 完成为止，未单独采集与基线同口径的 toast 发现延迟。同时脚本断言区（`750-760` 行）完全缺失对 `download_ready_wait` 发现延迟增幅 `<= 1.0s` 的检查；现有报告中两组数字口径不同且相差 `2.532s > 1.0s`，无法验证下载就绪等待满足 AC-0005 发现延迟上限。
    2. 在 `generation_wait` 组，正常基线单次直接写入 `GEN_NORM_1`（`527-535` 行，`4.015s` 计入 `0.3s` 注入前等待），而降耗侧使用 `GEN_TMP_1 -> 2.1s -> GEN_RED_1` 两次状态切换（`558-570` 行，扣减全部 `2.4s` 得 `3.689s`），两组结果注入时序不一致。
- 建议：在 `.scratch/e2e_t0396/live_benchmark_ac0005.py` 中对生成等待与下载就绪等待两组均固定完全一致的结果注入时序与起止计时口径：为 `download_ready_wait` 补充 `_noop_wait` 下走相同 `flow_mod._download_via_viewer` 与相同 `toast_ready` 注入时序的基线对比，单独记录双方从注入 `toast_ready` 到首次定位 `Download` toast 按钮的发现延迟并增加硬断言 `dl_red_discovery_delay - dl_norm_discovery_delay <= 1.0`；将 `generation_wait` 基线与降耗侧统一为同一注入序列与起算时刻，重跑隔离容器基准并更新 `.scratch/e2e_t0396/ac0005_report.json` 与 `docs/tasks/t0396_flow_wait_rendering_cpu/progress.md`。

### t0396_test_f0002 - `test_site_context_and_flow_generation_wait_lifecycle` 注释声明覆盖 `risk_rejected` 但实际缺测，且下载与会话错误退出分支可补充

- 严重度：minor
- 锚点：AC-0003 / AC-0004（错误分类与异常退出等待态清理覆盖完备性）。
- 位置：`tests/unit/test_t0396_flow_wait_client.py:307-313,441-450,454-530`
- 问题：`tests/unit/test_t0396_flow_wait_client.py:441` 注释写为 `# 3. CancelledError & risk_rejected always clear wait without masking.`，但 `442-450` 行仅通过 `extract` 抛出 `asyncio.CancelledError` 验证清理，未在启用 `set_render_wait` 的会话上验证 `risk_rejected` / `safety_rejected` 抛出时退出等待并保留 `charge_status`（`tests/unit/test_t0385_google_flow_generation_cli.py:762-790` 使用的 `FakeSession` 未实现 `set_render_wait`，该路径中 `wait_entered` 为 `False`）；此外 `test_flow_download_via_viewer_wait_and_toast_restore` 未覆盖无 toast 直落盘、超时 `transient_error` / `unsupported_capability` 时退出 `download_ready` 等待，以及 `ExecutorSession.set_render_wait(False)` 收到 `-32000 restore_failed` 报错时保留 `_render_wait_active` 并阻断交互调用的路径。
- 建议：在 `tests/unit/test_t0396_flow_wait_client.py` 补齐 `risk_rejected` / `safety_rejected`、`_download_via_viewer` 超时/直落盘与 `ExecutorSession` `restore_failed` 报错用例（或同步修正 `441` 行注释）。

### t0396_test_f0003 - `active_uploads` 仅通过内部属性直接赋值验证，缺少经由 `asgi_app` 上传请求打断等待与双向跨环境隔离用例

- 严重度：minor
- 锚点：AC-0001 / AC-0002（上传路由同步唤醒与多 Profile 双向隔离）。
- 位置：`tests/unit/test_t0396_render_wait_arbitration.py:188-197,245-248`（对应生产改动 `src/backend/cbrowser/next_core/asgi_app.py:351-363`）
- 问题：`tests/unit/test_t0396_render_wait_arbitration.py:245-248` 通过直接改写 `coord.activities[pid_a].active_uploads = 1` 并手工调用 `coord.sync_background_rendering(pid_a)` 验证上传阻断，未像下载那样在 `tests/integration/test_t0396_wait_lifecycle_integration.py` 中通过真实 `asgi_app` `POST /api/v1/profiles/{pid}/artifacts` 传输链路验证 `asgi_app.py:351-363` 新增的自动退避与释放重入；此外 `188-197` 行仅验证了 `pid_a` 进入等待不误伤 `pid_b`，未补充 `pid_b` 执行等待/查看器/断连时 `pid_a` 状态不受影响的反向断言。
- 建议：在 `tests/integration/test_t0396_wait_lifecycle_integration.py` 增补一个在途 `POST /api/v1/profiles/{pid}/artifacts` 请求中断与恢复 `wait_mode` 的集成用例，并在 `tests/unit/test_t0396_render_wait_arbitration.py` 补充 `pid_b` 操作不影响 `pid_a` 等待态的反向断言。

## 结论

- 改测方向复核：无（本 task 全部测试为新增文件 `tests/unit/test_t0396_render_wait_arbitration.py`、`tests/unit/test_t0396_flow_wait_client.py` 与 `tests/integration/test_t0396_wait_lifecycle_integration.py`，未修改或删除既有测试）。
- 危险模式扫描：已扫描全部 3 个新增测试文件及 `.scratch/e2e_t0396/live_benchmark_ac0005.py`，测试文件内无 `.skip`/`.only`/`xfail`、恒真断言、弱化/删除断言或抑制校验注解（仅 `.scratch/e2e_t0396/live_benchmark_ac0005.py:524,536,644,668` 存在用于基准测试桩替换的 `# type: ignore[method-assign]`，不掩盖失败）。
- 本轮新发现：3 条（`important` 1 条，`minor` 2 条）。
- 未进表的提示：
    - `src/backend/cbrowser/agent_executor/sites/runtime.py:655-670` 新增的 `SiteContext.render_wait` 上下文管理器当前无单测直接调用（生产路径 `flow_wait.py` 直接调用 `ctx.set_render_wait`）。
    - `src/backend/cbrowser/agent_executor/session.py:795-881` 中的 `extract_in_child_frames`（发送非安全方法 `Page.createIsolatedWorld`）与 `dialog_answer` 未像其他交互方法那样先调用 `_exit_render_wait()`；虽服务端 `asgi_ws_streams.py` 与 `guest_daemon.py` 会先强制恢复窗口（不破坏可见性安全），但 `ExecutorSession._render_wait_active` 会留在 `True`，若同一会话后续再调用 `set_render_wait(True)` 会被本地状态短路。
    - 可在 `tests/unit/test_t0396_flow_wait_client.py` 或 `tests/integration/test_t0396_wait_lifecycle_integration.py` 补充完整 Flow action（`_image`/`_video`/`_upscale`）结合 `set_render_wait` 与提交按钮点击计数 `== 1` 的回归用例。
- 总体判断：存在 1 条 `important` finding（`t0396_test_f0001`）且 `AC-0005` 判 `TICK-VOID`，测试审查判定 `FAIL`。
- 系统性 follow-up：无（已只读核查 `.repo_template/scripts/task.py list`，现有开放任务 `t0392`/`t0393`/`t0395` 均不涉及本次基准延迟校验缺口）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已核对并运行 `tests/unit/test_t0396_render_wait_arbitration.py`、`tests/unit/test_t0396_flow_wait_client.py` 与 `tests/integration/test_t0396_wait_lifecycle_integration.py`（13 passed in 2.20s），验证全部活跃会话显式等待与四类活动阻断真值表、普通/未知态保持正常渲染及 `evaluate_idle_sleep` 等待期保活免休眠。
- AC-0002：TICK-VALID，re_verified。已核对并运行上述 3 个测试文件（13 passed），验证查看器/并发会话/可听音频回调/下载上传立即退避、`ExecutorSession` 全部 12 个交互/导航/上传/清理接口及 WS/guest 代理在点击输入截图前同步恢复可见与聚焦、单调 `seq` 拒迟到及跨环境隔离，并核查 `.scratch/e2e_t0396/restored_screen.png` 确认首次点击与截图为当前内容。
- AC-0003：TICK-VALID，re_verified。已核对并运行 `test_site_context_and_flow_generation_wait_lifecycle`、`test_flow_download_via_viewer_wait_and_toast_restore` 及 `test_full_asgi_wait_lifecycle_concurrent_session_and_recovery`（13 passed），验证等待期生成与放大就绪发现、`candidate_seen >= 2` 防临时 token 误认、超时前恢复复查防 `rAF` 漏检及 `.crdownload` 阻断降耗不中断传输。
- AC-0004：TICK-VALID，re_verified。已核对并运行 `test_t0396_flow_wait_client.py` 与 `test_t0396_wait_lifecycle_integration.py`（13 passed）及 `flow.py` / `flow_wait.py` 源码，验证成功、`CancelledError`、超时（`submitted_outcome_unknown` / `charge_status=unknown` 无重试）、`restore_failed` 拒绝及断线后清理等待态且后续会话正常交互，且保留费用预检与错误分类。
- AC-0005：TICK-VOID，trust_prior。未在审查侧启动 Docker 重跑容器基准，依赖既有 `.scratch/e2e_t0396/live_benchmark_ac0005.py`、`.scratch/e2e_t0396/ac0005_report.json` 与 `.scratch/e2e_t0396/restored_screen.png`；产物显示两组 3x20s CPU 中位数降约 99.6%+ 且交互/下载/失败检查通过，但 `download_ready_wait` 缺失同 `_download_via_viewer` 流程与同注入时序的发现延迟基线对照及 `<= 1.0s` 断言，`generation_wait` 两组结果注入时序亦不对称，不足以支撑 AC-0005 打勾。

coverage = 4 / 5

verdict: FAIL

## Round 2 (2026-12-15T00:47:23+08:00)

- task：`t0396_flow_wait_rendering_cpu`
- spec：`docs/tasks/t0396_flow_wait_rendering_cpu/task.md`
- diff_anchor：`094b221f451e67c5a55b10b88767ba81232fa4ce`
- target：`git diff 094b221f451e67c5a55b10b88767ba81232fa4ce`
- round：2
- reviewed_at：2026-12-15T00:47:23+08:00

reviewed_scope: 24a6445671bbc021

### Findings

#### t0396_test_f0004 - `test_t0396_wait_error_recovery.py` 残留未用占位断言与未消费辅助记录，且 `_download_via_viewer` 超时 `transient_error` 缺单测

- 严重度：minor
- 锚点：AC-0003 / AC-0004（测试结构清理与错误退出分支覆盖完备性）
- 位置：`tests/unit/test_t0396_wait_error_recovery.py:16,113-114,139,153-154,219-225,263`；`tests/unit/test_t0396_flow_wait_client.py:441`
- 问题：
    1. `tests/unit/test_t0396_wait_error_recovery.py:16` 导入 `_image` 并在 `263` 行保留存在性占位断言 `assert _image is not None`（未实际调用 `_image`），同时 `_WaitCapableSession` 在 `113-114,139,153-154` 行记录 `eval_calls_after_timeout` 与 `generate_clicks`，但全文件未对这两个字段做任何断言（`219-225` 行虽已通过 `restore_failed=True` 验证短路分支，未顺带校验未继续触发复查）。该占位行不作为任何 AC 证据且未掩盖 `198-262` 行真实清理与错误码断言，故定级为 `minor`。
    2. `tests/unit/test_t0396_flow_wait_client.py:441` 注释仍写为 `# 3. CancelledError & risk_rejected always clear wait without masking.`（`risk_rejected` 实测于 `test_t0396_wait_error_recovery.py:199-204`）；另 `flow_viewer_wait.py:178-189` 中格式已点击但预算到期未落盘触发 `transient_error` 退出等待的分支尚无单测覆盖。
- 建议：删除 `tests/unit/test_t0396_wait_error_recovery.py:16,263` 未用 `_image` 导入与占位断言（或补充真实 `_image`/`_video` 结合 `set_render_wait`、`--max-cost` 与提交点击计数断言），对 `s4` 补充退出后零复查断言或清理无用记录字段，补齐 `_download_via_viewer` `transient_error` 超时单测并同步修正 `tests/unit/test_t0396_flow_wait_client.py:441` 注释。

### 结论

- 前轮 finding 复核：
    - `t0396_test_f0001`（important）：**已消除**。`.scratch/e2e_t0396/live_benchmark_ac0005.py:530-578` 将 `generation_wait` 正常与降耗发现延迟对照统一到同函数 `_run_symmetric_gen_discovery`（相同 `0.3s -> TMP -> 1.1s -> FINAL` 注入时序与 `t_discovered - t_final_emitted` 起算口径），`.scratch/e2e_t0396/ac0005_report.json:162-166` 实测 Chrome CPU 中位数降 `99.32%`、软件渲染降 `100.0%`、发现延迟 `2.348s` vs `3.802s`（增幅 `+1.454s <= 2.0s`）；`.scratch/e2e_t0396/live_benchmark_ac0005.py:620-716,800-807` 将 `download_ready_wait` 统一到同函数 `_run_symmetric_viewer_discovery`，正常与降耗两侧均走完整 `flow_mod._download_via_viewer` 与相同 `1.5s` `toast_ready` 注入时序，单独采集 `toast_clicked_at[0] - toast_emitted_at[0]`（`0.307s` vs `0.604s`，增幅 `+0.297s <= 1.0s`），CPU 中位数降 `98.79%`、软件渲染降 `100.0%`，`viewer_entered_wait_occluded: true`、MP4 字节完全匹配且第 `800-805` 行含硬断言。
    - `t0396_test_f0002`（minor）：**已消除**（残留注释与清理细节并入 `t0396_test_f0004`）。新增 `tests/unit/test_t0396_wait_error_recovery.py:54-99,193-262` 已覆盖 `risk_rejected`（`charge_status="unknown"`）、`safety_rejected`（`charge_status="not_charged"`）、超时+`CancelledError` 传播、超时+`restore_failed`（`restore_failed=True`）、`SiteContext.render_wait`、`unsupported_capability`（`charge_status="not_charged"`）、无 toast 直落盘下载与 `ExecutorSession` 的 `applied=False` / `extract_in_child_frames` / `dialog_answer` / `restore_failed` 拒交互路径。
    - `t0396_test_f0003`（minor）：**已消除**。`tests/integration/test_t0396_wait_lifecycle_integration.py:351-393` 新增真实 `POST /api/v1/auth/login` 与分块挂起 `POST /api/v1/profiles/{pid}/artifacts` 上传打断等待并恢复重入验证；`tests/unit/test_t0396_render_wait_arbitration.py:190-204` 补齐 `pid_b` 进入等待/查看器接入/退出与休眠时 `pid_a` 不受影响的反向隔离断言。
- 改测方向复核：无（Round 2 未修改既有测试预期迁就实现；仅在 Round 1 基础上新增 `tests/unit/test_t0396_wait_error_recovery.py`、扩展 `tests/unit/test_t0396_render_wait_arbitration.py` 与 `tests/integration/test_t0396_wait_lifecycle_integration.py`，并重做 `.scratch/e2e_t0396/live_benchmark_ac0005.py` 对称基准）。
- 危险模式扫描：已扫描全部 4 个 `test_t0396*.py` 文件及 `.scratch/e2e_t0396/live_benchmark_ac0005.py`，无 `.skip` / `.only` / `xfail` 或条件跳过弱化断言；`.scratch/e2e_t0396/live_benchmark_ac0005.py` 原 `# type: ignore[method-assign]` 已消除（仅存导入顺序 `# noqa: E402` 与私有成员 `# noqa: SLF001`）；`tests/unit/test_t0396_wait_error_recovery.py:263` 的 `assert _image is not None` 属未用导入占位，已记 `t0396_test_f0004` minor。
- 本轮新发现：1 条（`minor` 1 条：`t0396_test_f0004`；`critical` / `important` 0 条）。
- 未进表的提示：
    - `tests/unit/test_t0396_flow_wait_client.py:465` 仅 monkeypatch `flow_wait._sleep` 而未同步 patch `flow_viewer_wait._sleep`（`flow_viewer_wait.py:10` 按值导入），导致单测中 `_download_via_viewer` 按真实 `1.0s` 轮询等待运行（15 条用例共耗时 13.15s，实测全绿）。
    - 后续可在旁支草稿中补充完整 Flow action（`_image` / `_video` / `_upscale`）带 `set_render_wait`、`--max-cost` 预检与提交点击计数 `== 1` 的端到端动作回归用例。
- 总体判断：Round 1 阻断项 `t0396_test_f0001` 及两项 `minor` 均已切实修复，4 个 `test_t0396*.py` 套件（15 passed in 13.15s）与同机隔离容器对称基准（`run_id=be65c6ee`）全部通过，全部 5 条 AC 打勾成立；仅余 1 条非阻断 `minor` 清理项（`t0396_test_f0004`），测试审查判定 `PASS`。
- 系统性 follow-up：无（已只读核查 `task.py list`，无需新建跨 task 基础设施任务；`t0396_test_f0004` 可由实施方按流程转旁支草稿收口）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已核查并运行 `tests/unit/test_t0396_*.py` 与 `tests/integration/test_t0396_wait_lifecycle_integration.py`（15 passed in 13.15s），验证全部活跃自动化隧道显式进入等待且四类活动为空才降耗、普通/未知态保持正常渲染、等待期 `evaluate_idle_sleep` 保活不休眠及真实下载/上传/查看器/音频阻断。
- AC-0002：TICK-VALID，re_verified。已核查并运行上述 4 个测试文件（15 passed），验证查看器/并发会话/可听音频回调/`.crdownload`/在途 `POST /artifacts` 上传立即恢复可见、`ExecutorSession` 全部 14 个交互/子帧/弹窗/上传/清理接口先退出等待且 `restore_failed` 拒交互、单调 `seq` 拒迟到、X11 `IsViewable` 后设焦点、双向跨 Profile 隔离及 `.scratch/e2e_t0396/restored_screen.png` 呈现首次点击当前画面。
- AC-0003：TICK-VALID，re_verified。已核查并运行 `test_site_context_and_flow_generation_wait_lifecycle`、`test_flow_download_via_viewer_wait_and_toast_restore`、`test_wait_error_paths_risk_safety_cancel_restore_failed_and_direct_download` 与 `test_full_asgi_wait_lifecycle_concurrent_session_and_recovery`（15 passed），验证等待期生成/放大发现、`candidate_seen >= 2` 防临时 token 误认、超时退出恢复后复查兜底、Toast 与直落盘下载取回正确文件及传输期不断流。
- AC-0004：TICK-VALID，re_verified。已核查并运行上述 4 个测试文件（15 passed）及 `flow_wait.py` / `flow_viewer_wait.py` / `session.py`，验证成功、`CancelledError`（含超时退出期不吞并）、`risk_rejected`（`unknown`）、`safety_rejected`（`not_charged`）、`unsupported_capability`（`not_charged`）、`restore_failed`、`submitted_outcome_unknown`（无重试）与 WS 断线均清理等待态且后续会话正常交互。
- AC-0005：TICK-VALID，trust_prior。审阅期不启动 Docker 容器重跑，依赖已审计的 `.scratch/e2e_t0396/live_benchmark_ac0005.py`、`.scratch/e2e_t0396/ac0005_report.json`（`run_id=be65c6ee`）与 `.scratch/e2e_t0396/restored_screen.png`：generation wait（3x20s Chrome CPU 中位数 331.14%→2.24%/-99.32%、软件渲染 -100%，同注入时序发现延迟 2.348s vs 3.802s，+1.454s\<=2.0s）与 download_ready wait（156.63%→1.89%/-98.79%、软件渲染 -100%，完整 `_download_via_viewer` 对照 Toast 发现延迟 0.307s vs 0.604s，+0.297s\<=1.0s，90144/90143 字节 MP4 一致）及首点 `CLICKS:1`/23495B 截图/超时/断线恢复 `CLICKS:2` 全部通过。

coverage = 4 / 5

verdict: PASS
