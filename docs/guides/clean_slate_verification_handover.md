# 净室重构交付与独立验收交接手册

> 本文档供负责测试、数据迁移与切流上线的验收工程师直接按步骤执行。

## 1. 已交付代码与模块全景

主干分支 `main` 已完成全栈净室单中枢重构代码、真实容器驱动、无损迁移管线与多级自动化测试套件，核心落点如下：

|层级|目录或文件|核心职责与覆盖范围|
|---|---|---|
|**单中枢后端内核**|`src/backend/cbrowser/next_core/`|内存权威状态图与 CRC32 追加写日志、持久化自动化令牌、写时复制瞬时快照与一次性封存资产库、四合一持久化意图引擎、预热沙箱母体协调器、真实 `DockerSandboxBackend` 与容器内 `guest_daemon`（Xvfb/libX11 脏区差量采集、纯 Python PNG 预览、`/proc/<pid>/io` 写入静默、GTK3 上传书签、`nft -f` 原子规则加载）、16 项防关联与生命周期护栏、真实 `httpx` 四格式代理探测与 GeoIP 解析、CRX2/CRX3/ZIP 受管扩展与归档库、CDP 防重绑定 WebSocket 围栏、单进程 HTTPS ASGI 服务（全量 CRUD、长连接 SSE、二进制 `CBSF` 流、静态 SPA 托管）与统一 CLI|
|**极简前端与原生画布**|`src/frontend/src/next_workbench/`|服务端增量视图订阅存储、无嵌套第三方框架的原生 `CBSF` 二进制脏区解码与实时 WebSocket 画布（锁定远端物理分辨率的坐标映射）、1–6 自由分屏（拖拽交换、环境快速切换、键盘分屏比例、零卸载全屏专注、300px 一键复制详情抽屉）、三级剪贴板隐私门控、跨区身份矛盾实时预警条、双模式防封号克隆弹窗、四维代理故障徽标、写时复制时光机恢复面板及完整单中枢应用壳 `CleanSlateApp`（独立零 Selkies 构建入口 `build:clean-slate`）|
|**双镜像容器栈**|`config/docker/single_core/` 与 `compose.clean_slate.yaml`|将原 6 镜像 / 4 常驻服务 + 每环境 3 容器收敛为 `Dockerfile.core`（单中枢 HTTPS 服务 + 内嵌零 Selkies 前端）+ `Dockerfile.zygote`（预热 Xvfb/Openbox/`nftables`/`guest_daemon` 沙箱母体）+ 全局单一受管网桥，均配严格白名单 `.dockerignore`|
|**安全切流与瘦身工具**|`scripts/cutover_clean_slate.py`|提供代码减半行数审计（`audit-loc`）、第一步存量离线封存校验（`seal-legacy`，支持数据库/用户目录/字体/扩展/产物）、第六步全表全字段确定性无损迁入（`migrate-seal`，对齐真实 ORM schema 含 `proxy_egress_observations` 与自动化令牌）以及强制绑定封存凭证的旧代码物理清理（`prune-legacy`）|
|**多级自动化测试**|`tests/unit/`、`tests/integration/`、`tests/e2e/` 与 `src/frontend/src/next_workbench/*.test.*`|覆盖全部 16 项边界条件、断电半截日志恢复、真实 SQLAlchemy ORM 全表无损封存迁移、单中枢全量 HTTP CRUD/长连接 SSE/二进制 CBSF WebSocket/受控 CDP WebSocket、前端同源安全与组件交互，以及真实双镜像容器 E2E（fontconfig 零泄露、Xvfb 实时 `CBSF` + 静止零帧、`nftables` 实拦截、HTTPS 单中枢全链、`DockerSandboxBackend` 实时流与单网桥不变量）|

## 2. 验收执行步骤

### 2.1 执行后端单元、集成与仓库卫生测试

在仓库根目录执行：

```bash
.venv/bin/pytest -v \
    tests/unit/test_next_core.py \
    tests/unit/test_next_core_subsystems.py \
    tests/unit/test_cutover_clean_slate.py \
    tests/integration/test_next_core_asgi_lifecycle.py \
    tests/unit/test_repo_hygiene.py \
    tests/unit/test_t051_generation_hygiene.py
```

### 2.2 执行前端设计语义门禁、类型检查、组件单测与零 Selkies 独立构建

```bash
npm run design:lint --prefix src/frontend
npm run design:check --prefix src/frontend
npm test --prefix src/frontend -- src/next_workbench
npm run build:clean-slate --prefix src/frontend
```

### 2.3 审计代码规模削减比例（验证减半指标）

运行内置源码行数审计命令，验证退役旧分布式与流媒体兼容目录可削减超过 55% 的总代码量：

```bash
PYTHONPATH=src/backend python3 scripts/cutover_clean_slate.py audit-loc --require-half
```

### 2.4 双镜像构建与真实容器端到端验收

先完成 `npm run build:clean-slate --prefix src/frontend` 生成零 Selkies 前端产物，再构建双镜像并运行隔离容器 E2E（使用独立测试前缀与网桥，不干扰宿主机现有运行实例）：

```bash
docker build -f config/docker/single_core/Dockerfile.core -t cbrowser-core:clean-slate .
docker build -f config/docker/single_core/Dockerfile.zygote -t cbrowser-zygote:clean-slate .
CBROWSER_RUN_E2E=1 \
    CBROWSER_CORE_IMAGE=cbrowser-core:clean-slate \
    CBROWSER_ZYGOTE_IMAGE=cbrowser-zygote:clean-slate \
    .venv/bin/pytest -v tests/e2e/test_clean_slate_container_e2e.py
```

### 2.5 存量生产数据离线封存、迁入与旧代码物理清退（正式停机窗口）

在正式停机切换本机生产实例时，严格按「先停止旧实例、再封存校验、再无损迁入、验证通过后最后清理旧目录」的强制顺序执行（未提供校验通过的封存目录时，`prune-legacy` 会直接拒绝删除任何文件）：

```bash
# 1. 停止旧容器栈后，封存原 SQLite 数据库、浏览器用户目录与平台字体目录并生成逐文件 SHA-256 清单
PYTHONPATH=src/backend python3 scripts/cutover_clean_slate.py seal-legacy \
    --legacy-db /path/to/legacy/cbrowser.db \
    --legacy-profiles /path/to/legacy/profiles \
    --legacy-fonts /path/to/legacy/fonts \
    --output .scratch/verified_legacy_seal

# 2. 将封存数据通过写时复制无损导入新单中枢数据根目录（自动封存字体至 vault）
PYTHONPATH=src/backend python3 scripts/cutover_clean_slate.py migrate-seal \
    --seal-dir .scratch/verified_legacy_seal \
    --target-data-root .scratch/next_data_root

# 3. 切流并验收全部环境登录态正常后，凭已校验封存目录物理移除旧分布式与第三方流媒体冗余目录
PYTHONPATH=src/backend python3 scripts/cutover_clean_slate.py prune-legacy \
    --confirm-verified-seal .scratch/verified_legacy_seal
```
