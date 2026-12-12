# Task spec

## 背景

项目曾为单核控制面新增了长期并存的 macOS 独立桌面应用形态（`CBrowser.app`、`HostMacosSandboxBackend`、本地认证代理桥与 Docker 到桌面跨栈迁移管线）。经全仓架构重审并与唯一用户确认，本机日常完全不使用 `CBrowser.app`，系统定位回归纯粹的单核 Docker 双镜像容器架构（`cbrowser-core` + `cbrowser-zygote`）。继续保留桌面形态会引入近四千行跨栈后端/前端适配代码、桌面专属测试与双端功能分叉（如 `t0363`/`t0368`），需彻底移除该形态代码与契约（同时经用户授权按真实活跃测试水位同步重定门禁基线）。本 task 承接原 `t0369`，在 `main` 经 `t0374`/`t0375` 直修基线门禁阻塞后，基于更新后的 `main` 重新实施验证并交付。

## 契约区

### 范围

- 移除 macOS 桌面应用壳（`src/desktop/`）、构建安装与跨栈迁移脚本（`scripts/build_desktop_app.py`、`scripts/desktop_app.py`、`scripts/migrate_docker_to_desktop.py`）。
- 移除 `next_core` 内的桌面专属后端模块与分支：`host_macos_backend.py`、`desktop_runtime.py`、`local_proxy_bridge.py`、`docker_desktop_migration.py`、`docker_desktop_source.py`、`docker_desktop_staging.py`、`migrated_profile_repair.py`，以及 `cli.py`（`--desktop`/`--macos-backend`）、`sandbox_zygote.py`、`asgi_app.py`、`control_server.py`、`state_store.py` 中仅服务桌面模式的分支与接口（如 `/api/v1/profiles/{profile_id}/activate`、`/api/v1/system/capabilities` 与 `allow_lan_access` / `unrunnable_on_host` / `unrunnable_reason` 字段）。
- 保证 `AuthoritativeStateStore` 在加载存量容器检查点或 WAL 时能安全忽略已退役的历史设置键（如 `allow_lan_access`），不因旧字段报错，并在下次生成检查点时自动清理。
- 同步更新 `schemas/openapi/cbrowser_v1.json` 并重新生成前端类型 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`。
- 移除前端桌面能力适配层与桌面专属 UI 分支（`src/frontend/src/features/desktop/`、`SettingsDialog.tsx` 的桌面专属区块与 `LanAccessSettingsSection.tsx`、环境列表与详情页仅在桌面显示触发的 `ChromeImportDialog` 入口及 `unrunnable_on_host` 禁用分支），完整保留容器模式的远程多窗工作台、`ProfileImportBindingSection` 来源展示/解绑、后端 `56662` Chrome 导入引擎与宿主导出 CLI。
- 移除桌面专属后端单测、集成测试与前端桌面测试；将 `docs/specs/standalone_desktop_app.md` 状态置为 `retired` 并删除 `docs/guides/desktop_app.md`；按真实活跃测试水位更新 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md`。

### 非范围

- 不在本 task 执行宿主机 `/Applications/CBrowser.app` 卸载、不删除本机 `dist_native/` 或触碰正在运行的 Docker 容器数据卷（归 `t0373` 统一执行）。
- 不删除旧多服务架构代码/配置/脚本（归 `t0370`）及前端平行原型 `CleanSlateApp` / 孤儿 `SettingsPage`（归 `t0371`）。
- 不破坏容器模式下的局域网绑定能力（`compose.core.yaml` 的 `CBROWSER_BIND_ADDR` 与 `CBROWSER_ALLOWED_ORIGIN` 契约原样保留）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：控制面启动命令不再接受桌面或宿主机本机运行时启动选项，默认单核容器控制面按既有口令文件与允许源契约正常启动并响应健康检查，且所有环境均可正常支持远程表面流，不再返回仅面向桌面模式的窗口激活或能力降级端点。
- [x] AC-0002：当持久化状态检查点或追加写日志包含已退役的桌面设置字段（如 `allow_lan_access`）时，状态存储能够无报错加载既有全部环境、分组、代理与设置记录，且在写入新检查点后不再输出该退役字段。
- [x] AC-0003：前端管理界面直接以容器远程工作台为唯一运行形态渲染导航、环境列表、代理管理与设置弹窗，不再请求或依赖桌面能力查询接口，不再展示桌面专属运行时说明或桌面局域网开关，且所有 `windows` 与 `macos` 环境均不再因宿主机平台限制被禁用。
- [x] AC-0004：容器模式下的 Chrome 导入后端服务（专用回环导入监听端口、单次作用域导入令牌、导入作业与绑定查询/解绑）及宿主导出 CLI 保持完全可用；环境详情页继续展示已导入来源绑定并支持解绑，环境列表工具栏不展示面向桌面端的导入按钮。
- [x] AC-0005：容器编排的局域网绑定与允许源白名单配置保持有效，公开接口契约与前端生成类型逐字节一致，且仓库全量质量门禁（含按真实活跃用例校准后的门禁计数基线）全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/standalone_desktop_app.md
- 附带涉及 spec：`docs/specs/chrome_data_import.md`、`docs/specs/release_deployment.md`、`docs/specs/gate_verification.md`
- 来源：docs/reviews/review_20261212_211536/review_architecture_simplification.md（用户 2026-12-12 裁决退役桌面应用并授权重定基线；因 `fd795724` 存在基线阻断，于 `t0374`/`t0375` 修复 `main` 后由本单承接 `t0369` 继续交付）

### 有意不测

- 宿主机 `/Applications/CBrowser.app` 真实删除与生产容器切换：留待全量代码清理完成后的 `t0373` 部署验收 task 统一在冷备后执行。

### 测试策略

- 新增回归用例验证 `AuthoritativeStateStore` 容忍并剥离存量检查点/WAL 中的历史 `allow_lan_access` 字段。
- 验证已移除的桌面专属接口不再暴露、桌面模式参数启动被明确拒绝。
- 验证容器模式 Chrome 导入 API（`test_t0177_*`、`test_t0352_*`、`test_t0354_*`）、容器局域网绑定（`test_t0348_lan_bind.py`）、前端设置弹窗/环境列表/绑定解绑单测及 `scripts/run_gates.sh` 全绿。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：移除桌面前端组件时若误删 `ProfileImportBindingSection` 或 `ChromeImportDialog` 共享类型，可能影响容器模式查看已有导入绑定；移除 `allow_lan_access` 若未兼容旧状态加载，可能导致存量容器升级后反序列化报错。
- 回退：单提交标准分支实施，若门禁或兼容性验证异常可直接回退分支而不影响主干与运行中容器。

### 依赖与约束

- `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` 随桌面专属测试删除同步下调至真实活跃用例数（已获用户明确授权）。
- 保留 `cbrowser/engine_artifacts.py` 供 Linux 容器引擎缓存校验使用，不破坏容器侧引擎验签能力。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：移除 macOS 独立桌面运行时条目与并存形态描述。
- `docs/blueprint/frontend.md`：移除桌面能力分支与桌面设置区块说明。
- `docs/blueprint/testing.md`：移除 `t0359` 桌面 GUI 验收章节并同步校准测试最小用例基线。
- `docs/blueprint/decisions/20261205_single_core_cbsf_http_architecture.md`：标注「macOS 独立桌面运行时」补充节已退役。
- `docs/blueprint/decisions/20261209_desktop_bundle_naming.md`：标注状态为 `Superseded / Retired`。
