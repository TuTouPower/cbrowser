# cbrowser 全仓架构重审、死资产清点与精简重构报告（HEAD `67b25ab7`）

- **审阅基线**：`main` @ `67b25ab7`（2026-12-12，全仓 852 个非文档受跟踪代码/配置/测试文件）
- **审阅方法**：Python AST 传递导入闭包穷举、TypeScript/TSX 路由可达闭包穷举、`git ls-files` 全仓交叉引用矩阵、55 份 ADR 与 `t0001`–`t0368` 演进核对、桌面包 `dist_native/CBrowser.app` 与宿主机容器运行态只读取证
- **已确认治理裁决（2026-12-12）**：**允许在清理废弃旧架构测试时，按真实活跃测试水位同步重定 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` 的门禁最小用例数基线**，解除「死测试与死代码互锁」

______________________________________________________________________

## 一、产品真实目标还原与需求三态界定

经历四轮架构演进（上游衍生 $\rightarrow$ 多守护进程 Selkies WebRTC/SQLite $\rightarrow$ `next_core` 单核双镜像 + `CBSF/CBAU` 原生画布 $\rightarrow$ macOS 独立桌面端 `CBrowser.app` + 本机 Chrome 只读导入 + `cbrowser-agent` 统一 CLI）后，当前系统的真实核心定位为：

> **运行在个人主力 Mac 上的「人机无缝协同（Human + AI Agent）多身份隔离隐私浏览器工作台」**。

核心价值闭环由四部分组成：

1. **强身份与零泄漏出口隔离**：基于 CloakBrowser 反指纹内核，为国内外不同站点账号提供独立的用户目录、指纹（Seed / Windows·macOS 平台 / 内容寻址字体白名单）、确定性生效时区（`manual -> proxy -> host`）及容器内核级 `table inet cbrowser_egress` 双栈 `DROP` 防漏（宿主回环代理自动映射 `host.docker.internal`）。
2. **存量 Chrome 登录态无损迁入**：对宿主机 macOS Google Chrome 执行只读快照与显式授权钥匙串解密，经专用回环端口 `56662` 单次令牌投递、staging 原子切换与失败回滚迁入隔离环境。
3. **反指纹安全的 AI 自动化驱动**：统一通过宿主 CLI `cbrowser-agent` 与受控 CDP 隧道（`cbat_` + `CdpTunnelFilter`，硬拦截 `Emulation.*` / UA / 下载行为篡改）执行跨调用 `snapshot/ref` 页面操作与 `/exchange` 文件互传，联动 13 个常用站点实战手册。
4. **无租约多端人工随时接管**：遇到 Turnstile / 验证码 / 二次验证时 Agent 立即停手，人在 `1–6` 窗 Web 工作台（`UnifiedWorkbench` + `NativeSurfaceCanvas`）或 macOS 原生窗口直接交互过检，无租约抢占、不断流、不杀沙箱。

### 需求与现存资产三态分类

|分类|具体能力与现存模块|处置原则|
|---|---|---|
|**已确认核心需求**|`next_core` 单进程控制面、`AuthoritativeStateStore`（内存状态图 + CRC32 WAL）、`AdminSessionStore`（30 天 `0600` 独立会话）、`CowSnapshotStore` / `SealedAssetVault`、`cbrowser-zygote` 容器隔离与表级 `nftables`、`CBSF/CBAU` 二进制流 + `UnifiedWorkbench`、`DESIGN.md` Token 体系、`CBrowser.app` 桌面端、`cbrowser-agent` CLI + `CdpTunnelFilter`、Chrome 只读导出与原子回滚导入（UI 按钮按 `t0368` 仅桌面 APP 显示，容器保留 CLI）、个人代理导入脚本 `scripts/import_mihomo_proxies.py`|**完整保留安全边界、业务行为与用户体验**|
|**历史设想 / 已废弃**|六镜像多守护进程（`caddy` + `api` + `gateway` + `supervisor` + `browser-runtime` + `policy-agent`）及跨容器 Bearer/HMAC/`forward_auth`/`viewer_grants` 状态协调协议；Selkies WebRTC + UDP Mux（`30000–30991`）+ 强制自签 HTTPS；SQLite + SQLAlchemy + Alembic 持久层；已 `parked` 的多用户租约（`t0367`）、内置 Mihomo 托管（`t0172`）、站点经验子系统（`t0165`）|**彻底删除代码/配置/死契约/死测试残留**|
|**临时解决方案 / 过渡妥协**|`src/frontend/src/next_workbench/` 下的第二套平行原型前端 `CleanSlateApp`；`SettingsDialog.tsx` 从死页面 `SettingsPage.tsx` 寄生导入格式化函数；`build_desktop_app.py` 借壳读取死文件 `config/docker/api_runtime/requirements.txt` 并整拷宿主 `sys.base_prefix`；`cbrowser-agent` 之外另起 580 行 `scripts/import_chrome_to_container.py`；2,299 行离线一次性迁移管线常驻 `next_core/`|**优先删除与复用收口，其次模块化重构**|

______________________________________________________________________

## 二、最值得质疑的 5 个设计决策

### D1. 门禁硬编码「单测用例数下限棘轮」（`unit >= 580`），导致死代码与死测试互相锁死

- **位置**：`scripts/check_gate_count.py:12-18`、`docs/blueprint/testing.md:61-70`
- **事实证据**：实测当前 `tests/unit` 共收集 **821 个用例**，其中 \*\*34 个测试文件（共 313 个用例）\*\*完全不触达任何活跃生产模块（`next_core` / `agent_executor` / `chrome_exporter` / 桌面壳），100% 在测已废弃的旧模块与旧部署脚本（`udp_mux`、`edge_caddyfile`、`compose.yaml`、`deploy.sh`、`viewer_grants`、`cbrowser.domain` 等）。一旦删除这 313 个死测试，活跃单测数为 `821 - 313 = 508 < 580`，门禁直接判败。
- **架构后果**：防漏跑规则异化为阻碍净室收尾的死锁——为了保住 `580` 数字，34 个死单测不敢删，进而被其 `import` 的 36 个死后端模块、20+ 个死脚本、`compose.yaml` 与旧依赖全部被迫留在主干，甚至在 `67b25ab7`（2026-12-11）仍在耗费精力升级这批零生产使用的重依赖。
- **裁决状态**：已获准重定基线，随死测试清理同步校准为真实活跃用例水位。

### D2. 构建与依赖链「精神分裂」：Docker 镜像裸跑无锁 `pip install`，桌面包却塞入 109 个旧遗产包并漏声明必需的 `cryptography`

- **位置**：`pyproject.toml:11-46`、`config/docker/single_core/Dockerfile.core:22`、`config/docker/single_core/Dockerfile.zygote:44`、`scripts/build_desktop_app.py:41,115-139`、`scripts/generate_requirements.sh:26-30`
- **事实证据**：
    1. Python AST 全量导入扫描证明：全仓所有活跃后端、桌面端、CLI 与迁移脚本**仅导入 6 个第三方顶层包**：`['cloakbrowser', 'cryptography', 'geoip2', 'httpx', 'uvicorn', 'websockets']`。
    2. `Dockerfile.core` 与 `Dockerfile.zygote` 完全绕开 `uv.lock`，直接手写无版本上限/哈希锁的 `pip install "uvicorn[standard]>=0.34.0" "httpx[socks]>=0.27.0" "geoip2>=5.0.0"` 与 `"websockets>=14.0"`，直接违反 `docs/blueprint/conventions.md` §1 单一依赖真源规范。
    3. `scripts/build_desktop_app.py:41` 却把 `DEFAULT_REQUIREMENTS` 指向早已废弃的 `config/docker/api_runtime/requirements.txt`（109 行包），并在 `provision_python` 中整棵拷贝宿主 `sys.base_prefix`（连带宿主全局污染包），导致 `dist_native/CBrowser.app` 体积达 **110 MB**（`Contents/Resources/python` 占 **106 MB / 3,571 个文件**），其中仅 `sqlalchemy`（10 MB）、`pydantic_core`（4.4 MB）、`aiohttp`（2.1 MB）、`pydantic`（2.0 MB）、`alembic`（1.3 MB）、`greenlet`（1.2 MB）、`fastapi`（996 KB）、`docker`（632 KB）等零引用死包就超过 **26 MB**。
    4. **真实可靠性隐患（P1）**：活跃模块 `src/backend/cbrowser/engine_artifacts.py:469`（Ed25519 引擎制品验签）与 `src/backend/cbrowser/chrome_host_crypto.py:99`（Chrome Cookie/密码 AES-CBC 解密）均直接 `import cryptography`，但 `pyproject.toml` 与 `Dockerfile.core` **均未声明 `cryptography`**。当前桌面包仅靠拷贝开发者本机被污染的 `sys.base_prefix` 侥幸混入 `cryptography`；在任何干净 Python 前缀下构建，桌面首启下载引擎验签必崩。

### D3. 前端保留「未挂载平行应用」与「跨文件寄生死页面」，曾直接诱发线上功能缺失（`t0348` $\rightarrow$ `t0363`）

- **位置**：`src/frontend/clean_slate.html`、`src/frontend/vite.clean_slate.config.ts`、`src/frontend/src/next_workbench/*`、`src/frontend/src/features/settings/SettingsPage.tsx`、`src/frontend/src/features/settings/SettingsDialog.tsx:31`
- **事实证据**：
    1. 生产前端唯一入口为 `index.html` $\rightarrow$ `src/main.tsx` $\rightarrow$ `src/app/router.tsx`（`/settings` 已重定向至 `/`，真实设置入口为 `SettingsDialog.tsx`）。
    2. `SettingsDialog.tsx:31` 与 `SessionDetailsPanel.tsx` 仅为了一个 22 行纯函数 `formatFontSetDisplayName` 而 `import` 了 333 行的死页面 `SettingsPage.tsx`，使 264 行死组件留在生产 bundle 中并保留了 3 个单测文件——直接导致 `t0348` 把局域网访问开关误加进死页面 `SettingsPage.tsx` 且单测全绿，直到用户反馈 `t0363` 才补入 `SettingsDialog.tsx`。
    3. `src/next_workbench/` 中除 `NativeSurfaceCanvas.tsx` 与 `surface_canvas_decoder.ts` 被主应用 `SessionPage.tsx` 正式复用外，其余 6 个文件（`CleanSlateApp.tsx` 660L、`WorkbenchSessionPage.tsx` 403L、`api_client.ts` 316L、`EnvironmentsAndProxiesView.tsx` 266L、`streamed_workbench.ts` 256L、`main_clean_slate.tsx` 13L）是完全未挂载的第二套平行 React 应用，却在 `35a7eea6` 视觉深化时被无谓地全量重构。

### D4. 为去框架化在双巨石文件手写 3,422 行路由/解析器/流编码，并造成沙箱守护进程反向导入控制面

- **位置**：`src/backend/cbrowser/next_core/asgi_app.py`（1,356 行）、`src/backend/cbrowser/next_core/control_server.py`（2,066 行）、`src/backend/cbrowser/next_core/guest_daemon.py:37`、`schemas/openapi/cbrowser_v1.json`（12,945 行）
- **事实证据**：
    1. `asgi_app.py` 与 `control_server.py` 将 HTTP 路径字符串切分、`email.parser` multipart 解析、登录鉴权、集合筛选排序、代理探测、恢复点编排以及二进制 `CBSF/CBAU` 帧打包全部揉在两个超大文件内，同时手工双写维护 12,945 行 OpenAPI JSON。
    2. **模块依赖倒挂**：运行在隔离沙箱容器内的 `guest_daemon.py:37` 仅为了 `encode_audio_packet` 与 `encode_surface_packet` 两个二进制打包函数，直接 `from .control_server import encode_audio_packet, encode_surface_packet`，连带在每个浏览器沙箱进程启动时导入整个 2,066 行的控制面枢纽及其下游 `chrome_import`、`cdp_automation`、`proxy_url_parser`、`state_store`、`storage_cow` 模块树。

### D5. 容器形态与 macOS 原生桌面形态共享 CLI/前端，但宿主路径与能力边界未彻底收口

- **位置**：`src/backend/cbrowser/agent_executor/control_client.py:588-592`、`src/backend/cbrowser/agent_executor/cli.py:420`、`src/backend/cbrowser/next_core/docker_desktop_*.py`（1,852 行）
- **事实证据**：
    1. **桌面模式 `/exchange` 路径错位 bug**：`agent_executor/control_client.py:592` 在 `artifacts push` / `artifacts list` 中无条件硬编码返回 `"sandbox_path": f"/exchange/{subdir}/{name}"`。在 Docker 容器内 `/exchange` 是绑定挂载点；但在 macOS 桌面模式（`HostMacosSandboxBackend`）下，CloakBrowser 直接跑在宿主机，macOS 根目录只读且不存在 `/exchange`（真实路径位于 `~/Library/Application Support/cbrowser/artifacts/<profile_id>/exchange/...`），导致指向桌面端执行 `artifacts push` + `set_input_files` 必败。
    2. **CLI 悬空平台枚举**：`agent_executor/cli.py:420` 与 `assets/skills/cbrowser-agent/SKILL.md:59` 声明 `profiles create --os` 可选 `("windows", "macos", "linux")`，而 `next_core` 平台契约仅允许 `windows` 与 `macos`。

______________________________________________________________________

## 三、全仓具体问题与死资产核查清单（逐项定位）

### 3.1 零生产可达的后端死模块（36 个文件 / 7,078 行）

从 `cbrowser.next_core.cli`、`cbrowser.next_core.guest_daemon`、`cbrowser.next_core.docker_desktop_migration`、`cbrowser.agent_executor.cli`、`cbrowser.chrome_exporter` 及活跃脚本（`build_desktop_app.py`、`desktop_app.py`、`import_chrome_to_container.py`、`migrate_docker_to_desktop.py`）出发做 AST 传递闭包，以下 **36 个文件可达性为 0**（除 `cbrowser/font_sets/` 仍被离线字体夹具脚本 `scripts/import_font_set.py` / `check_font_sets.py` 与 `tests/unit/conftest.py` 调用外，其余 34 个文件完全可随旧测试一并删除）：

- **`src/backend/cbrowser/auth/`（4 文件 / 737 行，已被 `next_core/session_store.py` + `control_server.py` 替代）**：
    - `src/backend/cbrowser/auth/__init__.py`（6L）
    - `src/backend/cbrowser/auth/dependencies.py`（85L）
    - `src/backend/cbrowser/auth/rate_limiter.py`（94L）
    - `src/backend/cbrowser/auth/service.py`（552L，全仓唯一仍引用 `sqlalchemy` / `argon2` 的死模块）
- **`src/backend/cbrowser/domain/`（6 文件 / 1,789 行，已被 `next_core/state_store.py` + `identity_guard.py` + `proxy_url_parser.py` 替代）**：
    - `src/backend/cbrowser/domain/__init__.py`（0L）
    - `src/backend/cbrowser/domain/egress_observation.py`（54L）
    - `src/backend/cbrowser/domain/models.py`（1,301L，重度依赖 `pydantic`）
    - `src/backend/cbrowser/domain/profile_locale.py`（65L）
    - `src/backend/cbrowser/domain/proxy_endpoint.py`（343L）
    - `src/backend/cbrowser/domain/runtime_policy.py`（26L）
- **`src/backend/cbrowser/fingerprint_verification/`（6 文件 / 2,319 行，零生产/门禁调用）**：
    - `src/backend/cbrowser/fingerprint_verification/__init__.py`（35L）
    - `src/backend/cbrowser/fingerprint_verification/__main__.py`（4L）
    - `src/backend/cbrowser/fingerprint_verification/cli.py`（105L）
    - `src/backend/cbrowser/fingerprint_verification/comparator.py`（497L）
    - `src/backend/cbrowser/fingerprint_verification/consistency.py`（310L）
    - `src/backend/cbrowser/fingerprint_verification/probe_collector.py`（635L）
    - `src/backend/cbrowser/fingerprint_verification/tls_capture.py`（733L）
- **`src/backend/cbrowser/shared/` 下的 11 个旧跨容器协调模块（1,245 行）**（注：仅保留仍在使用的 `atomic_write.py`、`endpoints.py`、`error_response.py`）：
    - `src/backend/cbrowser/shared/agent_credentials.py`（38L）
    - `src/backend/cbrowser/shared/client_ip.py`（57L）
    - `src/backend/cbrowser/shared/delivery.py`（25L）
    - `src/backend/cbrowser/shared/egress.py`（531L）
    - `src/backend/cbrowser/shared/egress_plan.py`（199L）
    - `src/backend/cbrowser/shared/fencing.py`（29L）
    - `src/backend/cbrowser/shared/profile_locks.py`（55L）
    - `src/backend/cbrowser/shared/runtime_tuning.py`（34L）
    - `src/backend/cbrowser/shared/state_protocol.py`（108L，仅被门禁死检查 `export_state_protocol.py` 自嗨调用）
    - `src/backend/cbrowser/shared/storage_layout.py`（44L）
    - `src/backend/cbrowser/shared/viewer_grants.py`（125L）
- **顶层零可达单文件模块（6 文件 + 1 个常量寄生文件 / 609 行）**：
    - `src/backend/cbrowser/network_config_cli.py`（67L）
    - `src/backend/cbrowser/network_config.py`（130L，活代码 7 处导入**仅取整数 `DEFAULT_HTTPS_PORT = 56661`**，其余 129 行全死）
    - `src/backend/cbrowser/preview.py`（216L，已被 `guest_daemon.py` 与 `host_macos_backend.py` 内置截图替代）
    - `src/backend/cbrowser/runtime_event_log.py`（79L）
    - `src/backend/cbrowser/secret_files.py`（61L）
    - `src/backend/cbrowser/service_errors.py`（16L）
    - `src/backend/cbrowser/udp_mux.py`（40L，WebRTC UDP 端口范围遗产）
- **重复离线字体清单模块（2 文件 / 509 行）**：
    - `src/backend/cbrowser/font_sets/__init__.py`（29L）与 `manifest.py`（480L）：运行时字体封存已统一由 `next_core/storage_cow.py:SealedAssetVault` 承担，该包仅剩离线夹具脚本 `scripts/import_font_set.py`、`scripts/check_font_sets.py` 与 `tests/unit/conftest.py` 调用，可后续收敛至 `SealedAssetVault`。

### 3.2 废弃编排、坏死/僵尸脚本与无人消费的生成物

1. **旧六镜像编排与构建定义（14 个受跟踪文件）**：
    - `compose.yaml`（280L，现行唯一编排为 `compose.core.yaml`）
    - `install.sh`（5L，仅转发调用 `scripts/deploy.sh`）
    - `config/caddy/.gitkeep`
    - `config/docker/api_runtime/{Dockerfile,Dockerfile.dockerignore,requirements.txt}`
    - `config/docker/browser_runtime/{Dockerfile,Dockerfile.dockerignore,entrypoint.sh,requirements.txt}`
    - `config/docker/caddy_runtime/{Dockerfile,Dockerfile.dockerignore}`
    - `config/docker/automation_probe/{Dockerfile,Dockerfile.dockerignore}`
2. **执行即崩溃（`ModuleNotFoundError`）的 5 个坏死脚本（421 行）**：
    - `scripts/export_policy_agent_protocol.py`（68L，导入不存在的 `cbrowser.supervisor.policy_agent_protocol`）
    - `scripts/export_runtime_agent_protocol.py`（74L，导入不存在的 `cbrowser.runtime_agent.protocol`）
    - `scripts/export_stream_protocol.py`（64L，导入不存在的 `cbrowser.stream_agent.protocol`）
    - `scripts/export_supervisor_protocol.py`（64L，导入不存在的 `cbrowser.supervisor.protocol`）
    - `scripts/storage_migration.py`（151L，导入不存在的 `cbrowser.supervisor.storage_migration`）
3. **服务于已退役架构的 19 个僵尸运维/探针脚本（4,580 行）**：
    - `scripts/deploy.sh`（1,416L）、`scripts/restore_point.py`（867L，旧 SQLite 恢复点 CLI）、`scripts/steady_state_probe.py`（350L）、`scripts/automation_probe_evidence.py`（311L）、`scripts/check_edge_subnet.py`（271L）、`scripts/measure_steady_state.py`（233L）、`scripts/supervisor_readiness_probe.py`（191L）、`scripts/verify_image_packages.py`（177L）、`scripts/run_automation_probe.sh`（166L）、`scripts/service_readiness_probe.py`（144L）、`scripts/deploy_volume_ops.py`（140L）、`scripts/font_bundle.py`（113L）、`scripts/ensure_jpeginfo.py`（108L）、`scripts/db_inspect.py`（87L）、`scripts/export_state_protocol.py`（66L）、`scripts/build_images.sh`（65L，构建旧 4 镜像）、`scripts/db_backup.py`（55L）、`scripts/package_install.py`（51L）、`scripts/image_manifest.py`（50L）、`scripts/db_restore.py`（44L）。
4. **生成了却全仓 0 消费的 5 份 JSON Schema（2,784 行）**：
    - `schemas/runtime/agent_protocol.json`（550L）
    - `schemas/runtime/policy_agent_protocol.json`（260L）
    - `schemas/runtime/state_protocol.json`（269L）
    - `schemas/runtime/supervisor_protocol.json`（985L）
    - `schemas/stream/agent_protocol.json`（720L）
    - （注：`schemas/openapi/cbrowser_v1.json` 12,945L 与 `scripts/export_profile_field_classification.py` 87L 仍被前端类型与字段差异比对活跃消费，必须保留。）
5. **本机未跟踪历史运行残留（建议由清理流程或手工归档清理）**：
    - `config/deploy/releases/` 下堆积 **98 个**旧 `deploy.sh` 生成的历史 `.json`/`.env` 快照；`src/frontend/dist-clean-slate/` 未挂载构建产物。

### 3.3 前端死应用、寄生组件与孤儿代码（11 个生产文件 / ~2,260 行）

- **未挂载平行原型（保留同目录下的 `NativeSurfaceCanvas.tsx` 与 `surface_canvas_decoder.ts`）**：
    - `src/frontend/clean_slate.html`
    - `src/frontend/vite.clean_slate.config.ts`（32L）及 `src/frontend/package.json:13` 的 `build:clean-slate` 脚本
    - `src/frontend/src/next_workbench/CleanSlateApp.tsx`（660L）
    - `src/frontend/src/next_workbench/WorkbenchSessionPage.tsx`（403L）
    - `src/frontend/src/next_workbench/api_client.ts`（316L）
    - `src/frontend/src/next_workbench/EnvironmentsAndProxiesView.tsx`（266L）
    - `src/frontend/src/next_workbench/streamed_workbench.ts`（256L）
    - `src/frontend/src/next_workbench/main_clean_slate.tsx`（13L）
    - 对应平行原型测试：`src/frontend/src/next_workbench/next_frontend.test.tsx`、`streamed_workbench.test.ts`
- **寄生孤儿页面与彻底未引用文件**：
    - `src/frontend/src/features/settings/SettingsPage.tsx`（333L）：抽离 `formatFontSetDisplayName`（45–67 行）后，整页组件（69–333 行）与 `SettingsPage.test.tsx`、`SettingsPage.network.test.tsx` 可删除（核对保留 `a21_settings_contract.test.tsx` 对 `SettingsDialog` 的有效断言）。
    - `src/frontend/src/routes/PlaceholderPage.tsx`（11L，0 引用）
    - `src/frontend/src/features/browser-session/index.ts`（2L，0 引用）

### 3.4 死单测与零引用旧测试夹具（34 个单测文件 / 313 用例 + 10 个死夹具 / >11,500 行）

1. **34 个零活跃代码引用的旧架构单测文件（收集 313 个用例）**：
    `test_a14_secret_fd.py`、`test_a24_deploy_network_source.py`、`test_a25_compose_secret_mounts.py`、`test_a38_probe_evidence.py`、`test_browser_entrypoint.py`、`test_build_images.py`、`test_exit_reason_allowlist.py`、`test_font_bundle.py`、`test_image_manifest.py`、`test_preview.py`、`test_shared_viewer_grants.py`、`test_supervisor_agent_credentials.py`、`test_t034_dependency_lock.py`、`test_t034_runtime_paths.py`、`test_t041_font_hygiene.py`、`test_t044_verify_image_packages.py`、`test_t045_e2e_host_port_allocation.py`、`test_t051_deploy_scripts.py`、`test_t052_egress_observation.py`、`test_t052_proxy_link.py`、`test_t053_profile_locale.py`、`test_t054_check_edge_subnet.py`、`test_t054_compose_deploy_structure.py`、`test_t054_deploy_network_config.py`、`test_t054_network_config_cli.py`、`test_t054_no_default_port_literal.py`、`test_t062_shared_rules.py`、`test_t064_edge_caddyfile.py`、`test_t066_deploy_restore_point_wiring.py`、`test_t083_service_readiness_probe.py`、`test_t083_steady_state_probe.py`、`test_t113_steady_state_measurement.py`、`test_t118_geoip_reader_lifecycle.py`、`test_udp_mux_bounds.py`（另含辅助死夹具 `tests/unit/policy_agent_test_support.py` 120L、`tests/unit/data/t056_fresh_schema_before.txt`）。
2. **`tests/fixtures/` 下的废弃探针夹具（逾 11,500 行）**：
    - `tests/fixtures/automation_probe/`（3,675L，0 引用）
    - `tests/fixtures/supervisor_recovery_probe/`（3,573L，0 引用）
    - `tests/fixtures/gateway_probe/`（2,639L，仅被 2 个旧路径/脱敏单测导入常量，可内联后整目录移除）
    - `tests/fixtures/runtime_probe/`（495L，仅被废弃 `run_automation_probe.sh` 引用）
    - `tests/fixtures/frontend_probe/`（433L，0 引用）
    - `tests/fixtures/frontend_app_probe/`（384L，0 引用）
    - `tests/fixtures/stream_probe/`（214L，0 引用）
    - `tests/fixtures/supervisor_resource_probe/`（167L，0 引用）
    - `tests/fixtures/docker_doubles.py`（112L，0 引用）
    - `tests/fixtures/supervisor_container_probe/`（空目录）

### 3.5 活跃代码内部重复、隐性缺陷与文档契约漂移

1. **4 套 Python 控制面 HTTP 客户端重复**：`agent_executor/control_client.py`（660L）、`chrome_exporter.py`、`scripts/import_chrome_to_container.py`（580L，重复实现口令登录/CSRF/按名查找/轮询）、`scripts/import_mihomo_proxies.py`（第 21 行 `DEFAULT_API_BASE = "https://127.0.0.1:56661"` 仍为旧 HTTPS 协议，现行默认已是明文 `http://127.0.0.1:56661`）。
2. **5 套手写 CDP WebSocket JSON-RPC 传输重复**：分别位于 `agent_executor/transport.py`、`next_core/chrome_import_cdp.py`、`next_core/guest_daemon.py`、`next_core/host_macos_backend.py`、`next_core/cdp_automation.py`。
3. **2,299 行离线一次性迁移管线常驻 `next_core/`**：`next_core/migration_pipeline.py`（447L，SQLite $\rightarrow$ WAL）+ `next_core/docker_desktop_{migration,source,staging}.py`（1,852L，Docker $\rightarrow$ Desktop），占核心包体积 12.9%。
4. **7 处权威文档与现行代码事实冲突**：
    - `README.md:3` 链接 `[简体中文](README_cn.md)` 大小写拼写错误（实际文件为 `README_CN.md`，大小写敏感环境 404）。
    - `AGENTS.md`、`README.md`、`README_CN.md`、`docs/blueprint/architecture.md` 开篇仍将系统单一定义为「以 Google Chrome 作为唯一官方外部标签页客户端的单机 Docker 系统」，遗漏长期并存的 macOS 原生桌面端 `CBrowser.app` 与局域网监听能力。
    - `pyproject.toml:4` 项目描述仍写着 `"with WebRTC display"`。
    - `docs/blueprint/conventions.md` §1/§2 仍将 `generate_requirements.sh` 多组导出与 `schemas/runtime/state_protocol.json` 列为现行契约权威。
    - `docs/specs/access_control.md` §1.1 规定口令缺失绝不自动生成（桌面模式 `desktop_runtime.py` 首启自动生成 `0600` 本地凭据）。
    - `docs/specs/profile_management.md` 规定 `display_number` 永不复用（`t0366` 已改为取最小未用正整数）。
    - `docs/blueprint/frontend.md` 规定环境列表工具栏提供「从 Chrome 导入」（`t0368` 已裁决容器 Web UI 隐藏、仅桌面 APP 显示）。

______________________________________________________________________

## 四、推荐分批执行路线（按「先删后改、风险由低到高」排序）

|批次|主题|核心动作|影响面与回滚保障|
|---|---|---|---|
|**S1**<br>（首刀推荐）|**依赖与构建真源收敛 + `CBrowser.app` 瘦身排雷**|1. `pyproject.toml` 收敛为单一真实核心依赖（`uvicorn[standard]`、`httpx[socks]`、`geoip2`、`websockets`、显式补齐 `cryptography`），剔除 `sqlalchemy`/`alembic`/`aiosqlite`/`fastapi`/`pydantic`/`aiohttp`/`docker`/`argon2-cffi` 等僵尸组。<br>2. `Dockerfile.core`、`Dockerfile.zygote` 与 `build_desktop_app.py` 统一消费锁定的精简依赖清单，`build_desktop_app.py` 停止把宿主污染 `site-packages` 与 109 个旧包塞进 `.app`。<br>3. 移除 `run_gates.sh` 中的 `export_state_protocol.py` 与旧镜像包校验，删除 5 个 `export_*_protocol.py` 与 5 份无人消费的 `schemas/{runtime,stream}/*.json`（2,784L）。|API/WS/数据卷 0 变动；修复干净环境缺 `cryptography` 崩溃隐患；桌面包预计净减 ~25–30 MB 死包；单分支独立提交可一键 `git revert`。|
|**S2**|**前端平行死应用与寄生 `SettingsPage` 清理**|1. 将 `formatFontSetDisplayName` 抽入 `features/settings/font_set_display.ts`，删除 `SettingsPage.tsx` 死组件及死测试。<br>2. 删除 `clean_slate.html`、`vite.clean_slate.config.ts`、`PlaceholderPage.tsx`、`browser-session/index.ts` 及 `next_workbench/` 下 6 个未挂载原型文件（完整保留 `NativeSurfaceCanvas.tsx` 与 `surface_canvas_decoder.ts`），同步校准前端测试计数基线。|用户可达路由与视觉交互 0 变动；根除把新功能误写进死页面的隐患。|
|**S3**|**整块清退旧架构死模块、死脚本与 313 个死单测**|1. 将 `DEFAULT_HTTPS_PORT = 56661` 内聚进 `next_core`，删除 34 个后端零可达 `.py` 模块、`compose.yaml`、`install.sh`、4 个旧 Dockerfile 目录、`config/caddy` 及 `deploy.sh` 等 ~20 个死运维脚本。<br>2. 删除 34 个纯旧架构单测（313 个死用例）与 10 个废弃 `tests/fixtures/*` 探针，**按已授权裁决同步重定 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` 的 `unit` 最小用例基线**；顺手修正 `import_mihomo_proxies.py` 默认 `http://`。|全仓净减逾 23,000 行历史噪音，单测收集与执行显著提速，现行单核双镜像与桌面运行态 0 影响。|
|**S4**|**宿主 CLI 收口、桌面 `/exchange` 修复与文档对齐**|1. 将 `scripts/import_chrome_to_container.py` 的按名定位与等待终态能力合入 `cbrowser-agent chrome-import`。<br>2. 修复桌面模式下 `artifacts push/list` 硬编码 `/exchange` 路径，移除 CLI `--os linux` 无效枚举。<br>3. 统一修正 `AGENTS.md`、`README*.md`（含 `README_CN.md` 大小写链接）、`docs/blueprint/*` 与 `docs/specs/*` 的 7 处漂移。|打通桌面模式文件推送契约，消除 CLI 与脚本双栈维护。|
|**S5**|**单核内部解耦重构**|1. 将 `CBSF/CBAU` 二进制编解码从 `control_server.py` 迁回 `surface_stream.py`，解除 `guest_daemon.py` 对 2,066 行控制面的反向依赖。<br>2. 按领域路由表拆分 `asgi_app.py` + `control_server.py`，抽取统一轻量 CDP JSON-RPC 客户端并将离线迁移模块迁出核心热路径。|保持 REST/SSE/WS 与 OpenAPI 契约 100% 兼容，显著降低核心模块认知与修改成本。|
