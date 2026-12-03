# 净室重构交付与独立验收交接手册

> 本文档供负责测试、数据迁移与切流上线的验收工程师直接按步骤执行。

## 1. 已交付代码与模块全景

分支 `refactor/clean-slate-core` 已完成全栈净室重构代码与自动化测试套件编写，核心落点如下：

|层级|目录或文件|核心职责与覆盖范围|
|---|---|---|
|**单中枢后端内核**|`src/backend/cbrowser/next_core/`|内存权威状态图与 CRC32 追加写日志、写时复制瞬时快照与一次性封存资产库、四合一持久化意图引擎、预热沙箱母体协调器、16 项防关联与生命周期护栏、四格式代理链接解析与测速、CRX2/CRX3/ZIP 受管扩展与归档库、CDP 防重绑定围栏、单进程纯 ASGI 服务及二进制脏区帧编解码|
|**极简前端与原生画布**|`src/frontend/src/next_workbench/`|服务端增量视图订阅存储、无嵌套第三方框架的原生 `CBSF` 二进制脏区解码画布、1–6 自由分屏与全屏专注工作台、三级剪贴板隐私门控、跨区身份矛盾实时预警条、双模式防封号克隆弹窗、四维代理故障徽标与写时复制时光机恢复面板|
|**双镜像容器栈**|`config/docker/single_core/` 与 `compose.clean_slate.yaml`|将原 6 镜像 / 4 常驻服务 + 每环境 3 容器收敛为 `Dockerfile.core`（单中枢）+ `Dockerfile.zygote`（预热沙箱母体）+ 全局单一受管网桥|
|**安全切流与瘦身工具**|`scripts/cutover_clean_slate.py`|提供代码减半行数审计（`audit-loc`）、第一步存量离线封存校验（`seal-legacy`）、第六步确定性无损迁入（`migrate-seal`）以及强制绑定封存凭证的旧代码物理清理（`prune-legacy`）|
|**多级自动化测试**|`tests/unit/`、`tests/integration/`、`tests/e2e/` 与 `src/frontend/src/next_workbench/*.test.*`|覆盖全部 16 项边界条件、断电半截日志恢复、存量库无损迁入、单中枢 HTTP/SSE/二进制 WebSocket 全链路、前端同源安全与分屏交互及真实容器隔离验证|

## 2. 验收执行步骤

### 2.1 拉取分支并执行后端单元与集成测试

在具备项目 Python 环境的机器上执行：

```bash
git fetch origin
git checkout refactor/clean-slate-core
PYTHONPATH=src/backend:. pytest -v \
  tests/unit/test_next_core.py \
  tests/unit/test_next_core_subsystems.py \
  tests/unit/test_cutover_clean_slate.py \
  tests/integration/test_next_core_asgi_lifecycle.py
```

### 2.2 执行前端类型检查、设计语义门禁与组件单测

```bash
npm run design:lint --prefix src/frontend
npm test --prefix src/frontend -- src/next_workbench
```

### 2.3 审计代码规模削减比例（验证减半指标）

运行内置源码行数审计命令，验证退役旧分布式与流媒体兼容目录可削减超过 55% 的总代码量：

```bash
PYTHONPATH=src/backend python3 scripts/cutover_clean_slate.py audit-loc --require-half
```

### 2.4 存量生产数据离线封存、迁入与旧代码物理清退

在正式停机切换本机实例时，严格按「先封存校验、再无损迁入、最后清理旧目录」的强制顺序执行（未提供校验通过的封存目录时，`prune-legacy` 会直接拒绝删除任何文件）：

```bash
# 1. 停止旧容器栈后，封存原 SQLite 数据库与全部浏览器用户目录并生成逐文件 SHA-256 清单
PYTHONPATH=src/backend python3 scripts/cutover_clean_slate.py seal-legacy \
  --legacy-db /path/to/legacy/cbrowser.db \
  --legacy-profiles /path/to/legacy/profiles \
  --output .scratch/verified_legacy_seal

# 2. 将封存数据通过写时复制无损导入新单中枢数据根目录
PYTHONPATH=src/backend python3 scripts/cutover_clean_slate.py migrate-seal \
  --seal-dir .scratch/verified_legacy_seal \
  --target-data-root .scratch/next_data_root

# 3. 验收通过后，凭已校验封存目录物理移除旧分布式与第三方流媒体冗余目录
PYTHONPATH=src/backend python3 scripts/cutover_clean_slate.py prune-legacy \
  --confirm-verified-seal .scratch/verified_legacy_seal
```

### 2.5 双镜像构建与真实容器端到端验收

```bash
docker build -f config/docker/single_core/Dockerfile.core -t cbrowser-core:clean-slate .
docker build -f config/docker/single_core/Dockerfile.zygote -t cbrowser-zygote:clean-slate .
CBROWSER_RUN_E2E=1 CBROWSER_ZYGOTE_IMAGE=cbrowser-zygote:clean-slate \
  PYTHONPATH=src/backend pytest -v tests/e2e/test_clean_slate_container_e2e.py
```
