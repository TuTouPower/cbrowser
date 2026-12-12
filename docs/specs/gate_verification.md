---
slug: gate_verification
status: active
tasks: [t0134, t0125, baseline, t0076, t0088, t0091, t0096, t0376, t0370, t0371]
---
# 需求规范：门禁与验证体系 (gate_verification)

本规约定义仓库统一门禁脚本 `scripts/run_gates.sh` 的并行分阶调度、共享虚拟环境锁、契约防漂移检查、最小用例数基线、测试容器租约清理及路径/代际卫生检查契约。门禁命令锚点与最新用例下限表以 [测试门禁规范](../blueprint/testing.md) 为权威。

## 1. 分阶段并行执行与证据汇总

1. **两阶段划分（`run_gate_suite`）**：
    - `unit`、`integration` 与 `e2e` 套件统一拆分为多 worker 并行阶段（`-n <workers> -m "not serial"`，`CBROWSER_GATE_WORKERS` 默认 `4`）与单进程串行阶段（`-n 0 -m "serial"`），由 `scripts/merge_junit.py` 合并为单一 JUnit XML，确保用例不重不漏。
    - 当某一阶段无匹配用例返回 pytest 退出码 `5` 时自动放行另一阶段结果；仅当两阶段均为空时判门禁失败。
2. **默认模式与证据归档模式**：
    - 默认模式按固定顺序串行 fail-fast 执行：`protocol_drift_check` -> `requirements_check` -> `contract` -> `unit` -> `integration` -> `design_lint` -> `design_check` -> `frontend_test` -> `frontend_build`（开启 `CBROWSER_RUN_E2E=1` 时追加单核 `e2e`）。
    - 设置 `CBROWSER_GATE_EVIDENCE_DIR=<dir>` 时启用证据模式：先清理该目录旧运行残留防止假绿，后端组与前端组并发运行，每项输出经 `scripts/redact_evidence.py` 脱敏落盘并汇总生成 `manifest.json`，任一 suite 非零则总退出码非零。
3. **只读设计检查与离线前端构建**：
    - 门禁只执行只读 `design:lint` 与 `design:check`（不运行会改写受跟踪文件的 `design:tokens`），门禁前后工作树受跟踪文件保持零改动。
    - `npm --prefix src/frontend run build` 全程纯离线构建原生前端包，`postbuild` 执行 `scripts/write_frontend_build_stamp.py` 与 `scripts/verify_frontend_dist.py --check-freshness`，强制校验入口模块、设计系统语义类与构建戳新鲜度。

## 2. 锁隔离、容器租约回收与收集下限守卫

- **共享环境读写锁（`scripts/gate_run.py`）**：基于 `fcntl.flock` 在虚拟环境准备/重建期持排他锁、在测试执行期持共享读锁，并在当前 checkout 持构建产物互斥锁，支持多 worktree 安全共享 `.scratch/gate_venv` 与 `uv` 缓存。
- **容器与卷租约清理（`scripts/gate_container_cleanup.py`）**：每轮门禁分配唯一 `run_id` 与本地文件租约，启动与 `EXIT`/`INT`/`TERM` 退出钩子仅按 `com.cbrowser.gate-run` 标签清理租约已结束的资源，绝不按名称模糊误删活跃测试或生产实例。
- **最小收集基线（`scripts/check_gate_count.py`）**：每个测试套件结束后核对合并 JUnit 的 `testcase` 数量或 Vitest JSON 的 `numTotalTests`，低于审定基线、报告缺失或损坏时直接判失败。
- **E2E 必跑预检**：`CBROWSER_RUN_E2E=1` 下先执行单进程 `--collect-only` 预检，缺少必需镜像或环境前置时一次性明确报错退出；门禁全程 `unset CBROWSER_FONTS_DIR`，仅通过测试专用 `CBROWSER_E2E_FONTS_DIR` 读取持久测试字体集。

## 3. 依赖锁、弃用告警与仓库卫生门禁

- **契约与依赖防漂移**：`protocol_drift_check` 执行 `npm --prefix src/frontend run check:api` 校验 OpenAPI 生成类型一致性；`requirements_check` 执行 `scripts/generate_requirements.sh --check` 校验 `core` / `zygote` / `gate` 导出清单与 `uv.lock` 一致（已退役 `export_state_protocol.py` 与旧多服务镜像包校验）。
- **严格弃用告警策略**：`pyproject.toml` 配置 `error::DeprecationWarning`，除显式登记的第三方库警告外，任何新增弃用调用均使测试直接失败。
- **路径隐私与无代际自指门禁**：`tests/unit/test_repo_hygiene.py` 拦截全部受跟踪及未忽略新文件中的开发者本机家目录路径泄漏；`tests/unit/test_t051_generation_hygiene.py` 拦截现行交付面中的产品代际自指短语。
