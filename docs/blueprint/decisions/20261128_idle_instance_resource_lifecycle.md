# ADR 20261128：空闲实例资源生命周期与消费者感知根因重构

> **治理状态（2026-12-05 核定）**：`Partially Superseded`（消费者感知空闲自动休眠与 `MALLOC_ARENA_MAX=2` 持续有效；多容器按需 Stream 编排已由 [ADR 053](20261205_single_core_cbsf_http_architecture.md) `ZygoteSandboxCoordinator` 收敛）

- 日期：2026-11-28
- 状态：accepted
- 关联：t113、p173、p174

## 背景

2026-11-28 两份审计（p173 控制面/进程审计与 p174 全栈容器内存审计）指出：系统在 6 套空闲 Profile（0 观看者、0 自动化）稳态下存在监控高频外部探针、每 15 秒无差别预览抓拍与 `jpeginfo` 校验子进程、Stream 媒体容器长期常驻、Browser 容器带 `--disable-dev-shm-usage` 导致 `/dev/shm` 未使用且常驻 Playwright Node 驱动与独立 Agent 两套进程、Policy Agent 沿用全量 Supervisor 镜像、后台渲染零节流、缺少容器硬限与控制面内存边界（GeoIP 重复打开、glibc arena 无上限）。两者共享同一根因：「资源生命周期不随消费者状态收敛」。

## 决策

1. **统一消费者感知模型**：由 `SupervisorCore` 统一汇总观看请求/活跃 Viewer、自动化会话（含 CDP 代理连接与接续中的控制会话）与按 Profile 预览订阅，驱动探针层级、预览抓拍、按需媒体、后台渲染节流与空闲休眠；消费者状态未知时保护性禁止误休眠。
2. **休眠与唤醒复用代次模型**：沿用 t112 的持久化意图与代次，新增 `desired_state_source` 区分 `"manual"` / `"idle_sleep"` / `"wake"`；手动启停始终置 `"manual"` 并清除休眠资格，合法 Viewer 媒体请求或自动化接入按代次唤醒 `"idle_sleep"` 实例。
3. **按需媒体层与「纯浏览器就绪」**：Browser 与 Stream 生命周期解耦（默认 `CBROWSER_STREAM_ON_DEMAND=1`、`CBROWSER_STREAM_IDLE_GRACE_SEC=30`）；零 Viewer 时不保留 Stream 容器，`observed_state=running` 仅要求 Browser + Policy Agent 就绪。首个合法请求经 `request_viewer_media` + `_replace_stream_only`（`_stream_lock` 下按实例去重）拉起 Stream，重连复用既有 Browser X11/Pulse/IPC 通道（验证见 s030 / d056）。
4. **单进程 Browser 运行时与共享内存修复**：彻底移除 Browser 容器内 Playwright Node 驱动，改为原生 Python 启动 CloakBrowser + 持久化上下文 + 退出码 5s 优雅落盘（`stealth_launch.py`、`native_cdp.py`），并将运行器与 UDS Agent 合并为单进程 `cbrowser.runtime_agent.merged_runtime`（隔离 `Xvfb`/`openbox` 进程组防容器停止前抢杀浏览器）。移除 `--disable-dev-shm-usage`，由 Browser 提供 `shareable` IPC 并与按需 Stream 共享配额。
5. **实测锁定的 CDP 后台节流边界**：Chromium 146 实测表明，对目标页调用 `Target.detachFromTarget` 会立刻取消 `Emulation.setCPUThrottlingRate`，而 `Page.setWebLifecycleState("frozen")` 会不可逆冻结 `visibilityState` 与 `requestAnimationFrame`。因此 `cdp_proxy` 在空闲节流期保留受控 session 并在活跃恢复时显式解除并分离，页面可见性切分使用可恢复的 `Browser.setWindowBounds`（`minimized` ↔ `normal`/`maximized`）保持 `1920x1080` 几何与动画帧率恢复。
6. **极简 Policy 镜像与容器硬限**：保留 Browser 专属 Policy Agent（`cbrowser.supervisor.policy_agent` + `media_egress`）但拆分独立 `network_policy` 镜像（剥离 FastAPI/Uvicorn/Docker SDK/SQLite），按 browser / stream / policy-agent 三角色实施 `mem_limit`、`memswap_limit`、`pids_limit` 硬限。
7. **零 fork 探针与进程内预览流水线**：存活检查进程内完成、深度自检 60s 低频后台化；预览仅按 Profile 兴趣触发并在进程内完成 `_verify_jpeg_bitstream`（标记链 + 霍夫曼/MCU 完整熵解码）与 Pillow `Image.open` / `load()` 校验（取代 `jpeginfo` 外部命令，更新 `d040`），Supervisor 按持久化水位与 `runtime_instance_id` 去重并在 ACK 成功后才推进水位；控制面 `GeoIpLookup` 使用实例缓存单例并配置 `MALLOC_ARENA_MAX=2`。

## 理由

统一消费者状态机比分别调整定时器/超时更彻底且可验证，消除多套观察状态分叉的风险；去除常驻 Stream、Playwright Node 驱动与外部子进程直接削减进程与容器常驻开销，同时保持 t097/t112 已冻结的安全与单一收敛边界不变。

## 后果

- 破坏性移除 Browser 容器内 Node Playwright 驱动、外部 `jpeginfo` 二进制校验层及完整 Supervisor 镜像运行 Policy Agent 路径，不保留双轨兼容。
- 实测隔离生产配置 Compose（6 空闲 Profile 运行态 → `idle_sleep` 后 → 3 次 Chrome 真实唤醒首帧）与全量门禁 E2E 已通过并登记于 `progress.md` 与 `docs/blueprint/testing.md`。
