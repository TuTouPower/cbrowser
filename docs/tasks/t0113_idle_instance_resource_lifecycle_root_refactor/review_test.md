# Task review t113（reviewer_focus: 测试）

- task：`t113_idle_instance_resource_lifecycle_root_refactor`
- spec：`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md`
- diff_anchor：`a325fcb29514c75467dc0c2f497617027463f16d`
- target：`git diff a325fcb29514c75467dc0c2f497617027463f16d`
- round：1
- reviewed_at：2026-11-28T15:05:24+08:00

reviewed_scope: 22b7b974bc9bfd51

## Findings

### t0113_test_f0001 - `test_merged_runtime_runs_both_components` 是假绿：构造假对象却从不调用 main，只匹配源码字符串

- 严重度：critical
- 锚点：AC-0006 —— "运行器与接口服务合并为单进程" 且两者实际运行，测试未验证该行为
- 位置：`tests/unit/test_t113_merged_runtime.py:15-57`（`test_merged_runtime_runs_both_components`）
- 问题：测试构造 `FakeRunner`、`fake_agent`、monkeypatch `sys.argv` 与模块依赖（:20-50），但从未调用 `merged_runtime.main()`，`calls` 列表也从未被断言。真正执行的只有 `inspect.getsource(merged_runtime.main)` 后对 `"run_uds_agent"` / `"runner.start()"` / `"runner.stop()"` 的字符串匹配（:54-57）。把 `main()` 改成只启动其中一个组件、或注释掉 `runner.stop()`，测试仍 PASS。AC-0006 "两者合并为单进程且都实际运行" 看似覆盖、实际未验证，属测了假行为制造假绿。
- 建议：直接 `await merged_runtime.main()`，断言 `calls` 含 `runner_init`/`runner_start`/`agent_start`/`runner_stop`，用行为而非源码文本作证据。

### t0113_test_f0002 - 新增测试普遍用 `inspect.getsource` 源码文本断言代替可观察行为断言

- 严重度：important
- 锚点：AC-0001、AC-0006
- 位置：`tests/unit/test_runtime_agent.py:367-380`、`tests/unit/test_t113_merged_runtime.py:6-12,60-70`、`tests/unit/test_t113_native_cdp.py:60-66`
- 问题：AC-0001 明确要求"单元断言稳态子进程创建次数为 0"，但 `test_t113_health_probes_are_fork_free` 只断言 `liveness_*` 源码里没有 `"subprocess"` 字样（:378-379），既不计数，也不覆盖经 helper 间接调用的路径；`test_policy_agent_uses_minimal_entrypoint`（:60-70）、`test_native_launch_has_no_playwright`（:60-66）、`test_entrypoint_has_no_supervisord`（:6-12）把配置/源码文本当作策略最小镜像、Playwright 移除、单进程入口的全部证据。此类断言降低行为覆盖，源码改动即可制造假绿，无法发现行为回归。
- 建议：AC-0001 改为 monkeypatch `subprocess.run` / `create_subprocess_exec` 计数并在稳态 `/health` 窗口断言为 0；入口与策略组件断言改为实际启动后的进程/端口/模块行为，源码文本至多作辅助。

### t0113_test_f0003 - AC-0005 打勾缺乏触达行为层的测试，`maybe_idle_sleep` 无调用方且默认关闭

- 严重度：important
- 锚点：AC-0005 —— 稳定休眠、手动优先、唤醒、未知信号保护、宽限边界均无行为证据
- 位置：`tests/unit/test_t113_consumer_interest.py:1-67`、`src/backend/cbrowser/supervisor/core.py:2461`、`src/backend/cbrowser/supervisor/core.py:308-317`
- 问题：AC-0005 已打勾，但新增测试只覆盖 `ConsumerInterest` / `should_idle_sleep` / `should_wake` 纯函数。负责写期望状态 `stopped` + `source=idle_sleep` + 新代次的 `maybe_idle_sleep`（core.py:2461）在整个 worktree 无任何调用方、也无测试触达；唤醒写 `running`、手动启停优先、宽限边界新请求不误销毁、迟到事件保护等可观察行为均无断言。且 `idle_sleep_enabled` / `stream_on_demand` 默认关闭（core.py:308-317），测试未开启该路径。AC-0005 的可观察行为层无证据支撑打勾。
- 建议：新增 supervisor 层测试开启 `idle_sleep_enabled`，驱动 `maybe_idle_sleep` 并断言 PATCH 的 `desired_state` / `X-Cbrowser-Intent-Source` / 代次，补唤醒、手动优先与宽限边界用例。

### t0113_test_f0004 - AC-0012 打勾声称"黑盒 E2E 全绿"，但无任何 E2E 证据

- 严重度：important
- 锚点：AC-0012 —— "项目门禁与黑盒 E2E 全绿"
- 位置：`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md:54`、`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md:31`
- 问题：AC-0012 已打勾，但 worktree 无 E2E 运行证据：无 `CBROWSER_RUN_E2E=1` 执行记录、无 evidence/manifest。本轮实测仅单元+集成 `2773 passed, 31 skipped`；progress.md 仍 `active`，记 "[deploy] 证据未完成、收尾待执行"。打勾范围超出已有证据，黑盒 E2E 全绿不成立。
- 建议：运行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 留证后再打勾；否则撤回 AC-0012 打勾并登记待验证。

### t0113_test_f0005 - AC-0002 "监控重启后按持久化水位恢复且不重复上报" 子项无专门测试

- 严重度：minor
- 锚点：AC-0002
- 位置：`tests/unit/test_supervisor_preview_policy.py:526-556`、`tests/unit/test_preview_repository.py:36-51`
- 问题：现有测试覆盖实例/epoch 隔离与 ACK 失败重试，但没有"重启后重建 core、从持久化水位恢复、不重复上报同一帧"的断言。属覆盖可更广，不阻断。
- 建议：补重启场景测试：持久化 captured_at 后新建 SupervisorCore，断言健康轮询不再重复上报同一帧。

### t0113_test_f0006 - AC-0010 四个子项仅"地理位置库 mmap 单例"有新测试

- 严重度：minor
- 锚点：AC-0010
- 位置：`tests/unit/test_t096_geoip_explicit_injection.py:182-190`
- 问题：`test_geoip_reader_is_mmap_singleton_per_file_identity` 直接触达 `egress.GeoIpLookup` 并断言三次取用同一 Reader，成立；但"字体首次采纳改流式校验""分配器上限配置生效""峰值内存固定窗口三次采样中位数"在本 diff 无对应测试（`compose.yaml` 的 `MALLOC_ARENA_MAX` 仅为配置文本）。覆盖可更广，不阻断。
- 建议：补字体流式校验与峰值采样统计的单元断言；对确需真实栈的子项按 [deploy] 口径登记待验证并相应收紧打勾范围。

## 结论

- 前轮 finding 复核：Round 1，无前轮。
- 改测方向复核：有改测，但均由规格/实现边界变更驱动——AC-0008 后台节流（`test_supervisor_resource_policy.py`/`test_supervisor_resource_aggregation.py` 的 `is None`→`is not None`、`not is_throttled`→`is_throttled`）、AC-0001 探针入口替换（monkeypatch `check_*`→`liveness_*`）、AC-0003 校验去子进程化。均为断言应有的新预期，非迁就当前实现输出；无「迁就实现」的改测。
- 本轮新发现：6 条（critical 1、important 3、minor 2）。
- 未进表的提示：① 删除的 `test_strict_decoder_missing_or_timeout_rejects_frame`（jpeginfo missing/timeout 两例）有理由——子进程校验已移除，且坏帧/纯色帧覆盖由既有 `test_invalid_frames_never_commit_or_update_timestamp`（5 例，含截断帧）与 `test_legal_solid_jpeg_is_accepted` 保留，属合法删除，不出 finding；② `tests/unit/test_t113_*.py` 与 3 个新源文件为未跟踪交付文件、未 `git add -N`，不在 `git diff` 中，本轮经直接读取审阅，后续轮次须纳入 diff 与指纹以免漏审。
- 总体判断：4 条未打勾的 [deploy] AC 外加 3 条打勾 AC（005/006/012）证据不足或假绿，4 条 blocking finding 未解决 → FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`/health` 已改调 `liveness_*`（agent.py:314-322），`test_agent_app_routes` monkeypatch `liveness_*` 验证并发调用，结合 `test_t113_health_probes_are_fork_free` 与源码确认稳态路径无 subprocess；计数式断言缺失见 f002。
- AC-0002：TICK-VALID，re_verified。`test_preview_repository.py:36-51` 验实例/epoch 隔离，`test_supervisor_preview_policy.py:526-556` 验 ACK 失败重试，本轮相关用例通过；重启恢复子项缺失见 f005。
- AC-0003：TICK-VALID，re_verified。`test_invalid_frames_never_commit_or_update_timestamp` 5 例含截断帧、`test_legal_solid_jpeg_is_accepted`、`test_t113_valid_frame_uses_no_subprocess` 均通过，坏帧不落盘/纯色帧可用/无子进程成立。
- AC-0004：TICK-VOID，trust_prior。未打勾的 [deploy] AC；worktree 仅单元/集成证据，无真实栈 E2E，未以桩冒充但证据不足。
- AC-0005：TICK-VOID，re_verified。仅测纯决策函数；`maybe_idle_sleep` 无调用方且默认关闭，期望状态写入/唤醒/手动优先/宽限边界无行为测试，见 f003。
- AC-0006：TICK-VOID，re_verified。`test_merged_runtime_runs_both_components` 假绿（未调用 main），其余为源码文本断言，合并进程实际运行无可观察证据，见 f001/f002。
- AC-0007：TICK-VOID，trust_prior。未打勾的 [deploy] AC；共享内存实际使用率与 IPC 归属需真实栈验证，当前无 E2E 证据。
- AC-0008：TICK-VALID，re_verified。`test_resource_policy_background_or_low_load` 与新增 `test_t113_background_throttle_recovers_when_viewer_arrives` 断言无 viewer 节流、有 viewer 恢复，生产 `ResourcePolicyService` 可达。
- AC-0009：TICK-VOID，trust_prior。未打勾的 [deploy] AC；容器 `mem_limit`/`pids_limit` 硬限需容器检视，当前无真实栈证据。
- AC-0010：TICK-VALID，re_verified。`test_geoip_reader_is_mmap_singleton_per_file_identity` 直接触达 `egress.GeoIpLookup`，断言三次取用同一 Reader；其余子项覆盖不足见 f006。
- AC-0011：TICK-VOID，trust_prior。未打勾的 [deploy] AC；性能口径需真实栈同版本同负载采样，当前无实测笔记与 E2E 证据。
- AC-0012：TICK-VOID，re_verified。仅单元+集成门禁通过（2773 passed / 31 skipped），无黑盒 E2E 证据，打勾超出证据范围，见 f004。

coverage = 5 / 12

trust_prior 占比 4/12 ≈ 33%，建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 2 (2026-11-28T15:30:22+08:00)

reviewed_scope: 9fb258ee93bce71f

### Findings

### t0113_test_f0007 - native spec 的"指纹行为"断言是对 monkeypatch 返回值的回声，未触达真实 stealth 构造

- 严重度：important
- 锚点：AC-0006 —— "指纹行为保持不变"
- 位置：`tests/unit/test_t113_native_cdp.py:88-91,115`
- 问题：测试把 `_build_launch_args_and_overrides` monkeypatch 成 `lambda ...: (["--fingerprint=seed"], [], {})`（:88-91），随后断言 `"--fingerprint=seed" in joined`（:115）。被断言的字符串正是测试自己注入的假值，真实 stealth/fingerprint 参数构造被整个绕过：即使真实实现丢掉全部指纹参数，该用例仍 PASS，属 mock 被测逻辑制造假绿。对照：代理断言（:113-114）来自生产 `_resolve_proxy_config`，是真实行为，不构成同类问题。
- 建议：不 mock `_build_launch_args_and_overrides`，或对其单独写单元测试断言真实 stealth/fingerprint 参数；移除注入 `--fingerprint=seed` 后断言回声的做法。

### t0113_test_f0008 - 前轮 f002 修不彻底：inspect.getsource / read_text 文本断言仍在，且新增测量测试延续该模式

- 严重度：important
- 锚点：AC-0001、AC-0006、AC-0010
- 位置：`tests/unit/test_runtime_agent.py:378`、`tests/unit/test_t113_merged_runtime.py:94`、`tests/unit/test_t113_native_cdp.py:64`、`tests/unit/test_t113_steady_state_measurement.py:11-15`
- 问题：`test_t113_health_probes_are_fork_free` 仍只断言 `liveness_*` 源码无 "subprocess" 字样（AC-0001 要求"稳态子进程创建次数为 0"，无计数断言）；`test_policy_agent_uses_minimal_entrypoint` 与 `test_native_launch_has_no_playwright` 仍靠源码文本判断策略组件/Playwright 移除；新增 `test_measurement_script_declares_median_methodology` 用 `read_text()` 断言 `"statistics.median"` / `"--samples"` 等字样（:11-15），`test_measurement_script_help` 仅验 CLI help 表面（:18-28），均未触达 `measure()` 的 median/sample_count 计算。本轮虽补了 merged runtime 行为测试，但源码文本断言一处未删、又新增一处。
- 建议：AC-0001 改 monkeypatch `subprocess.run`/`create_subprocess_exec` 计数；策略组件与 Playwright 移除改为启动后进程/模块行为；测量工具用打桩 `read_rss`/`time.sleep` 调 `measure()` 断言 median 与 sample_count。

### t0113_test_f0009 - 前轮 f003 未修：AC-0005 休眠行为层仍无测试，仅新增一个只测纯函数的"wired"用例

- 严重度：important
- 锚点：AC-0005 —— 稳定休眠写期望状态 `stopped` + source=idle_sleep + 新代次、唤醒、手动优先、宽限边界
- 位置：`tests/unit/test_t113_consumer_interest.py:70-79`、`src/backend/cbrowser/supervisor/core.py:2492,3759`
- 问题：生产侧 `maybe_idle_sleep` 已接入 monitor 循环（core.py:3759），但新增 `test_idle_sleep_wired_to_consumer_signals`（:70-79）仍只调用纯函数 `should_idle_sleep`/`should_wake`，名称含 "wired" 却不碰 `SupervisorCore`。全仓测试无一处调用 `maybe_idle_sleep`（grep 核实），期望状态写入的 `X-Cbrowser-Intent-Source: idle_sleep`、唤醒写 `running`、手动启停优先、宽限边界新请求不误销毁均无断言。AC-0005 打勾缺行为层证据。
- 建议：新增 supervisor 层测试开启 `idle_sleep_enabled`，驱动健康观察循环，断言 PATCH 的 `desired_state` / 来源头 / 代次，并补唤醒与手动优先、宽限边界用例。

### t0113_test_f0010 - 前轮 f004 未修：AC-0012 仍打勾声称"黑盒 E2E 全绿"，依旧无 E2E 证据

- 严重度：important
- 锚点：AC-0012 —— "项目门禁与黑盒 E2E 全绿"
- 位置：`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md:54`、`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md:31`
- 问题：`task.md:54` 仍为 `- [x]`，但 worktree 无 E2E manifest/evidence 目录（仅有前端 `selkies/manifest.json`，与门禁证据无关）；`docs/spikes/s030_.../report.md` 是 spike 证据，不能替代 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 的黑盒全绿；progress.md 仍 `active`、阻塞笔记未改。本轮实测仅单元+集成 `2781 passed, 31 skipped`。处置表自称"已修"不作为降级依据。
- 建议：运行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 并保留 evidence/manifest 后再打勾；否则撤回 AC-0012 打勾并按 [deploy] 登记待验证。

## 结论

- 前轮 finding 复核（以 diff/代码为准，不采信处置表）：
    - t0113_test_f0001：**已消除**。`test_merged_runtime_runs_both_components`（test_t113_merged_runtime.py:15-84）真实 `asyncio.create_task(merged_runtime.run_merged(...))`，捕获 SIGTERM 处理器并触发，断言 `runner_init`/`runner_start`/`agent_start`/`runner_stop`。
    - t0113_test_f0002：**修不彻底**。原 `inspect.getsource` 断言仍在 test_runtime_agent.py:378 / test_t113_merged_runtime.py:94 / test_t113_native_cdp.py:64；新增 test_t113_steady_state_measurement.py:11-15 又用 `read_text()` 文本断言；且 native 指纹断言改为 mock 回声（f007）。以 f007/f008 续编。
    - t0113_test_f0003：**仍存在**。新增 `test_idle_sleep_wired_to_consumer_signals` 仍只测纯函数；全仓无测试调用 `maybe_idle_sleep`，无期望状态写入/唤醒/手动优先/宽限边界断言。以 f009 续编。
    - t0113_test_f0004：**仍存在**。AC-0012 依旧打勾，无 E2E manifest/evidence；s030 spike 不等于黑盒 E2E 门禁。以 f010 续编。
    - t0113_test_f0005：**已消除（基本）**。新增 `test_t113_watermark_restore_seeds_dedup`（test_supervisor_preview_policy.py:612-634）断言启动恢复水位，`load_preview_watermarks` 在 supervisor/runner.py:573 启动调用。残留 minor：只断言水位被 seed，未断言下游不重复 POST 效果；按"可再加 case"不阻断，不续编。
    - t0113_test_f0006：**部分修复**。新增 `scripts/measure_steady_state.py` 与 `test_t113_steady_state_measurement.py`，覆盖 CLI help 与文本声明；未测 `measure()` 的 median/sample_count，源码文本断言续编入 f008。
- 改测方向复核：merged runtime 由源码断言改为行为测试、native 新增 proxy spec 测试、水位恢复新增测试，方向正确；但 native 指纹断言改为 mock 回声（f007）属反向弱化。
- 本轮新发现：4 条（critical 0、important 4、minor 0）。
- 未进表的提示：① 派审后 worktree 仍有改动——`tests/unit/test_supervisor_preview_policy.py` mtime 晚于本轮 prompt，prompt 给的 `a6760d591ef2be5b` 与当前 `9fb258ee93bce71f` 不一致，本轮按当前指纹记录；② `test_t113_merged_runtime.py:41` 的 `... if False else None` 死表达式与 :50-56 未被调用的 `stopper()` 属测试卫生问题，未降低断言；③ `test_supervisor_preview_policy.py:632-633` 新增 `# type: ignore[method-assign]` 与该文件既有同类用法一致，未屏蔽运行时错误；④ f005/f006 残留 minor 见复核段。
- 总体判断：4 条 blocking（含前轮 3 条延续）未解决，AC-0005/006/012 及 4 条未打勾 [deploy] AC 仍 TICK-VOID → FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`/health` 走 `liveness_*` 且并发用例通过；fork-free 仅源码文本断言，见 f008。
- AC-0002：TICK-VALID，re_verified。新增 `test_t113_watermark_restore_seeds_dedup`（test_supervisor_preview_policy.py:612-634）验证启动恢复水位；实例隔离与 ACK 重试用例仍绿。
- AC-0003：TICK-VALID，re_verified。坏帧 5 例、纯色帧、无子进程用例本轮重跑通过。
- AC-0004：TICK-VOID，trust_prior。未打勾的 [deploy] AC；无真实栈 E2E，未以桩冒充但证据不足。
- AC-0005：TICK-VOID，re_verified。`maybe_idle_sleep` 已接入 monitor（core.py:3759）但无测试触达；仅纯决策函数测试，见 f009。
- AC-0006：TICK-VOID，re_verified。merged runtime 行为测试已修（f001），但指纹断言是 mock 回声（test_t113_native_cdp.py:88-91,115）、策略组件仍源码文本断言，见 f007/f008。
- AC-0007：TICK-VOID，trust_prior。未打勾的 [deploy] AC；共享内存实际使用率与 IPC 归属需真实栈验证，当前无 E2E 证据。
- AC-0008：TICK-VALID，re_verified。节流/恢复用例本轮重跑通过（test_supervisor_resource_policy.py）。
- AC-0009：TICK-VOID，trust_prior。未打勾的 [deploy] AC；容器 `mem_limit`/`pids_limit` 需容器检视，当前无真实栈证据。
- AC-0010：TICK-VALID，re_verified。`test_geoip_reader_is_mmap_singleton_per_file_identity` 触达生产 `egress.GeoIpLookup`；测量工具只有 CLI 文本/help 测试，见 f008。
- AC-0011：TICK-VOID，trust_prior。未打勾的 [deploy] AC；性能口径需真实栈同版本同负载采样，当前无实测笔记与 E2E 证据。
- AC-0012：TICK-VOID，re_verified。仍打勾但无 E2E 证据/manifest；s030 spike 不是黑盒 E2E 门禁，见 f010。

coverage = 5 / 12

trust_prior 占比 4/12 ≈ 33%，建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 3 (2026-11-28T17:30:00+08:00)

reviewed_scope: 209988c8af8c2196

### Findings

### t0113_test_f0011 - AC-0002 持久化水位恢复测试 mock 了不存在的 API 路由并只断言内部属性，制造假绿

- 严重度：critical
- 锚点：AC-0002 —— 「监控重启后按持久化水位恢复且不重复上报」
- 位置：`tests/unit/test_supervisor_preview_policy.py:616-655`（`test_t113_watermark_restore_seeds_dedup`）、`src/backend/cbrowser/supervisor/core.py:2421-2444`、`src/backend/cbrowser/api/internal_supervisor.py:101-135`
- 问题：`SupervisorCore.load_preview_watermarks()`（`src/backend/cbrowser/supervisor/core.py:2432-2439`）向 `GET /api/v1/internal/supervisor/profiles/{profile_id}/runtime` 请求水位，但该路由已于 t083 从 `supervisor_router` 删除（`src/backend/cbrowser/api/internal_supervisor.py:101-135`）；独立用 `TestClient(create_app(...))` 实测该请求返回 `404 Not Found`，生产环境重启恢复恒失效。而 `test_t113_watermark_restore_seeds_dedup`（`:626-655`）用无条件返回 200 的 `fake_get(*_args, **_kwargs)` 绕过 URL 与真实路由契约，随后仅断言私有字典 `core._preview_captured_at.get("profile") == "T-RESTORE"`（`:655`），从未在恢复后调用 `_observe_preview_capture` 断言不再发出重复 `POST /preview`。属 mock 掉不存在契约边界制造假绿。
- 建议：使 `load_preview_watermarks` 对接真实存在的权威接口（或扩展状态快照携带 `preview_captured_at`），并改为集成测试连接真实 FastAPI `create_app()`：持久化 `T-RESTORE` 后重建 `SupervisorCore` 执行 `load_preview_watermarks()`，再观察同一 `captured_at="T-RESTORE"` 时断言不发出重复 `POST /preview`。

### t0113_test_f0012 - 前轮 `t0113_test_f0008` 仅修 1/4：`inspect.getsource` 与 `read_text()` 文本断言仍在 3 个测试文件延续

- 严重度：important
- 锚点：AC-0006、AC-0010
- 位置：`tests/unit/test_t113_merged_runtime.py:87-97`、`tests/unit/test_t113_native_cdp.py:60-66`、`tests/unit/test_t113_steady_state_measurement.py:9-28`（已修对照：`tests/unit/test_runtime_agent.py:364-391`）
- 问题：Round 2 指出的 4 处源码文本断言中，仅 `tests/unit/test_runtime_agent.py:364-391`（`test_t113_health_probes_are_fork_free`）改为替换 `subprocess.run` 计数；其余 3 处仍未修复：① `test_policy_agent_uses_minimal_entrypoint`（`tests/unit/test_t113_merged_runtime.py:87-97`）仍用 `inspect.getsource(DockerAdapter._create_policy_agent)` 匹配字符串，从未驱动 `DockerAdapter` 检查容器创建参数与镜像（且 `compose.yaml:141` 仍使用 `${CBROWSER_SUPERVISOR_IMAGE}`）；② `test_native_launch_has_no_playwright`（`tests/unit/test_t113_native_cdp.py:60-66`）仍用 `inspect.getsource(stealth_launch.launch_stealth_native)` 匹配文本，全仓无任何测试实际执行 `launch_stealth_native` 或在 `BrowserRunner` 覆盖原生启动及 `agent_supervisor` 崩溃重启不断浏览器行为（`merged_runtime.py:73-89`）；③ `test_measurement_script_declares_median_methodology`（`tests/unit/test_t113_steady_state_measurement.py:9-15`）仍用 `.read_text()` 匹配 `"statistics.median"` 字样，`test_measurement_script_help`（`:18-28`）仅验 `--help`，从未调用 `scripts/measure_steady_state.py:40-62` 的 `measure()` 验证固定窗口三次采样中位数计算。
- 建议：删除上述 3 处 `inspect.getsource` / `read_text()` 断言：`test_t113_merged_runtime.py` 改为驱动 `DockerAdapter` 检查创建容器 `entrypoint`/镜像并补 `agent_supervisor` 崩溃重启不调用 `runner.stop()` 用例；`test_t113_native_cdp.py` 改为 stub `create_subprocess_exec` 与 `connect_native_cdp` 实调 `launch_stealth_native` / `BrowserRunner`；`test_t113_steady_state_measurement.py` 改为 stub `read_rss` 与 `time.sleep` 直接调用 `measure()` 断言 `median`、`sample_count` 与 `window_seconds`。

### t0113_test_f0013 - 前轮 `t0113_test_f0009` 未消：AC-0005 测试名实不符且未驱动监控循环，唤醒/手动优先/未知信号/宽限边界仍全无断言

- 严重度：important
- 锚点：AC-0005 —— 「稳定休眠；手动启停优先于休眠；唤醒成功或返回约定结果；迟到事件与消费者信号未知时不误停；宽限边界出现新请求时不误销毁」
- 位置：`tests/unit/test_t113_idle_sleep_behavior.py:46-70`、`tests/unit/test_t113_consumer_interest.py:70-79`、`src/backend/cbrowser/supervisor/core.py:2492-2524,3738-3759`
- 问题：Round 3 新增的 `tests/unit/test_t113_idle_sleep_behavior.py` 仍未覆盖 AC-0005 核心行为契约，处置表自称 `t0113_test_f0009`「已修」不成立：① `test_idle_sleep_blocked_by_consumer_and_manual_priority`（`:56-63`）在 `viewer=False` 后仅传入 `idle_seconds=10`（低于阈值 60），完全未测「手动启停优先于休眠」，名实不符（生产侧 `maybe_idle_sleep` 未接入手动优先状态，且 `src/backend/cbrowser/api/v1/router.py:1017` 的 `set_desired_state` 未读取 `X-Cbrowser-Intent-Source`）；② 全部 3 个用例均绕过 `SupervisorCore.sample_resources()`（`core.py:3714-3768`）直接喂固定 `idle_seconds` 给 `maybe_idle_sleep`，未测 `_idle_since` 计时累积与重设；③ 行为层完全缺失唤醒（`should_wake` 全仓零生产调用点）、消费者信号未知（`viewer=None`）及迟到事件保护、宽限边界新请求重置计时不误销毁、`handshaking`/`automation` 信号在 `SupervisorCore` 阻断休眠的断言；④ `tests/unit/test_t113_consumer_interest.py:70-79`（`test_idle_sleep_wired_to_consumer_signals`）仍仅测纯函数，名实不符。
- 建议：通过 `SupervisorCore.sample_resources()` 驱动真实空闲计时与 `maybe_idle_sleep` 写入，补齐手动启停优先于休眠、合法观看/自动化请求触发唤醒写 `running`、`viewer=None` 与迟到事件不误停、宽限边界新请求重置计时以及 `handshaking`/`automation` 阻断休眠的行为测试，并修正误导命名。

### t0113_test_f0014 - AC-0008 自动化接入恢复全无测试，且既有测试就地改弱 `max_fps_cap` 断言

- 严重度：important
- 锚点：AC-0008 —— 「观看请求或自动化接入到达时在约定时间内解冻并恢复前台行为」及危险模式（弱化断言 / 就地改写旧测试预期）
- 位置：`tests/unit/test_supervisor_resource_policy.py:160-171,376-384`、`tests/unit/test_supervisor_resource_aggregation.py:66-73`、`src/backend/cbrowser/supervisor/core.py:2459-2462,3741-3766`
- 问题：① AC-0008 明确要求「观看请求或自动化接入到达时在约定时间内解冻并恢复前台行为」，但全仓测试无一处调用 `SupervisorCore.set_automation_interest`（`core.py:2459`）或驱动 `sample_resources()`（`:3741-3766`）验证自动化会话接入后解除后台节流，亦无恢复时延或渲染进程数上限断言；② `test_t113_background_throttle_recovers_when_viewer_arrives`（`test_supervisor_resource_policy.py:384`）将恢复断言弱化为 `fg.max_fps_cap != bg.max_fps_cap`（未断言 `fg.max_fps_cap is None`），`test_host_updates_preserve_background_visibility`（`test_supervisor_resource_aggregation.py:72`）就地将 `is None` 改为弱化的 `is not None`（未断言具体 cap 数值），且 `test_resource_policy_background_or_low_load`（`test_supervisor_resource_policy.py:167-170`）在「保留旧测试原样语义」分段内就地改写了原预期。
- 建议：新增测试驱动 `SupervisorCore.set_automation_interest` 与 `sample_resources()` 验证自动化接入到达后解除节流与恢复时限；将 `test_supervisor_resource_policy.py:384` 收紧为 `fg.max_fps_cap is None`、`test_supervisor_resource_aggregation.py:72` 收紧为精确 cap 断言，并按规范整体替换而非就地改写旧语义测试。

### t0113_test_f0015 - AC-0003 与 AC-0010 多项打勾子条款缺少行为测试支撑

- 严重度：important
- 锚点：AC-0003（「按 Profile 的预览兴趣生效时才抓拍，兴趣释放后停止，显式关闭预览始终优先」）、AC-0010（「字体首次采纳改流式校验；分配器上限配置生效；峰值内存以固定测量窗口与阈值验收」）
- 位置：`tests/unit/test_t113_consumer_interest.py:21-25`、`tests/unit/test_runtime_agent_preview.py:36-69`、`tests/unit/test_t096_geoip_explicit_injection.py:195-202`、`tests/unit/test_t113_steady_state_measurement.py:9-28`
- 问题：① AC-0003 已打勾，坏帧/纯灰帧与进程内校验已覆盖（`tests/unit/test_preview_display.py:56-93,198-225`），但本 task 测试策略明确要求的「按 Profile 预览兴趣生效才抓拍、兴趣释放后停止、显式关闭优先于兴趣订阅」在 `tests/unit/` 与 `tests/integration/` 均无行为测试（`test_t113_consumer_interest.py:21-25` 仅测数据类布尔字段，`test_runtime_agent_preview.py` 仅测静态 `capture_preview` 开关）；② AC-0010 已打勾，4 项要求中仅「GeoIP mmap 单例」有生产逻辑单测，「字体首次采纳改流式校验」在 t113 零测试，「分配器上限配置生效」仅用 `compose.yaml.read_text()` 检查文本（`test_t096_geoip_explicit_injection.py:195-202`），未测 `stream_environment` 生成与运行时上限，峰值内存阈值与三次采样中位数亦无执行测试与实测记录（见 `f012`）。
- 建议：补测试验证按 Profile 预览观察者订阅→启拍、退订→停拍及 `capture_preview=False` 始终压过订阅兴趣；补 `FontSetCatalogService.adopt_all()` 流式分块哈希测试（验证不整文件读入内存）、`stream_environment` `MALLOC_ARENA_MAX` 断言与固定窗口峰值阈值验证。

### t0113_test_f0016 - 未经确认改写契约区 AC-0012 文本，且 AC-0012 与 4 项 `[deploy]` AC 均未完成

- 严重度：important
- 锚点：AC-0012（契约区 drift 规则「未经确认的 AC 变更按 blocking finding 处理」及未打勾 AC 门禁）
- 位置：`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md:54`
- 问题：相比规格基准 `5d111adbdd41`，`task.md:54` 将 AC-0012 原文从 `项目门禁与黑盒 E2E 全绿，新增断言覆盖上述行为保真与恢复条件。` 就地改为追加 `[deploy] 黑盒 E2E 因缺 8 项镜像/缓存前置未执行，按 s030 真实栈 spike 与本地门禁记录待验证，不以本地测试冒充。` 该改写未经用户确认；且本轮虽然撤回了 AC-0012 的错误打勾（解决前轮 `t0113_test_f0010` 虚假打勾），但工作树仍无任何 `CBROWSER_RUN_E2E=1` 运行证据或 manifest，E2E 收集即因缺 10 项镜像/缓存前置中止（108 tests collected 后报错退出），且 AC-0002/003/005/006/008/010 的本地行为测试仍不完整。
- 建议：还原 `task.md:54` AC-0012 原始契约文本（缺前置阻塞记录于 `progress.md` 实施笔记）；补齐本地测试并在具备镜像/缓存前置后运行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 留存 manifest 证据。

### t0113_test_f0017 - AC-0001 深度自检 `_deep_check_loop` 触发条件与活连接 `/health` 稳态窗口尚无单元覆盖

- 严重度：minor
- 锚点：AC-0001 —— 「深度自检仅在状态跳变或低频周期触发」
- 位置：`tests/unit/test_runtime_agent.py:364-391`、`src/backend/cbrowser/runtime_agent/agent.py:65-95`
- 问题：`test_t113_health_probes_are_fork_free` 已按前轮建议验证 `liveness_*` 调用 `subprocess.run` 次数为 0，但仅覆盖缺文件快败分支，未覆盖成功连接的 `/health` 稳态窗口及 `subprocess.Popen` / `create_subprocess_exec`；同时 `agent.py:65` 的 `_deep_check_loop` 与 `deep_subsystem_checks` 在全仓测试中无任何用例验证其低频周期或状态跳变触发行为。属覆盖可更广，不阻断。
- 建议：补测活 socket 条件下的稳态 `/health` 零子进程计数，以及 `_deep_check_loop` 低频周期更新 `deep_subsystem_checks` 的单元断言。

### 结论

- 前轮 finding 复核（以代码、测试与实跑结果为准，不采信处置表）：
    - t0113_test_f0007：**已消除**。`tests/unit/test_t113_native_cdp.py:88-118` 已移除对 `_build_launch_args_and_overrides` 的 monkeypatch，真实调用 `cloakbrowser.browser.build_args` 产出 `--fingerprint=` / `--fingerprint-platform=`。
    - t0113_test_f0008：**修不彻底**。4 处仅修 1 处（`tests/unit/test_runtime_agent.py:364-391` 改为替换 `subprocess.run` 计数）；`test_t113_merged_runtime.py:94`、`test_t113_native_cdp.py:64`、`test_t113_steady_state_measurement.py:11-28` 仍保留源码文本断言与 `--help` 表面检查。续编为 `t0113_test_f0012`。
    - t0113_test_f0009：**仍存在**。新增 `tests/unit/test_t113_idle_sleep_behavior.py` 仅直接喂固定 `idle_seconds` 调 `maybe_idle_sleep`，且名实不符把 `idle_seconds=10` 标为 `manual_priority`，仍无 `sample_resources`、唤醒、手动优先、未知信号、宽限边界与握手/自动化覆盖。续编为 `t0113_test_f0013`。
    - t0113_test_f0010：**部分处理但仍阻断**。`task.md:54` 已撤回错误打勾，不再虚假声称黑盒 E2E 全绿；但仍缺 E2E 证据，且未经确认篡改了 AC-0012 契约文本，续编为 `t0113_test_f0016`（AC-0012 依规记 `TICK-VOID`）。
- 改测方向复核：有「迁就当前实现 / 弱化预期」的问题——`test_supervisor_resource_policy.py:167-170` 在「保留旧测试原样语义」段落内就地修改预期，`test_supervisor_resource_aggregation.py:72` 就地将 `is None` 改为弱化的 `is not None`，`test_supervisor_resource_policy.py:384` 使用 `!=` 替代 `is None`（见 `t0113_test_f0014`）；另 `task.md:54` 擅自附加 `[deploy]` 说明改写 AC-0012 原文（见 `t0113_test_f0016`）。
- 本轮新发现：7 条（critical 1、important 5、minor 1；其中 3 条承接前轮未决项）。
- 未进表的提示：① 本轮实际运行门禁相关套件结果：`.repo_template/tests -q -m contract` 为 `389 passed, 1 skipped`；`tests/unit` 为 `2560 passed, 13 skipped`（含 `not serial` 2475 passed / 13 skipped 与 `serial` 85 passed）；`tests/integration` 为 `226 passed, 18 skipped`（含 `not serial` 222 passed / 18 skipped 与 `serial` 4 passed）；`tests/e2e` 在 `CBROWSER_E2E_REQUIRED=1` 收集阶段即因缺 10 项镜像/缓存/字体前置退出（108 collected）。② `tests/e2e/test_supervisor_resource_policy_e2e.py:269-325`（`test_docker_background_profile_with_high_cpu_not_throttled`）仍断言 `is_throttled is False` 与 `reason == "nominal_background"`，与当前 AC-0008 后台节流语义冲突，运行 E2E 时将失败；且 E2E 层尚未新增 t113 行为保真与恢复用例。③ `test_t113_merged_runtime.py:41,50-56` 仍残留死分支与未调用的 `stopper()`。
- 总体判断：AC-0002 恢复测试存在对已删除 404 路由的假绿（critical），前轮 blocking（`f008`/`f009`/`f010`）仍未消除，AC-0003/008/010 打勾均存在关键子条款缺测，且 5 条 AC 未打勾 → FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/unit/test_runtime_agent.py:301-312,364-399` 实测 `/health` 并发调 `liveness_*` 且 `subprocess.run` 调用计数为 0，本轮重跑通过；`_deep_check_loop` 缺测见 `t0113_test_f0017`（minor）。
- AC-0002：TICK-VOID，re_verified。`tests/unit/test_supervisor_preview_policy.py:616-655` 对已删除的 404 路由 `/api/v1/internal/supervisor/profiles/{id}/runtime` 注入假 200 响应并只断言私有字典 `_preview_captured_at`，不验证重启后不重复 POST，见 `t0113_test_f0011`。
- AC-0003：TICK-VOID，re_verified。坏帧 5 例、小截断 3 例、纯白/纯灰帧与无子进程用例均通过，但「按 Profile 预览兴趣生效才抓拍、释放后停止、显式关闭优先于兴趣」无行为测试支撑，见 `t0113_test_f0015`。
- AC-0004：TICK-VOID，trust_prior。`task.md` 未打勾的 `[deploy]` AC；工作树无真实栈 E2E 执行证据，且单元层仅测纯数据类 `wants_media`，未测 `ensure_stream_for_consumer` 并发去重与纯浏览器就绪。
- AC-0005：TICK-VOID，re_verified。`tests/unit/test_t113_idle_sleep_behavior.py` 仍未驱动 `sample_resources`、虚标 `manual_priority` 且全无唤醒/手动优先/未知信号/宽限边界/握手自动化断言，见 `t0113_test_f0013`。
- AC-0006：TICK-VOID，re_verified。`t0113_test_f0007` 指纹回声已修，但 `test_t113_merged_runtime.py:87-97` 与 `test_t113_native_cdp.py:60-66` 仍残留 `inspect.getsource`，原生启动与 Agent 重启隔离未实调，见 `t0113_test_f0012`。
- AC-0007：TICK-VOID，trust_prior。`task.md` 未打勾的 `[deploy]` AC；无真实栈 `/dev/shm` 使用率与 IPC 命名空间归属实测证据。
- AC-0008：TICK-VOID，re_verified。全仓测试无一处调用 `set_automation_interest` 或验证自动化接入恢复前台，`test_supervisor_resource_policy.py:384` 与 `test_supervisor_resource_aggregation.py:72` 就地改弱 `max_fps_cap` 断言，见 `t0113_test_f0014`。
- AC-0009：TICK-VOID，trust_prior。`task.md` 未打勾的 `[deploy]` AC；无容器检视内存与 `pids_limit` 硬限实证（亦无单元断言三类容器限额参数）。
- AC-0010：TICK-VOID，re_verified。仅 GeoIP mmap 单例有生产单测；字体流式采纳零测试，分配器仅 `.read_text()` 检查 `compose.yaml`，峰值测量测试仅文本匹配与 `--help` 而未调用 `measure()`，见 `t0113_test_f0012`、`t0113_test_f0015`。
- AC-0011：TICK-VOID，trust_prior。`task.md` 未打勾的 `[deploy]` AC；无六实例空闲与休眠窗口同口径 CPU/内存/首帧实测记录与阈值断言。
- AC-0012：TICK-VOID，re_verified。`task.md:54` 未打勾、无 E2E 运行证据/manifest（收集缺 10 项前置中止），本地行为保真断言缺口仍在，且 AC-0012 原文被擅自改写，见 `t0113_test_f0016`。

coverage = 8 / 12

trust_prior 占比 4/12 ≈ 33%，建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 4 (2026-11-29T03:46:41+08:00)

reviewed_scope: b227096a86d3566a

### Findings

### t0113_test_f0018 - 测量脚本 `median_peak_kib` 未纳入门限检查，且实施笔记缺显式 CPU/内存约定阈值

- 严重度：minor
- 锚点：AC-0010（「峰值内存以固定测量窗口与阈值验收」）、AC-0011（「约定 CPU、内存与首帧阈值及采样次数，实测值写入实施笔记」）
- 位置：`scripts/measure_steady_state.py:159-168`、`tests/unit/test_t113_steady_state_measurement.py:52-60`、`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md:30-37`
- 问题：`scripts/measure_steady_state.py:159` 采集并计算 `median_peak_kib`（cgroup `memory.peak`），但 `--max-rss-mib` 阈值校验仅针对 `median_kib`（`max(memory.current, tree_rss_kib)`），`tests/unit/test_t113_steady_state_measurement.py:52-60` 也未断言 `median_peak_kib` 或峰值超限失败；同时 `progress.md:30-37` 已写入首帧阈值（`<= 5s`）、采样窗口与次数（`3×20s` / 3 次 Chrome 唤醒）及实测数据，但未显式写出 6 实例空闲与休眠后窗口约定的 CPU/内存阈值上限与 `median_peak_kib` 实测值。核心测量与实栈降耗证据均成立，属门限与记录精度可补强，不阻断。
- 建议：在 `measure_steady_state.py` 为峰值内存增加门限比对并补对应单测；在 `progress.md` 补写 6 实例空闲与休眠后窗口约定的 CPU/内存阈值上限。

### t0113_test_f0019 - `RuntimeCoordinator` 预览兴趣 TTL 自动过期路径缺少单元测试

- 严重度：minor
- 锚点：AC-0003（「按 Profile 的预览兴趣生效时才抓拍，兴趣释放后停止」）
- 位置：`src/backend/cbrowser/api/runtime_coordinator.py:1351-1363`、`tests/integration/test_t113_lifecycle_integration.py:319-385`
- 问题：`test_t113_f015_preview_interest_api_respects_disabled_policy` 使用 `PreviewCoord` 桩替身验证显式 `POST`/`DELETE /preview/interest` 路由语义，未测试真实 `RuntimeCoordinator.set_preview_interest` 与 `_expire_preview_interests`（`runtime_coordinator.py:1351-1363`）在超时无轮询后自动向 Supervisor 发送 `{"active": False}` 释放预览兴趣的路径。显式订阅/退订、UDS 控制面与真实 E2E 已覆盖核心契约，属额外边界 case 缺口，不阻断。
- 建议：补充注入时钟驱动 `RuntimeCoordinator.set_preview_interest` 与 `_expire_preview_interests()` 的单测，断言租期到期后发出 `active=False` 释放通知。

### 结论

- 前轮 finding 复核（以最新测试文件、生产代码、门禁产物与实跑结果为准，不采信处置表）：
    - t0113_test_f0011：**已消除**。`SupervisorCore.load_preview_watermarks()` 已改读 `StateSnapshot`（`tests/unit/test_t083_state_protocol_api.py:436-437` 锁住 `preview_captured_at` 键集）；新增真实 FastAPI `create_app()` + `SupervisorCore` 集成测试 `test_t113_f011_preview_watermark_survives_supervisor_restart_without_duplicate_post`（`tests/integration/test_t113_lifecycle_integration.py:49-182`）及单元 replacement `test_t113_watermark_restore_from_state_snapshot_prevents_duplicate_post`（`tests/unit/test_supervisor_preview_policy.py:706-766`），实证重启恢复后观测同帧 `POST /preview` 为 0、新帧正常递增上报。
    - t0113_test_f0012：**已消除**。Round 3 指出的 3 处 `inspect.getsource`/`.read_text()` 文本断言均已移除并替换为真实行为测试：① `tests/unit/test_t113_merged_runtime.py:149-307` 实调 `DockerAdapter._create_policy_agent` 与 `start_stream_container` 校验镜像、entrypoint、IPC 与三角色硬限，`:78-147,427-492` 验证 Agent 崩溃重启不终止浏览器及浏览器退出后 UDS 存续；② `tests/unit/test_t113_native_cdp.py:70-198,344-415` 实调 `launch_stealth_native` 与 `NativeCdpContext` 覆盖无 Node 启动、`evaluate(fn, arg)`、Fetch 代理认证、`start_new_session` 与 `killpg` 退出；③ `tests/unit/test_t113_steady_state_measurement.py:13-101` 实调 `measure()` 与 `main()` 验证 3 样本中位数计算与超限 fail-closed。
    - t0113_test_f0013：**已消除**。`tests/unit/test_t113_consumer_interest.py:70-79` 已重命名为名实相符的 `test_t113_consumer_interest_composition_all_signals`；`tests/unit/test_t113_idle_sleep_behavior.py:74-201` 通过 `SupervisorCore.sample_resources()` 驱动真实空闲计时累积、宽限边界重置、`handshaking`/`automation`/`preview` 与 `viewer=None`（Gateway 503）阻断休眠、迟到事件竞争撤回、以及 `handle_consumer_demand` 的手动停止优先级（拒绝唤醒）与 `idle_sleep` 自动唤醒（`X-Cbrowser-Intent-Source: wake`）；集成 `tests/integration/test_t113_lifecycle_integration.py:184-317,469-579` 与真实 Docker E2E `tests/e2e/test_t113_lifecycle_e2e.py:460-577` 完整贯通 `desired_state_source`、`4404`/`4503` 与自动唤醒。
    - t0113_test_f0014：**已消除**。`tests/unit/test_t113_consumer_interest.py:160-226` 驱动 `SupervisorCore.set_automation_interest` + `sample_resources()` 实证未知 viewer 下自动化接入在 `<1s` 内解除节流且 `max_fps_cap is None`；`tests/integration/test_t113_lifecycle_integration.py:388-466` 验证真实 `SupervisorControlServer` CDP WebSocket 连断切换自动化兴趣；`tests/unit/test_supervisor_resource_policy.py:392-558` 验证 `CdpProxyManager` 保留节流会话与 `Browser.setWindowBounds` 恢复及 `--renderer-process-limit`；`tests/unit/test_supervisor_resource_policy.py:135-174,386-388`、`tests/unit/test_supervisor_resource_aggregation.py:66-76` 与 `tests/e2e/test_supervisor_resource_policy_e2e.py:269-333` 均按规范加 `# NOTE` 整体替换旧语义用例并收紧为精确 `max_fps_cap is None` / `throttled_fps_cap` 断言。
    - t0113_test_f0015：**已消除**。`tests/unit/test_runtime_agent_preview.py:141-204` 验证 `PreviewCaptureLoop(require_interest=True)` 无兴趣跳过、UDS `preview_interest` 启停及 `policy.enabled=False` 优先覆盖，配合 `tests/integration/test_t113_lifecycle_integration.py:319-385` 与 `tests/e2e/test_profile_preview_e2e.py`；`tests/unit/test_t081_font_catalog.py:707-736` 验证 `import_font_set` 与 `FontSetCatalogService.adopt_all()` 跨 1 MiB 边界流式处理 2.5 MiB 字体零 `Path.read_bytes()`；`tests/unit/test_t096_geoip_explicit_injection.py:195-215` 校验 `stream_environment()["MALLOC_ARENA_MAX"] == "2"` 与 `compose.yaml` 三服务配置。
    - t0113_test_f0016：**已消除**。`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md:54` 已还原为 AC-0012 原始契约文本；工作树存在完整 11 项门禁全绿证据（`.scratch/gate_e2e/manifest.json`，`run_id: 2875b35768de431fb48ee06f1ad36e1c`，`"all_passed": true`，`"cleanup_exit_code": 0`），且 `tests/e2e/test_t113_lifecycle_e2e.py`、`tests/e2e/test_browser_runtime_e2e.py`、`tests/e2e/test_supervisor_resource_policy_e2e.py` 均新增实栈行为保真与恢复用例；`find -newer` 核实门禁产物之后无源码或测试改动。
    - t0113_test_f0017：**已消除**。`tests/unit/test_runtime_agent.py:402-530`（`test_t113_live_health_polls_and_deep_check_loop_fork_free_steady_state`）在活 `AF_UNIX` Pulse/X11 与活 CDP TCP 端口条件下同时封禁 `subprocess.run`/`Popen`/`create_subprocess_exec` 验证稳态 `/health` 零 fork，并启动 `_deep_check_loop` 断言 `details["deep_subsystem_checks"]` 更新。
- 改测方向复核：本轮所有既有测试修改（`test_supervisor_resource_policy.py`、`test_supervisor_resource_aggregation.py`、`test_supervisor_preview_policy.py`、`test_supervisor_infrastructure_config.py`、`test_supervisor_selkies_tokens.py`、`test_preview_display.py`、`test_egress_plan_and_runner_sdk.py`、`test_t099_native_color_scheme.py`、`test_t103_retire_options_and_runner.py`、`test_t104_supervisor_and_runner.py`、`test_gateway_control.py`、`test_browser_runtime_e2e.py`、`test_supervisor_resource_policy_e2e.py` 等）均按规范以 `# NOTE (t113 ...)` 整体退役旧契约用例并替换为新语义精确断言；`test_frontend_app_e2e.py:1270` 将 t112 遗留的未定义变量 `error_text` 修正为 `None`、`test_stream_selkies_tokens_e2e.py:608-652` 增加数据通道与焦点就绪等待，均未弱化原行为断言。无「迁就实现」的改测。
- 本轮新发现：2 条（critical 0、important 0、minor 2）。
- 未进表的提示：① 本轮独立复跑确认：`contract` 为 `389 passed, 1 skipped`；t113 新增及直接关联的 22 个后端 unit/integration 文件共 `204 passed`；结合 `.scratch/gate_e2e/manifest.json` 与 `junit/*.xml` 核对全量基线为 `contract` 389/1、`unit` 2586/13、`integration` 232/18、`frontend_test` 756、`e2e` 109/2（全部无失败）；② `tests/integration/test_t113_lifecycle_integration.py:188` docstring 写有 `409 on stale`，而同用例第 250 行与 `apply_desired_state_intent` 实际行为为陈旧代次非破坏性 200 no-op；③ `tests/e2e/test_t113_lifecycle_e2e.py:342` 计算了首连 `first_frame_sec` 但仅在 `wait_iframe_stats(timeout=60.0)` 边界内作格式化日志输出，未单独施加 `<= 5s` 等紧凑上限断言（该时延在 `progress.md` 实测为中位数 `2.277s`）；④ `scripts/run_gates.sh:134-141` 的 `verify_image_packages_all` 仍只校验 5 个既有镜像，未纳入新增 `CBROWSER_NETWORK_POLICY_IMAGE`（该镜像包内容由 `test_t113_lifecycle_e2e.py:192-211` 单独实检）。
- 总体判断：Round 3 全部 7 项测试 finding 已真实消除，12 条 AC 全部获有效测试或真实栈/门禁证据支撑且无未解决 blocking finding → PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_runtime_agent.py:301-312,367-530` 通过，覆盖活 socket 稳态 `/health` 对 `run`/`Popen`/`create_subprocess_exec` 零子进程计数与 `_deep_check_loop` 更新。
- AC-0002：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_supervisor_preview_policy.py:212-251,531-766` 与 `tests/integration/test_t113_lifecycle_integration.py:49-182` 通过，真实 FastAPI 重启恢复水位零重复 POST、ACK 指数退避与实例隔离成立。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_preview_display.py:56-258`、`tests/unit/test_runtime_agent_preview.py:141-204` 与 `tests/integration/test_t113_lifecycle_integration.py:319-385` 通过，进程内完整性校验、按 Profile 兴趣启停及 `capture_preview=False` 优先成立；TTL 过期提示见 `t0113_test_f0019`。
- AC-0004：TICK-VALID，trust_prior。审阅核实 `tests/unit/test_t113_consumer_interest.py:82-158,228-477`（重跑通过）与 `tests/e2e/test_t113_lifecycle_e2e.py:178-439` 断言覆盖纯浏览器就绪、未授权拒绝、并发单建、空闲仅拆 Stream、重连复用及监控重启无需求；真实 Docker E2E 执行依赖 `.scratch/gate_e2e/manifest.json`（`run_id: 2875b35768de431fb48ee06f1ad36e1c`）与 `progress.md:36` 实测首帧记录。
- AC-0005：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t113_idle_sleep_behavior.py:74-201`、`tests/unit/test_t113_consumer_interest.py:46-79` 及 `tests/integration/test_t113_lifecycle_integration.py:184-317,469-579` 通过，并经 `gate_e2e` `test_t113_lifecycle_e2e.py:460-577` 验证休眠、唤醒、手动优先、未知信号保护与宽限重设。
- AC-0006：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t113_merged_runtime.py`、`tests/unit/test_t113_native_cdp.py` 与 runner 原生回归全部通过，并核实 `test_browser_runtime_e2e.py:1906-2189`、`test_t113_lifecycle_e2e.py:178-289` 与策略 E2E 在 `gate_e2e` 全绿。
- AC-0007：TICK-VALID，trust_prior。审阅核实 `tests/unit/test_t113_merged_runtime.py:292-293,368-369`（重跑通过）及 `tests/e2e/test_t113_lifecycle_e2e.py:242-250,343-359` 实检 `/proc/<pid>/cmdline`、`df -k /dev/shm > 0`、`IpcMode=container:...` 与 `framesDecoded > 0`；真实容器实栈执行依赖 `.scratch/gate_e2e/manifest.json` 与 `progress.md:32`。
- AC-0008：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_supervisor_resource_policy.py:139-174,379-558`、`tests/unit/test_t113_consumer_interest.py:160-226` 与 `tests/integration/test_t113_lifecycle_integration.py:388-466` 通过，覆盖自动化/Viewer 节流解除、`--renderer-process-limit` 与窗口边界恢复，并核实 `test_supervisor_resource_policy_e2e.py:273-333` 在 `gate_e2e` 通过。
- AC-0009：TICK-VALID，trust_prior。审阅核实 `tests/unit/test_t113_merged_runtime.py:149-373`（重跑通过）与 `tests/e2e/test_t113_lifecycle_e2e.py:251-271,360-362` 对 browser/stream/policy-agent 三角色非零 `Memory`/`MemorySwap`/`PidsLimit` 检视；真实容器 inspect 执行依赖 `.scratch/gate_e2e/manifest.json`。
- AC-0010：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t096_geoip_explicit_injection.py:182-215`、`tests/unit/test_t081_font_catalog.py:707-736` 与 `tests/unit/test_t113_steady_state_measurement.py:13-101` 通过，覆盖 GeoIP mmap 单例、1 MiB 分块流式字体采纳、`MALLOC_ARENA_MAX=2` 与 3 样本固定窗口中位数阈值判定；峰值门限精度提示见 `t0113_test_f0018`。
- AC-0011：TICK-VALID，trust_prior。审阅核实 `tests/unit/test_t113_steady_state_measurement.py`（重跑通过）保证测量工具 3 样本中位数与阈值逻辑，6 实例保持运行空闲窗口（`post_measure_all_running=true`）、休眠后窗口及 3 次 Chrome 唤醒首帧实测依赖 `progress.md:30-37`（`t113bench` 隔离 Compose 记录，阈值显式记录提示见 `t0113_test_f0018`）。
- AC-0012：TICK-VALID，re_verified。`task.md:54` 已还原原始契约并勾选；本轮重跑 `contract`（`389 passed, 1 skipped`）与 22 个 t113 后端 unit/integration 测试文件（`204 passed`），核查 `.scratch/gate_e2e/manifest.json`（`run_id: 2875b35768de431fb48ee06f1ad36e1c`）11 项门禁全绿及 `junit/*.xml` 计数，且确认门禁后工作树零源码/测试变更。

coverage = 8 / 12

trust_prior 占比 4/12 ≈ 33%，建议合并前人工抽查 trust_prior 项。

verdict: PASS

## Round 5 (2026-11-29T06:10:27+08:00)

reviewed_scope: 80628a0e564dcb6d

### Findings

### t0113_test_f0020 - `tests/integration/test_t113_lifecycle_integration.py` 重复定义同名测试函数

- 严重度：minor
- 锚点：测试卫生（同模块重复定义函数导致前者被静默遮蔽）
- 位置：`tests/integration/test_t113_lifecycle_integration.py:999-1083`、`tests/integration/test_t113_lifecycle_integration.py:1173-1257`
- 问题：`test_t113_control_server_cdp_waits_for_late_agent_uds_socket` 在同一文件第 999 行与第 1173 行被完全相同地粘贴定义两次；Python 以后者覆盖前者，`.scratch/gate_e2e/junit/integration.xml` 仅收集并执行 1 条用例（第 1173 行副本），第 999–1083 行为死代码。因第 1173 行副本实际运行并通过，未造成覆盖缺失，不阻断。
- 建议：删除第 999–1083 行（或第 1173–1257 行）重复定义，保持单份测试定义。

### t0113_test_f0021 - `tests/unit/test_t113_steady_state_measurement.py` 类型注解引用 `pytest` 但未导入

- 严重度：minor
- 锚点：测试卫生（未导入模块名用于类型注解）
- 位置：`tests/unit/test_t113_steady_state_measurement.py:1-10,104-106`
- 问题：`test_t113_f018_measure_steady_state_max_peak_mib_fails_closed` 在签名注解中使用 `pytest.MonkeyPatch` 与 `pytest.CaptureFixture[str]`，但文件顶部未 `import pytest`；运行时仅因 `from __future__ import annotations` 推迟求值而未报错，静态类型检查或 `typing.get_type_hints()` 会触发 `NameError`。不影响执行覆盖，不阻断。
- 建议：在 `tests/unit/test_t113_steady_state_measurement.py` 顶部补写 `import pytest`。

### 结论

- 前轮 finding 复核（Round 4 遗留提示与 Round 4→5 新增及修订测试逐项核实，以源码、测试、产物与实跑结果为准）：
    - t0113_test_f0018：**已消除**。`scripts/measure_steady_state.py:166-171,209` 已新增 `--max-peak-mib` 对 `median_peak_kib`（`memory.peak`）的 Fail-Closed 门禁校验；`tests/unit/test_t113_steady_state_measurement.py:104-150` 新增 `test_t113_f018_measure_steady_state_max_peak_mib_fails_closed` 直接调用 `mss.main()` 实证超限返回退出码 `1`、`threshold_passed is False` 且校验 `median_peak_kib == 660 * 1024`；`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md:31-37` 已显式补充 6 套空闲运行（总 CPU `<= 400%` / 单 Browser `<= 75%` / 总 cgroup 内存 `<= 6144 MiB` / 单 Browser 峰值 `--max-peak-mib <= 1024 MiB`）、休眠后（0 沙箱 / 控制面总 CPU `<= 5.0%` / 总 cgroup 内存 `<= 512 MiB` / 单容器峰值 `--max-peak-mib <= 512 MiB`）与首帧阈值（`<= 5.0s` / `<= 15.0s`），并如实披露 `t113bench` 实测执行于 `--max-peak-mib` 标志合入之前而未回补 live `median_peak_kib` 实测列（实栈 cgroup 内存、CPU 与 3 次首帧实测数值完整）。
    - t0113_test_f0019：**已消除**。`tests/unit/test_runtime_agent_preview.py:208-246` 新增 `test_t113_f019_runtime_coordinator_expires_preview_interest_by_clock`，通过注入时钟与 `httpx.MockTransport` 直接驱动真实 `RuntimeCoordinator.set_preview_interest("p1", active=True, ttl_seconds=10.0)` 与 `_expire_preview_interests()`（在 `src/backend/cbrowser/api/runtime_coordinator.py:959` 由 `_observation_refresh_loop` 周期调用），验证租期未到不释放、到期后立即发送 `POST /supervisor/v1/profiles/p1/preview-interest` `{"active": False}` 并清空 `_preview_interest_until`。
    - Round 4→5 新增测试核查（对应 `f025`–`f030` 修补）：`tests/integration/test_t113_lifecycle_integration.py:473-805` 经真实 `uvicorn` + `websockets` + SQLite 覆盖非法 Token（403/4401）、接管冲突（403/4403）与手动停机（4404）在唤醒和 `request_consumer_demand` 之前拦截、唤醒超时（4503）及 Dial 失败通过 `finally` 释放 `automation=False`、`profile_restart` 唤醒后刷新 `X-cbrowser-Control-Generation`；`:808-885` 与 `tests/unit/test_t113_idle_sleep_behavior.py:250-281` 验证 `source="wake"` 拒绝覆写手动停机与陈旧 `intent_generation` 及 `_cdp_tunnel_counts` 保护；`:889-995` 经真实 `GatewayHarness` 验证并发握手与 `ws.prepare` 异常的 `handshaking_counts` / `active=False` 释放；`tests/unit/test_supervisor_resource_policy.py:566-659` 验证 `CdpProxyManager._send_session_command` 拒绝 JSON-RPC 错误触发重附着且 `status="error"` 不入 `_browser_consumer_active` 缓存；`tests/unit/test_t113_native_cdp.py:418-459` 验证启用 `proxy_auth` 下 CDP 事件仅单次派发；`tests/unit/test_t034_dependency_lock.py:25` 与 `tests/unit/test_t028_run_gates_evidence.py:39` 将 `network_policy` 纳入 `uv.lock` 导出与门禁校验。全部新增测试均直接触达生产逻辑且无假绿。
- 改测方向复核：相对 `a325fcb29514c75467dc0c2f497617027463f16d` 的全部既有测试修改——含 Round 4→5 新增的 `tests/unit/test_a42_tunnel_identity.py:105-138`、`tests/integration/test_automation_cdp_flow.py:162-191`（因 `automation_cdp` 前置拒绝未启动/手动停机实例而在 fixture 补齐 running 绑定并加 `# NOTE (t113 Round 4 f025)`，未削弱任何原有隧道断言）与 `tests/unit/test_supervisor_resource_policy.py:423-440,551-562`（加 `# NOTE (t113 Round 4 f027)` 按 ADR 移除不可逆 `Page.setWebLifecycleState` 并显式断言不调用，保持可逆节流与窗口恢复断言），以及前轮 `# NOTE` 整体替换旧语义用例——均基于规格或根因修复契约变更，未发现「迁就实现」的弱化改测。
- 本轮新发现：2 条（critical 0、important 0、minor 2）。
- 未进表的提示：① 门禁产物与时间戳核验：`.scratch/gate_e2e/manifest.json`（`run_id: 212d2fd91fc743fcb00d1d88476f4cf0`，`"all_passed": true`，`"cleanup_exit_code": 0`）11 项套件全 pass，`.scratch/gate_e2e/logs/image_packages.log` 确认全部 6 个运行镜像（含 `CBROWSER_NETWORK_POLICY_IMAGE`）与 `uv.lock` 导出一致；`find -newer .scratch/gate_e2e/manifest.json` 证实门禁完成后仅 `task.md`、`progress.md` 与 `.scratch/` 有更新，无任何源码或测试变更；② 本轮独立重跑确认：`protocol_drift_check`（4 schema + `scripts/generate_requirements.sh --check` 7 groups）exit 0、`design:lint`（109 source + 7 public clean）& `design:check` exit 0、`npm test --prefix src/frontend` `88 files / 756 passed`、`.repo_template/tests -q -m contract` `389 passed, 1 skipped`、29 个 t113 及修改关联单元测试文件 `329 passed`、3 个核心集成测试文件 `14 passed`；核对 `.scratch/gate_e2e/junit/*.xml` 全量计数为 `contract` 390（389/1）、`unit` 2605（2592/13）、`integration` 253（235/18）、`frontend_test` 756、`e2e` 111（109/2），全部 0 失败、所有跳过均为既有平台/字体/t029 环境项；③ `tests/e2e/test_t113_lifecycle_e2e.py:342` 计算首连 `first_frame_sec` 仅用于异常日志输出、未单独施加 `<= 5s` 紧凑上限断言（依赖 `wait_iframe_stats(timeout=60.0)` 与重连 `reconn_sec <= 20.0`），按需首连首帧时延由 `progress.md:36` `t113bench` 实测中位数 `2.277s`（`<= 5.0s`）支撑。
- 总体判断：Round 4 两项 minor（`t0113_test_f0018`/`f019`）均已消除，Round 4→5 围绕 `f025`–`f030` 补齐且触达真实生产路径的测试无假绿或弱化改测，11 项全量门禁（含 111 项 E2E）与本轮直接复跑全绿且门禁后代码/测试零改动，仅余 2 条不阻断的 minor 测试卫生问题，全部 12 条 AC 满足 → PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_runtime_agent.py:301-312,367-530` 通过，覆盖活 socket 稳态 `/health` 对 `run`/`Popen`/`create_subprocess_exec` 零子进程计数与 `_deep_check_loop` 周期更新。
- AC-0002：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_supervisor_preview_policy.py:212-251,531-766` 与 `tests/integration/test_t113_lifecycle_integration.py:49-182` 通过，实证真实 FastAPI 重启后经 `StateSnapshot` 恢复水位且零重复 `POST /preview`、ACK 指数退避与实例/epoch 隔离。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_preview_display.py:56-258`、`tests/unit/test_runtime_agent_preview.py:141-246`（含 `f019` 时钟到期释放单测）与 `tests/integration/test_t113_lifecycle_integration.py:319-385` 通过，进程内完整性校验、按 Profile 兴趣启停/过期释放及 `capture_preview=False` 优先成立。
- AC-0004：TICK-VALID，trust_prior。审阅并重跑 `tests/unit/test_t113_consumer_interest.py:82-158,228-477` 与 `tests/integration/test_t113_lifecycle_integration.py:889-1257`（含 `f030` 并发握手与 `ws.prepare` 释放用例）通过，并核实 `tests/e2e/test_t113_lifecycle_e2e.py:293-439` 覆盖纯浏览器就绪、401 零拉起、并发单建、空闲仅拆 Stream、重连复用及监控重启无需求；真实容器执行依赖 `.scratch/gate_e2e/manifest.json`（`run_id: 212d2fd91fc743fcb00d1d88476f4cf0`）与 `progress.md:36` 首帧实测。
- AC-0005：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t113_idle_sleep_behavior.py:74-281`、`tests/unit/test_t113_consumer_interest.py:46-79` 与 `tests/integration/test_t113_lifecycle_integration.py:184-317,473-885`（含 `f025`/`f026` 前置校验、回滚与代次围栏用例）通过，并经 `.scratch/gate_e2e/junit/e2e.xml` 核实 `test_t113_lifecycle_e2e.py:460-577` 通过。
- AC-0006：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t113_merged_runtime.py`、`tests/unit/test_t113_native_cdp.py`（含 `f028` 单次事件派发用例）及 runner/proxy/extension 原生回归（`test_egress_plan_and_runner_sdk.py`、`test_t099_native_color_scheme.py`、`test_t103_retire_options_and_runner.py`、`test_t104_supervisor_and_runner.py`）全部通过，并经 `gate_e2e` 核实 `test_browser_runtime_e2e.py:1906-2189`、`test_t113_lifecycle_e2e.py:178-289` 与策略 E2E 全绿。
- AC-0007：TICK-VALID，trust_prior。审阅并重跑 `tests/unit/test_t113_merged_runtime.py:292-293,368-369` 通过，并核实 `tests/e2e/test_t113_lifecycle_e2e.py:242-250,343-359` 实检 `/proc/<pid>/cmdline` 无 `--disable-dev-shm-usage`、`df -k /dev/shm > 0`、`IpcMode=container:...` 与 `framesDecoded > 0`；真实容器执行依赖 `.scratch/gate_e2e/manifest.json` 与 `progress.md:32`（`/dev/shm` `3%` 使用率）。
- AC-0008：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_supervisor_resource_policy.py:139-174,379-659`（含 `f027` 错误不缓存与可逆节流断言）、`tests/unit/test_t113_consumer_interest.py:160-226` 与 `tests/integration/test_t113_lifecycle_integration.py:388-466,1173-1257` 通过，并经 `gate_e2e` 核实 `test_supervisor_resource_policy_e2e.py:273-333` 与 `test_t113_lifecycle_e2e.py:485-512` 通过。
- AC-0009：TICK-VALID，trust_prior。审阅并重跑 `tests/unit/test_t113_merged_runtime.py:149-373` 通过，并核实 `tests/e2e/test_t113_lifecycle_e2e.py:251-271,360-362` 对 browser/stream/policy-agent 三角色非零 `Memory`/`MemorySwap`/`PidsLimit` 检视；真实容器 inspect 执行依赖 `.scratch/gate_e2e/manifest.json`（`run_id: 212d2fd91fc743fcb00d1d88476f4cf0`）与 `progress.md:32`。
- AC-0010：TICK-VALID，re_verified。本轮重跑 `tests/unit/test_t096_geoip_explicit_injection.py:182-215`、`tests/unit/test_t081_font_catalog.py:707-736` 与 `tests/unit/test_t113_steady_state_measurement.py:13-150`（含 `f018` `--max-peak-mib` Fail-Closed 单测）通过，覆盖 GeoIP mmap 单例、1 MiB 分块流式字体采纳、`MALLOC_ARENA_MAX=2` 与 3 样本固定窗口中位数及峰值阈值拦截。
- AC-0011：TICK-VALID，trust_prior。审阅并重跑 `tests/unit/test_t113_steady_state_measurement.py:13-150` 确认 3 样本中位数与阈值校验逻辑；6 套运行空闲窗口（`post_measure_all_running=true`）、休眠后窗口、约定 CPU/内存/首帧阈值与 3 次 Chrome 真实唤醒实测值依赖 `progress.md:30-37` 的 `t113bench` 隔离 Compose 记录（其中 `t113bench` 执行早于 `--max-peak-mib` 标志合入，已如实说明）。
- AC-0012：TICK-VALID，re_verified。`task.md:54` 保持原始契约并已勾选；本轮直接复跑 `protocol_drift_check`、`requirements_check`、`design_lint`、`design_check`、`frontend_test`（88 files / 756 passed）、`contract`（389 passed, 1 skipped）、29 个后端单元文件（329 passed）与 3 个后端集成文件（14 passed），并核验 `.scratch/gate_e2e/manifest.json`（`run_id: 212d2fd91fc743fcb00d1d88476f4cf0`）11 项门禁全绿、JUnit 计数与零门禁后代码/测试变动。

coverage = 8 / 12

trust_prior 占比 4/12 ≈ 33%，建议合并前人工抽查 trust_prior 项。

verdict: PASS
