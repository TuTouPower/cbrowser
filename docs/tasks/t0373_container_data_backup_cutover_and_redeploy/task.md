# Task spec

## 背景

在 `t0369`–`t0372` 完成桌面端退役、旧多服务资产清退、前端死应用删除与单核控制面解耦重构后，需要在本机单人生产环境中完成最终的「安全备份 $\rightarrow$ 无损数据接管/迁移 $\rightarrow$ 新双镜像重建上线 $\rightarrow$ 本机旧桌面残留清理」闭环，确保正在运行的容器化隐私浏览器账号、Cookie、代理池、分组、字体白名单、扩展与登录会话零丢失，并实机验证整套精简后系统的可靠性与可回退性。

## 契约区

### 范围

- **停机前与全量冷备**：记录升级前运行中 `cbrowser-core:2.0.0` 与 `cbrowser-zygote:2.0.0` 不可变镜像 ID；按 `compose.core.yaml` 优雅停机刷新状态检查点并确认无残留沙箱容器；将全部业务命名卷（`cbrowser-core-{state,auth,storage,vault,artifacts}`）离线打包备份至宿主机时间戳目录并生成 `SHA256SUMS` 校验清单，且执行备份归档解包校验确认可完整恢复。
- **精简产物重建与存量数据无损接管/迁移**：基于优化收口后的代码重新构建前端静态产物、`cbrowser-core:2.0.0` 与 `cbrowser-zygote:2.0.0` 双镜像；按 `compose.core.yaml` 启动服务，核对存量 `state_checkpoint.json` / `state_wal.jsonl` 无损加载并剥离历史废弃字段（如 `allow_lan_access`），触发一次全新检查点与在线 CoW 恢复点写入。
- **实机全链路验收**：校验既有全部环境、显示编号、分组、代理、字体包、扩展与持久化管理员会话完整保留；实测启动既有环境验证 `CBSF/CBAU` 远程画面流交互、表级 `nftables` 出站隔离、代理测速及 `cbrowser-agent` CLI 控制面与受控 CDP 自动化全通；执行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 真实容器黑盒门禁。
- **本机遗留桌面与历史构建残留卸载清理**：卸载移除 `/Applications/CBrowser.app`（及 `~/Applications/CBrowser.app` 若存在）符号链接、清理仓库内未跟踪的 `dist_native/`、`src/frontend/dist-clean-slate/` 及 `config/deploy/releases/` 历史旧发布快照（绝不触碰外部 `cbrowser-data` 引擎缓存卷、冷备归档与其他宿主机无关容器）。

### 非范围

- 不修改业务功能源码或门禁代码（代码改造已由 `t0369`–`t0372` 交付）。
- 不触碰宿主机上的其他独立容器（如 `mihomo-proxy`、`kkmail-*`、`workbuddy*`、`haiwa`）及其数据。
- 不删除升级前生成的离线冷备归档（留供运维长期回退兜底）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] [deploy] AC-0001：停机切换前已记录旧双镜像不可变 ID，并完成全部容器业务命名卷的离线归档冷备与 SHA-256 完整性校验，抽检验证归档可读且包含完整状态检查点与环境数据。
- [ ] [deploy] AC-0002：基于精简后代码重建前端与双运行镜像并重新拉起服务后，`GET /api/v1/health` 返回健康状态，既有管理员登录会话免重登或按既有口令文件正常登录，全部存量环境、展示编号、分组、代理、字体集、扩展与导入绑定记录与切换前逐项一致且无废弃桌面字段残留。
- [ ] [deploy] AC-0003：在真实容器环境中启动既有环境可正常加载远程画面与音频流、正确执行代理出站隔离与测速，且宿主 `cbrowser-agent` CLI 控制面与受控 CDP 页面操作正常执行，真实容器黑盒门禁 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 全部通过。
- [ ] [deploy] AC-0004：本机遗留的桌面应用安装链接、`dist_native/` 构建产物、`src/frontend/dist-clean-slate/` 与历史旧版发布快照已清理卸载，且清理过程未影响容器运行态、冷备归档及宿主机其他无关服务。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001：涉及本机真实运行中的容器命名卷优雅停机与离线冷备，无法在纯单元测试中替代；通过宿主机真实 `docker compose -f compose.core.yaml down`、只读容器归档与 `shasum -a 256 -c` 实测并留存脱敏验证记录。
- AC-0002：涉及真实存量生产数据接管与重建后数据对账；通过切换前后脱敏计数与记录哈希比对及真实 HTTP 接口查询验证。
- AC-0003：涉及宿主机真实 Docker 守护进程、引擎缓存与无头 Chrome 黑盒验收；通过 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 与实机 `cbrowser-agent status` / 沙箱启停实测验证。
- AC-0004：涉及宿主机应用目录与未跟踪构建产物卸载清理；通过清理前后目录存在性核查与 `docker ps` 状态核对验证。

## 上下文区

- 关联 spec：docs/specs/release_deployment.md
- 附带涉及 spec：`docs/specs/storage_and_artifacts.md`、`docs/specs/browser_isolation.md`、`docs/specs/agent_executor.md`
- 来源：docs/reviews/review_20261212_211536/review_architecture_simplification.md（用户 2026-12-12 裁决卸载桌面 APP 并一次性完成容器数据迁移与上线）

### 有意不测

- 公网穿透与 `x86_64` 物理机实测：沿用 `docs/blueprint/architecture.md` 既有 `NOT_RUN / USER_WAIVED` 范围声明。

### 测试策略

- 切换前记录环境数、分组数、代理数、字体集数、扩展数与导入绑定数基线（严格脱敏代理密码与凭据）。
- 切换后逐项复核数据对账清单、运行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`、验证 `cbrowser-agent status` 与单环境启动/画面流/停止回收。
- 在 `docs/handoff.md` 记录本次最终切换的镜像摘要、冷备位置占位符与验收结论。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：停机期间若强杀容器可能导致正在运行的沙箱未完整落盘；重建镜像后若存在未预料到的状态反序列化兼容问题会影响既有环境启动。
- 回退：使用切换前记录的旧双镜像不可变 ID 与带 SHA-256 校验的离线命名卷冷备归档，停机后成套恢复命名卷并切回旧镜像 ID 重新 `up -d` 即可在分钟级完整回退。

### 依赖与约束

- 必须等待 `t0369`、`t0370`、`t0371`、`t0372` 全部合入主干后再执行，以实现用户要求的「一次性优化收口后再做容器数据迁移与切换」。
- 冷备、日志与交接记录严禁写入明文口令、会话令牌、Cookie、代理密码或开发者本机家目录绝对路径。

### Finalization 时更新的 blueprint

- `docs/handoff.md`：更新全量精简上线后的最新分支提交、双镜像状态与门禁结果。
