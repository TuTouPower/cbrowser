# Task spec

## 背景

在 `t0376`、`t0370`–`t0372` 完成桌面端退役、旧多服务资产清退、前端死应用删除与单核控制面解耦重构并已全部合入 `main`，且通过 `t0377` 修复 `RollingNumber` 真浏览器 light DOM `innerText` 缺陷后，基于最新 `main` 在本机单人生产环境完成等价接替 `t0373` 的「安全冷备完整性核验 -> 无损数据接管/迁移 -> 最新双镜像重建上线 -> 本机旧桌面残留清理 -> 全量真实容器与 Chromium E2E 闭环验收」。

注：`t0373` 在首次切换中已完成旧双镜像冷备打包至 `<repo>/config/deploy/backups/pre_t0373_20261213/` 并验证归档校验和，但因后续触发模板 `blocked -> rewind` 状态机限制已按用户裁决标为 `dropped (obsolete)`，由本任务基于最新 `main` 完成完整验证并收尾。

## 契约区

### 范围

- **停机前冷备完整性核对与安全边界**：核验既有升级前不可变旧镜像 ID 记录与全量命名卷离线冷备归档（`<repo>/config/deploy/backups/pre_t0373_20261213/` 及 `SHA256SUMS`）完整可读，确保持久化回退路径完好。
- **基于最新 `main` 的双镜像重建与无损接管**：基于包含 `t0370`–`t0372` 与 `t0377` 的最新 `main` 代码重新构建前端静态产物、`cbrowser-core:2.0.0` 与 `cbrowser-zygote:2.0.0` 双镜像；按 `compose.core.yaml` 优雅重启并保持 6 个业务命名卷数据零丢失、管理员会话延续及 `state_checkpoint.json` 无废弃字段残留。
- **实机全链路验收**：校验既有全部环境、显示编号、分组、代理、字体包、扩展与导入绑定完整保留；实测启动既有环境验证 `CBSF/CBAU` 远程画面流交互、表级 `nftables` 出站隔离、代理测速及 `cbrowser-agent` CLI 控制面与受控 CDP 自动化全通；执行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 真实容器与 Chromium 黑盒门禁全部通过。
- **本机遗留桌面与历史构建残留清理核查**：确认 `/Applications/CBrowser.app`（及 `~/Applications/CBrowser.app`）符号链接、`dist_native/`、`src/frontend/dist-clean-slate/` 与 `config/deploy/releases/` 历史旧发布快照已清理干净，且未影响容器运行态、冷备归档及宿主机其他无关服务。

### 非范围

- 不修改业务功能源码或门禁代码（业务改造与 `t0377` 修复已合入 `main`）。
- 不触碰宿主机上的其他独立容器（如 `mihomo-proxy`、`kkmail-*`、`workbuddy*`、`haiwa`）及其数据。
- 不删除升级前生成的离线冷备归档（`<repo>/config/deploy/backups/pre_t0373_20261213/`，留供运维长期回退兜底）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] [deploy] AC-0001：停机切换前记录的旧双镜像不可变 ID 与全部容器业务命名卷的离线归档冷备及 `SHA256SUMS` 校验完整可读，抽检可恢复性结论已核实留存。
- [x] [deploy] AC-0002：基于最新 `main` 重建前端与双运行镜像并重新拉起服务后，`GET /api/v1/health` 返回健康状态，既有管理员登录会话免重登或按既有口令文件正常登录，全部存量环境、展示编号、分组、代理、字体集、扩展与导入绑定记录与切换前逐项一致且无废弃桌面字段残留。
- [x] [deploy] AC-0003：在真实容器环境中启动既有环境可正常加载远程画面与音频流、正确执行代理出站隔离与测速，且宿主 `cbrowser-agent` CLI 控制面与受控 CDP 页面操作正常执行，真实容器黑盒门禁 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 全部通过。
- [x] [deploy] AC-0004：本机遗留的桌面应用安装链接、`dist_native/` 构建产物、`src/frontend/dist-clean-slate/` 与历史旧版发布快照均已清理完毕，且未影响容器运行态、冷备归档及宿主机其他无关服务。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001：涉及本机真实容器命名卷离线冷备与 `shasum -a 256 -c` 完整性核验，无法在纯单元测试中替代；通过宿主机归档校验与解包核对实测并留存脱敏验证记录。
- AC-0002：涉及真实存量生产数据接管与最新双镜像重启对账；通过切换前后脱敏计数核对及真实 HTTP 接口查询验证。
- AC-0003：涉及宿主机真实 Docker 守护进程、引擎缓存与无头 Chrome 黑盒验收；通过 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 与实机 `cbrowser-agent status` / 沙箱启停实测验证。
- AC-0004：涉及宿主机应用目录与未跟踪构建产物清理核查；通过目录存在性检查与 `docker ps` 状态核对验证。

## 上下文区

- 关联 spec：docs/specs/release_deployment.md
- 附带涉及 spec：`docs/specs/storage_and_artifacts.md`、`docs/specs/browser_isolation.md`、`docs/specs/agent_executor.md`
- 来源：docs/reviews/review_20261212_211536/review_architecture_simplification.md（等价接替因工作流账本状态限制丢弃的 `t0373`）

### 有意不测

- 公网穿透与 `x86_64` 物理机实测：沿用 `docs/blueprint/architecture.md` 既有 `NOT_RUN / USER_WAIVED` 范围声明。

### 测试策略

- 复核冷备 `SHA256SUMS` 与离线解包清单、重建双镜像后逐项对账生产环境数据、运行全量 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 并实测 `cbrowser-agent` 与单环境沙箱启停。
- 在 `docs/handoff.md` 记录本次最终切换的分支、提交说明占位/引用、镜像摘要、冷备位置占位符与验收结论，并在 `docs/specs/release_deployment.md` 登记 `t0378`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：重启与镜像重建过程若优雅停机异常或镜像包漂移可能导致存量环境状态不可用。
- 回退：使用切换前记录的旧双镜像不可变 ID 与 `<repo>/config/deploy/backups/pre_t0373_20261213/` 带 `SHA256SUMS` 校验的离线命名卷冷备归档，停机恢复命名卷并切回旧镜像 ID 重新 `up -d` 即可完整回退。

### 依赖与约束

- 已前置满足：`t0376`、`t0370`、`t0371`、`t0372` 与 `t0377` 均已完成并合入 `main`。
- 冷备、日志与交接记录严禁写入明文口令、会话令牌、Cookie、代理密码或开发者本机家目录绝对路径。

### Finalization 时更新的 blueprint

- `docs/handoff.md`：更新全量精简上线后的最新分支提交、双镜像状态与全量门禁结果。
