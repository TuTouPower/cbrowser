# Task review t113（reviewer_focus: 代码）

- task：`t113_idle_instance_resource_lifecycle_root_refactor`
- spec：`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md`
- diff_anchor：`a325fcb29514c75467dc0c2f497617027463f16d`
- target：`git diff a325fcb29514c75467dc0c2f497617027463f16d`
- round：1
- reviewed_at：2026-11-28T15:02:38+08:00

reviewed_scope: 22b7b974bc9bfd51

## Findings

### t0113_code_f0001 - 原生 CDP 路径门控常闭，启用后又破坏代理/指纹/许可证行为

- 严重度：critical
- 锚点：AC-0006「浏览器容器内不再常驻节点驱动……CDP 与代理/指纹行为均保持」；默认交付仍启动 Playwright Node driver，若启用开关则代理/指纹行为丢失，两条分支互斥且都不满足 AC。
- 位置：`src/backend/cbrowser/runtime_agent/runner.py:178`、`src/backend/cbrowser/runtime_agent/runner.py:757`、`src/backend/cbrowser/runtime_agent/stealth_launch.py:232`、`src/backend/cbrowser/shared/egress_plan.py:23`
- 问题：`runner.py:178` 以 `CBROWSER_NATIVE_LAUNCH` 决定是否走 `launch_stealth_native`，全仓 grep 仅此一处引用，`compose.yaml` / `config/docker/browser_runtime/` 从未设置该变量 → 默认交付永远走 `launch_stealth_persistent_context`，Playwright Node driver 并未拔除。反向看启用分支：`launch_stealth_native`（`stealth_launch.py:232-268`）只拼 `--user-data-dir / --remote-debugging-port=0 / --no-first-run / --no-default-browser-check` 与 `extra_args` 后直接 `create_subprocess_exec`，完全绕过 `launch_stealth_persistent_context` 中的 `ensure_binary`、`maybe_resolve_geoip`、`_resolve_proxy_config`、`_resolve_webrtc_args`、`persistent_seed_args`、`build_args(stealth_args=...)`、`mint_denial_file` + `build_launch_env`、`_install_license_guard_async`、`seed_widevine_hint`、timezone/locale/color_scheme。`extra_args` 仅追加 `PROXY_HARDENING_ARGS`（`--disable-quic`、WebRTC IP 策略），不含 `--proxy-server` 与代理凭据（`egress_plan.py:23-26`）。即启用后浏览器不经代理、无 stealth 指纹参数、无 license guard，AC 明确要求的「代理/指纹行为保持」被直接违反。`test_t113_native_cdp.py:60` 只用 `inspect.getsource` 断言函数体不含 `async_playwright`，无法覆盖上述行为面。
- 建议：删除 env 门控与双轨 launch；把 Playwright 路径中的 egress/stealth/geoip/license 参数构造抽为共享函数，原生启动路径必须调用同一构造函数后再 spawn，单进程内以真实 CDP 会话完成初始化，并用行为断言（代理出口、fingerprint flags、license denial）守护。

### t0113_code_f0002 - AC-0005 休眠逻辑为死代码，从未被任何调用点触发

- 严重度：important
- 锚点：AC-0005「超过可配置阈值的 Profile 稳定休眠；唤醒成功……消费者信号未知时不误停」。
- 位置：`src/backend/cbrowser/supervisor/core.py:2461`、`src/backend/cbrowser/supervisor/core.py:3707`、`src/backend/cbrowser/supervisor/consumer_interest.py:24`
- 问题：全仓 grep `maybe_idle_sleep` 仅有 `core.py:2461` 的定义，无调用点；`CBROWSER_IDLE_SLEEP` 仅在 `core.py:316` 读取，无任何配置/部署文件设置（`compose.yaml`、`config/docker/browser_runtime/` grep 为空）→ 默认 `False`，即便被调用也会立即返回。消费者信号只喂 `viewer`（`core.py:3707`），`handshaking` / `automation` / `preview` 三个字段（`consumer_interest.py:24-28`）全仓无生产者，`should_wake`（`consumer_interest.py:77`）无调用点。由此 AC 要求的「含鉴权/握手/接续中的需求计入消费者」「唤醒」「宽限期新请求重置计时」均无实现载体；`progress.md:28` 亦自记 AC-0004/005 真实触发链未完成。
- 建议：在观察者轮询（资源/可见性汇总处）按代次化意图调用 `maybe_idle_sleep`，在合法观看/自动化请求入口调用唤醒并把 `handshaking`、`automation`、`preview`、`unknown` 全部接入同一 `ConsumerInterest`；提供宽限期计时器与显式配置默认值，删去不可达的门控分支。

### t0113_code_f0003 - AC-0004 按需媒体门控同样未接通，零画面容器拓扑未生效

- 严重度：important
- 锚点：AC-0004「零画面容器时浏览器与自动化可用……首个合法请求……同时接入只建立一次」。
- 位置：`src/backend/cbrowser/supervisor/core.py:311`、`src/backend/cbrowser/supervisor/core.py:2433`、`src/backend/cbrowser/supervisor/core.py:3708`
- 问题：`CBROWSER_STREAM_ON_DEMAND` 仅在 `core.py:311` 读取，部署配置未设置，默认 `False`；`ensure_stream_for_consumer` 在 `core.py:2441` 因 gate 为假直接返回 `False`，`core.py:3708` 的首次拉起调用在默认交付中永远不执行。AC 未打勾本属待验证，但交付代码里「按需」路径是不可达的，且未实现「同时接入只建立一次」的并发去重（失败时每个观察 tick 都会重试 `_replace_stream_only`）。
- 建议：把 gate 配置为可配置默认值并在部署编排接通；把「首个合法请求触发」与去重锁放在同一消费者信号源上，未授权/未知信号不得触发；按 `[deploy]` 口径补充真实栈 E2E 后再打勾。

### t0113_code_f0004 - AC-0002 监控重启后未从持久化水位恢复，ACK「退避」名不副实

- 严重度：important
- 锚点：AC-0002「监控重启后按持久化水位恢复且不重复上报；上报确认失败后的重试」。
- 位置：`src/backend/cbrowser/supervisor/core.py:327`、`src/backend/cbrowser/supervisor/core.py:2495`、`src/backend/cbrowser/adapters/database/repository.py:1280`
- 问题：`_preview_captured_at` 在 `core.py:327` 初始化为空字典，全仓无任何从 `ProfileRuntimeModel.preview_captured_at`（`repository.py:1280` 写入）加载回该字典的代码。监控重启后同一 `captured_at` 会被 `core.py:2535` 判定为「未上报」并再次 POST，与 AC「按持久化水位恢复且不重复上报」相反；`_deliver_preview_ack` 文档声称 bounded backoff，实现只有 1 Hz 固定重试且 `_warn_preview_observation` 30s 限频，无退避、无上限、无重启恢复逻辑。服务端单调水位（`repository.py:1281`）只能保证状态不被回退，不能消除重复上报请求。
- 建议：监控启动时按 profile 读取持久化 `preview_captured_at` 注入 `_preview_captured_at`；重试改为有上限的指数退避并持久化待 ACK 队列或由水位恢复重建；为重启不重复上报补可观察断言。

### t0113_code_f0005 - AC-0003 进程内帧完整性校验漏放截断帧，坏帧可落盘

- 严重度：important
- 锚点：AC-0003「坏帧不落盘、合法纯色帧可用，帧完整性在进程内校验且不依赖外部工具」。
- 位置：`src/backend/cbrowser/runtime_agent/preview_capture.py:60`
- 问题：`valid_frame` 用「同质量重编码体积 ≤ 原体积 ×1.25」替代 `jpeginfo --check`。实测（480×200 纯色 JPEG，quality=JPEG_QUALITY，合法帧 2189 字节）：截去 100/200 字节熵数据再补 FFD9 的帧仍返回 `True`，解码后底部出现 128/128/128 灰色填充（像素 diff bbox 分别为 `(95,191,480,200)`、`(0,175,480,200)`），即损坏帧被 `commit_preview` 落盘；d040 原契约验证的「删除 1000 字节熵数据补 EOI 应拒绝」只在 cut≥400 时才生效。原 `jpeginfo --check` 可拒绝任意截断，行为出现可观测回退。
- 建议：改为进程内的严格结构校验（逐 marker 扫描 SOS 熵流至 FFD9、检查 DC/AC Huffman 解码完整性或比较解码像素与预期纯色/区域连续性），而不是体积比启发式；把 d040 的截断样本固化为回归断言。

### t0113_code_f0006 - AC-0001 深度自检被整体删除，而非「降频到后台低频或状态跳变触发」

- 严重度：important
- 锚点：AC-0001「稳态子进程创建次数为 0，深度自检仅在状态跳变或低频周期触发」。
- 位置：`src/backend/cbrowser/runtime_agent/subsystems.py:87`、`src/backend/cbrowser/runtime_agent/subsystems.py:125`、`src/backend/cbrowser/runtime_agent/agent.py:267`
- 问题：`agent.py:320-322` 的 `/health` 已切到 fork-free 的 `liveness_*`，零 fork 部分成立；但全仓 grep 显示 `check_display` / `check_audio` 除定义与测试外无任何生产调用点，`check_browser` 仅剩 `agent.py:267` 的终态矛盾检查一处。规格要求深度协议自检仍然存在于低频/跳变路径，实现是直接移除，导致 X11/Pulse 深度健康故障不再被任何路径发现——这是可观测的可观测性退化，而非仅「降频」。
- 建议：保留 `check_display` / `check_audio` / `check_browser` 并以低频定时器（如 60 s）或运行态→终态跳变触发，结果只更新健康详情，不进入 1 Hz 稳态路径。

### t0113_code_f0007 - s030/d056 真实栈证据在实际仓库中不存在，未知契约被虚假判「已核实」

- 严重度：critical
- 锚点：AC-0004 / AC-0007 / AC-0009 / AC-0011（全部 `[deploy]`），以及上下文区「进入 review 前未知契约清单应无 UNVERIFIED 标记」的门禁。
- 位置：`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md:93`
- 问题：`task.md:93` 把原 `UNVERIFIED-BLOCKING` 改写为「已核实（s030 spike / d056，2026-11-28，真实 production 栈 Profile 0084）」，并给出 6 s 自愈、12 s 注册、首帧 2.93 s 等具体数字，声明「验证见 docs/spikes/s030_stream_on_demand_reattach/report.md」。实际 `docs/spikes/` 仅有 s001–s029，`docs/findings/` 仅有 d001–d055（无 d056），`rg --files docs | rg 's030|d056'` 零命中。即支撑四个 `[deploy]` AC 与「首连拉起与重连同构」结论的真实栈证据在交付中完全缺失，门禁被绕过。
- 建议：按 `[deploy]` 口径恢复该条目为未验证，补建 spike report 与 finding（含原始日志/截图/首帧样本/隔离复核），或明确登记为待验证并撤回相关打勾；不得以文本声明替代真实栈产物。

### t0113_code_f0008 - 单进程合并改变故障边界：UDS Agent 异常退出会连带杀死浏览器

- 严重度：important
- 锚点：AC-0006「持久化上下文启动/退出语义……均保持」。
- 位置：`src/backend/cbrowser/runtime_agent/merged_runtime.py:57`、`src/backend/cbrowser/runtime_agent/merged_runtime.py:69`、`config/docker/browser_runtime/entrypoint.sh:106`
- 问题：原 supervisord 布局中 `uds_agent` 为 `autorestart=true`，其崩溃不会结束浏览器进程；合并后 `run_uds_agent` 与 runner 在同一 loop，`asyncio.wait(..., FIRST_COMPLETED)` 的 waits 包含 `agent_task`，一旦 agent 抛异常或提前结束就进入 `finally` 执行 `runner.stop()` 并关闭浏览器上下文/Xvfb/Openbox，且 agent 异常未被 `await` 取回。AC 要求「行为不变」，此处是可观测的故障域扩大：Agent 单点故障即终止整个 Profile 运行时。
- 建议：把 agent_task 从 FIRST_COMPLETED 集合中移出，on agent 退出时按策略重启 agent（保留浏览器）或显式上报后整体停机；取回并上报 task 异常，避免静默吞掉。

### t0113_code_f0009 - AC-0009 容器硬限默认 None，交付配置下上限为「无限」

- 严重度：important
- 锚点：AC-0009「按最终保留的容器角色设置可配置内存与进程数硬限；上限生效，而非零/无限」。
- 位置：`src/backend/cbrowser/supervisor/docker_adapter.py:360`、`src/backend/cbrowser/supervisor/docker_adapter.py:648`、`src/backend/cbrowser/supervisor/docker_adapter.py:2369`
- 问题：`sandbox_mem_limit` / `sandbox_memswap_limit` / `sandbox_pids_limit` 仅接受构造参数或 `CBROWSER_SANDBOX_*` 环境变量；全仓 grep 这些变量只出现在 `docker_adapter.py`，`compose.yaml` / `config/` 未配置 → 默认 `None` 传给 Docker `mem_limit` / `memswap_limit` / `pids_limit`，即无限制。规格明确要求「以可配置默认值交付」且「非无限」，当前交付不满足；`shm_size` 有具体值（512m/64m/16m）但内存与 pids 没有。
- 建议：在 `config/` 默认值与 `compose.yaml` 给出各角色具体默认上限（如 mem/memswap/pids 数值），允许环境覆盖但不允许默认无限；用容器检视输出作为 `[deploy]` 证据。

### t0113_code_f0010 - AC-0010 峰值内存「固定窗口 + 三次采样中位数」无任何实现或证据

- 严重度：important
- 锚点：AC-0010「峰值内存以固定测量窗口与阈值验收，同机、同版本、同输入负载下取至少三次采样中位数」。
- 位置：`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md:46`、`src/backend/cbrowser/shared/egress.py:111`
- 问题：`egress.py:111` 的 mmap Reader 单例与 `container_spec.py:331` / `compose.yaml:45` 的 `MALLOC_ARENA_MAX=2` 已落地，字体流式校验（`font_sets/manifest.py:121`）为既有实现；但全仓无测量窗口、阈值、三次采样中位数的脚本或记录，`progress.md:46-53` 的验收/结果摘要仍为「待执行时填写」。AC 打勾所依赖的验收条款没有交付物。
- 建议：补固定窗口采样脚本与三次中位数统计，将实测值写入实施笔记；否则撤回该 AC 打勾。

### t0113_code_f0011 - AC-0008 解冻条件漏掉自动化接入，节流的实际生效面也不完整

- 严重度：important
- 锚点：AC-0008「观看请求或自动化接入到达时在约定时间内解冻并恢复前台行为」。
- 位置：`src/backend/cbrowser/supervisor/core.py:3691`、`src/backend/cbrowser/supervisor/core.py:3716`、`src/backend/cbrowser/supervisor/resource_policy.py:536`
- 问题：`has_foreground_viewers` 来自 `gateway_control.has_foreground_viewers`（`core.py:3691`），只反映观看者；自动化 CDP 会话不进入该值，也不进入 `ConsumerInterest`（全仓无 `with_signal("automation", ...)` 生产调用）。因此自动化接入时 `resource_policy.py:536` 仍走 background_throttled 分支，FPS cap 不解除，AC 要求的「自动化接入到达时恢复前台行为」不成立。此外实现只改了决策标签与 FPS cap，未对渲染进程数上限或标签冻结/丢弃做可观察控制。
- 建议：把自动化消费者状态并入 `has_foreground_viewers` 的等价输入（经统一 `ConsumerInterest.has_consumer`），并为恢复时延写可观察断言；渲染进程上限需要真实控制点而非仅改决策字符串。

## 结论

- 本轮新发现：11 条（critical 2、important 9）。
- 未进表的提示：无文件过大/圈复杂度命中需要披露的项；`src/backend/cbrowser/runtime_agent/merged_runtime.py`（84 行）、`native_cdp.py`（139 行）、`supervisor/consumer_interest.py`（79 行）均未达 400 行阈值。改动面覆盖 25 个已跟踪文件 + 6 个未跟踪交付文件，未发现范围外功能模块；未跟踪交付文件已由 reviewer 直接读取核实，不是不可见产物。
- 总体判断：12 条 AC 中 8 条被打勾但均存在实现缺口或证据缺口，4 条 `[deploy]` AC 未打勾且引用的真实栈证据不存在；默认交付下原生 CDP、按需媒体、休眠三条主路径均不可达，FAIL。
- 系统性 follow-up：建议标题「t113 真实栈 spike 证据与消费者感知闭环重建」，slug `t113_real_stack_evidence_and_consumer_wiring`；阻断性为 critical。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。fork-free 的 `liveness_*` 已接入 `/health`（`agent.py:320-322`），但深度自检 `check_display`/`check_audio` 失去全部生产调用点，未降频保留（`subsystems.py:87,125`）。
- AC-0002：TICK-VOID，re_verified。服务端单调水位存在（`repository.py:1281`），但 supervisor 重启不从持久化水位恢复（`core.py:327`），且 ACK 无退避上限（`core.py:2495`）。
- AC-0003：TICK-VOID，re_verified。重编码体积比放过截断 100/200 字节的坏帧，解码出现灰色填充仍落盘（`preview_capture.py:60-75`）。
- AC-0004：TICK-VOID，trust_prior。未打勾；`CBROWSER_STREAM_ON_DEMAND` 无部署配置且默认 False（`core.py:311,2441`），引用的 s030/d056 真实栈证据在仓库不存在。
- AC-0005：TICK-VOID，re_verified。`maybe_idle_sleep` 全仓零调用点（`core.py:2461`），handshaking/automation/preview 信号无生产者（`consumer_interest.py:24`）。
- AC-0006：TICK-VOID，re_verified。单进程入口已落地（`entrypoint.sh:106`），但原生 CDP 门控默认关闭且启用后绕过代理/指纹/license 构造（`runner.py:757`、`stealth_launch.py:232`）。
- AC-0007：TICK-VOID，trust_prior。未打勾；`--disable-dev-shm-usage` 已移除（`runner.py:712`），但共享内存实际使用率与 IPC 归属需真实栈验证，仓库无 s030/d056 证据。
- AC-0008：TICK-VOID，re_verified。后台 FPS cap 已生效（`resource_policy.py:536`），但自动化接入不进入可见性输入（`core.py:3691,3716`），恢复条件未覆盖 AC 全文。
- AC-0009：TICK-VOID，trust_prior。未打勾；`mem_limit`/`pids_limit` 默认 None 即无限（`docker_adapter.py:360,648`），无容器检视证据。
- AC-0010：TICK-VOID，re_verified。mmap 单例与 `MALLOC_ARENA_MAX` 已落地（`egress.py:111`、`compose.yaml:45`），但三次采样中位数与阈值验收无任何交付物（`progress.md:46`）。
- AC-0011：TICK-VOID，trust_prior。未打勾；无空闲窗口/休眠窗口同口径实测样本与采样次数记录。
- AC-0012：TICK-VOID，re_verified。触及的 73 个单元用例本地通过，但无 E2E 证据目录或 manifest；新增 merged-runtime 用例仅断言源码字符串（`test_t113_merged_runtime.py:53-57`），不构成行为保真复验。

coverage = 8 / 12

建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 2 (2026-11-28T15:29:56+08:00)

reviewed_scope: 9fb258ee93bce71f

说明：本 prompt 注入的 `reviewed_scope: a6760d591ef2be5b` 已过期。派审（15:18:40）后 `src/backend/cbrowser/supervisor/core.py`、`tests/unit/test_supervisor_preview_policy.py`、`tests/unit/test_t113_consumer_interest.py` 于 15:19 再次写入；按当前完整 worktree 重算得 `9fb258ee93bce71f`。本轮按实际审查内容记录该值。

### 前轮 finding 复核

- t0113_code_f0001（critical）：**修不彻底，仍阻断**。共享 spec 已抽出（`stealth_launch.py:923` 的 `build_stealth_launch_spec`，原生/Playwright 两条路径复用同一代理/指纹/geoip/license 构造），但 `CBROWSER_NATIVE_LAUNCH` 仍只在 `runner.py:181` 读取且默认 `""`（False），全仓无部署配置设置它 → 默认交付仍走 Playwright，常驻 Node driver 未拔除。
- t0113_code_f0002（important）：**部分修复**。休眠默认已启用（`core.py:315` 默认 `"1"`）且 `maybe_idle_sleep` 已接入监控循环（`core.py:3759`），`_idle_since` 计时已实现；但 `set_automation_interest`（`core.py:2459`）零调用点，`handshaking`/`preview` 信号无生产者，`should_wake`（`consumer_interest.py:77`）无调用点 → 唤醒契约与「握手/接续中的需求计入消费者」仍未实现。
- t0113_code_f0003（important）：**部分修复**。`CBROWSER_STREAM_ON_DEMAND` 默认改为 `"1"`（`core.py:307`）且 `ensure_stream_for_consumer` 已接入（`core.py:3742`）；但全仓无空闲销毁 stream 的路径（仅 `_replace_stream_only` 重建，无 remove/stop stream），「零画面容器」前提不成立，首连拉起真实栈 E2E 仍缺席。
- t0113_code_f0004（important）：**修不彻底，转化为本轮 f013**。`load_preview_watermarks`（`core.py:2421`）调用 `self._observe_profiles()`，该方法只存在于 `RecoveryCoordinator`，`SupervisorCore` 未继承也未定义 → 运行时 AttributeError 被宽 except 吞掉，水位恢复在生产环境从不生效；单测靠 monkeypatch 补出该方法形成假绿。
- t0113_code_f0005（important）：**部分修复，转化为本轮 f012**。100/200 字节截断帧现已被拒绝（实测 100/200/400/700/1000 字节全为 False）；但新增的中性灰像素判定误杀合法纯灰纯色帧，违反 AC-0003「合法纯色帧可用」。
- t0113_code_f0006（important）：**已消除**。`agent.py:69` 的 `_deep_check_loop` 以 60s 低频在后台运行 `check_display`/`check_audio`/`check_browser`，由 `run_uds_agent` 启动并在退出时取消（`agent.py:704,839`）；1 Hz `/health` 只用 fork-free `liveness_*`。仅余轻微可观测缺口：深度结果只在终态 health details 暴露（`agent.py:336`），正常态不可见，不阻断。
- t0113_code_f0007（critical）：**已消除**。`docs/spikes/s030_stream_on_demand_reattach/report.md`、`code/measure_first_frame.py`、`code/measure_reconnect.py` 与 `docs/findings/d056_stream_on_demand_reattach_feasible.md` 已带入 worktree，含 CID/IPC/挂载/实例身份与首帧 2.93s 证据口径。
- t0113_code_f0008（important）：**已消除**。`merged_runtime.py:73` 的 `agent_supervisor` 在 Agent task 退出后 `task.exception()` 上报并于 0.2s 后进程内重启；Agent 故障不再进入外层 finally 连带 `runner.stop()`。
- t0113_code_f0009（important）：**已消除代码层缺口**。`compose.yaml:28-30` 给出 `CBROWSER_SANDBOX_MEM_LIMIT=2g`、`MEMSWAP=2g`、`PIDS=512` 默认并透传到三类容器创建（`docker_adapter.py:648,2369,2623`）。容器检视实证仍属 `[deploy]` 未打勾项。
- t0113_code_f0010（important）：**部分修复**。`scripts/measure_steady_state.py` 提供固定窗口、`--samples 3`、`statistics.median`；但仅采 `docker exec` 读 PID1 `VmRSS`，无 CPU 指标、无阈值判定，`progress.md` 仍无三次采样实测值，`test_t113_steady_state_measurement.py` 只断言脚本文本与 `--help`。
- t0113_code_f0011（important）：**未消除**。`set_automation_interest`（`core.py:2459`）在 src/tests 中仅定义无调用；`core.py:3752` 的 `consumer_present` 只能反映 viewer/unknown，自动化接入不进入节流决策，恢复条件仍不成立。

### Findings

### t0113_code_f0012 - 中性灰判定误杀合法纯灰帧，AC「合法纯色帧可用」不成立

- 严重度：important
- 锚点：AC-0003「坏帧不落盘、合法纯色帧可用」；合法纯灰画面被当作坏帧丢弃。
- 位置：`src/backend/cbrowser/runtime_agent/preview_capture.py:648`
- 问题：`valid_frame` 新增 `if total and neutral > total // 100: return False`，把 ±2 范围内的 RGB(128,128,128) 像素视为截断填充；但合法纯灰 JPEG 的像素本身就是该值。实测 `Image.new("RGB",(480,200),(128,128,128))` 以 `JPEG_QUALITY` 编码后的合法帧被判 False，而红/黑/白纯色帧判 True。即新增校验在补上小截断漏放的同时引入了对合法纯色帧的假阴性，预览在灰底页面会持续不落盘。
- 建议：不要把颜色值当结构性证据；改为检测「截断填充」的空间特征（如仅出现在图像底部连续区域且与上一行突变），或保留原体积比并在编码侧写入可校验的长度/校验字段；补一条合法纯灰帧回归断言。

### t0113_code_f0013 - 持久化水位恢复调用不存在的方法，生产环境恒失效且单测假绿

- 严重度：critical
- 锚点：AC-0002「监控重启后按持久化水位恢复且不重复上报」；恢复路径从不执行。
- 位置：`src/backend/cbrowser/supervisor/core.py:2425`
- 问题：`load_preview_watermarks` 调用 `await self._observe_profiles()`，但 `SupervisorCore`（`core.py:248`）无基类、`hasattr(SupervisorCore,"_observe_profiles") == False`；该方法只在 `RecoveryCoordinator:111` 定义且未被继承。运行到此必然抛 `AttributeError`，被 `core.py:2429` 的宽 except 吞成一条 warning，`_preview_captured_at` 保持空字典，重启后仍重复 POST。`test_supervisor_preview_policy.py:632` 用 `core._observe_profiles = fake_profiles` 把缺失方法补出来才通过，属 mock 掉被测依赖的假绿，不能作为 AC-0002 的证据。
- 建议：改为调用 `self._state_entries()`（与 `core.py:1227` 同口径）或直接复用 API 的 profile 列表；删除 monkeypatch 注入方法的测试，改为不注入任何方法也能验证恢复真实发生的用例。

### 结论

- 前轮 finding 复核：11 条中 f006/f007/f008/f009 已消除；f001/f011 仍存在；f002/f003/f005/f010 修不彻底；f004 未修且引入 f013。逐条见上节。
- 本轮新发现：2 条（critical 1、important 1）。
- 未进表的提示：`scripts/measure_steady_state.py`（82 行）、`src/backend/cbrowser/runtime_agent/merged_runtime.py`（110 行）、`native_cdp.py`（139 行）、`consumer_interest.py`（79 行）均未达 400 行阈值；未发现圈复杂度 ≥15 的函数。触及的 99 个单元用例本地全绿，但 E2E 证据仍未出现。
- 总体判断：两处 critical（原生启动门控默认关闭、水位恢复恒失效）加多处 important 未解决，且 4 条 `[deploy]` AC 仍未打勾，FAIL。
- 系统性 follow-up：维持 Round 1 建议的 `t113_real_stack_evidence_and_consumer_wiring`；另建议「t113 合法纯色帧与截断结构校验回归」，slug `t113_frame_integrity_regression`，阻断性 important。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`agent.py:69` 的 `_deep_check_loop` 60s 低频运行深度自检，`/health` 仅用 fork-free `liveness_*`（`agent.py:361-364`）。
- AC-0002：TICK-VOID，re_verified。`core.py:2425` 调用未定义的 `_observe_profiles`，`hasattr(SupervisorCore,...)` 为 False，恢复被宽 except 吞掉且单测靠 monkeypatch 假绿（本轮 f013）。
- AC-0003：TICK-VOID，re_verified。小截断帧已拒绝，但合法纯灰纯色帧被中性灰判定误杀（本轮 f012）。
- AC-0004：TICK-VOID，trust_prior。未打勾；门控已默认启用且接入，但无空闲销毁 stream 路径，「零画面容器」前提不成立，s030 仍未覆盖首次拉起 E2E。
- AC-0005：TICK-VOID，re_verified。休眠已默认启用并接入监控循环，但 `should_wake` 零调用、`set_automation_interest` 零调用，握手/接续信号无生产者，唤醒契约未实现。
- AC-0006：TICK-VOID，re_verified。共享 launch spec 已消除行为分叉、单进程与 Agent 重启已落地，但 `CBROWSER_NATIVE_LAUNCH` 默认关闭且无部署配置，常驻 Node driver 仍在默认交付中。
- AC-0007：TICK-VOID，trust_prior。未打勾；启动参数已去掉 `--disable-dev-shm-usage`，共享内存实际使用率与 IPC 归属无真实栈验证产物。
- AC-0008：TICK-VOID，re_verified。后台 FPS cap 与 viewer 恢复已落地，但自动化消费者 setter 无调用点，自动化接入不触发解冻。
- AC-0009：TICK-VOID，trust_prior。未打勾；compose 已给出 2g/2g/512 默认值，但无容器检视实证，且需真实栈确认。
- AC-0010：TICK-VOID，re_verified。mmap 单例与 `MALLOC_ARENA_MAX` 已落地、采样脚本存在，但无 CPU 指标、无阈值判定、无三次采样实测值入实施笔记。
- AC-0011：TICK-VOID，trust_prior。未打勾；无空闲窗口与休眠窗口的同口径实测样本和采样次数记录。
- AC-0012：TICK-VOID，re_verified。99 个触及单元用例通过，但无 E2E 证据目录/manifest，新增测量用例仅断言脚本文本与 `--help`。

coverage = 8 / 12

建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 3 (2026-11-28T17:29:03+08:00)

reviewed_scope: 209988c8af8c2196

### 前轮 finding 复核

- `t0113_code_f0001`（critical）：**仍存在并发现新致命缺陷**，续编为 `t0113_code_f0014`。`runner.py:180-182` 的 `CBROWSER_NATIVE_LAUNCH` 仍默认空串（False），全仓无部署配置开启它；同时开启分支因 `runner.py:787-793` 在解析 `DevToolsActivePort`（`:835-848`）之前即调用 `_discover_browser_ws_url()` 轮询 `127.0.0.1:0/json/version` 而必然失败，且丢弃 `build_launch_env` 的 license env/denial、dict 代理账密、`NativeCdpPage.evaluate`（无 `arg` 且不调用箭头函数）与 `NativeCdpContext.close` 进程回收语义；此外 `compose.yaml:143` 仍把策略组件镜像设为 `${CBROWSER_SUPERVISOR_IMAGE}`。
- `t0113_code_f0002`（important）：**修不彻底**，续编为 `t0113_code_f0018`。`set_automation_interest`（`core.py:2459`）、`ConsumerInterest.handshaking`/`preview`（`consumer_interest.py:24-26`）与 `should_wake`（`consumer_interest.py:77`）全仓仍零生产调用点；`maybe_idle_sleep`（`core.py:2513-2520`）发送的 `X-Cbrowser-Intent-Source: idle_sleep` 被 API/持久化层（`internal_supervisor.py:114-118`、`api/v1/router.py:1017`、`repository.py:1375`）完全忽略，且未传递 `manually_stopped` 参数。
- `t0113_code_f0003`（important）：**仍存在**，续编为 `t0113_code_f0019`。`_launch_runtime_containers`（`core.py:3364-3399`）仍无条件拉起 stream 并阻塞等待注册，`_reconcile_profile`（`core.py:1568-1601`）在 `s_c is None` 时仍无条件重建 stream，全仓无空闲销毁 stream 路径；`core.py:3744-3746` 仅在 `visible is True` 时触发 `ensure_stream_for_consumer` 形成 Catch-22 死锁，`gateway/server.py:810` 对无连接 agent 直接返回 503 拒绝。
- `t0113_code_f0004`（important）：**修不彻底，并入 `f013` 后续编为 `t0113_code_f0016`**。重启水位恢复调用了已删除的 404 路由；`_deliver_preview_ack`（`core.py:2526-2558`）仍为 1 Hz 无退避上限，且 `_forget_preview_state`（`core.py:2405-2409`）漏清 `_pending_preview_ack`。
- `t0113_code_f0005`（important）：**修不彻底，并入 `f012` 后续编为 `t0113_code_f0017`**。空间中性灰启发式误杀合法灰底栏截图且漏放截断纯灰帧与小截断复杂帧。
- `t0113_code_f0006`（important）：**已消除**（Round 2 复核成立）。`_deep_check_loop`（`agent.py:62-97`）每 60 s 在后台执行深度检查，`/health` 仅使用 fork-free `liveness_*`（`agent.py:361-365`）。遗留轻微耦合：`_deep_check_loop` 读 `CBROWSER_RUN_DIR` 而非 `run_uds_agent` 入参 `r_dir`，且运行态 `/health` 未暴露 `deep_subsystem_checks`，不阻断。
- `t0113_code_f0007`（critical）：**已消除**（Round 2 复核成立）。`docs/spikes/s030_stream_on_demand_reattach/report.md`、`code/measure_first_frame.py`、`code/measure_reconnect.py` 及 `docs/findings/d056_stream_on_demand_reattach_feasible.md` 均存在且口径自洽；s030 仅测重连未测首次拉起，首次拉起留归 AC-0004/012 待验证。
- `t0113_code_f0008`（important）：**未消除（Round 2 误判）**，续编为 `t0113_code_f0015`。`merged_runtime.py:85` 调用未定义的 `logger.warning(...)` 触发 `NameError`，使 `supervisor_task` 崩溃并触发 `FIRST_COMPLETED` 执行 `runner.stop()`，已直接复现验证。
- `t0113_code_f0009`（important）：**部分消除**，代码侧残余缺口续编为 `t0113_code_f0024`（minor）。`compose.yaml:137-139` 已注入 `2g`/`2g`/`512` 默认值并透传三类容器（`docker_adapter.py:648-650,2369-2371,2623-2625`），但未按三类角色分别配置且无 compose env 时 `DockerAdapter` 仍默认 `None`；真实栈容器检视仍属 `[deploy]` AC-0009 待验证。
- `t0113_code_f0010`（important）：**修不彻底**，续编为 `t0113_code_f0022`。`scripts/measure_steady_state.py` 仅采集 PID 1 瞬时 `VmRSS`、无阈值判定、无 CPU 指标，且 `progress.md` 至今无三次采样中位数实测数据，AC-0010 仍维持打勾。
- `t0113_code_f0011`（important）：**仍存在**，续编为 `t0113_code_f0021`。`set_automation_interest` 零生产调用点，且 `core.py:3765` 在 `visible is None` 时向 `ResourceMonitor` 传 `None` 导致整 Profile 跳过配额评估；缺渲染进程上限与冻结控制。
- `t0113_code_f0012`（important）：**修不彻底**，续编为 `t0113_code_f0017`（见下，已实测双向失效）。
- `t0113_code_f0013`（critical）：**修不彻底**，续编为 `t0113_code_f0016`（`progress.md:71` 自称已修但未真修：`core.py:2425` 改为 `self._state_entries()` 消除了 `AttributeError`，但紧接着 `:2433` 请求已自 t083 删除的 `/api/v1/internal/supervisor/profiles/{id}/runtime` 路由，生产环境恒返回 404，`test_supervisor_preview_policy.py:653` 注入 `fake_get` 返回伪造 200 掩盖了该事实）。

### Findings

### t0113_code_f0014 - 原生启动门控仍默认关闭、开启即在 port=0 必挂且丢失上下文语义；策略组件仍使用完整监控镜像

- 严重度：critical
- 锚点：AC-0006「浏览器容器内不再常驻节点驱动……CDP 与代理/指纹行为均保持；策略组件保留浏览器专属容器角色但不再使用完整监控镜像」。
- 位置：`src/backend/cbrowser/runtime_agent/runner.py:173,180-182,763-793,834-848,967-984`、`src/backend/cbrowser/runtime_agent/stealth_launch.py:114-132,213-217,328-363`、`src/backend/cbrowser/runtime_agent/native_cdp.py:59-88,127-129`、`compose.yaml:143`
- 问题：
    1. **默认仍启动 Playwright Node driver**：`runner.py:180-182` 的 `CBROWSER_NATIVE_LAUNCH` 仍默认 `""`（False），`compose.yaml`、`config/docker/` 与 `container_spec.py` 均未设置该变量。
    2. **开启原生启动必然超时崩溃**：`runner.py:787-793` 传入 `browser_ws_url_ready=self._discover_browser_ws_url` 给 `launch_stealth_native`，而 `launch_stealth_native`（`stealth_launch.py:360`）在返回前即 `await browser_ws_url_ready()`；此时 `runner.py:835-848` 尚未读取 `DevToolsActivePort`，`self._chrome_port` 仍为初始值 `0`（`runner.py:173`），`_discover_browser_ws_url`（`runner.py:969`）连续 5 秒轮询 `http://127.0.0.1:0/json/version` 返回 `None`，`connect_native_cdp(None)` 直接报错崩溃。
    3. **行为保真与关闭语义缺口**：`runner.py:791` 向 `launch_stealth_native` 传 `env=browser_env`，丢弃了 `spec["context_kwargs"].get("env")`（内含 `build_launch_env` 生成的 `CLOAKBROWSER_LICENSE_KEY` 与 `denial_path`），且未调用 `_install_license_guard_async`；`_proxy_kwargs_to_chrome_args`（`stealth_launch.py:114-132`）丢弃 dict 代理中的 `username`/`password`，同时 `native_args`（`stealth_launch.py:214-215`）将 `proxy_extra_args` 重复注入两次；`NativeCdpPage.evaluate(self, expression)`（`native_cdp.py:63-76`）不接受第二个 `arg` 参数且不调用箭头函数体，导致 `profile_defaults.py:359,378` 的初始化 JS 必然报错或返回 `None`；`NativeCdpContext.close()`（`native_cdp.py:127-128`）只关闭 WebSocket 不终止 `self._chrome_proc`。
    4. **策略组件未脱去完整监控镜像**：`compose.yaml:143` 仍配置 `CBROWSER_NETWORK_POLICY_IMAGE: ${CBROWSER_SUPERVISOR_IMAGE:?build supervisor image first}`，`scripts/build_images.sh:37` 与 `config/docker/` 均无独立极简静态策略镜像。
- 建议：移除 `CBROWSER_NATIVE_LAUNCH` 默认关闭开关并将原生启动作为唯一路径；在 `launch_stealth_native` 中直接从 `user_data_dir/DevToolsActivePort` 解析真实端口和 `webSocketDebuggerUrl`，合并 `spec["context_kwargs"].get("env")` 并补齐 `NativeCdpPage.evaluate(expr, arg)` 函数调用包装与 `NativeCdpContext.close()` 进程退出语义；在 `config/docker/` 与 `compose.yaml` 为策略组件拆分独立极简静态镜像。

### t0113_code_f0015 - `merged_runtime` 未定义 `logger`，Agent 退出触发 `NameError` 仍会连带杀死浏览器

- 严重度：important
- 锚点：AC-0006「持久化上下文启动/退出语义、既有 Profile 数据、异常退出上报……均保持」；`t0113_code_f0008` 复核未消除。
- 位置：`src/backend/cbrowser/runtime_agent/merged_runtime.py:13,54,85-88,94-104`
- 问题：`merged_runtime.py` 全文未定义 `logger`。实测使 `run_uds_agent` 抛出 `RuntimeError` 后，`agent_supervisor` 在 `:85` 执行 `logger.warning(...)` 触发 `NameError: name 'logger' is not defined`，`supervisor_task` 随即结束并唤醒 `:97` 的 `FIRST_COMPLETED`，进入 `finally` 调用 `await runner.stop()`（`:104`）关闭浏览器，且 `:103` 的 `asyncio.gather(..., return_exceptions=True)` 吞掉该异常使 `run_merged` 静默返回（实际输出 `RUNNER_STOPPED`）。
- 建议：在 `merged_runtime.py` 顶部补充 `logger = logging.getLogger("cbrowser.runtime_agent.merged_runtime")`（及 `from typing import Any`），并在 `agent_supervisor` 内记录异常后继续重启、仅在 `stop_task` 或 `runner.exit_task` 退出时结束 `run_merged`。

### t0113_code_f0016 - 预览水位恢复请求已删除的 404 路由，生产环境仍恒失效；ACK 缺退避且清理漏掉 `_pending_preview_ack`

- 严重度：critical
- 锚点：AC-0002「监控重启后按持久化水位恢复且不重复上报；上报确认失败后的重试」；`t0113_code_f0013`/`t0113_code_f0004` 延续。
- 位置：`src/backend/cbrowser/supervisor/core.py:2405-2409,2421-2444,2526-2558`、`src/backend/cbrowser/supervisor/runner.py:573-579`、`src/backend/cbrowser/api/internal_supervisor.py:101-135,200-213`
- 问题：
    1. `load_preview_watermarks`（`core.py:2425`）虽已改调 `self._state_entries()`，但 `:2432-2435` 仍请求 `GET /api/v1/internal/supervisor/profiles/{profile_id}/runtime`。经核查 `internal_supervisor.py:101-135` 与实测 `supervisor_router.routes`，该路由自 t083 起已删除，生产环境固定返回 HTTP 404，`_preview_captured_at` 永远为空（`test_supervisor_preview_policy.py:653` 以 `fake_get` 返回伪造 200 掩盖了该 404）。且 `SupervisorProfileState`（`shared/state_protocol.py:41-61`）不含 `preview_captured_at`，`runner.py:573-579` 的一次性后台任务若在 API 就绪前返回 `None` 也不会重试。
    2. `_deliver_preview_ack`（`core.py:2535-2557`）仍为 1 Hz 固定重发，无指数退避和上限；`_forget_preview_state`（`core.py:2405-2409`）未清理 `_pending_preview_ack`，若旧实例 ACK 失败后发生重建/重启，遗留的旧实例 `PreviewObservedRequest` 会在新实例 `:2535` 劫持新帧上报，触发服务端 `internal_supervisor.py:206-210` 删除新实例的有效预览文件并返回 `200 ok`，污染 `_preview_captured_at`。
- 建议：在内部状态协议（`SupervisorProfileState` 或专门的 supervisor 水位端点）持久化提供 `preview_captured_at` 并在缓存首次权威同步后（失败可重试）灌入 `_preview_captured_at`；在 `_deliver_preview_ack` 实现有上限指数退避，并在 `_forget_preview_state` 同步 `pop` `_pending_preview_ack`。

### t0113_code_f0017 - 空间中性灰校验仍存在双向失效：误杀灰底栏合法截图，且漏放截断纯灰帧与小截断复杂帧

- 严重度：important
- 锚点：AC-0003「坏帧不落盘、合法纯色帧可用，帧完整性在进程内校验且不依赖外部工具」；`t0113_code_f0012` 延续。
- 位置：`src/backend/cbrowser/runtime_agent/preview_capture.py:83-125`
- 问题：`valid_frame` 改用「顶部采样中性灰 < 20% 且底行/底边存在 `RGB(128±2,128±2,128±2)` 像素则判假」（`:88-124`），在当前代码实测（480×200，`JPEG_QUALITY=70`）出现双向错误：
    1. **合法帧假阴性**：白底带 CSS 灰底栏（`RGB(128,128,128)`，`y=180..200`）的合法 JPEG 返回 `False`，任何浅/深色网页底部出现 `#808080` 滚动条、状态栏或页脚时预览将被拒绝落盘；
    2. **坏帧假阳性**：截断的纯灰帧（`cut=50/100/200/400` 字节 + `\xff\xd9`）因顶部 `top_neutral >= top_samples * 0.2` 跳过两段灰检测而全部返回 `True`；复杂纹理 JPEG 的小截断（`cut=20`、`cut=50` + `\xff\xd9`）同样返回 `True`。
- 建议：停止用 RGB(128,128,128) 颜色像素推断截断；改为在进程内对 JPEG SOF0/SOS 熵编码比特流按 MCU 计数校验至 EOI 完整解码（或通过 `libjpeg` 解码告警回调拦截 corrupt/premature EOF warning），确保任意截断必拒、任意完整合法帧必过。

### t0113_code_f0018 - 休眠/唤醒信号与意图来源契约未闭环：`should_wake` 与非观看信号无生产者，API 忽略 `X-Cbrowser-Intent-Source`

- 严重度：important
- 锚点：AC-0005「满足无观看者、无自动化（含鉴权/握手/接续中的需求）且超过可配置阈值的 Profile 稳定休眠；手动启停优先于休眠；唤醒成功或返回约定结果」；`t0113_code_f0002` 延续。
- 位置：`src/backend/cbrowser/supervisor/core.py:2459-2462,2492-2524,3738-3760`、`src/backend/cbrowser/supervisor/consumer_interest.py:57-79`、`src/backend/cbrowser/api/internal_supervisor.py:114-118`、`src/backend/cbrowser/api/v1/router.py:1017-1042`、`src/backend/cbrowser/adapters/database/repository.py:1375-1430`
- 问题：
    1. `ConsumerInterest.handshaking`、`preview` 与 `set_automation_interest`（`core.py:2459`）全仓仍零生产调用点，`should_wake`（`consumer_interest.py:77`）零调用点；合法观看请求或自动化请求到达已休眠/停止实例时不会触发唤醒写入 `running`，处于握手期、自动化会话或按 Profile 预览订阅中的运行实例也会被误判无消费者而休眠。
    2. `maybe_idle_sleep`（`core.py:2513-2520`）虽附带 `X-Cbrowser-Intent-Source: idle_sleep` 头调用内部 `desired-state` 路由，但该路由直接复用 `runtime_api.set_desired_state`（`internal_supervisor.py:116`），`router.py:1017`、`profile_service.py:1474` 与 `repository.py:1375` 均未读取、校验或持久化来源标记，且 `core.py:2507` 从未传入 `manually_stopped`，导致「空闲休眠」与用户主动停止在数据模型与优先级仲裁上不可区分。
- 建议：把鉴权/握手态（Gateway）、自动化隧道（`control_server.py` / `automation_router.py`）和预览订阅统一接入 `ConsumerInterest`；在 API 的 `desired-state` 写路径显式接收并持久化 `intent_source` 与手动优先标记；在观看/自动化接入入口接入 `should_wake` 触发 `running` 新代次写入。

### t0113_code_f0019 - 按需媒体层存在 Catch-22 死锁，启动仍强建常驻 stream 且无空闲销毁路径

- 严重度：important
- 锚点：AC-0004「零画面容器时浏览器与自动化可用且被判定为正常就绪；未授权请求不拉起画面容器；首个合法请求在约定时间内取得媒体首帧；同时接入只建立一次」；`t0113_code_f0003` 延续。
- 位置：`src/backend/cbrowser/supervisor/core.py:211,1568-1601,2464-2490,3364-3399,3744-3746`、`src/backend/cbrowser/gateway/server.py:809-825`
- 问题：
    1. `_launch_runtime_containers`（`core.py:3364-3399`）仍无条件启动 stream 容器并阻塞等待其在 Gateway 注册，`_reconcile_profile`（`core.py:1568-1601`）在 `s_c is None` 时仍无条件重建 stream，且全仓无任何空闲销毁 stream 容器的逻辑——「纯浏览器就绪（零画面容器）」状态实际上不可达。
    2. `core.py:3744-3746` 仅在 `visible is True` 时调用 `ensure_stream_for_consumer`，但零画面容器时 Gateway 无已注册 agent，`has_foreground_viewers` 固定返回 503（`visible=None`），而 `gateway/server.py:810` 对无连接 agent 的合法观看请求直接返回 503 拒绝而非通知拉起并等待，`visible` 永远无法成为 `True`，形成死锁。
    3. `ensure_stream_for_consumer`（`core.py:2464-2490`）缺少单 Profile in-flight 去重锁，并发调用会多次触发 `_replace_stream_only`；`ActiveSession.stream_container_id` 未兼容 `None`，且 `sample_resources`（`:3764`）将 `(browser_container_id, stream_container_id)` 直接传给 `ResourceMonitor._collect` 会因查 `None` 容器报错。
- 建议：在 `stream_on_demand` 下支持无 stream 启动与就绪，对账循环仅在 `wants_media` 为真或权威媒体故障时才拉起/替换 stream，空闲超时则销毁 stream 并置 `stream_container_id=None`；将 Gateway 鉴权后的观看请求（含 `handshaking` 状态）与 per-profile 单飞锁接入 `ensure_stream_for_consumer`，让鉴权握手期间等待就绪而非立即 503 拒绝。

### t0113_code_f0020 - Stream 容器在加入 Browser IPC 后仍声明 `shm_size="64m"`，违反共享内存契约

- 严重度：important
- 锚点：AC-0007「画面容器加入浏览器 IPC 命名空间并共享其配额，不宣称独立小配额」。
- 位置：`src/backend/cbrowser/supervisor/docker_adapter.py:2621-2622`
- 问题：`start_stream_container` 新增了 `shm_size="64m"`（`:2622`），与同处 `:2621` 的 `ipc_mode=f"container:{browser_container_name}"` 并存。这直接违反 AC-0007 与共享内存契约（「画面容器加入浏览器 IPC 命名空间，共享其配额，不宣称独立小配额；仅为不共享 IPC 的保留角色显式设置小配额」），且 Docker Engine 禁止 `--ipc=container:...` 与 `--shm-size` 同时指定，真实栈拉起 Stream 容器会报错拒绝。
- 建议：删除 `docker_adapter.py:2622` 的 `shm_size="64m"`，使 Stream 彻底共享 Browser 的 `ipc_mode="shareable"` / `shm_size="512m"` 配额。

### t0113_code_f0021 - 自动化会话仍不解除后台节流，`visible is None` 时丢弃评估，且缺渲染进程/冻结控制

- 严重度：important
- 锚点：AC-0008「无观看者且无自动化时后台标签节流、内存节省或冻结/丢弃生效，渲染进程数与空闲帧率受控；观看请求或自动化接入到达时在约定时间内解冻并恢复前台行为，条件写成可观察断言」；`t0113_code_f0011` 延续。
- 位置：`src/backend/cbrowser/supervisor/core.py:2459-2462,3741-3765`、`src/backend/cbrowser/supervisor/resource_monitor.py:63-65`、`src/backend/cbrowser/runtime_agent/stealth_launch.py:55-61`、`src/backend/cbrowser/runtime_agent/runner.py:718-747`
- 问题：
    1. `set_automation_interest`（`core.py:2459`）全仓零生产调用点，自动化 CDP 隧道（`control_server.py:422` / `agent.py:590`）建立与关闭不会通知 `SupervisorCore`，导致仅有自动化消费者时仍停留在 `background_throttled`。
    2. `core.py:3765` 传递 `consumer_present if visible is not None else None` 给 `ProfileResourceTarget`：当无 stream 或 Gateway 返回 503（`visible is None`）时，`ResourceMonitor._collect`（`resource_monitor.py:63-65`）把该 Profile 直接加入 `failed` 并跳过 `evaluate_profile`，从而即便 `automation=True` 也无法恢复前台配额。
    3. 节流仅调整了 Selkies `max_fps_cap` 与 Playwright `ignore_default_args`（后者在原生启动路径完全无效），未对 Chromium 渲染进程数上限（如 `--renderer-process-limit`）及空闲标签冻结/丢弃做实现与可观察恢复时限断言。
- 建议：把 `control_server.py` / `agent.py` 的 CDP 会话状态接入 `set_automation_interest`，仅在「没有任何活跃非未知信号」且 `visible is None` 时才降级为未知；补齐 Chromium 进程上限与标签冻结/内存节省控制及恢复时延验证。

### t0113_code_f0022 - AC-0010 仍打勾，但峰值内存窗口/阈值/三次中位数实测与脚本口径均缺位

- 严重度：important
- 锚点：AC-0010「峰值内存以固定测量窗口与阈值验收，同机、同版本、同输入负载下取至少三次采样中位数」；`t0113_code_f0010` 延续。
- 位置：`scripts/measure_steady_state.py:21-62`、`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md:52`、`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md:28,83-90`
- 问题：`task.md:52` 对 AC-0010 维持 `[x]`，但 `scripts/measure_steady_state.py` 仅通过 `docker exec` 读取容器 PID 1（`tini` 或单个 python 进程）的瞬时 `VmRSS`（既未覆盖 Chrome 渲染子进程、Xvfb、PulseAudio 等同容器多进程内存，也不是峰值内存 `VmHWM` / cgroup `memory.peak`），无阈值参数与达标判定，且 `progress.md` 仍写「待执行时填写」，没有任何同机同版本同负载三次采样中位数的实测记录。
- 建议：修正 `scripts/measure_steady_state.py` 以采集容器级内存（cgroup `memory.current`/`memory.peak` 或全进程 RSS 求和）与 CPU 并校验阈值；执行并记录三次采样中位数实证后再保留 AC-0010 打勾，否则撤回打勾。

### t0113_code_f0023 - AC-0012 存在未经确认的契约文本漂移且缺黑盒 E2E 门禁实证

- 严重度：important
- 锚点：AC-0012「项目门禁与黑盒 E2E 全绿，新增断言覆盖上述行为保真与恢复条件」与 spec 契约区不可擅改规则。
- 位置：`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md:54`、`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md:28,84`
- 问题：相对规格基准 `5d111adbdd41`，`task.md:54` 擅自改写 AC-0012 契约句，在尾部追加 `[deploy] 黑盒 E2E 因缺 8 项镜像/缓存前置未执行，按 s030 真实栈 spike 与本地门禁记录待验证，不以本地测试冒充`（规范要求契约区变更须经用户确认）；同时 worktree 无 `CBROWSER_RUN_E2E=1` 门禁证据目录与 `manifest.json`，`AC-0012` 与 `AC-0004/007/009/011` 均为未勾选状态（`- [ ]`）。
- 建议：恢复 AC-0012 原契约文本，将待验证说明放回「可测试性声明」或 `progress.md` 实施笔记；按 `scripts/run_gates.sh` 执行完整门禁及真实栈黑盒 E2E 并留存证据后，再统一勾选 AC。

### t0113_code_f0024 - `DockerAdapter` 脱离 compose 时容器硬限仍默认无限，且三类角色共用同一配额旋钮

- 严重度：minor
- 锚点：AC-0009「按最终保留的容器角色设置可配置内存与进程数硬限」。
- 位置：`src/backend/cbrowser/supervisor/docker_adapter.py:358-369,648-650,2369-2371,2623-2625`、`compose.yaml:137-139`
- 问题：`DockerAdapter.__init__` 在未注入 `CBROWSER_SANDBOX_*` 环境变量时仍将 `sandbox_mem_limit` / `sandbox_memswap_limit` / `sandbox_pids_limit` 设为 `None`（无限），且 Browser、按需 Stream、极简 Policy Agent 三类职责体量完全不同的角色共用同一个 `CBROWSER_SANDBOX_*` 上限（`2g/2g/512`），无法为极简策略组件和按需画面容器独立设定更紧凑的资源配额。
- 建议：为 `DockerAdapter` 提供非 `None` 的安全默认硬限，并按 `browser` / `stream` / `policy_agent` 角色拆分为可独立覆盖的配置项。

### 结论

- 前轮 finding 复核：Round 1/2 全部 13 条（`f001`–`f013`）中，仅 `f006`、`f007` 确认已消除，`f009` 代码层部分消除（留 `f024` minor 及 `[deploy]` 实证待补）；`f001`、`f002`/`f011`、`f003`、`f004`/`f013`、`f005`/`f012`、`f008`（Round 2 误判已修，实测因未定义 `logger` 仍存在）、`f010` 共 10 条历史问题仍未消除或修不彻底，全部在 Round 3 续编并锚定。
- 本轮新发现：11 条（critical 2、important 8、minor 1；含前轮未消除/扩出的续编项 `f014`–`f019`、`f021`–`f022`，及本轮新发现的 `f020` Stream 违规 `shm_size="64m"`、`f023` AC-0012 契约漂移、`f024` 角色配额未拆分）。
- 未进表的提示：
    - 文件过大提示（净增行数且达阈值）：`src/backend/cbrowser/supervisor/core.py`（3853 行，≥800）、`src/backend/cbrowser/supervisor/docker_adapter.py`（3114 行，≥800）、`src/backend/cbrowser/adapters/database/repository.py`（3089 行，≥800）、`src/backend/cbrowser/runtime_agent/runner.py`（1270 行，≥800）、`src/backend/cbrowser/runtime_agent/agent.py`（885 行，≥800）、`src/backend/cbrowser/supervisor/runner.py`（768 行，≥400）、`src/backend/cbrowser/supervisor/resource_policy.py`（654 行，≥400）、`tests/unit/test_supervisor_preview_policy.py`（655 行，≥600）。
    - 圈复杂度提示：触及函数 `valid_frame`（`preview_capture.py:50`）CC=30、`DockerAdapter.__init__`（`docker_adapter.py:234`）CC=29、`start_stream_container`（`docker_adapter.py:2462`）CC=24（均 ≥15 且与已报缺陷路径相关）；`start_browser_container` CC=14、`_create_policy_agent` CC=13、`SupervisorCore.sample_resources` CC=12、`_observe_preview_capture` CC=12、`PreviewCaptureLoop.capture_once` CC=11（均 ≥10）。
    - 卫生/可观测轻微观察：`agent.py:77` `_deep_check_loop` 硬编码读取 `CBROWSER_RUN_DIR` 而非 `run_uds_agent` 入参 `r_dir`（`entrypoint.sh` 仅导出了 `RUN_DIR`，若自定义 `--run-dir` 将读不到 `runner_info.json`）；正常态 `/health`（`agent.py:394-409`）未输出 `deep_subsystem_checks`；`config/docker/browser_runtime/Dockerfile:42` 仍安装已不再使用的 `supervisor` apt 包。
- 总体判断：2 条 critical（原生启动门控未默认启用且启用必挂/策略镜像未剥离；预览水位恢复请求已删除的 404 路由）与 8 条 important 未解决（含 `merged_runtime` `NameError`、`valid_frame` 双向失效、休眠唤醒与自动化解冻未接通、按需媒体死锁、Stream 冲突 `shm_size="64m"`、AC-0010 缺实测、AC-0012 契约漂移），且 5 条 AC 未打勾，FAIL。
- 系统性 follow-up：维持 Round 1 建议 `t113_real_stack_evidence_and_consumer_wiring`；Round 2 建议 `t113_frame_integrity_regression`；本轮实查未发现主仓库存在等价已立项 follow-up，但上述缺陷属本 task 契约核心交付面，须在本 task 修复而非推迟。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`subsystems.py:21-84` 提供 fork-free `liveness_*`，`agent.py:62-97,361-365` 将 `/health` 切至 `liveness_*` 并由 `_deep_check_loop` 每 60s 后台深度自检，复跑 `test_runtime_agent.py` 11 项通过。
- AC-0002：TICK-VOID，re_verified。`core.py:2433` 请求已自 t083 删除的 `/api/v1/internal/supervisor/profiles/{id}/runtime` 路由恒得 404，`_deliver_preview_ack` 无退避且 `_forget_preview_state` 漏清 `_pending_preview_ack`（`f016`）。
- AC-0003：TICK-VOID，re_verified。实测 `valid_frame`（`preview_capture.py:83-125`）对合法白底+CSS灰底栏 JPEG 返回 `False`，而对截断纯灰帧及 `cut=20/50` 复杂截断帧返回 `True`（`f017`）。
- AC-0004：TICK-VOID，trust_prior。未打勾的 `[deploy]` 项；代码检查亦确认启动仍无条件拉起 stream（`core.py:3364`）、无空闲销毁路径且 `core.py:3744` 在 `visible is True` 处形成死锁（`f019`），缺真实栈首次拉起 E2E。
- AC-0005：TICK-VOID，re_verified。`handshaking`/`preview`/`automation` 信号零生产者、`should_wake` 零调用点，API 忽略 `X-Cbrowser-Intent-Source` 头致休眠与用户停机不可区分（`f018`）。
- AC-0006：TICK-VOID，re_verified。`CBROWSER_NATIVE_LAUNCH` 默认 False 且启用即因 `_chrome_port=0` 必挂、策略组件仍用 `CBROWSER_SUPERVISOR_IMAGE`（`f014`），且 `merged_runtime.py:85` 缺 `logger` 致 Agent 退出仍杀死浏览器（`f015`）。
- AC-0007：TICK-VOID，trust_prior。未打勾的 `[deploy]` 项；虽移除 `--disable-dev-shm-usage`，但 `docker_adapter.py:2622` 对加入 Browser IPC 的 Stream 仍设置冲突的 `shm_size="64m"`（`f020`），且缺真实栈 `/dev/shm` 使用率验证。
- AC-0008：TICK-VOID，re_verified。`set_automation_interest` 全仓零调用点，`core.py:3765` 在 `visible is None` 时向监控传入 `None` 丢弃评估，缺渲染进程上限与标签冻结控制（`f021`）。
- AC-0009：TICK-VOID，trust_prior。未打勾的 `[deploy]` 项；`compose.yaml:137-139` 仅设单一共享 `2g/2g/512`，未按角色配置且无 env 时仍默认 `None`（`f024`），缺真实栈容器检视实证。
- AC-0010：TICK-VOID，re_verified。`egress.py:114-153` mmap 单例与 `MALLOC_ARENA_MAX=2` 已落地，但 `measure_steady_state.py` 仅采 PID 1 `VmRSS`、无阈值且 `progress.md` 无三次采样中位数实测（`f022`）。
- AC-0011：TICK-VOID，trust_prior。未打勾的 `[deploy]` 项；`progress.md` 无六套保持运行空闲窗口与休眠后窗口同口径 CPU/内存/首帧实测记录。
- AC-0012：TICK-VOID，re_verified。未打勾且擅自改动 AC-0012 契约原文登记待验证（`f023`）；本地 12 个触及单测文件 104 用例通过，但无 `CBROWSER_RUN_E2E=1` 门禁证据与 `manifest.json`。

coverage = 8 / 12

建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 4 (2026-11-29T03:52:35+08:00)

reviewed_scope: b227096a86d3566a

### 前轮 finding 复核

- `t0113_code_f0014`（critical）：**已消除**。`CBROWSER_NATIVE_LAUNCH` 开关已移除，原生启动成为唯一路径；`src/backend/cbrowser/runtime_agent/runner.py:756-850` 先轮询 `chrome.pid` 与 `DevToolsActivePort` 解析真实 `self._chrome_port` 再调用 `_discover_browser_ws_url()`；`runner.py:812-837` 向 `build_stealth_launch_spec` 与 `launch_stealth_native` 透传环境，`src/backend/cbrowser/runtime_agent/native_cdp.py:58-69,420-465` 已支持 `_build_eval_expression(expr, arg)` 与 5s 优雅落盘及进程组清理；`config/docker/network_policy_runtime/{Dockerfile,requirements.txt}` 与 `compose.yaml:149` 已剥离独立 `network_policy` 极简镜像。残余 `proxy_auth` 重复事件派发与极简依赖清单维护脱节单列为 `t0113_code_f0028`（minor）与 `t0113_code_f0029`（minor）。
- `t0113_code_f0015`（important）：**已消除**。`src/backend/cbrowser/runtime_agent/merged_runtime.py:22` 已定义 `logger = logging.getLogger("cbrowser.runtime_agent.merged_runtime")`；`agent_supervisor`（`:76-92`）在 Agent 异常退出后记日志并重启而不触发 `stop_task` 终止浏览器，`run_merged`（`:99-115`）亦在浏览器退出后继续保留 UDS Agent；`tests/unit/test_t113_merged_runtime.py` 复跑通过。
- `t0113_code_f0016`（critical）：**已消除**。`load_preview_watermarks`（`src/backend/cbrowser/supervisor/core.py:2533-2549`）与 `_observe_preview_capture`（`core.py:2940-2945`）改走批状态协议 `self._state_entries()` / `self.state_cache`（含 `preview_captured_at`）恢复水位并在 cache 权威后补填；`_deliver_preview_ack`（`core.py:2892-2931`）加入上限指数退避；`_forget_preview_state`（`core.py:2503-2508`）同步清理 `_pending_preview_ack` 与 `_preview_ack_backoff`；`src/backend/cbrowser/adapters/database/repository.py:1280-1284` 守住单调水位；`tests/unit/test_supervisor_preview_policy.py` 与 `tests/integration/test_t113_lifecycle_integration.py` 复跑通过。
- `t0113_code_f0017`（important）：**已消除**。`src/backend/cbrowser/runtime_agent/preview_capture.py:193-360` 删除空间中性灰启发式，改为进程内 `_verify_jpeg_bitstream` 标记链与 Huffman/MCU 熵解码 + Pillow 验证。本轮直接执行 Python 复测：`480x200` 全灰 `RGB(128,128,128)` 帧与白底带 `RGB(128,128,128)` 底栏合法 JPEG 均返回 `True`，两者尾部截断（`[:-50] + b"\xff\xd9"`）均返回 `False`；`tests/unit/test_preview_display.py` 与 `tests/unit/test_runtime_agent_preview.py` 复跑通过。
- `t0113_code_f0018`（important）：**修不彻底，续编为 `t0113_code_f0025` 与 `t0113_code_f0026`**。`desired_state_source`（`manual`/`idle_sleep`/`wake`）已穿透 `repository.py:1376-1450`、`src/backend/cbrowser/api/internal_gateway.py:111-160`、`src/backend/cbrowser/api/v1/automation_router.py:141-193` 与 `core.py:2740-2790`，并接入 `handshaking`/`preview`/`automation` 信号与 `should_wake`。但仍存在两处状态安全缺陷：`automation_router.py:146-238` 在鉴权与控制权校验之前写 `wake` 并设置 `automation=True` 且无失败回滚（`t0113_code_f0025`）；`repository.py:1432-1450` 对 `source == "wake"` 缺少 `manual` 停机优先与 `expected_intent_generation` 围栏（`t0113_code_f0026`）。
- `t0113_code_f0019`（important）：**已消除主体（遗留轻微边界缺陷 `t0113_code_f0030`）**。`_launch_runtime_containers`（`core.py:3749-3752`）支持 0 stream 纯浏览器就绪；`ensure_stream_for_consumer`（`core.py:2664-2692`）使用 `_stream_lock` 单飞拉起，`gateway/server.py:822-846` 触发需求并等待 Agent 注册，`_maybe_teardown_idle_stream`（`core.py:2694-2738`）在宽限期满拆除空闲 Stream 并保持通道；`.scratch/gate_e2e/manifest.json` 记录 `e2e` 111 用例全通过。残余握手期异常/并发释放竞态单列 `t0113_code_f0030`（minor）。
- `t0113_code_f0020`（important）：**已消除**。`src/backend/cbrowser/supervisor/docker_adapter.py:2684-2710`（`start_stream_container`）已删除与 `ipc_mode=f"container:{browser_container_name}"` 冲突的 `shm_size="64m"` 参数。
- `t0113_code_f0021`（important）：**修不彻底，主要部分已落地但引入/遗留 `t0113_code_f0027`（及连带 `t0113_code_f0025`）**。`src/backend/cbrowser/supervisor/control_server.py:518-526,606-615` 已接入 `set_automation_interest` 并在隧道结束归零清除，`runner.py:742-749` 注入 `--renderer-process-limit`，`core.py:4175-4180` 对 `visible is None` 且存在 `automation`/`handshaking` 保持前台。但 `src/backend/cbrowser/runtime_agent/cdp_proxy.py:251,273-346` 仍调用 ADR 明确否决的 `Page.setWebLifecycleState("frozen")` 且 `_send_session_command` 吞掉 CDP 错误响应，导致状态同步假缓存（`t0113_code_f0027`）。
- `t0113_code_f0022`（important）：**已消除主体**。`scripts/measure_steady_state.py:113-178` 现读取 cgroup 内存/峰值/CPU 与完整 `/proc` 进程树 RSS，计算 `--samples 3` 固定窗口中位数并支持 `--max-rss-mib`/`--max-cpu-pct` Fail-Closed 判定（`tests/unit/test_t113_steady_state_measurement.py` 复跑通过）；`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md:30-37` 已写入隔离 Compose 3×20s 实测数值。脚本仅校验 `median_kib` 未校验 `median_peak_kib` 的细节记入未进表提示。
- `t0113_code_f0023`（important）：**已消除**。`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/task.md:43-54` AC-0012 契约原文已恢复；`.scratch/gate_e2e/manifest.json`（`run_id: 2875b35768de431fb48ee06f1ad36e1c`）记录全量 11 项门禁 `"all_passed": true`、`"cleanup_exit_code": 0`；本轮复跑 16 个相关单测与集成套件共 160 用例全部通过。
- `t0113_code_f0024`（minor）：**已消除**。`src/backend/cbrowser/supervisor/docker_adapter.py:367-442` 对 `browser`（`2g`/`2g`/`512`）、`stream`（`512m`/`512m`/`128`）、`policy`（`128m`/`128m`/`32`）设置非零默认硬限并拒绝 `0`/负值，`compose.yaml:137-145` 已按角色注入可覆盖环境变量。

### Findings

### t0113_code_f0025 - 自动化 WS 在鉴权与控制权校验前提前唤醒并永久泄漏 `automation=True`

- 严重度：important
- 锚点：AC-0005「满足无观看者、无自动化（含鉴权/握手/接续中的需求）且超过可配置阈值的 Profile 稳定休眠」与 AC-0008「无观看者且无自动化时后台标签节流……生效」；`t0113_code_f0018`/`t0113_code_f0021` 延续。
- 位置：`src/backend/cbrowser/api/v1/automation_router.py:141-238`、`src/backend/cbrowser/supervisor/control_server.py:518-526,606-615`、`src/backend/cbrowser/supervisor/core.py:2740-2759,4149-4165`
- 问题：`automation_cdp` 先执行 `set_desired_state(profile_id, "running", source="wake")`（`:150`）与 `coordinator.request_consumer_demand(profile_id, automation=True, active=True)`（`:160-162`），之后才执行 `auth_service.resolve_automation_token_id(token)`（`:199-206`）与 `control_service.claim(profile_id, token_id, None)`（`:212-238`）。
    1. 一旦外部客户端携带无效 Token（4401 关闭）、控制权已被人类接管/冲突（4403 关闭）、Profile 不存在（4404）或等待唤醒超时（4503），连接未进入 `control_server.py:518` 即被关闭。
    2. `control_server.py:606-615` 仅对成功连到 Supervisor 的 WS 隧道在退出时递减 `_cdp_tunnel_counts` 并调用 `set_automation_interest(profile_id, False)`，而 `sample_resources`（`core.py:4149-4165`）只刷新 `viewer`/`handshaking`，从不核对/回收 `automation`。因此任一次未授权、冲突或超时的自动化接入都会先唤醒已休眠实例，并将 `SupervisorCore` 内存中的 `automation=True` 永久卡死至 Supervisor 重启，彻底阻断后续空闲休眠（AC-0005）与后台节流（AC-0008）。
- 建议：将 `auth_service.resolve_automation_token_id` 与 `control_service.claim` 校验前移到任何 `wake` 写库和 `request_consumer_demand` 之前；将 `request_consumer_demand(..., automation=True, active=True)` 至隧道移交期包裹 `try...finally`（或由短 TTL 握手态/隧道计数兜底），在控制权获取失败、唤醒超时或建连前断开时保证发送 `active=False`（当无其他活跃隧道时）回滚。

### t0113_code_f0026 - `source="wake"` 写路径缺少 `manual` 停机优先保护与 `expected_intent_generation` 围栏

- 严重度：important
- 锚点：AC-0005「手动启停优先于休眠；唤醒成功或返回约定结果；迟到事件……时不误停」；`t0113_code_f0018` 延续。
- 位置：`src/backend/cbrowser/adapters/database/repository.py:1432-1450`、`src/backend/cbrowser/supervisor/core.py:2773-2786`、`src/backend/cbrowser/api/internal_gateway.py:148-154`
- 问题：`repository.py:1432-1442` 仅在 `source == "idle_sleep"` 时校检 `expected_intent_generation` 与 `desired_state == "stopped" and desired_state_source == "manual"` 不可被覆盖，而对 `source == "wake"` 直接放行覆盖 `desired_state`（`:1447-1450`）。同时 `SupervisorCore.handle_consumer_demand`（`core.py:2773-2783`）依据本地 `state_cache` 看到 `desired == "stopped" and source == "idle_sleep"` 即无条件发送 `PATCH .../desired-state`（`X-Cbrowser-Intent-Source: wake`），且未携带 `X-Cbrowser-Expected-Intent-Generation`。当用户在 `state_cache` 尚未同步或并发窗口内执行手动停止（`desired="stopped", source="manual"`）时，来自 Supervisor（或先通过读检查再并发写库）的 `source="wake"` 请求会越过用户意图把已手动停机的实例重新拉起，破坏「手动启停优先」。
- 建议：在 `repository.py:set_desired_state` 对 `source == "wake"` 强制执行与 `idle_sleep` 对称的原子保护：仅允许在当前持久化 `desired_state == "stopped" and desired_state_source == "idle_sleep"`（以及可选匹配 `expected_intent_generation`）时转为 `running`，绝不允许把 `manual` 停机覆盖为 `running`；并在 `core.py:2774-2783` 透传 `X-Cbrowser-Expected-Intent-Generation`。

### t0113_code_f0027 - `cdp_proxy` 仍调用 ADR 否决的 `Page.setWebLifecycleState` 且 `_send_session_command` 吞掉 CDP 错误导致状态假缓存

- 严重度：important
- 锚点：AC-0008「无观看者且无自动化时后台标签节流、内存节省或冻结/丢弃生效……观看请求或自动化接入到达时在约定时间内解冻并恢复前台行为」与代码质量（错误处理）。
- 位置：`src/backend/cbrowser/runtime_agent/cdp_proxy.py:122-123,251,273-300,320-346`、`src/backend/cbrowser/supervisor/core.py:2591-2615`、`src/backend/cbrowser/runtime_agent/agent.py:581-592`、`docs/blueprint/decisions/20261128_idle_instance_resource_lifecycle.md:17`
- 问题：
    1. **设计与代码直接自相矛盾**：`docs/blueprint/decisions/20261128_idle_instance_resource_lifecycle.md:17` 明确记载 Chromium 146 实测表明 `Page.setWebLifecycleState("frozen")` 会不可逆冻结 `visibilityState` 与 `requestAnimationFrame`，因此改用 `Browser.setWindowBounds` 切分可见性；但 `cdp_proxy.py:251,276` 仍在 `set_consumer_active` 中对每个页面发送 `Page.setWebLifecycleState({"state": "frozen"})`（且发送时机在 `:311` 最小化窗口之前）。
    2. **错误吞没与永久假缓存**：`send_command`（`cdp_proxy.py:122-123`）检查 `if "error" in resp or "result" not in resp: raise RuntimeError(...)`，而会话命令 `_send_session_command`（`:320-346`）直接 `return await asyncio.wait_for(fut, timeout=timeout)`，完全不检查返回的 `"error"` 字段。当 Chromium 拒绝 `Page.setWebLifecycleState` 或 `Emulation.*`（如会话陈旧或页面非 hidden 态）返回 JSON-RPC `{"error": ...}` 时，`:281` 的重附着恢复分支永不触发，`set_consumer_active` 仍返回 `"status": "ok"`、`targets: updated`；即便发生传输异常被 `:299` 静默 `continue` 且 `updated == 0`，`agent.py:587` 仍返回 HTTP 200，随即 `core.py:2608-2609` 写入 `self._browser_consumer_active[key] = active` 缓存并在后续轮询中彻底跳过重试。
- 建议：按照 ADR 实测结论移除 `Page.setWebLifecycleState`（或先最小化后仅使用已验证可逆恢复的原语），在 `_send_session_command` 中与 `send_command` 一致检查 `"error" in resp or "result" not in resp` 并抛错以激活会话重附着与失败反馈；当 `page_target_ids` 非空而 `updated == 0` 时返回非 ok/失败状态，避免 Supervisor 误缓存未生效的节流/解冻状态。

### t0113_code_f0028 - `NativeCdpContext` 启用 `proxy_auth` 时将页面 CDP 事件派发两次

- 严重度：minor
- 锚点：AC-0006「CDP 与代理/指纹行为均保持」。
- 位置：`src/backend/cbrowser/runtime_agent/native_cdp.py:301-314,360-376`
- 问题：在启用代理认证（`self._proxy_auth is not None`）时，`_recv_loop`（`:364-368`）先同步调用 `page._on_cdp_event(method, params)`，随后对于除 `Target.targetDestroyed` 之外的事件（`:373-376`）又调度 `_handle_event(payload)`，而 `_handle_event`（`:305-309`）再次遍历 `self._pages` 调用 `page._on_cdp_event(method, params)`。本轮 Python 直接复测 `NativeCdpContext(..., proxy_auth=("alice", "secret"))` 注入单条 `Runtime.consoleAPICalled` 后，`page.on("console", ...)` 收到 `['hello', 'hello']`（无 `proxy_auth` 时为 `['hello']`）。当前 `BrowserRunner` 内部未注册 `page.on` 监听故不阻断默认容器路径，但破坏兼容层调用方的单次事件语义。
- 建议：移除 `_handle_event`（`:305-309`）中的重复 `page._on_cdp_event` 分发（由 `_recv_loop` 统一执行），让 `_handle_event` 仅处理 `Fetch.*` 代理认证与 `Target.attachedToTarget` 逻辑。

### t0113_code_f0029 - `network_policy_runtime/requirements.txt` 脱离 `uv.lock` 导出与门禁锁校验，`verify_image_packages_all` 漏检策略镜像

- 严重度：minor
- 锚点：`docs/blueprint/conventions.md:9`（「各镜像与门禁的 requirements 由 `scripts/generate_requirements.sh` 按依赖组 `uv export` 生成，禁止手写并行依赖清单（t034）」）。
- 位置：`config/docker/network_policy_runtime/requirements.txt:1-5`、`scripts/generate_requirements.sh:28-35`、`tests/unit/test_t034_dependency_lock.py:19-26`、`scripts/run_gates.sh:134-141`
- 问题：`config/docker/network_policy_runtime/requirements.txt` 为本 task 新建的手写依赖清单，未在 `pyproject.toml` 声明对应 group，也未纳入 `scripts/generate_requirements.sh`、`tests/unit/test_t034_dependency_lock.py` 的锁漂移检查与 `scripts/run_gates.sh:verify_image_packages_all` 的镜像包校验矩阵。虽已核对当前 5 项版本 pin（`annotated-types==0.8.0`、`pydantic==2.14.1`、`pydantic-core==2.50.1`、`typing-extensions==4.16.0`、`typing-inspection==0.4.5`）与 `uv.lock` 一致且不造成当前构建/运行失败，但后续 `uv lock` 升级时将无门禁告警并静默漂移。
- 建议：在 `pyproject.toml` 为极简策略组件增加依赖组并同步登记至 `scripts/generate_requirements.sh`、`tests/unit/test_t034_dependency_lock.py` 与 `scripts/run_gates.sh:verify_image_packages_all`。

### t0113_code_f0030 - `gateway/server.py` `handle_viewer_signal` 媒体需求释放未覆盖握手期异常且存在并发首播竞态

- 严重度：minor
- 锚点：AC-0004「首个合法请求在约定时间内取得媒体首帧；同时接入只建立一次」。
- 位置：`src/backend/cbrowser/gateway/server.py:822-924`
- 问题：
    1. `demand_notified = True`（`:825`）后，若轮询循环（`:835-845`）抛异常或 `await ws.prepare(request)`（`:872`）异常中断，未包裹 `try...finally` 通知 API `active=False`；且 `open_env` 发送失败路径（`:893-924`）仅清理 `viewers` 并提前 `return ws`，同样漏调 `api.request_viewer_media(profile_id, active=False)`，导致后续需要依赖 `SupervisorCore.sample_resources` 重写 `handshaking` 才收回状态。
    2. `:848-851` 与 `:861-864` 仅检查 `not any(v.profile_id == profile_id for v in viewers.values())`，若两路并发请求同时在 `:835` 轮询尚未插入 `viewers` 且其中一路超时退回 503，后者会误向 API 发射 `active=False` 抵消仍在等待中的前驱请求。
- 建议：在 `gateway/server.py` 增加 per-profile 握手期在途连接计数，并用 `try...finally` 统一覆盖从 `demand_notified = True` 到登记 `viewers`（含 `open_env` 失败）的异常与退出清理路径，仅当在途握手数与活跃 `viewers` 均归零时才发送 `active=False`。

### 结论

- 前轮 finding 复核：Round 3 全部 11 条（`t0113_code_f0014`–`t0113_code_f0024`）中，`f014`、`f015`、`f016`、`f017`、`f019`（主体）、`f020`、`f022`（主体）、`f023`、`f024` 确认已消除或解决主体；`f018` 与 `f021` 仍修不彻底或引入后续阻断缺陷，分别续编为 `t0113_code_f0025`–`t0113_code_f0027`。
- 本轮新发现：6 条（critical 0、important 3、minor 3：`f025`–`f027` 阻断通过，`f028`–`f030` 非阻断）。
- 未进表的提示：
    - 文件过大提示（净增行数且达阈值；生成物 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts` 与夹具正文 `tests/fixtures/` 已按规范排除）：
        - `src/`（≥800）：`src/backend/cbrowser/supervisor/core.py`（4279 行，+604）、`src/backend/cbrowser/supervisor/docker_adapter.py`（3186 行，+98）、`src/backend/cbrowser/adapters/database/repository.py`（3121 行，+37）、`src/backend/cbrowser/services/profile_service.py`（2376 行，+10）、`src/backend/cbrowser/api/runtime_coordinator.py`（1575 行，+97）、`src/backend/cbrowser/domain/models.py`（1295 行，+1）、`src/backend/cbrowser/api/v1/router.py`（1251 行，+26）、`src/backend/cbrowser/runtime_agent/runner.py`（1246 行，+38）、`src/backend/cbrowser/gateway/server.py`（1058 行，+48）、`src/backend/cbrowser/runtime_agent/agent.py`（921 行，+90）、`src/backend/cbrowser/api/app.py`（843 行，+1）。
        - `src/`（≥400）：`src/backend/cbrowser/supervisor/runner.py`（768 行，+11）、`src/backend/cbrowser/adapters/database/models.py`（663 行，+3）、`src/backend/cbrowser/supervisor/resource_policy.py`（654 行，+5）、`src/backend/cbrowser/supervisor/control_server.py`（621 行，+63）、`src/backend/cbrowser/runtime_agent/cdp_proxy.py`（620 行，+197）、`src/backend/cbrowser/runtime_agent/native_cdp.py`（488 行，+488）、`src/backend/cbrowser/runtime_agent/preview_capture.py`（460 行，+305）、`src/backend/cbrowser/runtime_agent/stealth_launch.py`（414 行，+198）。
        - `scripts/`（≥800）：`scripts/deploy.sh`（1413 行，+3）。
        - `tests/`（≥600）：`tests/unit/test_t027_release_controller.py`（1770 行，+2）、`tests/e2e/test_supervisor_recovery_e2e.py`（1218 行，+5）、`tests/e2e/test_frontend_media_e2e.py`（962 行，+3）、`tests/e2e/test_supervisor_container_graph_e2e.py`（929 行，+18）、`tests/e2e/test_supervisor_namespace_policy_e2e.py`（914 行，+26）、`tests/unit/test_supervisor_preview_policy.py`（766 行，+154）、`tests/unit/test_t081_font_catalog.py`（736 行，+33）、`tests/e2e/test_stream_selkies_tokens_e2e.py`（693 行，+10）、`tests/integration/test_t113_lifecycle_integration.py`（664 行，+664）、`tests/unit/test_egress_plan_and_runner_sdk.py`（638 行，+11）。
    - 圈复杂度提示（本轮 diff 触及或新增函数中 AST 近似 McCabe CC ≥ 15 重点项；与已报缺陷直接相关者已按缺陷本身进表，其余仅作拆分建议）：`create_gateway_app`（`gateway/server.py:193`，CC=140）、`create_agent_app`（`agent.py:140`，CC=115）、`_reconcile_profile`（`core.py:1487`，CC=94）、`_verify_jpeg_bitstream`（`preview_capture.py:193`，CC=67）、`create_app`（`api/app.py:220`，CC=58）、`create_control_app`（`control_server.py:107`，CC=57）、`automation_cdp`（`automation_router.py:105`，CC=55）、`handle_viewer_signal`（`gateway/server.py:768`，CC=48）、`_converge_session`（`core.py:811`，CC=41）、`get_health`（`agent.py:253`，CC=41）、`cdp_proxy`（`control_server.py:467`，CC=39）、`DockerAdapter.__init__`（`docker_adapter.py:234`，CC=38）、`BrowserRunner.start`（`runner.py:576`，CC=35）、`_profile_readiness`（`core.py:1275`，CC=26）、`_listen_events`（`cdp_proxy.py:348`，CC=26）、`serve_supervisor`（`supervisor/runner.py:377`，CC=25）、`handle_control`（`agent.py:450`，CC=25）、`measure`（`scripts/measure_steady_state.py:113`，CC=25）、`start_stream_container`（`docker_adapter.py:2535`，CC=24）、`handle_consumer_demand`（`core.py:2740`，CC=24）、`run_uds_agent`（`agent.py:735`，CC=24）、`_stop_session_unlocked`（`core.py:3912`，CC=23）、`_wait_for_chrome_exit`（`runner.py:1026`，CC=22）、`sample_resources`（`core.py:4109`，CC=21）、`NativeCdpContext.close`（`native_cdp.py:420`，CC=21）。
    - 卫生/可观测轻微观察：`agent.py:743` 在 `try...finally`（`:869`）外提前创建 `deep_task`，早期退出时未显式取消；`scripts/measure_steady_state.py:161-168` 记录 `median_peak_kib` 但 `--max-rss-mib` 仅校验 `median_kib`，且 `progress.md:30-33` 未列明 6 实例运行态预设通过阈值；`shared/egress.py:152` `_GEOIP_READERS` 换用新文件 key 时未关闭旧 Reader；`preview_capture.py` `_verify_jpeg_bitstream` 对渐进扫描 `0xC2` 跳过逐 MCU 熵解码（当前 `capture_display` 仅写 baseline JPEG）。
- 总体判断：Round 3 的绝大多数核心阻塞项（零 fork 探针、批状态恢复预览水位与指数退避、进程内完整 JPEG 校验、原生无 Node 单进程运行时、独立极简策略镜像、按需 Stream 启停销毁、共享内存移除冲突配额、全量门禁与 E2E 证据链）已真实落地；但仍存在 3 条阻断性状态机与错误处理缺陷（`t0113_code_f0025` 自动化未鉴权前提前唤醒并永久泄漏 `automation=True`、`t0113_code_f0026` `wake` 缺乏 `manual` 停机优先与代次围栏、`t0113_code_f0027` `cdp_proxy` 保留 ADR 否决的 `Page.setWebLifecycleState` 且吞掉会话级 CDP 错误导致永久假缓存），直接违反 AC-0005 与 AC-0008，故判 FAIL。
- 系统性 follow-up：无（已只读运行 `.repo_template/scripts/task.py list`，无等价已立项 follow-up；`f025`–`f027` 均为本 task 契约核心交付面，须在本 task 内修复）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`agent.py:65-102` 的 `_deep_check_loop` 60s 低频后台运行深度自检，`/health`（`agent.py:380-423`）仅用 fork-free 检查不创建子进程，本轮复跑 `tests/unit/test_runtime_agent.py`（包含在 16 个关联套件 160 passed 中）通过。
- AC-0002：TICK-VALID，re_verified。`core.py:2521-2549,2940-2945` 改由批状态协议与权威 cache 恢复 `preview_captured_at` 水位，`_deliver_preview_ack`（`core.py:2892-2931`）支持上限指数退避，`_forget_preview_state`（`:2503-2508`）同步清 `_pending_preview_ack`，`repository.py:1280-1284` 守住单调水位，本轮复跑 `test_supervisor_preview_policy.py` 与 `test_t113_lifecycle_integration.py` 通过。
- AC-0003：TICK-VALID，re_verified。`preview_capture.py:193-360` 以进程内 `_verify_jpeg_bitstream` + Pillow 校验帧完整性，本轮直接复测全灰帧与白底灰底栏合法帧均返回 `True`、对应截断坏帧均返回 `False`，且 `test_preview_display.py` 与 `test_runtime_agent_preview.py` 复跑通过。
- AC-0004：TICK-VALID，trust_prior。`core.py:2664-2738,3749-3752` 与 `gateway/server.py:822-846` 已实现零 stream 就绪、单飞按需拉起与空闲销毁（残余握手异常边界记为 `f030` minor）；真实栈按需拉起与 `2.277s` 首帧复连依赖 `.scratch/gate_e2e/manifest.json`（`e2e` 111 cases passed）及 `progress.md:34-37` 实施实测记录。
- AC-0005：TICK-VOID，re_verified。`automation_router.py:146-238` 在鉴权与控制权校验前提前 `wake` 并永久泄漏 `automation=True`（`t0113_code_f0025`），且 `repository.py:1432-1450` 与 `core.py:2773-2786` 对 `source="wake"` 缺少 `manual` 停机优先与 `expected_intent_generation` 围栏，迟到/stale `wake` 可覆盖手动停止（`t0113_code_f0026`）。
- AC-0006：TICK-VALID，re_verified。`runner.py:756-850` 与 `native_cdp.py` 固定无 Node 原生启动并先解析 `DevToolsActivePort`，`merged_runtime.py:22,76-115` 实现单进程 Agent 重启与浏览器终态留存，`config/docker/network_policy_runtime/` 与 `compose.yaml:149` 剥离独立极简策略镜像，`test_t113_merged_runtime.py`、`test_t113_native_cdp.py` 与 `test_egress_plan_and_runner_sdk.py` 复跑通过（残余 `f028`/`f029` minor 不阻断核心交付）。
- AC-0007：TICK-VALID，trust_prior。`docker_adapter.py:2684-2710` 已删除与 `ipc_mode=container:...` 冲突的 `shm_size="64m"` 并去除 `--disable-dev-shm-usage`；真实栈 `/dev/shm` `3%` 使用率与媒体首帧依赖 `.scratch/gate_e2e/manifest.json`（`e2e` passed）及 `progress.md:32` 实测记录。
- AC-0008：TICK-VOID，re_verified。`cdp_proxy.py:251,273-346` 仍发送 ADR 已实测判定不可逆冻结的 `Page.setWebLifecycleState("frozen")` 且 `_send_session_command` 吞掉 CDP 错误响应使 `core.py:2607-2609` 永久假缓存同步状态（`t0113_code_f0027`），叠加 `t0113_code_f0025` 的 `automation=True` 泄漏，无法保障可靠节流与恢复。
- AC-0009：TICK-VALID，trust_prior。`docker_adapter.py:367-442` 与 `compose.yaml:137-145` 已按 `browser`/`stream`/`policy` 三角色配置非零 `mem_limit`/`memswap_limit`/`pids_limit`；真实容器 inspect 验证依赖 `.scratch/gate_e2e/manifest.json`（`e2e` passed）及 `progress.md:32` 记录。
- AC-0010：TICK-VALID，re_verified。`egress.py:114-153` mmap 单例、`font_sets/manifest.py:119-124` 1 MiB 流式校验、`compose.yaml:45,99,147` `MALLOC_ARENA_MAX="2"` 与 `scripts/measure_steady_state.py:113-178` 固定窗口三次中位数统计/阈值逻辑已落地，`test_t096_geoip_explicit_injection.py`、`test_t081_font_catalog.py` 与 `test_t113_steady_state_measurement.py` 复跑通过，`progress.md:30-37` 已附 Compose 三次中位数实测（`median_peak_kib` 未设阈值校验记入未进表提示）。
- AC-0011：TICK-VALID，trust_prior。6 实例运行空闲窗口（`4672.34 MiB` / CPU `334.76%`）与休眠后窗口（`278.21 MiB` / CPU `1.27%`）及 3 次真实 Chrome 唤醒首帧中位数（`8.832s` / 按需首帧 `2.277s`）依赖 `progress.md:30-37` 与 `.scratch/gate_e2e/manifest.json` 实施实测证据，reviewer 未在本地重跑隔离 Compose 栈（已记入 6 运行态未明示预设阈值之提示）。
- AC-0012：TICK-VALID，re_verified。`task.md:43-54` 契约原文已恢复，`.scratch/gate_e2e/manifest.json`（`run_id: 2875b35768de431fb48ee06f1ad36e1c`）记录全量 11 项门禁含 `e2e` 111 用例全通过（`"all_passed": true`, `"cleanup_exit_code": 0`），且本轮本地复跑 16 个核心单元测试与集成测试文件 `160 passed`。

coverage = 8 / 12

建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 5 (2026-11-29T06:09:40+08:00)

reviewed_scope: 80628a0e564dcb6d

### 前轮 finding 复核

- `t0113_code_f0025`（important）：**已消除**。`src/backend/cbrowser/api/v1/automation_router.py:148-241` 已将 Bearer 鉴权、`authorize_automation`、`resolve_automation_token_id`、`service.get_runtime`（对 `desired_state == "stopped"` 且非 `idle_sleep` 直接 4404 `manually_stopped` 拒绝）及控制权抢占 `_claim_control_or_close`（`:222`）全部前移至 `set_desired_state(..., source="wake")` 与 `request_consumer_demand(..., automation=True, active=True)` 之前；并在 `try...finally`（`:241-416`）中对唤醒超时（`:283-288`）、二次控制刷新失败（`:289-301`）及未移交 Supervisor 之前的异常/断开路径确保释放 `request_consumer_demand(profile_id, automation=True, active=False)`（`:401-416`），同时在唤醒启动后刷新 `control_generation` 以对齐 `profile_restart` 代次递进。`src/backend/cbrowser/supervisor/core.py:2764-2776,4178-4184` 补齐 `_automation_demand_until` TTL 兜底回收（与 `_cdp_tunnel_counts` 协同），`src/backend/cbrowser/supervisor/control_server.py:520-531,540-573,626-635` 增加 5s UDS 等待并在隧道关闭归零时清除 `automation=False` 并即时调用 `sync_consumer_browser_state`。本轮复跑 `tests/integration/test_t113_lifecycle_integration.py`（含 `test_t113_f025_*`）与 `tests/integration/test_automation_cdp_flow.py` 全部通过。
- `t0113_code_f0026`（important）：**已消除**。`src/backend/cbrowser/adapters/database/repository.py:1443-1454` 对 `source == "wake"` 强制要求当前持久化 `desired_state == "stopped"` 且 `desired_state_source == "idle_sleep"` 才允许转为 `"running"`，绝不允许覆盖 `"manual"` 停机，并强制校检 `expected_intent_generation`；`src/backend/cbrowser/supervisor/core.py:2795-2803,2901-2906`、`src/backend/cbrowser/api/v1/automation_router.py:206,247` 与 `src/backend/cbrowser/api/internal_gateway.py:148-154` 全部透传 `expected_intent_generation`。公共 `/api/v1/profiles/{profile_id}/runtime/desired-state`（`src/backend/cbrowser/api/v1/router.py:1065-1073`）固定 `source="manual"`。本轮复跑 `tests/unit/test_t113_idle_sleep_behavior.py` 与 `tests/integration/test_t113_lifecycle_integration.py`（`test_t113_f026_*`）通过。
- `t0113_code_f0027`（important）：**已消除**。`src/backend/cbrowser/runtime_agent/cdp_proxy.py:240-316` 已彻底删除 ADR 否决的 `Page.setWebLifecycleState("frozen")`（全 `src/` grep 零命中），仅保留 `Emulation.setFocusEmulationEnabled`、`Emulation.setCPUThrottlingRate` 与可逆 `Browser.setWindowBounds`（`_sync_window_visibility`，`:169-238`）；`_send_session_command`（`:341-342`）已与 `send_command` 对齐检查 `"error" in resp or "result" not in resp` 并抛 `RuntimeError`，触发 stale 会话重附着并在无页成功更新时返回 `"status": "error"`（`:310`）；`src/backend/cbrowser/runtime_agent/agent.py:587-597` 与 `src/backend/cbrowser/supervisor/core.py:2608-2620` 拒绝缓存 `"status": "error"`。本轮复跑 `tests/unit/test_supervisor_resource_policy.py`（含 `test_t113_f027_*`）全部通过。
- `t0113_code_f0028`（minor）：**已消除**。`src/backend/cbrowser/runtime_agent/native_cdp.py:301-343` 已删除 `_handle_event` 内的重复 `page._on_cdp_event` 分发，统一由 `_recv_loop`（`:359-363`）单次派发。本轮直接运行 Python 探针验证 `NativeCdpContext(..., proxy_auth=("u", "p"))` 单条 `Runtime.consoleAPICalled` 仅触发 1 次监听回调，且 `tests/unit/test_t113_native_cdp.py` 复跑通过。
- `t0113_code_f0029`（minor）：**已消除**。`pyproject.toml:38` 已声明 `network_policy = ["pydantic==2.14.1"]` 并更新 `uv.lock`，`scripts/generate_requirements.sh:34`、`tests/unit/test_t034_dependency_lock.py:25`、`tests/unit/test_t028_run_gates_evidence.py:39` 与 `scripts/run_gates.sh:141`（`CBROWSER_NETWORK_POLICY_IMAGE`）均已纳入锁校验与 6 运行镜像校验矩阵。本轮实测 `bash scripts/generate_requirements.sh --check` 与 `test_t034_dependency_lock.py` 均通过，且 `.scratch/gate_e2e/logs/image_packages.log` 记录 `network_policy` 镜像 5 包校验 OK。
- `t0113_code_f0030`（minor）：**已消除**。`src/backend/cbrowser/gateway/server.py:224-237,835-948,990-992` 引入 per-profile `handshaking_counts` 与 `media_demand_active`，以 `try...finally` 覆盖 `request_viewer_media`、轮询、`ws.prepare` 与 `open_env` 全路径，仅当在途握手数与活跃 `viewers` 均归零时才发射 `active=False` 释放。本轮复跑 `tests/integration/test_t113_lifecycle_integration.py`（含 `test_t113_f030_*`）与 `tests/integration/test_gateway_control.py` 通过。

### Findings

### t0113_code_f0031 - `agent.py` 对 `consumer_state` 的 `"disconnected"` 返回仍映射为 `"ok"`

- 严重度：minor
- 锚点：AC-0008「无观看者且无自动化时后台标签节流……恢复前台行为」与错误处理一致性。
- 位置：`src/backend/cbrowser/runtime_agent/agent.py:587`、`src/backend/cbrowser/runtime_agent/cdp_proxy.py:242-243`、`src/backend/cbrowser/supervisor/core.py:2615-2620`
- 问题：`CdpProxyManager.set_consumer_active` 在 `not self.agent_ws or self.shutting_down` 时返回 `{"status": "disconnected", "targets": 0}`（`cdp_proxy.py:243`），而 `agent.py:587` 仅检查 `outcome.get("status") == "error"`，把 `"disconnected"` 映射为 `ControlResponse(status="ok")`；随即 `core.py:2615-2620` 仅以 `status == "error"` 判失败，会在未实际下发 CDP 节流/解冻时写入 `self._browser_consumer_active[key] = active` 缓存。因正常重连期间 `self.agent_ws` 保持非空并在 `Target.getTargets` 抛错返回 `"error"`，该分支仅在停机阶段或未建连测试桩时可触达，不构成阻塞缺陷。
- 建议：将 `agent.py:587` 改为 `status_val = "ok" if outcome.get("status") == "ok" else "error"`，确保非 `"ok"` 状态均不写入 Supervisor 缓存。

### 结论

- 前轮 finding 复核：Round 4 全部 6 条（`t0113_code_f0025`–`t0113_code_f0030`，含 3 条 blocking 与 3 条 minor）经逐条核对源码、diff、门禁产物与本地复跑验证，已全部消除。
- 本轮新发现：1 条（critical 0、important 0、minor 1；无阻断项）。
- 未进表的提示：
    - 文件过大提示（净增行数且达阈值；生成物 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts` 与夹具正文 `tests/fixtures/` 已按规范排除）：
        - `src/`（≥800）：`src/backend/cbrowser/supervisor/core.py`（4311 行，+636）、`src/backend/cbrowser/supervisor/docker_adapter.py`（3186 行，+98）、`src/backend/cbrowser/adapters/database/repository.py`（3133 行，+49）、`src/backend/cbrowser/services/profile_service.py`（2376 行，+10）、`src/backend/cbrowser/api/runtime_coordinator.py`（1575 行，+97）、`src/backend/cbrowser/domain/models.py`（1295 行，+1）、`src/backend/cbrowser/api/v1/router.py`（1251 行，+26）、`src/backend/cbrowser/runtime_agent/runner.py`（1246 行，+38）、`src/backend/cbrowser/gateway/server.py`（1078 行，+68）、`src/backend/cbrowser/runtime_agent/agent.py`（930 行，+99）、`src/backend/cbrowser/api/app.py`（843 行，+1）。
        - `src/`（≥400）：`src/backend/cbrowser/supervisor/runner.py`（768 行，+11）、`src/backend/cbrowser/adapters/database/models.py`（663 行，+3）、`src/backend/cbrowser/supervisor/resource_policy.py`（654 行，+5）、`src/backend/cbrowser/supervisor/control_server.py`（641 行，+83）、`src/backend/cbrowser/runtime_agent/cdp_proxy.py`（621 行，+198）、`src/backend/cbrowser/runtime_agent/native_cdp.py`（483 行，+483）、`src/backend/cbrowser/runtime_agent/preview_capture.py`（460 行，+305）、`src/backend/cbrowser/api/v1/automation_router.py`（431 行，+155）、`src/backend/cbrowser/runtime_agent/stealth_launch.py`（414 行，+198）。
        - `scripts/`（≥800）：`scripts/deploy.sh`（1413 行，+3）。
        - `tests/`（≥600）：`tests/unit/test_t027_release_controller.py`（1770 行，+2）、`tests/integration/test_t113_lifecycle_integration.py`（1257 行，+1257）、`tests/e2e/test_supervisor_recovery_e2e.py`（1218 行，+5）、`tests/e2e/test_frontend_media_e2e.py`（962 行，+3）、`tests/e2e/test_supervisor_container_graph_e2e.py`（929 行，+18）、`tests/e2e/test_supervisor_namespace_policy_e2e.py`（914 行，+26）、`tests/unit/test_supervisor_preview_policy.py`（766 行，+154）、`tests/unit/test_t081_font_catalog.py`（736 行，+33）、`tests/e2e/test_stream_selkies_tokens_e2e.py`（693 行，+10）、`tests/unit/test_supervisor_resource_policy.py`（659 行，+287）、`tests/unit/test_egress_plan_and_runner_sdk.py`（638 行，+11）。
    - 圈复杂度提示（本轮 diff 触及或新增函数中 AST 近似 McCabe CC ≥ 15 重点项，仅作拆分建议）：`create_gateway_app`（`gateway/server.py:193`，CC=150）、`create_agent_app`（`agent.py:140`，CC=122）、`_reconcile_profile`（`core.py:1488`，CC=99）、`_verify_jpeg_bitstream`（`preview_capture.py:193`，CC=69）、`automation_cdp`（`automation_router.py:148`，CC=68）、`create_control_app`（`control_server.py:109`，CC=67）、`create_app`（`api/app.py:220`，CC=59）、`handle_agent_register`（`gateway/server.py:469`，CC=53）、`handle_viewer_signal`（`gateway/server.py:782`，CC=51）、`cdp_proxy`（`control_server.py:469`，CC=48）、`get_health`（`agent.py:253`，CC=43）、`_converge_session`（`core.py:812`，CC=41）、`DockerAdapter.__init__`（`docker_adapter.py:234`，CC=38）、`record_stats`（`resource_policy.py:306`，CC=37）、`BrowserRunner.start`（`runner.py:576`，CC=35）、`measure`（`scripts/measure_steady_state.py:113`，CC=32）、`handle_consumer_demand`（`core.py:2751`，CC=28）、`_profile_readiness`（`core.py:1276`，CC=27）、`run_uds_agent`（`agent.py:740`，CC=26）、`sample_resources`（`core.py:4134`，CC=26）、`set_desired_state`（`repository.py:1376`，CC=24）、`set_consumer_active`（`cdp_proxy.py:240`，CC=22）、`NativeCdpContext.close`（`native_cdp.py:415`，CC=21）、`NativeCdpContext._recv_loop`（`native_cdp.py:345`，CC=17）。
    - 卫生/范围外轻微观察：`tests/integration/test_t113_lifecycle_integration.py:999` 与 `:1173` 重复定义了同名的 `test_t113_control_server_cdp_waits_for_late_agent_uds_socket`（后者覆盖前者，测试层由 test review 口径治理，不影响生产实现）；`src/backend/cbrowser/shared/egress.py:152` 换用新 mmdb 文件身份键时未显式关闭旧 Reader；`docs/tasks/t113_idle_instance_resource_lifecycle_root_refactor/progress.md:31` 明确披露 `t113bench` 实测早于 `--max-peak-mib` 标志补充，后续由 `tests/unit/test_t113_steady_state_measurement.py:104` 锁定 Fail-Closed 阈值判定。
- 总体判断：Round 4 遗留的全部 3 条阻断项与 3 条 minor 项已通过真实状态机围栏、事务原子校验、CDP 错误检查与单测/集成/E2E 门禁（`.scratch/gate_e2e/manifest.json` `run_id: 212d2fd91fc743fcb00d1d88476f4cf0` 于最新代码改动后全绿）彻底解决，当前仅余 1 条非阻断 minor，12 条 AC 全部为 `TICK-VALID`，判 PASS。
- 系统性 follow-up：无（当前 diff 闭环完备，无需新立 follow-up）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/backend/cbrowser/runtime_agent/subsystems.py:21-85` 与 `src/backend/cbrowser/runtime_agent/agent.py:65-103,367-423` 实现 `/health` 零 fork `liveness_*` 检查与 60s 后台 `_deep_check_loop`，本轮复跑 `tests/unit/test_runtime_agent.py`（198 passed 批次）通过。
- AC-0002：TICK-VALID，re_verified。`src/backend/cbrowser/supervisor/core.py:2504-2550,2917-2995` 与 `src/backend/cbrowser/adapters/database/repository.py:1275-1284` 实现批状态协议恢复 `preview_captured_at`、指数退避 ACK 与实例单调水位去重，本轮复跑 `tests/unit/test_supervisor_preview_policy.py` 与 `tests/integration/test_t113_lifecycle_integration.py` 通过。
- AC-0003：TICK-VALID，re_verified。`src/backend/cbrowser/runtime_agent/preview_capture.py:193-442`、`src/backend/cbrowser/api/v1/preview_router.py:93-146` 与 `config/docker/browser_runtime/Dockerfile:77-78` 实现按 Profile 预览兴趣、关闭优先及进程内 `_verify_jpeg_bitstream` + Pillow 校验（移除 `jpeginfo`），本轮直接以 Python 脚本实测合法纯灰/黑白/灰底栏帧均通过而 20/50/100/200 字节截断坏帧均拒，且复跑 `test_preview_display.py` 与 `test_runtime_agent_preview.py` 通过。
- AC-0004：TICK-VALID，trust_prior。代码层 `core.py:2667-2749,3771-3774` 与 `gateway/server.py:224-237,826-992` 实现纯浏览器就绪、未授权拦截、`_stream_lock` 单飞拉起与握手计数释放（`f030` 已修）；真实容器按需拉起、并发去重、重连复用与 `2.277s` 首帧依赖 `.scratch/gate_e2e/manifest.json`（`run_id: 212d2fd91fc743fcb00d1d88476f4cf0`，`junit/e2e.xml` 中 `test_t113_ac004_*` 71.75s 通过）及 `progress.md:34-37` 实测记录。
- AC-0005：TICK-VALID，re_verified。`consumer_interest.py`、`core.py:2751-2915,4174-4206`、`automation_router.py:148-416`、`internal_gateway.py:129-159` 与 `repository.py:1376-1476` 实现鉴权/手停/控制权前置校验、休眠/唤醒代次与 `desired_state_source` 原子围栏及超时回滚（`f025`/`f026` 已修），本轮复跑 `test_t113_consumer_interest.py`、`test_t113_idle_sleep_behavior.py` 与 `test_t113_lifecycle_integration.py` 通过。
- AC-0006：TICK-VALID，re_verified。`runner.py`、`stealth_launch.py`、`native_cdp.py:301-376`、`merged_runtime.py`、`config/docker/browser_runtime/entrypoint.sh`、`config/docker/network_policy_runtime/` 与 `scripts/run_gates.sh:141` 完成无 Node 原生单进程合并与极简策略镜像锁纳入（`f028`/`f029` 已修），本轮直接验证 `NATIVE_CDP_ONCE_OK`、`generate_requirements.sh --check` 与 77 项构建/镜像/锁单测及 `test_t113_merged_runtime.py`/`test_t113_native_cdp.py` 通过。
- AC-0007：TICK-VALID，trust_prior。`stealth_launch.py:52-58` 已移除 `--disable-dev-shm-usage`，`docker_adapter.py:2441,2695` 配置 Browser `shareable`/`512m` 与 Stream `ipc_mode=container:...` 且无冲突 `shm_size`；真实容器 `/dev/shm` 使用率 `3%` 与首帧依赖 `.scratch/gate_e2e/manifest.json`（`run_id: 212d2fd91fc743fcb00d1d88476f4cf0`）及 `progress.md:32` 实测记录。
- AC-0008：TICK-VALID，re_verified。`cdp_proxy.py:169-347`、`agent.py:581-597`、`core.py:2592-2626,4178-4212`、`control_server.py:520-531,626-635`、`runner.py:742-749` 与 `resource_policy.py:536-550` 实现不可逆冻结调用清理、CDP 错误上抛与拒绝误缓存、自动化/观看解冻及进程上限（`f027`/`f025` 已修），本轮复跑 `test_supervisor_resource_policy.py`、`test_t113_consumer_interest.py` 与 `test_t113_lifecycle_integration.py` 通过。
- AC-0009：TICK-VALID，trust_prior。`docker_adapter.py:364-442,717-723,2438-2444,2692-2697` 与 `compose.yaml:137-145` 已按 `browser`/`stream`/`policy` 三角色配置非零 `mem_limit`/`memswap_limit`/`pids_limit`；真实容器 `docker inspect` 硬限验收依赖 `.scratch/gate_e2e/manifest.json`（`test_t113_ac006_ac007_ac009_*` 通过）及 `progress.md:32` 记录。
- AC-0010：TICK-VALID，re_verified。`shared/egress.py:43,114-156` mmap 单例、`font_sets/manifest.py:119-125,253` 流式校验与拷贝、`compose.yaml:45,99,147` / `container_spec.py:331` `MALLOC_ARENA_MAX="2"` 及 `scripts/measure_steady_state.py:113-229`（含 `--max-peak-mib` Fail-Closed）已落地，本轮复跑 `test_t096_geoip_explicit_injection.py`、`test_t081_font_catalog.py` 与 `test_t113_steady_state_measurement.py` 通过，且 `progress.md:30-37` 记有同机三次中位数实测。
- AC-0011：TICK-VALID，trust_prior。依赖 `progress.md:30-37` 隔离生产 Compose `t113bench` 的 6 实例保持运行空闲窗口（`4672.34 MiB` / CPU `334.76%` / 0 stream / 0 fork / `/dev/shm` 3%）与休眠后窗口（`278.21 MiB` / CPU `1.27%` / 0 沙箱）及 3 次 Chrome 唤醒首帧中位数（`2.277s` / `8.832s`）对照约定阈值达标记录，reviewer 未在本地重跑隔离 6 实例 Compose 栈。
- AC-0012：TICK-VALID，re_verified。`task.md:43-54` 契约原文完整保留，`.scratch/gate_e2e/manifest.json`（`run_id: 212d2fd91fc743fcb00d1d88476f4cf0`，生成时间晚于最后一次代码/测试改动）记录全量 11 项门禁含 `e2e`（109 passed, 2 skipped；`junit/e2e.xml` 6 项 `test_t113_*` 全通过）`"all_passed": true`、`"cleanup_exit_code": 0`；本轮另直接复跑 198 项核心单测与集成测试、77 项构建/镜像/锁单测、`generate_requirements.sh --check`、全部协议/OpenAPI 漂移校验、`md_format.py --check` 与 `git diff --check` 全部通过。

coverage = 8 / 12

建议合并前人工抽查 trust_prior 项。

verdict: PASS
