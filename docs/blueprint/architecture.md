> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# 架构

cbrowser 是面向隐私浏览器与多身份隔离的单机 Docker 管理系统。系统采用「单核控制枢纽（`cbrowser-core`）+ 预热容器沙箱母体（`cbrowser-zygote`）」双镜像架构，以同机 Google Chrome 作为官方管理客户端，通过同源二进制 `CBSF/CBAU` WebSocket 流与原生 Canvas 实现低延迟远程画面与音频交互。

## 1. 上游来源与开源技术依赖矩阵

本项目由 TuTouPower 维护，自上游仓库 [CloakHQ/CloakBrowser-Manager](https://github.com/CloakHQ/CloakBrowser-Manager) 独立演进。核心依赖边界如下：

|依赖层级|组件名称|开源/官方仓库|选型版本|职责与架构边界|
|---|---|---|---|---|
|**上游来源**|CloakBrowser-Manager|[CloakHQ/CloakBrowser-Manager](https://github.com/CloakHQ/CloakBrowser-Manager)|0.1.8+ 衍生分支|项目开源衍生起点；单核控制枢纽与前端工作台独立实现|
|**隐私指纹引擎**|CloakBrowser Engine|[PyPI: cloakbrowser](https://pypi.org/project/cloakbrowser/)|`0.6.4`（Linux `146.0.7680.177.3` / `146.0.7680.177.5`；macOS `145.0.7632.109.2`）|底层隐身浏览器内核与指纹对抗引擎（许可参见 `BINARY-LICENSE.md`，制品清单见 `cbrowser/engine_artifacts.py`）|
|**单核控制运行时**|Python + Uvicorn|[encode/uvicorn](https://github.com/encode/uvicorn)|Python `3.15` + `uvicorn 0.54` + `httpx` / `websockets` / `geoip2` / `cryptography`|由根 `pyproject.toml` + `uv.lock` 统一锁定，导出至 `config/docker/single_core/requirements.{core,zygote}.txt`；承载 `next_core/asgi_app.py` 及其拆分子模块、二进制 `CBSF/CBAU` WebSocket、引擎 Ed25519 验签与 Chrome 解密|
|**前端技术栈**|React + Vite + Tailwind|[facebook/react](https://github.com/facebook/react)|React `19.3` / Vite `8` / Tailwind `4`|单页管理界面、`UnifiedWorkbench` 1–6 分屏舞台与 `NativeSurfaceCanvas` 原生表面流解码画布|
|**模板与文档工具**|repo_template + md_kx|[TuTouPower/md_kx](https://github.com/TuTouPower/md_kx)|当前工作流基线|任务状态机、契约门禁与 Markdown 紧凑表格格式化检查|

## 2. 系统整体拓扑

```text
Google Chrome Stable（宿主机客户端，默认访问本机回环 56661 端口）
│
├── / 、/proxies 、/profiles/:id/*      # 环境管理、代理库与详情 SPA 路由
├── /session 、/session/:id 、?view=split # 1–6 窗统一工作台（NativeSurfaceCanvas）
├── GET  /api/v1/events                 # 增量 SSE（view_delta / runtime_state / probe_job_progress / artifacts_changed / import_bindings_changed）
├── WS   /stream/{profileId}/surface    # 同源二进制 CBSF 脏矩形画面流 + CBAU PCM 音频流 + 输入控制帧
├── WS   /api/v1/automation/.../cdp     # Bearer cbat_ 鉴权与 Host/Origin 围栏保护的受控 CDP 入口
└── REST /api/v1/*                      # 环境、分组、代理、设置、字体集、扩展、Artifact 与恢复点 CRUD
      │
      ▼
cbrowser-core 容器（单进程 ASGI 枢纽，UID 1000，只读 rootfs，stop_grace_period: 60s）
  ├── SingleCoreControlHub（control_server.py + serializers / profile_queries / *_routes）：统一请求分发、ErrorResponse、SSE 环形缓冲与并发代理探测
  ├── AdminSessionStore（session_store.py）：/data/auth/admin_sessions.json（0600 原子写，SHA-256，30 天 TTL）
  ├── AuthoritativeStateStore（state_store.py）：/data/state 内存权威状态图 + state_checkpoint.json + CRC32 state_wal.jsonl
  ├── CowSnapshotStore & SealedAssetVault（storage_cow.py）：/data/storage 写时复制快照与 /data/vault 字体/扩展封存库
  ├── ProfileArtifactCatalog & ManagedExtensionCatalog（artifacts_and_extensions.py）：/data/artifacts 交换文件与 CRX/ZIP 目录
  ├── IntentEngine（intent_engine.py）：受配额并发（默认 8）驱动代理测速与环境批量启停/移动/删除作业
  └── ZygoteSandboxCoordinator + DockerSandboxBackend（sandbox_zygote.py / docker_backend.py）
        │
        │  通过 /var/run/docker.sock 与共享 /run/cbrowser 套接字卷协调生命周期
        ▼
cbrowser-zygote 沙箱容器（按活跃 Profile 创建，接入单一受管网桥 cbrowser-core-net）
  ├── UID/GID 1000，只读 rootfs，--cap-drop=ALL，禁止挂载 Docker Socket 或其他 Profile 目录
  ├── Linux 表级出站防火墙（linux_sandbox_driver.py）：原子替换 table inet cbrowser_egress，保留 Docker 127.0.0.11 DNS NAT
  ├── guest_daemon.py：托管 Xvfb (:99) + Openbox + PulseAudio + CloakBrowser 子进程
  ├── libX11 脏区差量抓取（静止零帧 / 无损脏块 / 区域运动）+ PCM 音频切片 -> 回传核心编码 CBSF/CBAU；持续抓取仅在核心显式观看需求（capture_demand）下运行，默认停采；观看期以根窗口 XDamage 事件驱动分块区域读回（静止零读屏），扩展不可用回退整屏差量
  └── 按绑定只读挂载字体白名单（/mnt/fonts）与受管扩展（/data/vault），读写本环境专属 /data/profile 与 /exchange
```

## 3. 核心模块与职责边界

|模块路径|核心类型|职责与安全边界|
|---|---|---|
|`next_core/asgi_app.py` & `asgi_{http_io,ws_streams,media_routes}.py`|`create_asgi_app`|ASGI 3.0 组合根与路由分离层：静态前端托管（`/assets/*` `immutable` 与 SPA/HTML `no-cache` + `ETag`/`304`、`GET`/`HEAD`）、HTTP JSON/二进制上传下载、SSE 流、`/stream/{id}/surface` 表面流 WebSocket、受控 CDP WebSocket 与停机顺序回收钩子|
|`next_core/control_server.py` & 拆分子模块|`SingleCoreControlHub`|零跨进程 RPC 的内存控制面门面：登录/CSRF/Origin 校验与 SSE 广播；按 `serializers.py`（序列化与错误响应）、`profile_queries.py`（筛选/排序/分页与写白名单）、`import_routes.py`、`profile_routes.py`、`proxy_and_system_routes.py` 拆分为单职责路由模块|
|`next_core/surface_stream.py`|`SurfaceSessionController` / `CBSF` & `CBAU`|集中维护二进制 `CBSF` 脏矩形帧与 `CBAU` 音频帧编解码、三态画面切换、输入焦点门控与三级剪贴板模式|
|`next_core/cdp_rpc.py` & `sandbox_types.py`|`CdpClient` / `EgressRuleSet` / 轻量类型|零重模块依赖（仅标准库与按需 `websockets`）的共享 CDP WebSocket/JSON-RPC 传输与沙箱轻量契约；配合 PEP 562 懒加载的 `next_core/__init__.py`，使容器内 `guest_daemon.py` 与宿主机 `agent_executor` 复用同一份传输而不拉起控制面或状态库|
|`next_core/state_store.py`|`AuthoritativeStateStore`|内存权威状态图，所有变更先追加带逐行 CRC32 的 `state_wal.jsonl` 并支持 `state_checkpoint.json` 快照截断与断电尾帧恢复|
|`next_core/session_store.py`|`AdminSessionStore`|独立于业务状态与恢复点的管理员会话持久化（`0600`，仅存令牌 SHA-256 与配对 CSRF），重启容器免重新登录且登出不可复活|
|`next_core/storage_cow.py`|`CowSnapshotStore` / `SealedAssetVault`|负责 Profile 用户目录克隆/重置、瞬时写时复制恢复点（含磁盘余量门禁）及内容寻址不可变字体集/扩展资产封存|
|`next_core/sandbox_zygote.py`、`render_wait_policy.py` & `docker_backend.py`|`ZygoteSandboxCoordinator` / `RenderWaitTracker` / `DockerSandboxBackend`|负责容器沙箱创建/停止、回环代理 `host.docker.internal` 映射、表面帧/音频订阅扇出、实时 PNG 预览抓取、多会话等待降耗仲裁与空闲自动休眠评估|
|`next_core/guest_daemon.py` & `linux_sandbox_driver.py`|容器内守护与隔离驱动|沙箱内管理显示/音频/浏览器生命周期、生成隔离 `FONTCONFIG_FILE`、写入 GTK3 `Uploads` 书签，以及构建表级 `nftables` 出站规则|
|`next_core/identity_guard.py` & `proxy_url_parser.py`|代理探测与生效时区推导|四格式代理 URL 解析、回环改写、`httpx` 显式代理出口探测、本地 GeoIP2 解析、代理权威 `inferred_timezone` 推导与 `manual -> proxy -> host` 生效时区解析|
|`next_core/artifacts_and_extensions.py`|文件与扩展目录|Profile 上传/下载文件对账及配额管理，CRX2/CRX3/ZIP 扩展包校验、`_locales` 国际化回填与安全图标读取|
|`next_core/cdp_automation.py`|`AutomationController`|`cbat_` 自动化令牌签发/吊销与 CDP WebSocket 握手的 Bearer 鉴权及防 DNS 重绑定 Host/Origin 围栏|
|`next_core/chrome_import*.py`|`ChromeImportEngine` / `ImportJobRequest` / `ImportSourceBinding`|版本化 `ImportBundle` 校验、按环境围栏的 staging 原子切换与 profile 级回滚、`new`/`existing` 类型语义、逐类型报告、持久幂等与一次性作用域导入令牌；拆分为 bundle（模型/校验）、offline（离线写入）、cdp（注入/令牌）、engine（作业）；导入包提交端点只接受专用导入监听端口 + 回环 Host + 管理员/令牌鉴权，令牌签发与作业/绑定视图留在主同源管理 API；明文 Cookie/密码/密钥不进入状态与响应|

## 4. 关键运行机制

1. **无租约多页面并发观看与二进制表面流**：
    - `Profile`、`ZygoteSandbox` 与前端查看器连接完全解耦；同一环境支持多个标签页或 `1–6` 窗分屏同时接入，所有连接均为可交互控制端，关闭或刷新页面绝不停止底层沙箱。
    - `SurfaceSessionController` 按画面变化在静止零帧（`STATIC_ZERO_FRAME`）、无损脏矩形（`LOSSLESS_DIRTY_TILES`）与区域运动（`REGIONAL_MOTION`）三态间切换，音频经 `CBAU` 帧独立传输并附带可听能量位。
    - **查看器驱动采集**：`ZygoteSandboxCoordinator.set_viewer_count` 是观看需求的唯一权威——首位查看器接入经 `capture_demand` 开启沙箱内持续抓取（关键帧请求重置差量基线，保证静止画面新查看器也收到完整首帧），最后一位查看器离开满 30 秒宽限才回传停采，宽限期内重连取消回收、过期回调以实例句柄与代次校验失效；内部常驻控制连接与自动化会话不构成观看需求。停采不触碰沙箱生命周期（免休眠环境实例标识与页面会话不变），显式预览在停采期强制一次性新鲜读屏且不开启持续抓取。
    - **后台渲染遮蔽与等待期降耗（t0391/t0396）**：停采后若查看器、自动化会话、可听音频与传输均为空，`_sync_background_rendering` 经 `background_rendering` 命令使沙箱 iconify 浏览器窗口（页面进入浏览器原生 hidden 节流：rAF 停绘、timer 1 秒级继续），巡检 tick 持续复核。当存在自动化会话时默认保持常驻（推迟休眠）与正常渲染；仅当全部活跃自动化隧道均显式进入等待态（`Cbrowser.setRenderWait(enabled=true)` 经 `RenderWaitTracker` 按单调 `seq` 仲裁）且无查看器/音频/上传/下载时才进入 `wait_mode` 遮蔽，期间仅放行 `WAIT_SAFE_CDP_METHODS`（如 `Runtime.evaluate`/`DOM.getDocument`/`Accessibility.getFullAXTree`），查看器、音频、传输、新增自动化会话到达或非安全 CDP 方法 / 交互动作前均同步经 `XMapWindow` + `IsViewable` + 焦点恢复正常可见渲染。
2. **默认明文 HTTP 与动态安全传输适配**：
    - `cbrowser-core` 默认在容器 `8080` 端口提供 HTTP 服务并绑定宿主回环 `56661` 端口，同时支持 `--tls-dir` 内置 TLS 或外层反向代理 HTTPS（`X-Forwarded-Proto`）。导入面另起专用监听端口 `56662`，仅以 `127.0.0.1:${CBROWSER_IMPORT_PORT}:${CBROWSER_IMPORT_PORT}` 发布到宿主回环，局域网在 Docker 网络层不可达。
    - 会话与防跨站 Cookie 按当前请求真实协议动态附带 `Secure` 标记，前端一键复制按 `window.isSecureContext` 自动开闭。
3. **表级出站隔离、回环代理映射与确定性时区**：
    - 沙箱 `nftables` 规则仅幂等管理 `table inet cbrowser_egress`，保留容器内 Docker 原生 `table ip nat`（`127.0.0.11:53` 嵌入式 DNS）；直连模式放行 `127.0.0.11` DNS 与公网访问，代理模式执行双栈 `policy drop` 仅放行目标代理端点。
    - 容器模式下控制面测速与沙箱启动统一将 `localhost` / `127.0.0.0/8` / `::1` 代理目标映射为 `host.docker.internal`（不改写持久化显示值）。
    - 自动时区（`timezone=null`）统一按「显式手动值 -> 代理出口国家映射 -> 宿主机时区」解析出非空 `effective_timezone`，启动沙箱时同时注入 `--timezone` 与环境变量 `TZ`。
4. **消费者感知空闲自动休眠与优雅停机**：
    - 全局开关 `idle_sleep_enabled`（默认 `true`）与阈值 `idle_sleep_minutes`（默认 `15`，范围 `1..1440`）持久化于控制面设置，单环境可通过即时字段 `disable_idle_sleep` 豁免；存在活跃查看器、音频输出、自动化会话或活跃下载时自动推迟休眠。
    - `compose.core.yaml` 配置 `stop_grace_period: 60s`，确保 `cbrowser-core` 收到 `SIGTERM` 时顺序停止全部活跃沙箱并落盘检查点。
5. **导入作业信任边界与回环围栏**：
    - 只有导入包提交端点（`POST /api/v1/import-jobs`）接受到达专用导入端口（`scope["server"]` 本地端口）的请求，并强制回环 `Host`（缺失即拒绝）；鉴权接受已登录管理员会话 + CSRF，或管理员签发的一次性作用域导入令牌（仅存 SHA-256、单次消费）。可达性由专用端口只发布到宿主 `127.0.0.1` 与回环 `Host` 保证，不校验容器观测到的客户端 IP（Docker 网桥对端恒为网关，校验会误杀本机合法请求）。
    - 令牌签发、作业列表/详情、绑定查询与解绑属于主管理 API（同源 `56661` 或反代 `8080`），只要求管理员会话与写操作 CSRF/Origin，不经导入端口。导入包由宿主侧 CLI（`cbrowser-agent chrome-import`）提交；浏览器前端仅在详情页展示作业与 `ImportSource` 绑定/解绑，不再直接 POST 导入包或签发一次性导入命令（跨源、回环端口与混合内容约束）。
    - 导入包按块直写 `0700` 临时目录后逐行解析，作业内按类型落盘 spool，避免大体积 `IndexedDB` 整包入内存；`existing` 目标在 profile 生命周期锁内注册围栏并复验运行态，staging 采用真拷贝（物理 inode）并做磁盘余量预检，失败只还原目标目录；`new` 失败删除记录与目录，取消释放环境围栏与 staging。
    - Cookie 经 browser 级 `Storage.setCookies` 写入，localStorage/IndexedDB 先 `Target.attachToTarget` 取得 page session 并导航到 origin 后用 `Runtime.evaluate` 写入；`History` 新库直接写完整 v70 schema 并标记 `meta.version=70`，避免引擎 0→70 迁移清空 `urls`。

## 5. 目标运行环境基准与验证范围声明

- **基准运行环境**：个人开发机本地单机 Docker 环境（基准硬件：Apple M1 Max 10 核 CPU / 64 GiB 统一内存，OrbStack Linux `aarch64` 分配 10 CPU 与约 15.66 GiB 容器内存配额，CPU 纯软件渲染编码，同机 Google Chrome Stable 访问）。
- **验证范围豁免（`NOT_RUN / USER_WAIVED`）**：
    1. 公网跨互联网穿透与远程多租户暴露验证（系统定位为单机/受控内网运行）。
    2. 原生 Linux `x86_64` 物理机引擎运行实测（多架构构建定义与压缩包哈希登记保留，但不在 arm64 开发机宣称 `x86_64` 实机已测通过）。
