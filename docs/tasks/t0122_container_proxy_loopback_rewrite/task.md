# Task spec

## 背景

在单核 Docker 部署中，用户常将代理指向宿主机本地监听端口（例如 `mihomo-proxy` 暴露的 `127.0.0.1:21000-21093`）。当前浏览器沙箱启动与出口防火墙编译路径会将回环地址改写为 `host.docker.internal`，但控制面代理测速路径直接使用原始 `proxy.host`（`127.0.0.1`）发起探测，导致容器内访问自身回环网卡而全部报 `Connection refused`（界面全员显示「代理不可达」）；同时两处回环改写逻辑存在复制块且缺少大小写与完整回环段归一化，Docker CLI 启动路径亦缺少 `host.docker.internal:host-gateway` 映射。需要统一容器回环代理地址改写语义并补齐对称路径与自动化回归测试。

## 契约区

### 范围

- 统一容器模式下的回环代理主机改写逻辑（覆盖 `127.0.0.1`、`localhost` 不区分大小写、`::1` 及标准 loopback IPv4/IPv6 地址），将其复用于代理测速、沙箱启动代理 URL 组装及沙箱出口防火墙规则编译三条路径。
- 在容器模式下执行代理测速（单条与批量探测任务）时，对回环代理主机自动改写为宿主机网关目标地址进行实际探测，同时保持持久化代理配置中的原始 `host`、脱敏展示地址与 `endpoint_fingerprint` 不变。
- 在非容器（本机进程直连）模式下执行代理测速与沙箱协调时，保持回环代理主机原样不变，不对公网或非回环私网代理主机做改写。
- 补齐 Docker CLI 启动参数与 Docker Engine API 启动载荷之间的宿主机网关映射对称性（确保两者均向容器注入 `host.docker.internal:host-gateway`）。
- 补齐覆盖上述主位点与同类位点的单元测试与容器端到端回归测试。

### 非范围

- 不修改或重启外部 `mihomo-proxy` 容器及其上游代理节点配置。
- 不修改代理测速的 `validate_public_egress_ip` 安全策略（出口回显仍严格拒绝私网/回环/保留 IP，不引入直连回退）。
- 不变更前端页面布局、OpenAPI schema 字段或持久化数据库结构。
- 不在本 task 中变更 `ECHO_ENDPOINTS` 多端点自动回退策略（该观察项独立留存，不纳入本次范围）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：在容器后端模式下对主机为 `127.0.0.1`、`localhost`（含大小写变体如 `LOCALHOST`）、`::1` 或其他标准 loopback 地址的代理发起探测时，实际出站探测目标地址自动路由至 `host.docker.internal` 及原端口；同时代理列表读模型与观测记录中保存的原始 `host`、`endpoint_fingerprint` 保持未改写。
- [x] AC-0002：在非容器模式下的回环代理，以及任意模式下的非回环代理（域名、公网 IP、非回环私网 IP），探测与沙箱启动均保持原始主机不变，且探测出口回显仍严格拒绝私网/回环 IP（零直连回退）。
- [x] AC-0003：沙箱启动代理参数、出口防火墙规则编译与控制面代理测速三处路径对回环代理主机的解析结果完全一致，且 Docker CLI 与 Docker Engine API 两种沙箱启动方式均向容器注入 `host.docker.internal:host-gateway` 主机映射。
- [x] AC-0004：在真实 `cbrowser-core` 容器中针对配置为 `127.0.0.1:<port>` 的可达宿主机代理执行探测任务（`POST /api/v1/proxies/probe-jobs`）时，探测请求抵达宿主机对应端口并返回成功观测（不再因命中容器内部回环而误报 `proxy_unreachable`）。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试：AC-0001 至 AC-0003 由后端单元测试在 `scripts/run_gates.sh` 常规门禁中自动验证；AC-0004 由容器 E2E 测试在 `CBROWSER_RUN_E2E=1` 模式下针对真实 `cbrowser-core` 容器与宿主机临时回环桩代理自动验证。

## 上下文区

- 关联 spec：docs/specs/proxy_management.md
- 来源：p196（2026-12-04 复现确认：容器内 `_probe_proxy` 未将 `127.0.0.1` 改写为 `host.docker.internal` 导致宿主机代理全员误报「代理不可达」，并确认 `sandbox_zygote.py` 两处内联复制块与 `docker_backend.py` CLI 路径缺少 `--add-host=host.docker.internal:host-gateway` 两个同类位点；复现线索 `.scratch/repro_proxy_probe_loopback.py`）

### 有意不测

- 外部 `mihomo-proxy` 具体商用上游节点的公网可用性与 TLS 稳定性：属外部运行环境因素，不受本仓库控制，不纳入仓库自动化门禁断言。

### 测试策略

- 单元测试：覆盖回环主机改写矩阵（IPv4/IPv6 loopback、大小写 `localhost`、容器/非容器模式、非回环主机透传）、`SingleCoreControlHub._probe_proxy` 的实际传参及持久化字段不变性、`ZygoteSandboxCoordinator` 出口规则与启动参数一致性、`DockerSandboxBackend` CLI/Engine 两种构建路径的 `host-gateway` 对称性。
- 容器 E2E：在真实 `cbrowser-core` 容器中向宿主机本地监听端口的桩代理发起 `POST /api/v1/proxies/probe-jobs` 探测，验证容器经 `host.docker.internal` 命中宿主机代理端口并正确落库观测结果。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无（2026-12-04 已在实时 `cbrowser-core` 容器内经 `.scratch/repro_proxy_probe_loopback.py` 实证 `http://host.docker.internal:21060` 返回 `200 205.198.126.113`，`compose.clean_slate.yaml` 已配置 `extra_hosts: ["host.docker.internal:host-gateway"]`）。

### 风险与回退

- 风险：若容器模式判定条件误判（例如在非容器本机测试环境误改写为 `host.docker.internal`），会导致本机单测或非 Docker 运行模式无法连接本机回环代理；若错误修改持久化的 `proxy.host`，会导致既有代理指纹失效与重复入库。
- 回退：通过显式容器模式判定仅在出站连接层改写，保持持久化存储与对外 API 契约零变更；若发生异常可直接回退本 task 单个实现 commit 并使用既有 `pre-p192-backup` 或上一版镜像标签恢复。

### 依赖与约束

- 依赖容器编排在容器模式下提供 `host.docker.internal:host-gateway` 映射（`compose.clean_slate.yaml` 已具备）。
- 遵守单核架构约束：代理观测持久化字段、OpenAPI 契约与 `validate_public_egress_ip` 安全拒绝规则保持不变。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：如文档中列明容器代理回环地址访问边界，补充测速与沙箱启动共用同一 `host.docker.internal` 改写契约；若未涉及则无需改动并在收尾注明。
