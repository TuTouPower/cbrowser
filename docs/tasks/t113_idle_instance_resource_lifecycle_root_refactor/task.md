# Task spec

## 背景

p173（2026-11-28 生产审计）记录：6 套空闲 Profile（0 个活跃 WebRTC Viewer、0 个 CDP 会话）时 Supervisor 持续 2.5%–7.7% CPU，每秒约 12 条 UDS `/health` + 6 条 `/preview` 上报，稳态每秒 18 次外部子进程 fork/exec（每日约 155 万次），Browser Agent 累计 CPU 超 10 分钟；API 进程常驻 358 MiB。p174（同日全栈内存审计）记录：18 个沙箱容器 + 4 控制面容器合计约 7.87 GiB（近 16 GiB VM 的 90% 并触发 1.17 GiB Swap），单闲置实例 CPU 28%–38%；stream 容器在 Viewer 断开后仍常驻；Chromium `shm_size="1g"` 与 `--disable-dev-shm-usage` 自相矛盾导致 `/dev/shm` 使用率 0%；沙箱容器无 mem_limit/pids_limit。

2026-11-28 核实两组的机制在代码均存在：`subsystems.py` 的 `xdpyinfo`/`pactl` 外部探针、`preview_capture.py` 的 `jpeginfo` 子进程、`egress.py:124/150` 按次构造 `geoip2.database.Reader`、`font_set_catalog.py:248` 的 `adopt_all`、`stealth_launch.py:173` 的常驻 `async_playwright().start()`、`docker_adapter.py:2349` 的 `shm_size="1g"` 且无 mem_limit。

用户裁决 p173+p174 合一，按开发铁律从根因修复。两者共享同一架构根因——「资源生命周期不随消费者/观察者状态收敛」：无 Viewer 却持续重型探针与抓拍、stream 常驻、后台渲染不节流；大体积只读资产缺单例与分配器归还；单实例进程冗余；shm 参数矛盾；缺 cgroup 硬限。按「架构至上、拒绝局部补丁」，必须建立统一的消费者感知模型覆盖全部切面，避免各修一处留下第二套机制。

## 契约区

### 范围

- 建立统一的「消费者/观察者感知」模型：以 WebRTC Viewer 活跃数、CDP 自动化会话、前端 SSE/列表观察者为输入，统一驱动探针频率、preview 抓拍、stream 容器生命周期、后台渲染节流与空闲休眠，作为唯一信号源，不各自造一套观察逻辑。
- 探针去子进程化与事件化分层：Browser Agent 存活检查改为纯进程内零 fork 检查（PID `os.kill(pid, 0)` + X11/Pulse UDS socket 握手或文件句柄状态 + `runner_info.json` 基于 `(st_mtime_ns, st_size)` 缓存）；深度协议自检降频到后台低频协程或状态跳变触发，彻底清零稳态 `xdpyinfo`/`pactl` 子进程；Supervisor 仅在观察态或 `preview_captured_at` 实际变化时上报。
- Preview 按需门控与轻量流水线：无活跃前端 SSE/列表观察者时暂停周期抓拍；保留抓拍时改用 BILINEAR 缩放，移除对自产内存 JPEG 的全量二次解码与 `jpeginfo` 子进程，同步清理 Browser 镜像内仅为该处引入的 jpeginfo apt 层。
- stream 容器解耦为按需媒体层：仅在 Gateway 收到合法远程桌面观看请求时拉起；Viewer 全部断开超过宽限期后自动停止销毁；重连秒级拉起并接入既有 Browser X11/Pulse 套接字。
- 空闲自动休眠策略：同时满足无 WebRTC Viewer、无活跃 CDP 自动化隧道且超过可配置空闲阈值时自动收敛至 `stopped`；有任一消费者时不触发休眠。
- 消除单实例进程冗余：拔除常驻 playwright Node driver（复用 CloakBrowser 参数/环境/种子构造原语后直接 `subprocess.Popen` 启动并监管 Chromium，初始化期页面级设置走轻量原生 Python WebSocket CDP）；废除 Browser 容器内 supervisord，将 `BrowserRunner` 与 UDS FastAPI Agent 合并为单一 asyncio 进程由 tini 直接托管；policy-agent 由完整 supervisor 镜像常驻容器替换为极简静态守护或由 Supervisor 基于目标 netns 直接执行受控原子操作。
- 修复 shm 矛盾：从 `ignore_default_args` 剥离 `--disable-dev-shm-usage`，让 Chromium 真正走 `/dev/shm`；Browser `shm_size` 按水位调至 512m，stream/policy-agent 显式指定最小 shm（替代默认 8 GiB 上限）。
- 后台渲染动态节流：无 Viewer 且无活跃自动化时允许后台标签定时器节流、启用 Chromium Memory Saver 或通过 CDP 对闲置后台标签冻结/丢弃，并约束渲染进程上限与空闲帧率；有 Viewer 时恢复前台行为。
- 补齐容器级 cgroup 硬限：browser/stream/policy-agent 创建时设置可配置的 `mem_limit`、`memswap_limit`、`pids_limit`。
- API 资产零拷贝与堆收缩：`GeoIpLookup` 改进程级懒加载 mmap 单例（绑定 `(dev, ino, mtime_ns)`）；字体首次采纳改流式校验降低峰值；控制面与流媒体 Python 容器统一配置 `MALLOC_ARENA_MAX=2`。

### 非范围

- 不新增外部依赖（仅移除 jpeginfo）；不引入监控平台或新协议。
- 不改变 WebRTC 为唯一远程显示协议的事实，不引入双模回退或 TURN。
- 空闲阈值、stream 宽限期、cgroup 限值、shm 大小以可配置默认值交付，不在本 task 做产品级经验调优。
- 不改鉴权、代理链路、指纹引擎行为；不修改 p172 已定义的单一收敛责任模型（本 task 复用其观察/投影结果）。
- 不新增兼容层或双轨探针/抓拍路径。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：6 套空闲 Profile（0 Viewer、0 CDP）稳态窗口内，Browser Agent 不创建 `xdpyinfo`/`pactl`/`jpeginfo` 外部子进程；单元断言稳态 `subprocess.run`/`subprocess.Popen` 调用次数为 0，深度自检仅在状态跳变或低频周期触发。
- [ ] AC-002：Supervisor 对同一 `(runtime_instance_id, preview_captured_at)` 水位不重复向 API 发起 `/preview` 上报；单元断言同一水位重复 tick 无 RPC。
- [ ] AC-003：无活跃前端 SSE/列表观察者时 preview 周期抓拍暂停；观察者出现后恢复；集成测试用订阅/退订驱动并断言抓拍次数变化。
- [ ] AC-004：[deploy] stream 容器仅在合法远程桌面观看请求时拉起；Viewer 全部断开超过宽限期后自动停止并销毁；重连后复用既有 Browser X11/Pulse 套接字接入，不需重建 Browser 容器。
- [ ] AC-005：同时满足无 Viewer、无活跃 CDP 隧道且超过可配置阈值的 Profile 自动收敛至 `stopped`；有 Viewer 或 CDP 会话时不触发休眠；阈值由配置驱动，空闲判定使用 t112 收敛后的单一观察/投影来源。
- [ ] AC-006：Browser 容器内不再常驻 playwright Node driver；runner 与 agent 合并为单 asyncio 进程由 tini 直接托管，容器内 Python 常驻进程数由 3 降至 1；policy-agent 不再是完整 supervisor 镜像常驻容器。
- [ ] AC-007：[deploy] Chromium 命令行不再携带 `--disable-dev-shm-usage`；`/dev/shm` 实际使用率大于 0 且渲染共享内存走 `/dev/shm` 而非 `/tmp` tmpfs；stream/policy-agent 容器 shm_size 为显式小值而非默认 8 GiB 上限。
- [ ] AC-008：无 Viewer 且无自动化时后台标签定时器节流生效、闲置标签被冻结或丢弃，渲染进程数与空闲帧率受控；有 Viewer 时恢复前台行为，不牺牲观看体验。
- [ ] AC-009：[deploy] browser/stream/policy-agent 三类沙箱容器设置可配置的 `mem_limit`、`memswap_limit`、`pids_limit`；`docker inspect` 显示内存与进程数上限不再为 0/无限。
- [ ] AC-010：`GeoIpLookup` 连续多次查询复用同一底层 mmap Reader 实例（以 `(dev, ino, mtime_ns)` 为键）；字体首次采纳改流式校验且峰值内存受控；控制面与流媒体容器设置 `MALLOC_ARENA_MAX=2`。
- [ ] AC-011：[deploy] 项目门禁与黑盒 E2E 全绿；6 套空闲实例稳态 CPU 与内存基线相较合并前显著下降，实测数据写入实施笔记。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-004/007/009/011 标记 `[deploy]`：依赖真实 Docker 容器生命周期与 `/dev/shm`、`docker inspect`、整机内存读数，由黑盒 E2E 与本地真实栈验证；无真实栈时用集成测试断言状态机与配置的等价行为，并在实施笔记记录不可测原因。
- AC-001/002/003/005/006/008/010 全部可自动测试：用零 fork 计数断言、水位去重断言、观察者订阅驱动、进程数断言、空闲状态机断言、CDP 节流断言与 mmap 实例复用断言覆盖。

## 上下文区

- 关联 spec：docs/specs/runtime_lifecycle.md
- 来源：p173 + p174（2026-11-28 核实：探针子进程、preview 重复上报、GeoIP 按次打开、字体堆驻留、常驻 Node driver、3 Python 进程、policy-agent 容器、shm 矛盾、后台渲染不节流、无 cgroup 硬限均在代码存在；用户裁决合一，以统一消费者感知模型从根因修复）

### 有意不测

- 宿主机 16 GiB VM 的内存/Swap 绝对值：环境相关，不作为 AC；以相对基线与状态机行为为准。
- 第三方站点动画/定时器的逐个 CPU 占用：不可控，用「无 Viewer 时节流生效」的行为断言替代。
- 空闲休眠与 stream 拉起的产品级阈值调优：本 task 只交付可配置默认值，不做经验调参。

### 测试策略

- 单元层：稳态零 fork 计数断言；preview 水位去重；mmap Reader 复用；空闲休眠状态机（无 Viewer/无 CDP/超时三条件）；进程数与 CDP 节流断言。
- 集成层：观察者订阅/退订驱动抓拍启停；stream 容器生命周期状态机（on demand/宽限期/重连复用）；容器创建参数（shm/mem_limit/pids_limit）断言。
- E2E/真实栈：6 套空闲实例稳态探针与上报频率、`/dev/shm` 使用率、`docker inspect` 上限、内存 CPU 基线，按 `docs/blueprint/testing.md` 的 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`。
- 实施前先用 spike 验证 stream 停/重建后能否复用既有 Browser X11/Pulse 套接字（见未知契约清单）。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- stream 容器停止/重建后能否复用既有 Browser X11/Pulse 套接字并在秒级内完成 WebRTC 重连：UNVERIFIED-BLOCKING，启动前用隔离真实栈 spike 验证；若不可行须在动工前上报用户重新裁决按需媒体层方案，禁止用常驻 stream 的兼容兜底绕过。

### 风险与回退

- 风险：消费者感知信号源多，休眠/拉起竞态可能导致 Viewer 接入失败或活跃环境被误休眠；进程合并可能改变启动时序与 CDP 可用性；stream 按需与既有 Selkies 接入契约冲突。
- 回退：单实现 commit，失败时 `git revert`；休眠与 stream 按需以可配置默认值交付，异常时可临时调大阈值/宽限期缓解，但不保留双轨常驻路径。

### 依赖与约束

- 复用 t112 收敛后的 Supervisor 观察/投影结果作为消费者感知的唯一来源，不自造第二套观察逻辑；与 t112 不可在同一 worktree 并行。
- WebRTC 为唯一远程显示协议，不引入双模/TURN；所有阈值可配置。
- 破坏性移除常驻进程与 apt 层，不留兼容 wrapper。

### Finalization 时更新的 blueprint

- `docs/specs/runtime_lifecycle.md`、`docs/specs/browser_isolation.md`：front matter `tasks` 登记 t113。
- `docs/blueprint/architecture.md`：记录统一消费者感知资源生命周期模型与零 fork 探针分层。
- `docs/blueprint/decisions/`：新增 ADR 记录「stream 按需媒体层、进程合并、探针去子进程化、资产零拷贝」的决定与理由；stream 复用契约验证结论入 `docs/findings/`。
