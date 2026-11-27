---
pid: "p173"
slug: "healthcheck_subprocess_storm_and_api_heap_retention"
status: "closed"
resolution: "transferred"
reason: "已核实探针风暴与 API 堆驻留仍在，按铁律并入统一资源生命周期模型，转交 t113"
fix_ref: "t113"
---
# p173 健康检查子进程风暴、预览轮询冗余与 API 内存高水位驻留

- 现象：
    - 生产环境同时运行 6 套空闲 Profile（`0` 个活跃 WebRTC Viewer、`0` 个活跃 CDP 自动化会话）时，`cbrowser-supervisor` 持续占用 `2.5%–7.7%` CPU，每秒向容器日志输出约 12 条 `GET http://uds/health` 与 6 条 `POST /api/v1/internal/supervisor/profiles/{id}/preview`。
    - 每个运行态 Browser 容器内的 `cbrowser.runtime_agent.agent` 进程（含 6 个 `asyncio` 线程池 worker）累计消耗超 `10` 分钟 CPU，`Xvfb` 与 `pulseaudio` 亦因被动响应高频探针累计消耗数分钟 CPU。
    - `cbrowser-api` 单进程常驻内存达 `346 MiB`（实测 `VmRSS=358 MiB`、`VmHWM=424 MiB`、匿名页 `[anon]=314 MiB`、Swap `17 MiB`），远超控制面轻量元数据服务预期。
- 影响：
    - 覆盖所有运行态 Profile 的 Browser Runtime Agent、Supervisor 后台监控循环、缩略图抓拍链路以及 Control API 进程。
    - 6 套实例稳态每秒触发 **18 次 Linux 外部子进程 fork/exec（每小时 64,800 次、每日约 155 万次）** 外加 6 次本地 CDP HTTP 探针与 6 次无变更 Preview 元数据上报，持续制造无谓的 CPU 唤醒、内核进程表/页表抖动与日志噪音；实例数继续增加时呈线性恶化。
    - 已确认合并进同一修复范围的同类位点：
        1. Supervisor 1s 轮询与无去重上报：`src/backend/cbrowser/supervisor/runner.py:517-567`（`background_monitoring_loop` 固定 `timeout=1.0`）驱动 `src/backend/cbrowser/supervisor/recovery_coordinator.py:162-178` 对全部 `running` 实例每秒调用 `_reconcile_instance_observation`，进而触发 UDS `/health` 与未按 `captured_at` 去重的 `POST .../preview`。
        2. Browser Agent `/health` 外部子进程探针：`src/backend/cbrowser/runtime_agent/agent.py:310-314` 每次请求并发调用 `src/backend/cbrowser/runtime_agent/subsystems.py:15-154` 的 `check_display`（`subprocess.run(["xdpyinfo"])`）、`check_audio`（连续 `subprocess.run(["pactl", "info"])` 与 `subprocess.run(["pactl", "list", "sinks"])`）及 `check_browser`（`urllib.request.urlopen` 请求 `/json/version`），并每次重读解析磁盘 `runner_info.json` 与 `state.json`。
        3. Preview 全屏抓拍与二次校验开销：`src/backend/cbrowser/runtime_agent/preview_capture.py:38-72` 无视前端是否有活跃控制台订阅者，每 `15s` 抓取 `1920x1080` X11 帧缓冲并以最重的 `Image.Resampling.LANCZOS` 缩放编码 JPEG，随后 `valid_frame` 又将刚生成的 JPEG 完整解码一遍并额外 fork `subprocess.run(["jpeginfo", "--check", "-"])` 子进程。
        4. API 进程堆高水位驻留：`src/backend/cbrowser/shared/egress.py:124-160`（`GeoIpLookup.country_code` / `location` 每次调用均重新打开 `49 MB` 的 `GeoLite2-City.mmdb`，既非单例也未显式固定 `MODE_MMAP_EXT`）与 `src/backend/cbrowser/services/font_set_catalog.py:48-108, 248-260`（启动期 `adopt_all()` 全量校验达 `853 MB` 的字体资产目录后 Python/glibc 堆碎片常驻不归还 OS）。
- 根因（产品架构与探针机制缺陷）：
    1. **存活观察与重型子系统深检耦合在 1Hz 热路径**：`recovery_coordinator.tick` 只需获知进程存活与终态退出事件（而 `Runner` 本身已有进程退出观察与磁盘事件落盘），却每秒穿透调用原本面向启动就绪门禁的重型外部命令行探针（`xdpyinfo` + 双 `pactl`）。
    2. **Preview 同步缺乏水位去重与消费方感知**：Supervisor 未记录上次已上报的 `(runtime_instance_id, captured_at)` 水位，导致同一张 15s 周期截图被每秒重复 POST 15 次；Browser 侧抓拍循环也未与控制台活跃度联动，且用外部二进制 `jpeginfo` 二次校验刚由本进程 Pillow 内存编码出的字节流纯属冗余。
    3. **大体积只读资产缺少 mmap 单例与分配器归还约束**：`GeoIpLookup` 按次构造 `geoip2.database.Reader`，字体完整性校验在 API 主进程线程池内产生大量临时对象，叠加默认 glibc 多 arena 与 `pymalloc` 水位保留，将一次性峰值永久锁死为 `358 MiB` 常驻 RSS。
- 铁律重构方向（架构至上、拒绝局部补丁）：
    1. **探针去子进程化与事件化分层**：将 Browser Agent 的活跃存活检查重构为纯进程内零 fork 检查（进程 PID `os.kill(pid, 0)` + X11/Pulse Unix Domain Socket 原生 `socket` 握手或文件句柄状态 + `runner_info.json` 基于 `(st_mtime_ns, st_size)` 缓存）；深度协议自检降频至后台低频协程（如 `30s`）或状态跳变时触发，彻底清零稳态 `xdpyinfo` / `pactl` 子进程创建；Supervisor 侧仅在观察态或 `preview_captured_at` 实际变化时向 API 推送变更。
    2. **Preview 消费按需门控与轻量流水线**：当 API 无活跃前端 SSE/列表观察者时自动暂停后台周期抓拍；保留抓拍时改用 `BILINEAR` 缩放并移除对自产内存 JPEG 的全量二次解码与 `jpeginfo` 子进程（同步清理 Browser 镜像内仅为该处引入的 `jpeginfo` apt 层）。
    3. **API 资产零拷贝化与堆收缩**：将 `GeoIpLookup` 升级为绑定数据库文件 `(dev, ino, mtime_ns)` 的进程级懒加载 `mmap` 单例；收敛字体首次采纳时的流式校验内存峰值，并为控制面与流媒体 Python 容器统一配置 `MALLOC_ARENA_MAX=2`。
- 测试缺口：
    - 现有 `subsystems.py` 与 `agent.py` 单测大多 mock `subprocess.run` 返回值，仅验证异常分支映射，没有任何稳态窗口内 `subprocess` 调用次数上界或零子进程断言。
    - `recovery_coordinator` 单测未断言同一 `captured_at` 不重复触发内部 `/preview` RPC。
    - `GeoIpLookup` 单测未验证连续多次查询复用同一底层 `mmap` Reader 实例。
- 线索：
    - 生产运行态实测（2026-11-28，6 套运行中 Profile `0084`/`0087`/`0088`/`0089`/`0090`/`0091`）：`docker logs --tail 50 cbrowser-supervisor` 连续每秒打印 12 条 `GET http://uds/health "HTTP/1.1 200 OK"` 与 6 条 `POST .../preview "HTTP/1.1 200 OK"`；`cbrowser-0089-browser` 内 `top -H` 显示 `runtime_agent.agent` 累计 CPU `10:50.57`、`Xvfb` `5:10.25`、`pulseaudio` `2:45.68`；`cbrowser-api` `/proc/1/smaps_rollup` 实测 `Rss=358260 kB`、`Private_Dirty=352588 kB`。
- 处理：t113；resolution=transferred；reason=已核实探针风暴与 API 堆驻留仍在，按铁律并入统一资源生命周期模型，转交 t113
