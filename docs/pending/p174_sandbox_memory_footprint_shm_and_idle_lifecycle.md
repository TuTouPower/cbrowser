---
pid: "p174"
slug: "sandbox_memory_footprint_shm_and_idle_lifecycle"
status: "closed"
resolution: "transferred"
reason: "已核实沙箱内存与 shm 矛盾仍在，按用户裁决与 p173 合一，转交 t113"
fix_ref: "t113"
---
# p174 沙箱内存瘦身、/dev/shm 零拷贝修复、按需 Stream 与空闲休眠机制

- 来源：生产 Docker 全栈内存与性能审计（2026-11-28），6 套并发运行 Profile（共 18 个沙箱容器 + 4 个控制面容器）合计占用 `~7.87 GiB` 内存（占当时 16 GiB VM 的近 90% 并触发 `1.17 GiB` Swap），单闲置实例 CPU 高达 `28%–38%`。
- 内容：
    围绕「单实例常驻基线过高、闲置实例无限期驻留、Chromium 共享内存参数冲突与后台渲染失控」五大根因，按架构铁律系统降低内存消耗并提升运行性能：
    1. **空闲 Profile 自动休眠策略与 `stream`（Selkies WebRTC）按需生命周期（预计释放 `4–6 GiB`）**：
        - 现状：3 套实例已连续运行 3 天、3 套运行 5–9 小时，期间 `0` 个活跃 WebRTC Viewer，但全部容器全天候常驻；6 个 `stream` 容器合计占用 `~985 MiB`（其中 `0087-stream` 在 Viewer 早已断开后仍驻留 `321 MiB RSS + 57 MiB Swap`，`[anon]=296.7 MiB` 系 GStreamer/pixelflux 1080p 帧缓冲分配后不归还 OS），而纯后台或 UDS CDP 自动化场景根本不使用 `stream`。
        - 方案：① 将 `stream` 容器解耦为**按需媒体层**——仅在 Gateway 收到合法远程桌面观看请求时拉起（或在 Viewer 全部断开超过宽限期后自动停止销毁，重连时秒级拉起接入既有 Browser X11/Pulse 套接字）；② 为 Profile 引入可配置的**空闲自动休眠策略**（同时满足无 WebRTC Viewer、无活跃 CDP 自动化隧道且超过空闲阈值时自动收敛至 `stopped`）。
    2. **消除单实例三类常驻冗余进程（每套实例立省 `~180–220 MiB`，6 套省 `~1.2 GiB`）**：
        - **移除常驻 `playwright/driver/node`（省 `~75–90 MiB`/实例）**：`src/backend/cbrowser/runtime_agent/stealth_launch.py:173-183` 通过 `async_playwright().start()` 启动持久化上下文并在整个生命周期保留 Node.js driver 子进程（实测占 `75–90 MiB RSS`），但启动完成后系统实际经由 `CdpGuard` 直连 Chromium CDP 端口。改为复用 CloakBrowser 参数/环境/种子构造原语后直接由 `subprocess.Popen` 启动并监管 Chromium 进程，初始化阶段若需页面级设置直接走轻量原生 Python WebSocket CDP，彻底拔除常驻 Node 进程。
        - **合并 Browser 容器内 3 个 Python 进程为单进程（省 `~65–95 MiB`/实例）**：当前每个 Browser 容器在 `tini`（`config/docker/browser_runtime/Dockerfile:139`）之下先跑 Python `supervisord`（`5–19 MiB`），再分别拉起 `cbrowser.runtime_agent.runner`（`39–75 MiB`）与 `cbrowser.runtime_agent.agent`（`61–76 MiB`），三份 Python 3.15 解释器与依赖重复加载。废除容器内 `supervisord`，将 `BrowserRunner` 与 UDS `FastAPI` Agent 合并进单一 `asyncio` 进程由 `tini` 直接托管。
        - **精简每实例独立 `policy-agent` Python 容器（省 `~20 MiB`/实例）**：`src/backend/cbrowser/supervisor/policy_agent.py` 为每个 Browser 额外常驻一个完整 `supervisor` Python 镜像容器（`18–24 MiB` × 6 = `~131 MiB`），仅用于在目标网络命名空间执行低频 `iptables` 规则校验与 DNS 解析；可替换为几 MB 的极简静态守护或由 Supervisor 直接基于目标容器 netns 执行受控原子操作。
    3. **修复 `shm_size="1g"` 与 `--disable-dev-shm-usage` 自相矛盾（提升渲染帧率 + 省 `/tmp` tmpfs）**：
        - 现状：`src/backend/cbrowser/supervisor/docker_adapter.py:2349` 为每个 Browser 容器分配了 `1 GiB` `/dev/shm`，但 `stealth_launch.py:85` 未在 `ignore_default_args` 中剔除默认注入的 `--disable-dev-shm-usage`（实测 Chrome 命令行重复携带两次 `--disable-dev-shm-usage`），导致 `/dev/shm` 实际使用率为 **`0%`**，所有渲染器/合成器共享内存块退化写入 `/tmp` tmpfs（实测占 `~79 MiB`/实例并增加文件系统开销）。
        - 方案：剥离 `--disable-dev-shm-usage` 让 Chromium 真正走 `/dev/shm` 零拷贝共享内存，同时将 Browser `shm_size` 按实测水位调至 `512m`，并为 `stream`（`docker_adapter.py:2590`）与 `policy-agent`（`:622`）显式指定最小 `shm_size`（如 `64m`/`16m`，替代默认的 8 GiB 上限）。
    4. **无 Viewer 时的后台渲染节流、内存回收与 SwiftShader CPU 抑制**：
        - 现状：启动参数强制携带 `--disable-background-timer-throttling`、`--disable-renderer-backgrounding`、`--disable-backgrounding-occluded-windows`、`--disable-back-forward-cache` 与 `--autoplay-policy=no-user-gesture-required`。实测 `0084-browser` 渲染器群膨胀至 `1,152.9 MiB RSS` + `chrome-gpu`（SwiftShader 软件渲染）`300.5 MiB RSS`（整容器 `1.51 GiB`）；`0089-browser` 在无人观看时因网页动画/定时器不节流，单渲染器与 `Compositor` 持续吃掉 `28%–38%` CPU（累计 `106` 分钟 CPU）。
        - 方案：建立与 Gateway 可见性及 CDP 活跃状态联动的动态节流机制——当实例无前台 Viewer 且无活跃自动化会话时，允许后台标签定时器节流、启用 Chromium Memory Saver（`HighEfficiencyModeAvailable`）或通过 CDP 对闲置后台标签执行生命周期冻结/丢弃，并评估渲染进程上限与空闲帧率抑制。
    5. **补齐沙箱容器级 cgroup 资源硬限**：
        - `src/backend/cbrowser/supervisor/docker_adapter.py:2338, 2590, 622` 创建沙箱容器时均未设置 `mem_limit`、`memswap_limit` 与 `pids_limit`（`docker inspect` 显示 `Memory=0`、`NanoCpus=0`），单个恶意或泄漏页面即可耗尽宿主机 VM 内存；需补齐可配置的容器级内存与进程数硬边界。
- 处理：t113；resolution=transferred；reason=已核实沙箱内存与 shm 矛盾仍在，按用户裁决与 p173 合一，转交 t113
