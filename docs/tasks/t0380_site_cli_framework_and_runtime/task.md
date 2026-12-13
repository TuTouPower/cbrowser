# Task spec

## 背景

当前 `assets/skills/cbrowser-agent/sites/` 中的站点实战经验仅以 Markdown 文档形式供 Agent 临时阅读并手拼 JSON 动作程序与内嵌 JS 执行，存在 token 消耗高、易漏避坑细节、风控熔断与敏感脱敏不统一、以及人机均难以稳定复用的问题。需要参考 opencli 站点适配器理念，在现有 `cbrowser-agent` CLI 下建立统一的站点适配器框架、公共执行底座与 `cbrowser-agent site` 子命令入口，为 13 个存量站点及新增的 Google Flow 站点提供一致、安全、可测试、可扩展的运行契约。

## 契约区

### 范围

- 在现有 `cbrowser-agent` CLI 下新增 `site` 子命令族：`site list`、`site info <site>`、`site schema [site]` 与 `site <site> <action> --profile <selector> [args...]`。
- 实现类型化站点适配器注册与自动发现机制（内置适配器自动发现，且支持通过 `--adapter-dir <path>` 或环境变量 `CBROWSER_SITE_ADAPTER_DIR` 从外部/系统临时目录加载或覆写站点适配器以支持临时兜底执行）。
- 实现站点公共执行底座：强制显式 `--profile` 解析（绝不静默默认或猜测 Profile）、网络策略预检（`domestic_direct` / `overseas_proxy` 与可选显式覆盖开关）、严格基于既有受控 CDP 会话与 `/exchange` 文件互传（禁止裸 CDP/Playwright/Cookie 导出）、受管页创建/复用/清理、`about:blank` 假阳性防护、Cloudflare `wait_for`、首页预热再页内跳转辅助、同源安全 `fetch`（含 64 位长整数 ID 防截断与非 JSON/空体防护）。
- 实现统一安全与风控护栏：风控/验证码/Turnstile/二次登录墙/429 熔断器（立即中止不重试，返回标准错误码与工作台协同链接 `http://127.0.0.1:<port>/session/<profile_id>`）、写操作显式确认门禁（`--confirm` / `--publish` 与安全默认草稿模式）、单 Profile 串行执行锁、敏感字段脱敏器、以及可配置的外部凭据提供者接口（Bitwarden/kkmail，绝不硬编码个人条目名或路径，绝不回显或落盘明文凭据）。
- 实现非 Profile 站点本地配置读写（默认 `~/.config/cbrowser/sites.json`，`0600` 原子写，支持 CLI 显式覆写配置文件路径），仅用于保存站点级非身份偏好（如默认项目 ID、凭据条目别名等），严禁保存或隐式填充 `--profile`。

### 非范围

- 不在本 task 内实现具体业务站点（抖音、知乎、Google Flow 等 14 个站点在后续独立 task 实现）。
- 不新增独立顶层二进制入口名（统一挂载在 `cbrowser-agent site` 下）。
- 不引入第二套脚本语言或 YAML DSL 引擎，不修改服务端 `next_core` 协议或削弱 `CdpTunnelFilter` 围栏。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：执行 `cbrowser-agent site list`、`cbrowser-agent site info <site>` 与 `cbrowser-agent site schema [site]` 均在 `stdout` 输出标准 JSON 信封（`{"ok": true, "data": ...}`），完整列出已注册站点的名称、网络策略、支持子命令、参数定义与安全等级（`read` / `draft` / `write` / `auth`）；查询未知站点时返回 `{"ok": false, "error": {"code": "site_not_found", ...}}` 且退出码非零。
- [ ] AC-0002：执行任意站点动作 `cbrowser-agent site <site> <action>` 时，若未显式传入 `--profile` 则直接拒绝执行并返回结构化错误与非零退出码；CLI 既不从本地配置文件读取默认 Profile，也不隐式猜测环境。
- [ ] AC-0003：传入 `--adapter-dir <dir>` 或设置 `CBROWSER_SITE_ADAPTER_DIR` 指向临时目录中的自定义/覆写适配器时，`site list`、`site schema` 与 `site <site> <action>` 均能发现并优先执行临时目录中的覆写版本，且不修改仓库内任何文件；目录不存在或加载失败时返回结构化错误而非静默吞错。
- [ ] AC-0004：站点网络策略预检能在执行前核对目标 Profile 的代理配置与站点声明策略（`domestic_direct` 要求直连无代理，`overseas_proxy` 要求已绑定代理）；策略不匹配时默认拒绝执行并返回含明确诊断信息的 `network_policy_mismatch` 错误，仅在用户显式传入覆盖开关时放行。
- [ ] AC-0005：公共页面执行辅助具备 `about:blank` 域名校验等待、Cloudflare `Just a moment` / `Attention Required` 脱离等待、先首页停留再页内导航预热，以及同源 `fetch` 安全封装（自动在 `JSON.parse` 前把 16 位及以上 JSON 整数 ID 转为字符串，且遇到空 body 或非 JSON HTML 响应时返回结构化结果而非触发异常关页）。
- [ ] AC-0006：统一风控熔断器检测到验证码、滑块、Turnstile、`punish`/`baxia`/`risk_handler`、429 限流或二次登录墙信号时，立即中止后续步骤且不自动重试，输出标准 JSON 错误信封（含稳定风控错误码、触发信号摘要与对应环境的工作台人工协同 URL）。
- [ ] AC-0007：写操作安全门禁对标记为不可逆写入或公开发布的动作强制校验显式确认参数（未确认时拒绝提交并返回 `confirmation_required` 结构化提示）；单 Profile 串行执行锁在同 Profile 并发调用时阻止重入冲突并返回可诊断错误。
- [ ] AC-0008：非 Profile 站点配置文件采用 `0600` 原子写入且拒绝持久化 `profile` 键；凭据提供者辅助与脱敏器确保凭据值、卡号/CVV 与订阅链接在 `stdout`、`stderr` 与错误对象中零明文泄漏。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 来源：无

### 有意不测

- 真实第三方网站线上风控弹窗：本 task 仅构建公共框架与熔断器，用本地模拟响应、Mock 会话与 CLI 契约测试完整验证；真实站点验证由各站点实现 task 承担。

### 测试策略

- 使用单元测试与 CLI 子进程测试覆盖注册表发现、临时目录覆写、显式 `--profile` 强制校验、网络策略预检、64 位整数 ID 防截断、非 JSON 响应容错、风控熔断信封、写操作确认门禁、单 Profile 串行锁、`0600` 原子配置与敏感字段脱敏。
- 运行全量门禁 `scripts/run_gates.sh` 确认无回归且满足最小用例基线。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：新增 `site` 子命令解析可能影响既有 `cbrowser-agent` 顶层遗留 `--profile` 动作运行模式或已有子命令兼容性。
- 回退：通过完整回归既有 `agent_executor` CLI 单元测试验证零回归，必要时可独立回退本 task 单一提交。

### 依赖与约束

- 必须严格复用既有 `ExecutorSession`、`ControlPlaneClient`、受控 CDP 隧道与 `cbrowser.shared.atomic_write` / `cbrowser.redact`，严禁绕过 `CdpTunnelFilter` 或导出浏览器 Cookie。
- 不得在生产代码或测试夹具中硬编码任何开发者本机路径或个人环境名。

### Finalization 时更新的 blueprint

- `docs/blueprint/automation.md`：补充 `cbrowser-agent site` 站点适配器框架、公共执行底座与临时目录覆写能力说明。
- `docs/specs/agent_executor.md`：登记本 task 并补充 `cbrowser-agent site` 子命令与统一契约条款。
