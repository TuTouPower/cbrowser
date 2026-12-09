# 测试

cbrowser 质量门禁与测试契约规范。章节名 `verification_policy` / `verification_notes` / `doctor_cmd` / `test_cmd` / `blackbox_verify` 是 preflight 与 skill 的机械锚点，不得改名；命令写在对应章节的代码块内，严格按 Bash 的 `-e -o pipefail` 执行。

## verification_policy

project_configured

## verification_notes

当前项目采用围绕单核双镜像架构（`next_core` + React 19 前端）的多层自动化门禁体系：

1. **模板与工作流工具链契约（`contract`）**：运行 `.repo_template/tests`（带 `-m contract` 标记），校验 task 状态机、spec front matter、文档结构与仓库清理规则。
2. **契约防漂移与依赖锁检查（`protocol_drift_check` / `requirements_check`）**：运行 `scripts/export_state_protocol.py --check`、`npm --prefix src/frontend run check:api` 与 `bash scripts/generate_requirements.sh --check`，确保状态协议 JSON Schema、前端 OpenAPI 生成类型（`cbrowser_v1.d.ts`）及各依赖组导出文件与 `uv.lock` 无漂移。
3. **后端单元与集成测试基线（`unit` / `integration`）**：运行 `tests/unit` 与 `tests/integration`（分 `-m "not serial"` 多进程并行与 `-m "serial"` 单进程两阶段执行并合并 JUnit），覆盖 `AuthoritativeStateStore` WAL 恢复、写时复制快照、持久化管理员会话、HTTP 默认部署与动态安全 Cookie、回环代理改写、表级 `nftables` 规则与生效时区解析、受管扩展与 Artifact 对账、集合筛选/排序/分页、桌面首启引擎缓存与预览采集持久化（`tests/unit/test_t0357_desktop_preview_engine.py`）及仓库路径/代际卫生守卫。
4. **前端设计系统、严格类型、组件单测与离线生产构建（`design_lint` / `design_check` / `frontend_test` / `frontend_build`）**：
    - 宿主构建固定 Node 26 LTS（`.mise.toml` 固定 `26.13.0`，`engines.node=">=26.0.0 <27"`），`pretest` 与 `build` 首步执行 `node scripts/check_node.mjs` 校验版本。
    - `npm --prefix src/frontend run design:lint` 执行 `DESIGN.md` 官方 lint 及源码颜色字面量、默认调色板类与非 token 尺寸类零豁免扫描；`design:check` 校验 `design_tokens.css` 与品牌图标产物新鲜度。
    - `npm --prefix src/frontend test` 先执行 `test:types`（`tsconfig.test.json`，含 `noUncheckedIndexedAccess`），再运行 Vitest 5 套件；`npm --prefix src/frontend run build` 纯离线产出单页包并经 `scripts/verify_frontend_dist.py --check-freshness` 校验产物完整性。
5. **双镜像容器与真实浏览器端到端验证（`e2e`）**：在具备 Linux Docker daemon 与同机无头 Google Chrome 的环境下运行 `tests/e2e/test_clean_slate_container_e2e.py` 与 `tests/e2e/test_p192_real_browser_ui_e2e.py`，验证真实 `cbrowser-core` + `cbrowser-zygote` 容器拓扑、字体隔离、`CBSF/CBAU` 表面流、`nftables` 拦截、跨容器重建持久化会话与前端真实页面交互。
6. **Spike 目录只读与环境豁免规则**：
    - 严禁就地修改或运行 `docs/spikes/` 中状态为 `completed` 或 `superseded` 的实验代码；复现探针须先复制到专属 `.scratch/<probe_name>/` 目录并使用独立防冲突容器前缀，执行后完整清理临时容器、网络与卷。
    - 环境基准为个人开发机 macOS Apple Silicon + OrbStack Linux `aarch64`（10 CPU / 约 15.66 GiB 容器内存配额，CPU 纯软件渲染编码）；公网穿透可达性与原生 Linux `x86_64` 物理机运行验证正式记为 `NOT_RUN / USER_WAIVED`。

## doctor_cmd

环境前置检查：模板契约测试可正常收集，且 `md_kx` 在 `PATH` 中可用（预览图像校验与表面流编解码均为纯进程内实现，不依赖外部二进制工具；doctor 阶段不联网、不执行系统安装）。

```bash
export TMPDIR="$(mktemp -d)"
mkdir -p "$TMPDIR"
pytest .repo_template/tests -q --collect-only -m contract
command -v md_kx
```

## test_cmd

本仓不使用 GitHub Actions CI。日常全量门禁的唯一入口为 `scripts/run_gates.sh`；下方代码块中的模板契约命令为模板门禁锚点，完整验收执行 `scripts/run_gates.sh`。

```bash
pytest .repo_template/tests -q -m contract
# 全量门禁：scripts/run_gates.sh
```

## blackbox_verify

真实 Docker 容器与无头 Chrome 黑盒验收通过同一入口开启 `CBROWSER_RUN_E2E=1` 执行；缺少必需镜像、缓存或宿主机无头浏览器时在单进程收集预检阶段立即失败并列出缺项，不得静默降级为跳过。

```bash
CBROWSER_RUN_E2E=1 scripts/run_gates.sh
```

设置 `CBROWSER_GATE_EVIDENCE_DIR=<dir>` 运行 `scripts/run_gates.sh` 时启用证据归档模式：后端组与前端组并发执行、逐 suite 记录脱敏日志（`scripts/redact_evidence.py`）、JUnit XML 与退出码，汇总生成 `<dir>/manifest.json`（任一 suite 非零则总退出码非零）。

## gate_timeout_seconds

1800

## 门禁最小用例数基线与并发锁机制

1. **最小收集用例数守卫（`scripts/check_gate_count.py`）**：每个测试 suite 完成后自动核对实际收集并执行的用例数，低于以下审定下限时立即判门禁失败（测试集合增删时须同步更新 `scripts/check_gate_count.py` 与本表，严禁通过调低阈值掩盖漏跑）：

|suite|最小用例数|计数来源|
|---|---|---|
|`contract`|389|pytest JUnit `testcase` 计数|
|`unit`|580|并行与 `serial` 两阶段合并 JUnit|
|`integration`|3|并行与 `serial` 两阶段合并 JUnit|
|`frontend_test`|800|Vitest JSON `numTotalTests`|
|`e2e`|7|并行与 `serial` 两阶段合并 JUnit（`CBROWSER_RUN_E2E=1` 时必跑）|

2. **共享门禁环境与容器租约回收**：
    - `scripts/gate_run.py` 使用 `fcntl.flock` 协调共享门禁虚拟环境（`.scratch/gate_venv`，按 `scripts/gate-requirements.txt` 哈希戳复用）与当前工作树构建产物独占锁。
    - 门禁启动与信号退出统一调用 `scripts/gate_container_cleanup.py`，仅按 `com.cbrowser.gate-run` 标签与已结束本地文件租约清理测试容器、网络与命名卷，不触碰活跃租约或正式部署实例。
3. **OpenAPI 与生成类型同步**：
    - 前端 API 类型由 `npm --prefix src/frontend run generate:api` 从 `schemas/openapi/cbrowser_v1.json` 生成，并由 `npm --prefix src/frontend run check:api` 在 `protocol_drift_check` 中逐字节比对；变更公开接口形状时须同步更新 `schemas/openapi/cbrowser_v1.json` 并重新执行 `generate:api`。

详细门禁行为契约见 [门禁与验证体系规约](../specs/gate_verification.md)，单核交付独立验收步骤见 [单核架构交付与独立验收手册](../guides/clean_slate_verification_handover.md)。

4. **Chrome 导入 UI 与真机回归（t0353）**：
    - 前端 Vitest 覆盖一次性令牌/命令生成、非安全上下文复制门控、绑定来源与按类型计数、跨平台风险提示、解绑确认与 SSE 缓存刷新；`design:lint`、`design:check`、`check:api` 零告警。
    - 黑盒回归使用真实 macOS Chrome 158 测试 profile 与真实引擎完成新建/写入已有环境导入，断言 Cookie 请求头、Domain/Path/过期语义、`localStorage`、`IndexedDB`、书签、历史与密码存在，源 Chrome 零修改、另一环境不可见，且状态库/日志/临时目录/Artifact 无明文凭据；证据见 `docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/evidence/verification.txt`。

## macOS 桌面应用 GUI 端到端与并存回退验证（`t0359`）

1. **构建与安装校验（自动化单元测试）**：`tests/unit/test_t0349_desktop_build.py` 与 `tests/unit/test_t0349_desktop_install.py` 覆盖 `CBrowser.app` 打包布局、`desktop_build.json` 版本戳、`/Applications/CBrowser.app` 符号链接安装/原子替换/`--force`/真实包保护及仅删链接保留用户数据语义（`scripts/run_gates.sh` 默认包含）。

2. **真机 GUI E2E（OMS `[deploy]` 手动/技能验收前置）**：

    - 需本机已授予 OMS 桌面驱动（`cua-driver` / `kimi-cu`）**Accessibility** 与 **Screen Recording** TCC 权限，且通过 `scripts/desktop_app.py install --app dist_native/CBrowser.app` 建立应用目录符号链接。
    - 全流程覆盖：经 `/Applications/CBrowser.app` 启动、登录界面、迁移环境展示（`windows` 标为不可运行、`macos` 可启动）、创建/表单校验异常复现、编辑、启动本机 CloakBrowser 与页面输入/点击、手动“采集预览”及重启后预览与状态保持、删除清理，以及 Docker 控制面（`56661`）与桌面随机端口并存、重建替换升级与回退保留。

3. **Chrome 导入失败注入与静默 Cookie 读回（`t0354`）**：

    - `tests/unit/test_t0354_chrome_import_failure_injection.py` 固定两条回滚用例的判别性（抑制回滚时失败残留必须出现）、畸形 NDJSON、切换 `OSError → disk_full` 与 `Storage.setCookies {}` 读回计数。
    - `Storage.setCookies` 返回静默 `{}` 时按 host/name/path 读回核对，未落盘 Cookie 记 `failed`，不得计为 imported。

4. **迁移索引 schema 校验（`t0355`）**：

    - `tests/unit/test_t0350_docker_desktop_migration.py` 覆盖 `sealed_index.json` / `artifacts_index.json` 未知键与 `file_count`/`total_bytes`/`size_bytes` 类型错误，畸形归档在切换前以稳定 `MigrationIntegrityError` 失败，合法归档回归保持通过。

5. **迁移索引 CLI 畸形归档校验（`t0361`）**：

    - `tests/integration/test_t0350_docker_migration_e2e.py` 通过 `scripts/migrate_docker_to_desktop.py migrate --source-archive` 验证未知键索引退出码 1、stderr 稳定原因与桌面数据根未创建；`verify_vault_and_artifacts` 的索引校验已拆为独立 helper。
