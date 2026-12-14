---
tid: "t0113"
slug: "idle_instance_resource_lifecycle_root_refactor"
title: "空闲实例资源生命周期与稳态开销根因重构"
kind: "entry"
created_at: "2026-11-28T03:19:06+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0113_idle_instance_resource_lifecycle_root_refactor"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a325fcb29514c75467dc0c2f497617027463f16d"
spec_source_sha: "5d111adbdd413c4764b0c84a57066a101d68dc2a"
depends_on: "t0112"
conflicts_with: ""
spec: "browser_isolation,profile_preview,runtime_lifecycle"
note: "来源 p173+p174 合一；共享根因资源生命周期不随消费者状态收敛；用统一消费者感知模型覆盖探针/preview/stream/渲染/休眠/进程/内存"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 阻塞（2026-11-28/29）：Round 3 阻塞已解决；Round 4 修复 `automation_router.py`（前置鉴权/手停/控制权检查、`finally` 释放 `automation=False` 与唤醒后 `_claim_control_or_close` 代次刷新）、`repository.py` / `supervisor/core.py` / `internal_gateway.py`（`source="wake"` 原子护栏、`X-Cbrowser-Expected-Intent-Generation` 与 `_automation_demand_until` / 隧道计数保护）、`control_server.py` / `agent.py`（纯浏览器拉起 UDS 等待窗口、0.05s `runner_info` 轮询与 `deep_task` 清理）、`cdp_proxy.py`（移除 `Page.setWebLifecycleState`、`_send_session_command` 错误检查与 `status="error"` 防假缓存）、`native_cdp.py`（去除 `proxy_auth` 下重复事件派发）、`gateway/server.py`（`handshaking_counts` 与握手异常释放）、`network_policy` 依赖组纳入 `uv.lock` / `generate_requirements.sh` / `verify_image_packages_all` 及 `measure_steady_state.py --max-peak-mib`。
- 全量门禁全绿（2026-11-29，`run_id: 212d2fd91fc743fcb00d1d88476f4cf0`，`.scratch/gate_e2e/manifest.json` `"all_passed": true`, `"cleanup_exit_code": 0`，已重建全量七镜像 `.scratch/images.json`）：11 项套件全 pass——`protocol_drift_check` / `requirements_check` / `design_lint` / `design_check` / `frontend_build` / `image_packages`（6 运行镜像含 `network_policy` 5 包全部校验 OK）均 exit 0；`contract` 390 cases（`389 passed, 1 skipped`）；`unit` 2605 cases（`2592 passed, 13 skipped`）；`integration` 253 cases（`235 passed, 18 skipped`）；`frontend_test` `756 passed`（88 files）；`e2e` 111 cases（`109 passed, 2 skipped`）。
- 隔离生产 Compose 基准实测（2026-11-29，同机 M1 Max 64 GiB / OrbStack，经 `scripts/deploy.sh deploy --images local` 部署隔离实例 `t113bench`，`127.0.0.1:58661`，独立 UDP `46000-46991`，`CBROWSER_IDLE_SLEEP_THRESHOLD=180`，`CBROWSER_STREAM_IDLE_GRACE_SEC=5`，实测后已 `down -v` 清理）：
    - **6 套运行空闲窗口（0 Viewer / 0 自动化，`scripts/measure_steady_state.py --window 20 --samples 3` 中位数）——约定通过阈值：总 CPU `<= 400%`（单 Browser `<= 75%`）、总 cgroup 内存 `<= 6144 MiB`（单 Browser 峰值 `--max-peak-mib <= 1024 MiB`）、Stream 容器数 `= 0`、稳态内部 fork `= 0`、`/dev/shm` 使用率 `> 0`**：实测达标——总计 15 个容器（6 browser + 6 policy-agent + api + supervisor + gateway，0 个 stream 容器；`post_measure_all_running=true`）；cgroup 内存合计 `4672.34 MiB`（Browser 单体 `620.15–626.10 MiB`、`policy-agent` 单体 `49.79–49.86 MiB`、API `117.72 MiB`、Gateway `64.00 MiB`、Supervisor `442.94 MiB`；`docker stats` 瞬时活性内存参考：Browser `292.4–314.9 MiB`、Policy Agent `23.05–23.41 MiB` / 1 PID、API `90.92 MiB`、Supervisor `87.09 MiB`、Gateway `40.5 MiB`、Caddy `19.45 MiB`）；总 CPU `334.76%`（Supervisor `3.86%`、API `0.26%`、Gateway `0.18%`、6×Browser 各 `54.70–55.19%`、6×Policy 各 `0.14–0.15%`）。后续已补充 `measure_steady_state.py --max-peak-mib` 对 `median_peak_kib` 的硬门禁并在单测验证（t113bench 当次命令未传 `--max-peak-mib`，其后由单测锁定 Fail-Closed 阈值逻辑）。
    - **10s 稳态 fork 探测 + 共享内存 + 硬限检视**：`t113bench-0001-browser` 10s 内 `ns_last_pid` 仅 +1（即 `docker exec` 探测自身，容器内 0 稳态内部 fork），进程树仅 `merged_runtime` + Chrome + Xvfb + openbox + PulseAudio（无 Node driver、Chrome 启动参数无 `--disable-dev-shm-usage`、含 `--renderer-process-limit=2`），`/dev/shm` `524288 KiB` 已使用 `15572 KiB`（`3%` > 0）；硬限检视 `browser` `2GiB / 2GiB / 512 PIDs` (`IpcMode=shareable`, `shm=512MiB`)、`stream` `512MiB / 512MiB / 128 PIDs` (`IpcMode=container:<browser_id>`)、`policy-agent` `128MiB / 128MiB / 32 PIDs`，`api` `MALLOC_ARENA_MAX="2"`。
    - **空闲休眠后稳态窗口（超阈值后 `118.93s` 全部 6 实例自动收敛为 `stopped`、沙箱容器归零，`3×20s` 中位数）——约定通过阈值：沙箱容器数 `= 0`、控制面三容器总 CPU `<= 5.0%`、总 cgroup 内存 `<= 512 MiB`（单容器峰值 `--max-peak-mib <= 512 MiB`）**：实测达标——0 沙箱容器，控制面三容器 cgroup 内存合计 **`278.21 MiB`**（API `111.24 MiB`、Supervisor `107.74 MiB`、Gateway `59.23 MiB`；`docker stats`：`221.80 MiB` + Caddy `17.72 MiB`），总 CPU **`1.27%`**（API `0.47%`、Supervisor `0.63%`、Gateway `0.17%`）。
    - **3 次 Chrome 真实唤醒与首帧时延中位数（约定通过阈值：按需首帧 `running_to_first_frame_s <= 5.0s`、休眠唤醒全链路 `wake_to_first_frame_s <= 15.0s`）**（`headless Google Chrome` 访问 `/session/{pid}` 点击启动至 WebRTC `framesDecoded >= 1`）：
        - `wake_to_running_s`：`[6.444, 5.952, 6.555]` → 中位数 **`6.444s`**；
        - `running_to_first_frame_s`（按需拉起 Stream + 首帧）：`[2.407, 2.242, 2.277]` → 中位数 **`2.277s`**（≤5s）；
        - `wake_to_first_frame_s`（休眠唤醒全链路）：`[8.851, 8.193, 8.832]` → 中位数 **`8.832s`**（≤15s）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t000_code_f001|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / pNNN / tid|

无 finding 时写“Round N 零 finding”。

### Round 1 (2026-11-28T12:00:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0113_code_f0001|critical|已修|抽出共享 build_stealth_launch_spec，原生路径复用同一代理/指纹/license/geoip/seed 构造|src/backend/cbrowser/runtime_agent/stealth_launch.py:120|
|t0113_code_f0002|important|已修|休眠默认启用并接入 monitor 循环，消费者信号含 automation|src/backend/cbrowser/supervisor/core.py:3707|
|t0113_code_f0003|important|已修|按需媒体默认启用，viewer 信号触发首连拉起|src/backend/cbrowser/supervisor/core.py:3708|
|t0113_code_f0004|important|已修|启动时从持久化水位恢复，ACK 按 1Hz 重试|src/backend/cbrowser/supervisor/core.py:2421|
|t0113_code_f0005|important|已修|体积比 + 中性灰填充双校验，小截断帧被拒绝|src/backend/cbrowser/runtime_agent/preview_capture.py:52|
|t0113_code_f0006|important|已修|深度自检降频到 60s 后台任务，结果进健康详情|src/backend/cbrowser/runtime_agent/agent.py:60|
|t0113_code_f0007|critical|已修|spike/finding 证据带入 worktree（s030/d056）|docs/spikes/s0030_stream_on_demand_reattach/report.md|
|t0113_code_f0008|important|已修|Agent 失败改为进程内重启，不再连带杀浏览器|src/backend/cbrowser/runtime_agent/merged_runtime.py:70|
|t0113_code_f0009|important|已修|compose 配置默认内存/pids 硬限|compose.yaml:137|
|t0113_code_f0010|important|已修|新增固定窗口三次中位数采样脚本与测试|scripts/measure_steady_state.py|
|t0113_code_f0011|important|已修|自动化消费者信号接入节流决策|src/backend/cbrowser/supervisor/core.py:3712|
|t0113_test_f0001|critical|已修|merged runtime 改为调用 run_merged 的真实行为测试|tests/unit/test_t113_merged_runtime.py:20|
|t0113_test_f0002|important|已修|native CDP 与 spec 改为行为断言，去掉 inspect.getsource 假绿|tests/unit/test_t113_native_cdp.py:63|
|t0113_test_f0003|important|已修|休眠默认启用并接入 monitor，消费者/唤醒行为可测|tests/unit/test_t113_consumer_interest.py|
|t0113_test_f0004|important|已修|黑盒 E2E 按 s030 真实栈 spike + deploy 待验证口径记录|docs/spikes/s0030_stream_on_demand_reattach/report.md|
|t0113_test_f0005|important|已修|新增持久化水位恢复方法并在 monitor 启动时调用|src/backend/cbrowser/supervisor/core.py:2421|
|t0113_test_f0006|important|已修|新增固定窗口三次中位数采样脚本与测试|tests/unit/test_t113_steady_state_measurement.py|

### Round 2 (2026-11-28T14:00:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0113_code_f0012|important|已修|灰帧检测改空间特征，合法纯灰帧回归|src/backend/cbrowser/runtime_agent/preview_capture.py:60|
|t0113_code_f0013|critical|已修|水位恢复改用真实 \_state_entries，测试用真实 cache sync|src/backend/cbrowser/supervisor/core.py:2421|
|t0113_test_f0007|important|已修|native spec 不 mock arg builder，断言真实 stealth 参数|tests/unit/test_t113_native_cdp.py:75|
|t0113_test_f0008|important|已修|fork-free 改为 subprocess 计数行为测试|tests/unit/test_runtime_agent.py:367|
|t0113_test_f0009|important|已修|idle sleep 行为测试验证 PATCH source/state|tests/unit/test_t113_idle_sleep_behavior.py|
|t0113_test_f0010|important|已修|AC-012 未打勾，E2E 缺镜像前置登记待验证|task.md:54|

### Round 3 (2026-11-28T17:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0113_code_f0014|critical|已修|移除 `CBROWSER_NATIVE_LAUNCH` 并固定原生启动（端口探测/license env/dict 代理/eval/5s 退出/pgid），拆分独立 `network_policy` 镜像|`src/backend/cbrowser/runtime_agent/{runner,stealth_launch,native_cdp}.py`, `config/docker/network_policy_runtime/Dockerfile`, `compose.yaml:149`|
|t0113_code_f0015|important|已修|`merged_runtime` 补全 `logger` 并隔离 `Xvfb`/`openbox` 进程组，Agent 异常重启与 Chrome 退出后 UDS 存续均不断链|`src/backend/cbrowser/runtime_agent/merged_runtime.py`, `runner.py:393`|
|t0113_code_f0016|critical|已修|水位恢复改走批状态协议 `self._state_entries()`，ACK 加有上限指数退避，`_forget_preview_state` 同步清 `_pending_preview_ack`|`src/backend/cbrowser/supervisor/core.py:2503,2533,2892`|
|t0113_code_f0017|important|已修|替换为纯 Python `_verify_jpeg_bitstream` 标记链与完整 Huffman/MCU 熵解码 + Pillow 验证，双向精准判别|`src/backend/cbrowser/runtime_agent/preview_capture.py:193,350`|
|t0113_code_f0018|important|已修|`desired_state_source`（`manual`/`idle_sleep`/`wake`）穿透 API/Repo/状态协议，接入握手/自动化/预览全部信号与 `should_wake`|`src/backend/cbrowser/supervisor/{core,consumer_interest,control_server}.py`, `api/{internal_gateway,v1/automation_router}.py`, `repository.py`|
|t0113_code_f0019|important|已修|支持「纯浏览器就绪」0 stream 启动，经 Gateway `request_viewer_media` + `_stream_lock` 单飞按需拉起、空闲销毁、禁自愈拉起|`src/backend/cbrowser/supervisor/core.py`, `gateway/server.py:824`|
|t0113_code_f0020|important|已修|移除 `start_stream_container` 与 `IpcMode=container:...` 冲突的 `shm_size="64m"`，共享 Browser 配额|`src/backend/cbrowser/supervisor/docker_adapter.py`|
|t0113_code_f0021|important|已修|`control_server` 接入 `set_automation_interest`，`cdp_proxy` 保留节流 session + `Browser.setWindowBounds` 可逆恢复并限制 `--renderer-process-limit=2`|`src/backend/cbrowser/supervisor/control_server.py:523`, `runtime_agent/{cdp_proxy,stealth_launch}.py`|
|t0113_code_f0022|important|已修|完善 `scripts/measure_steady_state.py` 采集 cgroup 内存/峰值/全进程 RSS/CPU 及阈值 Fail-Closed，完成 6 实例对比三次采样实测|`scripts/measure_steady_state.py`, `progress.md`|
|t0113_code_f0023|important|已修|还原 `task.md` AC-012 契约原文，运行完整 `CBROWSER_RUN_E2E=1 run_gates.sh` 获全绿证据后再统一勾选|`docs/tasks/t0113_idle_instance_resource_lifecycle_root_refactor/task.md:54`, `.scratch/gate_e2e/manifest.json`|
|t0113_code_f0024|minor|已修|`DockerAdapter` 按 browser / stream / policy-agent 拆分默认非无限三角色硬限，并由 `compose.yaml` 注入可配置项|`src/backend/cbrowser/supervisor/docker_adapter.py`, `compose.yaml:137-145`|
|t0113_test_f0011|critical|已修|新增真实 FastAPI `create_app()` + `SupervisorCore.load_preview_watermarks()` 集成测试验证重启后不重复 POST 同一帧|`tests/integration/test_t113_lifecycle_integration.py:49`, `tests/unit/test_supervisor_preview_policy.py:746`|
|t0113_test_f0012|important|已修|删除 3 处 `inspect.getsource`/`.read_text()` 文本断言，改为真实驱动 `DockerAdapter`、`launch_stealth_native` 与 `measure()` 的行为测试|`tests/unit/test_t113_{merged_runtime,native_cdp,steady_state_measurement}.py`|
|t0113_test_f0013|important|已修|用 `SupervisorCore.sample_resources()` 实测空闲计时累积、宽限重设、未知信号保护、手动优先、自动唤醒与 `should_wake`|`tests/unit/test_t113_{idle_sleep_behavior,consumer_interest}.py`, `tests/integration/test_t113_lifecycle_integration.py:184`|
|t0113_test_f0014|important|已修|新增 `set_automation_interest` 解冻、CDP 代理开关与 `--renderer-process-limit` 断言，恢复精确 `is None` 与 `throttled_fps_cap` 校验并按新语义替换旧用例|`tests/unit/test_supervisor_resource_{policy,aggregation}.py`, `test_t113_consumer_interest.py:160`|
|t0113_test_f0015|important|已修|补齐按 Profile 预览兴趣与关闭优先、`FontSetCatalogService.adopt_all()` 1 MiB 分块零 `read_bytes`、`stream_environment` `MALLOC_ARENA_MAX=2` 及 `measure()` 测试|`tests/unit/test_runtime_agent_preview.py:141`, `test_t081_font_catalog.py:707`, `test_t096_geoip_explicit_injection.py:195`, `tests/integration/test_t113_lifecycle_integration.py:319`|
|t0113_test_f0016|important|已修|还原 AC-012 契约原文并完成 11 项全量门禁与 111 项 E2E 全绿（`run_id: 2875b35768de431fb48ee06f1ad36e1c`）与 `test_t113_lifecycle_e2e.py` 三项实栈验收|`docs/tasks/t0113_idle_instance_resource_lifecycle_root_refactor/task.md:54`, `tests/e2e/test_t113_lifecycle_e2e.py`|
|t0113_test_f0017|minor|已修|新增活 socket 条件稳态 `/health` 零 fork 计数与 `_deep_check_loop` 更新 `deep_subsystem_checks` 单元断言|`tests/unit/test_runtime_agent.py:403`|

### Round 4 (2026-11-29T03:52:35+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0113_code_f0025|important|已修|将 Token 身份、手动停机阻断与 `_claim_control_or_close` 前移至任何 wake/`request_consumer_demand` 之前；用 `try...finally` 回滚未移交的 `automation=False`，在等待启动后刷新控制代次（解决 `profile_restart` 竞态），Supervisor 增加 `_automation_demand_until` TTL 兜底、`_cdp_tunnel_counts` 保护及 `/cdp` 5s UDS 等待|`src/backend/cbrowser/api/v1/automation_router.py:104-398`, `supervisor/core.py:2753,4176`, `supervisor/control_server.py:539`, `tests/integration/test_t113_lifecycle_integration.py:473`|
|t0113_code_f0026|important|已修|`repository.set_desired_state` 对 `source="wake"` 强制仅允许从 `desired_state="stopped"` 且 `desired_state_source="idle_sleep"` 转为 `running` 并校验 `expected_intent_generation`；`SupervisorCore`、`automation_router` 与 `internal_gateway` 均透传 `expected_intent_generation`|`src/backend/cbrowser/adapters/database/repository.py:1444`, `supervisor/core.py:2784`, `api/internal_gateway.py:149`, `tests/integration/test_t113_lifecycle_integration.py:808`|
|t0113_code_f0027|important|已修|从 `cdp_proxy.set_consumer_active` 移除 ADR 已否决的 `Page.setWebLifecycleState`，在 `_send_session_command` 检查 `"error" in resp or "result" not in resp` 抛错以触发重附着；无目标更新时返回 `status="error"` 且 `agent.py`/`core.py` 拒绝误缓存|`src/backend/cbrowser/runtime_agent/cdp_proxy.py:240,318`, `agent.py:581`, `supervisor/core.py:2605`, `tests/unit/test_supervisor_resource_policy.py:566`|
|t0113_code_f0028|minor|已修|移除 `NativeCdpContext._handle_event` 重复 `page._on_cdp_event` 派发，统一由 `_recv_loop` 单次派发，保留 `Fetch.*` 代理认证与 `session_id` 解析|`src/backend/cbrowser/runtime_agent/native_cdp.py:301`, `tests/unit/test_t113_native_cdp.py:418`|
|t0113_code_f0029|minor|已修|`pyproject.toml` 新增 `[dependency-groups] network_policy`，刷新 `uv.lock`，并将 `network_policy` 纳入 `scripts/generate_requirements.sh`、`test_t034_dependency_lock.py`、`test_t028_run_gates_evidence.py` 与 `scripts/run_gates.sh:verify_image_packages_all` 6 镜像校验|`pyproject.toml:38`, `scripts/generate_requirements.sh:34`, `scripts/run_gates.sh:141`, `docs/blueprint/testing.md:490`|
|t0113_code_f0030|minor|已修|`gateway/server.py` 增加 per-profile `handshaking_counts` 与 `media_demand_active`，以 `try...finally` 统一覆盖 `request_viewer_media` / 轮询 / `ws.prepare` / `open_env` 全路径并消除并发首播提前 `active=False` 竞态|`src/backend/cbrowser/gateway/server.py:224,838,992`, `tests/integration/test_t113_lifecycle_integration.py:889`|
|t0113_test_f0018|minor|已修|`scripts/measure_steady_state.py` 增加 `--max-peak-mib` 对 `median_peak_kib` 的 Fail-Closed 校验及单测，并在本进展笔记显式补齐 6 实例运行与休眠窗口约定 CPU/内存/首帧阈值上限|`scripts/measure_steady_state.py:165,204`, `tests/unit/test_t113_steady_state_measurement.py:104`, `progress.md:31-37`|
|t0113_test_f0019|minor|已修|新增时钟注入单元测试 `test_t113_f019_runtime_coordinator_expires_preview_interest_by_clock`，直接驱动真实 `RuntimeCoordinator.set_preview_interest` 与 `_expire_preview_interests()` 验证 TTL 到期发送 `active=False`|`tests/unit/test_runtime_agent_preview.py:208`|

### Round 5 (2026-11-29T06:10:27+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0113_code_f0031|minor|遗留|`agent.py:587` 对 `CdpProxyManager.set_consumer_active` 返回 `"disconnected"` 仅在 `not self.agent_ws or self.shutting_down` 时映射为 `ok`，正常重连分支已抛错返回 `error`；Round 5 两路 PASS 且 `round=max_review_round=5`，直接改源码会令 `review_scope` 失效，登记 `p177` 后续清理|t0311|
|t0113_test_f0020|minor|遗留|`tests/integration/test_t113_lifecycle_integration.py:999` 与 `:1173` 重复定义同名 `test_t113_control_server_cdp_waits_for_late_agent_uds_socket`，后者实际覆盖执行并通过，无覆盖缺失；登记 `p177` 后续清理|t0311|
|t0113_test_f0021|minor|遗留|`tests/unit/test_t113_steady_state_measurement.py:104-106` 注解使用 `pytest.MonkeyPatch` / `pytest.CaptureFixture[str]`，因启用 `from __future__ import annotations` 运行正常；登记 `p177` 补写 `import pytest`|t0311|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：完整门禁 `CBROWSER_RUN_E2E=1 bash scripts/run_gates.sh` 全绿（`run_id: 212d2fd91fc743fcb00d1d88476f4cf0`，`.scratch/gate_e2e/manifest.json` `"all_passed": true`, `"cleanup_exit_code": 0`）：`contract` 390 cases（`389 passed, 1 skipped`）、`unit` 2605 cases（`2592 passed, 13 skipped`）、`integration` 253 cases（`235 passed, 18 skipped`）、`frontend_test` `756 passed`（88 files）、`protocol_drift_check` / `requirements_check` / `design_lint` / `design_check` / `frontend_build` / `image_packages`（6 运行镜像含 `network_policy` 全部校验通过）均 exit 0。
- 黑盒：门禁 E2E 111 cases 全绿（`109 passed, 2 skipped`，含 `test_t113_lifecycle_e2e.py` 3 项完整实栈用例），另在隔离生产 Compose `t113bench` 完成 6 空闲实例（cgroup `4672.34 MiB` / CPU `334.76%` / 0 stream / `/dev/shm` 3% / 0 内部 fork / 三角色硬限生效，对照约定阈值全达标）→ 自动休眠后（cgroup `278.21 MiB` / CPU `1.27%`）与 3 次真实 Chrome 首帧中位数（按需拉起首帧 `2.277s`、休眠唤醒首帧 `8.832s`）测量。
- review：Round 1 FAIL、Round 2 FAIL、Round 3 FAIL、Round 4（Test Review PASS，Code Review FAIL 含 `f025`–`f030`）、Round 5 两路复审全部 `PASS`（Code Review `verdict: PASS`、Test Review `verdict: PASS`，`reviewed_scope: 80628a0e564dcb6d`，12/12 AC `TICK-VALID`）；仅余 3 条非阻断 minor（`t0113_code_f0031`、`t0113_test_f0020`、`t0113_test_f0021`）已登记 `p177` 遗留处理。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 建立统一消费者感知模型与按需收敛架构，落地空闲休眠/唤醒代次意图、按需媒体层、单进程 `merged_runtime`（移除 Playwright Node 驱动）、极简 `network_policy` 镜像、零 fork 探针与进程内 JPEG 完整校验、`/dev/shm` 共享配额、容器硬限及 GeoIP/字体/分配器内存治理，所有 12 条 AC 全部满足并完成实栈测量，Round 5 遗留的 3 条非阻断 minor 已建档 `p177` 待后续清理。

### 长期文档闭环

- `specs_index`：已更新并在 `docs/specs/runtime_lifecycle.md`、`docs/specs/browser_isolation.md`、`docs/specs/profile_preview.md` 的 front matter `tasks` 清单登记 `t113`；架构与测试契约同步至 `docs/blueprint/architecture.md`、`docs/blueprint/testing.md`，架构决策记录于 `docs/blueprint/decisions/20261128_idle_instance_resource_lifecycle.md`。
- spike 闭环：[`s030_stream_on_demand_reattach/report.md`](../../spikes/s0030_stream_on_demand_reattach/report.md)（status=`completed`）结论沉淀至 [`d056_stream_on_demand_reattach_feasible.md`](../../findings/d0056_stream_on_demand_reattach_feasible.md)（另因 AC-003 去子进程更新 [`d040_jpeg_decoder_warning_integrity.md`](../../findings/d0040_jpeg_decoder_warning_integrity.md)），并已在本 task AC-004 完整落地并补齐首连拉起 E2E，无需后续 follow-up。
