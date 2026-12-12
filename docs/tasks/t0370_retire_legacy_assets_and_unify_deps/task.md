# Task spec

## 背景

项目已于 ADR 053 完成从多守护进程 WebRTC/SQLite 架构向单核双镜像（`cbrowser-core` + `cbrowser-zygote`）的切换，但仓库内仍滞留大量零生产引用的历史资产：34 个后端死模块、旧多容器 `compose.yaml` 与 4 组废弃 Dockerfile、`deploy.sh` 等逾 20 个旧部署/坏死导出脚本、5 份零消费进程间 JSON Schema、34 个纯旧架构单测（313 个用例）与 10 个废弃测试夹具目录。更严重的是，构建依赖链存在分裂——生产容器镜像使用未锁版本裸装命令，而项目依赖清单仍维护 5 组旧微服务重包且漏声明引擎验签与 Chrome 解密必需的加密库。用户已明确授权重定门禁最小用例数基线，需一次性彻底清退历史资产并收敛依赖真源。

## 契约区

### 范围

- 统一 `pyproject.toml` 与 `uv.lock` 为唯一依赖锁定真源：移除废弃多服务依赖组与零生产使用的重型库，显式声明单核运行、沙箱运行、宿主导出解密与引擎签名校验所需的全部运行时依赖（含缺失的加密库）及门禁测试依赖；调整 `scripts/generate_requirements.sh` 仅导出单核控制面、沙箱母体与门禁三份锁定清单，使 `Dockerfile.core` 与 `Dockerfile.zygote` 改为从锁定清单安装。
- 将 `DEFAULT_HTTPS_PORT` 收口至 `next_core`，删除全仓 AST 证死的 34 个零可达后端旧模块（`cbrowser/auth/`、`cbrowser/domain/`、`cbrowser/fingerprint_verification/`、`cbrowser/shared/` 下 11 个旧协调模块、`network_config*.py`、`udp_mux.py`、`preview.py`、`runtime_event_log.py`、`secret_files.py`、`service_errors.py`）以及已完成使命的旧 SQLite 迁移模块（`next_core/migration_pipeline.py`、`scripts/cutover_clean_slate.py`）。保留仍在使用的 `engine_artifacts.py`、`redact.py`、`extensions/manifest.py`、`shared/{atomic_write,endpoints,error_response}.py` 及离线测试字体夹具使用的 `font_sets/`。
- 删除废弃多容器编排与运维脚本/Schema：`compose.yaml`、`install.sh`、`config/caddy/`、`config/docker/{api_runtime,browser_runtime,caddy_runtime,automation_probe}`、5 份零消费的 `schemas/{runtime,stream}/*.json`、5 个导入报错脚本（`export_{policy_agent,runtime_agent,stream,supervisor}_protocol.py`、`storage_migration.py`）及 19 个旧架构运维探针脚本（`deploy.sh`、`restore_point.py`、`db_{backup,inspect,restore}.py`、`check_edge_subnet.py`、`deploy_volume_ops.py`、`image_manifest.py`、`service_readiness_probe.py`、`supervisor_readiness_probe.py`、`steady_state_probe.py`、`measure_steady_state.py`、`build_images.sh`、`ensure_jpeginfo.py`、`export_state_protocol.py`、`font_bundle.py`、`package_install.py`、`verify_image_packages.py`、`run_automation_probe.sh`、`automation_probe_evidence.py`）。保留并修复 `scripts/import_mihomo_proxies.py` 默认接口地址为明文 `http://127.0.0.1:56661`。
- 清理 `scripts/run_gates.sh` 与门禁配套逻辑：移除僵尸 `export_state_protocol.py --check`、废弃旧镜像依赖检查及 WebRTC UDP 端口基址分配；删除 34 个纯旧架构单测文件（313 用例）、`policy_agent_test_support.py`、`tests/unit/data/t056_fresh_schema_before.txt` 与 10 个废弃 `tests/fixtures/*` 探针目录；按真实活跃单测数量重定 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` 门禁下限。

### 非范围

- 不修改前端页面源码与并行死应用（归 `t0371`）。
- 不拆分 `asgi_app.py` / `control_server.py` 路由或改动 `cbrowser-agent` 子命令契约（归 `t0372`）。
- 不删除 `docs/archive/`、`docs/findings/`、`docs/tasks/` 中的历史记录，不触碰本机正在运行的生产容器与命名卷（归 `t0373`）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：项目依赖锁定清单仅包含单核控制面、浏览器沙箱与质量门禁实际使用的运行时及测试依赖，不含已退役多服务或关系型数据库迁移依赖，且两份生产容器构建定义均直接从唯一锁定导出清单安装依赖、并通过一致性漂移门禁。
- [x] AC-0002：在仅安装锁定核心依赖、不借助宿主机全局环境的隔离虚拟环境中，单核控制面启动校验、引擎制品 Ed25519 签名验证与本机 Chrome AES 解密流程均可无缺失依赖报错正常执行。
- [x] AC-0003：仓库中不再残留无法导入的坏死脚本、已退役多容器编排与构建定义、零消费的跨容器内部协议 Schema 及零生产引用的废弃旧模块；保留的个人代理批量导入工具默认指向现行明文回环控制面入口。
- [x] AC-0004：质量门禁入口仅执行现行单核架构有效检查（不再校验已退役状态协议或废弃镜像依赖、不再分配 WebRTC UDP 端口池），全部活跃单测、集成测试、模板契约测试与前端门禁在按真实活跃用例数重定基线后全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/gate_verification.md
- 附带涉及 spec：`docs/specs/release_deployment.md`、`docs/specs/engine_upgrade_fingerprint_gate.md`
- 来源：docs/reviews/review_20261212_211536/review_architecture_simplification.md（问题 D1、D2、3.1、3.2、3.4）

### 有意不测

- 真实生产容器重建与存量命名卷切换：归 `t0373` 在全量代码改造收口后统一冷备验证。

### 测试策略

- 在临时隔离虚拟环境中仅安装导出的锁定核心依赖，运行控制面、引擎验签（`engine_artifacts`）与 Chrome 解密（`chrome_host_crypto`）单元测试，证明自包含零隐性全局依赖。
- 静态 AST 校验仓库中现存全部 `scripts/*.py` 与 `src/backend/cbrowser/**/*.py` 无坏死导入。
- 执行完整 `scripts/run_gates.sh` 确认所有保留套件及校准后的 `check_gate_count.py` 全部通过。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：删除旧测试夹具（如 `tests/fixtures/gateway_probe`）时，需先将保留的 2 个有效卫生测试（`test_evidence_redaction.py`、`test_t034_runtime_paths.py`）中零散引用的常量迁出，避免误伤保留测试。
- 回退：所有废弃资产均保留在 Git 历史中，单提交异常可直接回退分支。

### 依赖与约束

- 依赖 `t0369` 先行移除引用废弃 `config/docker/api_runtime/requirements.txt` 的桌面构建脚本与测试。
- 同步更新 `test_t051_generation_hygiene.py` 中的 `ALLOWED` 豁免表（删除已移除的 `scripts/deploy.sh` 等条目）。

### Finalization 时更新的 blueprint

- `docs/blueprint/conventions.md`：更新唯一依赖导出清单范围并移除已退役 `state_protocol.json` 条目。
- `docs/blueprint/testing.md`：更新门禁检查步骤说明与真实活跃单测最小用例数基线。
- `docs/blueprint/architecture.md`：确认单核双镜像依赖矩阵与锁定来源一致。
