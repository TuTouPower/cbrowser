# Task spec

## 背景

`assets/skills/cbrowser-agent/sites/` 中已沉淀 VCC 虚拟卡（`vcc_agency.md`）与 FlowerCloud 机场（`flower_yt.md`）两个海外账户与工具站点的实战经验，涵盖会话过期检测、Bitwarden/kkmail 可配置自动重登与 Turnstile 人机交接、余额/卡片/订单财务明细与套餐流量查询，以及严格的资金安全与敏感信息脱敏红线。本 task 将这两个站点的全部文档能力固化为 `cbrowser-agent site` 下的确定性站点适配器与 CLI 命令。

## 契约区

### 范围

- 固化 `vcc`（别名 `vcc_agency`）适配器（`overseas_proxy`）：
    - `status`（同源 `/um/user/current` 与 `/dashboard` 重定向检测）；
    - `login`（打开 `/auth/login`，检测 Cloudflare Turnstile 是否自动通过、若停留在人工挑战立即熔断交人；通过可配置的 Bitwarden 条目/TOTP 与 kkmail 验证码参数完成零明文输入登录，不手写 RSA/AES 加密 POST）；
    - `balance`（`/bc/api_client/current` 总余额、可用余额、总充值、处理中金额、开卡费与充值费率）；
    - `recharges`（`/bc/api_client/recharge_record`）；
    - `daily-consume`（`/bc/consume/daily`）；
    - `notifications`（`/bc/api_client_inform`，支持分页与未读筛选）；
    - `cards`（打开 `/bin-manage` 等待前端表格及并发拉取的 `Balance` 列加载完成后提取并支持翻页；默认严格掩码卡号/有效期/CVV；可选 `--reveal-detail --confirm` 读取指定卡片弹窗详情并保证零落盘、零日志持久化）；
    - `orders`（支持 `open-card`、`card-recharge`、`account-recharge`、`consumption-history`、`financial-details` 五类订单/消费/财务明细页面表格或接口提取）。
    - 严格红线：不提供任何自动开卡、卡片充值（`Recharge`）、余额转出（`Roll-Out`）或销卡（`Dispose`）写操作命令。
- 固化 `flower`（别名 `flower_yt`）适配器（`overseas_proxy`）：
    - 支持通过参数或非 Profile 站点配置指定域名（默认 `flower.yt`，兼容历史备选 WHMCS 域名）。
    - `status`（内置 Cloudflare `wait_for` 与 `form[action*="dologin.php"]` / `#inputEmail` 过期检测）；
    - `login`（通过可配置 Bitwarden/kkmail 参数经 stdin/CDP 注入完成 WHMCS 登录，零明文落盘与回显，复核 `#inputEmail === null`）；
    - `overview`（`/clientarea.php` 可用余额、未付款账单数、已激活服务与到期时间）；
    - `services`（同源读取 `/clientarea.php?action=services` 并过滤 `有效的` / `Active` 服务及 `service_id`）；
    - `traffic`（提取指定或当前有效 `productdetails` 页面的套餐名、到期日与付费周期、下次重置日、总用量/总额度及上传/下载 GB，**强制对页面内全部 Clash/Trojan/Surge/Shadowrocket 等订阅链接执行脱敏移除**）。
    - 严格红线：不提供任何「重置订阅」「流量重置」「续费套餐」或支付未付款账单的写操作命令。

### 非范围

- 不实现任何 VCC 资金变更操作（开卡/充值/转出/销卡）或 FlowerCloud 重置/续费/付款操作。
- 不硬编码个人 Bitwarden 条目 ID/名称、Bitwarden session 文件路径、kkmail 配置或测试 Profile 名称。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：`cbrowser-agent site list` 注册包含 `vcc` 与 `flower` 且网络策略均为 `overseas_proxy`；两站所有子命令可通过 `site schema` 自省、强制要求显式 `--profile`，且不暴露任何资金变更、续费、支付或订阅重置命令。
- [ ] AC-0002：VCC 适配器 `cards` 默认仅输出掩码卡号/有效期/CVV，请求完整卡片详情时强制校验 `--reveal-detail --confirm` 且脱敏日志不留痕；`login` 检测到人工 Turnstile 挑战时立即熔断交人而不尝试绕过，所有凭据来源均通过可配置参数注入且零明文回显。
- [ ] AC-0003：FlowerCloud 适配器支持通过参数或配置覆盖 WHMCS 域名，内置 Cloudflare `wait_for` 脱离与过期判定；`services` 仅保留有效服务并过滤已删除/已取消项；`traffic` 准确提取套餐、到期日、重置日与流量数据，且强制脱敏剔除全部客户端订阅 URL（验证原始页面含订阅链接时输出 JSON 中绝不出现订阅明文 URL）。
- [ ] [deploy] AC-0004：在指定测试环境（`173`，核对并按需切换海外代理、完成后完整还原原代理配置）中执行 `vcc` 与 `flower` 的只读查询命令，均返回合法结构化 JSON 或在遇到登录过期/Turnstile 时准确触发标准化熔断回执，且输出中无任何订阅链接或敏感凭据明文泄漏，生产代码零硬编码 `173`。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0004：依赖真实公网站点（`vcc.agency` 与 `flower.yt`）、海外代理出口与测试环境 `173` 的实时登录态，无法纳入离线确定性单测；替代验证方式为实施期在 `173` 环境按代理规范逐站实测只读命令并核查脱敏输出，其余 AC-0001 至 AC-0003 全部通过自动化单元测试覆盖。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 来源：无

### 有意不测

- 真实自动提交 VCC 资金按钮或 FlowerCloud 续费/重置按钮：产品红线禁止此类写动作，通过 schema 契约测试断言对应危险动作不存在。

### 测试策略

- 编写单元测试覆盖 VCC 登录过期/Turnstile 熔断、余额/卡片表格与翻页解析、默认掩码与 `--reveal-detail --confirm` 门禁、五类订单路由映射，以及 FlowerCloud 自定义域名、CF 等待、有效服务过滤、流量字段提取、订阅 URL 强脱敏与零凭据明文泄漏。
- 在 `173` 环境下按海外代理切换与还原规程完成只读实机验证，并运行 `scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：敏感财务/订阅信息若在异常堆栈或原始页面文本中透出，可能造成凭据或订阅链接泄漏。
- 回退：全部输出必经公共脱敏器清洗并由单测验证；改动隔离于独立站点模块，可单提交回退。

### 依赖与约束

- 依赖 `t0380` 提供的站点框架、CF 等待、统一风控熔断器、可配置凭据提供者接口与敏感脱敏器。
- 严禁在代码中硬编码个人环境名、Bitwarden 条目 ID/路径或邮箱地址。

### Finalization 时更新的 blueprint

- `docs/specs/agent_executor.md`：登记本 task 至 front matter `tasks` 清单。
