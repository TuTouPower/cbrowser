# 单核架构交付与独立验收手册

本文档供测试与部署验收人员按步骤核验现行单核双镜像架构的代码门禁、前端产物与容器端到端行为。日常容器运维参数以 [容器化部署与运维手册](../../DOCKER_DEPLOYMENT.md) 为权威。

## 1. 模块全景与覆盖范围

|层级|目录或文件|核心职责与覆盖范围|
|---|---|---|
|**单核后端内核**|`src/backend/cbrowser/next_core/`|内存权威状态图与 CRC32 追加写日志（`state_store.py`）、独立 `0600` 持久化管理员会话（`session_store.py`）、写时复制瞬时恢复点与不可变封存资产库（`storage_cow.py`）、异步并发意图引擎（`intent_engine.py`）、沙箱协调器与 `DockerSandboxBackend`、容器内 `guest_daemon`（Xvfb/libX11 脏区采集、纯 Python PNG 预览、GTK3 上传书签）、表级 `nftables` 出站规则（`linux_sandbox_driver.py`）、生效时区解析与防关联护栏（`identity_guard.py`）、四格式代理探测与回环改写（`proxy_url_parser.py`）、CRX2/CRX3/ZIP 扩展与交换文件目录、受控 CDP WebSocket 围栏，以及默认明文 HTTP（可选内置 TLS）的单进程 ASGI 服务与 CLI|
|**前端与原生表面流画布**|`src/frontend/src/`|同源类型安全 API 客户端与增量 SSE 水位同步、原生 `CBSF/CBAU` 二进制 WebSocket 画布（`next_workbench/NativeSurfaceCanvas.tsx`）、1–6 窗统一工作台（`UnifiedWorkbench`）、视口滚动隔离与常驻 `CollectionPagination`（`20 / 50 / 100 / 200` 条/页）、环境与代理多维筛选排序、代理下拉实时延迟/错误展示，以及纯离线单页构建链（`npm --prefix src/frontend run build`）|
|**双镜像容器栈**|`config/docker/single_core/` 与 `compose.core.yaml`|`Dockerfile.core`（默认容器 `8080` 明文 HTTP 服务 + 内嵌前端静态包，`stop_grace_period: 60s`）与 `Dockerfile.zygote`（预热 Xvfb/Openbox/PulseAudio/`nftables`/`guest_daemon` 沙箱母体）加单一受管网桥 `cbrowser-core-net`，均配白名单 `.dockerignore`|
|**多级自动化测试**|`tests/unit/`、`tests/integration/`、`tests/e2e/` 与 `src/frontend/src/**/*.test.*`|覆盖状态机边界、断电尾帧 WAL 恢复、单核全路由 HTTP/SSE/`CBSF`/`CBAU`/CDP 生命周期、前端设计门禁与交互，以及双镜像真实容器 E2E|

## 2. 验收执行步骤

**前置条件**：工作目录为仓库根目录；本机已准备 Python 3.15 测试环境（含 `scripts/gate-requirements.txt` 依赖）与 Node.js 26 LTS（`>=26.0.0 <27`），执行 2.3 节容器 E2E 时另需运行中的 Linux Docker daemon（或 macOS OrbStack）。一键全量门禁可直接执行 `scripts/run_gates.sh`（详见 [测试门禁规范](../blueprint/testing.md)）。

### 2.1 执行后端单元、集成与仓库卫生测试

```bash
PYTHONPATH=src/backend python3 -m pytest -v \
    tests/unit/test_next_core.py \
    tests/unit/test_next_core_subsystems.py \
    tests/unit/test_t120_persistent_admin_sessions.py \
    tests/unit/test_t126_http_deploy_and_cookie_security.py \
    tests/unit/test_t127_running_exact_collection.py \
    tests/unit/test_t129_direct_dns_and_effective_timezone.py \
    tests/unit/test_t130_collection_filters_sort_and_pagesize.py \
    tests/integration/test_next_core_asgi_lifecycle.py \
    tests/integration/test_t120_asgi_persistent_sessions.py \
    tests/unit/test_repo_hygiene.py \
    tests/unit/test_t051_generation_hygiene.py
```

- **成功判据**：全部用例返回 `PASSED`，退出码为 `0`。

### 2.2 执行前端设计语义门禁、类型检查、组件单测与生产构建

```bash
npm --prefix src/frontend run check:api
npm --prefix src/frontend run design:lint
npm --prefix src/frontend run design:check
npm --prefix src/frontend test
npm --prefix src/frontend run build
```

- **成功判据**：`design:lint` 输出 `0 errors, 0 warnings`，Vitest 全绿，`postbuild` 的 `verify:dist` 校验通过并产出完整的 `src/frontend/dist`。

### 2.3 双镜像构建与真实容器端到端验收

先完成 2.2 节 `npm --prefix src/frontend run build` 生成 `src/frontend/dist`，再构建双镜像并运行隔离容器 E2E（测试使用独立前缀与临时卷，不干扰宿主机现有实例；失败或中断时测试夹具自动回收自有容器）：

```bash
docker build -f config/docker/single_core/Dockerfile.core -t cbrowser-core:2.0.0 .
docker build -f config/docker/single_core/Dockerfile.zygote -t cbrowser-zygote:2.0.0 .
CBROWSER_RUN_E2E=1 \
    CBROWSER_CORE_IMAGE=cbrowser-core:2.0.0 \
    CBROWSER_ZYGOTE_IMAGE=cbrowser-zygote:2.0.0 \
    PYTHONPATH=src/backend:tests/fixtures python3 -m pytest -v tests/e2e/test_clean_slate_container_e2e.py
```

- **成功判据**：字体隔离、`CBSF/CBAU` 表面流、`nftables` 出站控制、跨容器重建持久化会话及单网桥不变量用例全部返回 `PASSED`。
