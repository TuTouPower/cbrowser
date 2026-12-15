# 测试

cbrowser 质量门禁与测试契约规范。章节名 `verification_policy` / `verification_notes` / `full_gate_cmd` / `live_verify_guide` 是 preflight 与 skill 的机械锚点，不得改名；`full_gate_cmd` 命令写在代码块内，严格按 Bash 的 `-e -o pipefail` 执行。

## verification_policy

project_configured

## verification_notes

当前项目采用围绕单核双镜像架构（`next_core` + React 19 前端）的多层自动化门禁体系：

1. **模板与工作流工具链契约（`contract`）**：运行 `.repo_template/tests`（带 `-m contract` 标记），校验 task 状态机、spec front matter、文档结构与仓库清理规则。
2. **契约防漂移与依赖锁检查（`protocol_drift_check` / `requirements_check`）**：运行 `npm --prefix src/frontend run check:api` 与 `bash scripts/generate_requirements.sh --check`，确保前端 OpenAPI 生成类型（`cbrowser_v1.d.ts`）以及 `core` / `zygote` / `gate` 三份依赖导出清单与 `uv.lock` 无漂移（`tests/unit/test_t034_dependency_lock.py` 强制校验两份单核 Dockerfile 消费锁定导出文件）。
3. **后端单元与集成测试基线（`unit` / `integration`）**：运行 `tests/unit` 与 `tests/integration`（分 `-m "not serial"` 多进程并行与 `-m "serial"` 单进程两阶段执行并合并 JUnit），覆盖 `AuthoritativeStateStore` WAL 恢复、写时复制快照、持久化管理员会话、HTTP 默认部署与动态安全 Cookie、回环代理改写、表级 `nftables` 规则与生效时区解析、受管扩展与 Artifact 对账、集合筛选/排序/分页、Chrome 导出与失败注入校验（`t0352` / `t0354`）、核心/沙箱隔离依赖执行与导入完整性（`tests/unit/test_t0370_legacy_cleanup_and_deps.py`）及仓库路径/代际卫生守卫。
4. **前端设计系统、严格类型、组件单测与离线生产构建（`design_lint` / `design_check` / `frontend_test` / `frontend_build`）**：
    - 宿主构建固定 Node 26 LTS（`.mise.toml` 固定 `26.13.0`，`engines.node=">=26.0.0 <27"`），`pretest` 与 `build` 首步执行 `node scripts/check_node.mjs` 校验版本。
    - `npm --prefix src/frontend run design:lint` 执行 `DESIGN.md` 官方 lint 及源码颜色字面量、默认调色板类与非 token 尺寸类零豁免扫描；`design:check` 校验 `design_tokens.css` 与品牌图标产物新鲜度。
    - `npm --prefix src/frontend test` 先执行 `test:types`（`tsconfig.test.json`，含 `noUncheckedIndexedAccess`），再运行 Vitest 5 套件；`npm --prefix src/frontend run build` 纯离线产出单页包并经 `scripts/verify_frontend_dist.py --check-freshness` 校验产物完整性。
5. **双镜像容器与真实浏览器端到端验证（`e2e`）**：在具备 Linux Docker daemon 与同机无头 Google Chrome 的环境下运行 `tests/e2e/test_clean_slate_container_e2e.py` 与 `tests/e2e/test_p192_real_browser_ui_e2e.py`，验证真实 `cbrowser-core` + `cbrowser-zygote` 容器拓扑、字体隔离、`CBSF/CBAU` 表面流、`nftables` 拦截、跨容器重建持久化会话与前端真实页面交互。
6. **Spike 目录只读与环境豁免规则**：
    - 严禁就地修改或运行 `docs/spikes/` 中状态为 `completed` 或 `superseded` 的实验代码；复现探针须先复制到专属 `.scratch/<probe_name>/` 目录并使用独立防冲突容器前缀，执行后完整清理临时容器、网络与卷。
    - 环境基准为个人开发机 macOS Apple Silicon + OrbStack Linux `aarch64`（10 CPU / 约 15.66 GiB 容器内存配额，CPU 纯软件渲染编码）；公网穿透可达性与原生 Linux `x86_64` 物理机运行验证正式记为 `NOT_RUN / USER_WAIVED`。

## full_gate_cmd

合并入默认分支前的全量回归与构建命令。本仓不使用 GitHub Actions CI，日常全量门禁的唯一入口为 `scripts/run_gates.sh`；该入口内部按固定顺序执行 protocol_drift_check、requirements_check、contract、unit、integration、design_lint、design_check、frontend_test、frontend_build 等 suite，其中 contract suite 即模板契约测试（`pytest .repo_template/tests -q -m contract`），不单独作为业务门禁命令。环境前置检查（doctor 阶段）：在临时 `TMPDIR` 下确认模板契约测试可正常收集（`pytest .repo_template/tests -q --collect-only -m contract`），且 `md_kx` 在 `PATH` 中可用（`command -v md_kx`；表面流编解码为纯进程内实现，不依赖外部二进制工具；doctor 阶段不联网、不执行系统安装）。

```bash
scripts/run_gates.sh
```

## live_verify_guide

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
|`unit`|783|并行与 `serial` 两阶段合并 JUnit|
|`integration`|23|并行与 `serial` 两阶段合并 JUnit|
|`frontend_test`|829|Vitest JSON `numTotalTests`|
|`e2e`|8|并行与 `serial` 两阶段合并 JUnit（`CBROWSER_RUN_E2E=1` 时必跑）|

圈复杂度基线（t0404）：`pyproject.toml` 的 `[tool.ruff]` 固定 `C901` 与 `max-complexity = 10`，基线建立时已超限的 39 个存量文件逐文件豁免并随拆分递减；复算命令为 `uvx ruff check src/backend`（无仓内 ruff 依赖声明时经 uvx 拉取）。

2. **共享门禁环境与容器租约回收**：
    - `scripts/gate_run.py` 使用 `fcntl.flock` 协调共享门禁虚拟环境（`.scratch/gate_venv`，按 `scripts/gate-requirements.txt` 哈希戳复用）与当前工作树构建产物独占锁。
    - 门禁启动与信号退出统一调用 `scripts/gate_container_cleanup.py`，仅按 `com.cbrowser.gate-run` 标签与已结束本地文件租约清理测试容器、网络与命名卷，不触碰活跃租约或正式部署实例。
3. **OpenAPI 与生成类型同步**：
    - 前端 API 类型由 `npm --prefix src/frontend run generate:api` 从 `schemas/openapi/cbrowser_v1.json` 生成，并由 `npm --prefix src/frontend run check:api` 在 `protocol_drift_check` 中逐字节比对；变更公开接口形状时须同步更新 `schemas/openapi/cbrowser_v1.json` 并重新执行 `generate:api`。

详细门禁行为契约见 [门禁与验证体系规约](../specs/gate_verification.md)，单核交付独立验收步骤见 [单核架构交付与独立验收手册](../guides/clean_slate_verification_handover.md)。

4. **Chrome 导入 UI 与真机回归（t0353）**：

    - 前端 Vitest 覆盖绑定来源与按类型计数、跨平台/出口变化提示、解绑确认与 SSE 缓存刷新（独立桌面形态退役 `t0376` 与前端孤儿清理 `t0371` 后已移除无入口的 `ChromeImportDialog` 命令弹窗，宿主机侧改用 `cbrowser-agent` CLI 与专用回环导入端口）；`design:lint`、`design:check`、`check:api` 零告警。
    - 黑盒回归使用真实 macOS Chrome 158 测试 profile 与真实引擎完成新建/写入已有环境导入，断言 Cookie 请求头、Domain/Path/过期语义、`localStorage`、`IndexedDB`、书签、历史与密码存在，源 Chrome 零修改、另一环境不可见，且状态库/日志/临时目录/Artifact 无明文凭据；证据见 `docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/evidence/verification.txt`。

5. **Chrome 导入失败注入与静默 Cookie 读回（`t0354`）**：

    - `tests/unit/test_t0354_chrome_import_failure_injection.py` 固定两条回滚用例的判别性（抑制回滚时失败残留必须出现）、畸形 NDJSON、切换 `OSError → disk_full` 与 `Storage.setCookies {}` 读回计数。
    - `Storage.setCookies` 返回静默 `{}` 时按 host/name/path 读回核对，未落盘 Cookie 记 `failed`，不得计为 imported。
