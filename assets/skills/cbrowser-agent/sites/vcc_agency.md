# VCC 虚拟信用卡（`vcc.agency`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site vcc <action> --profile <selector>`（`cbrowser-agent site schema vcc` 查参数）；下文手工操作仅作兜底与排障参考。

面向海外虚拟信用卡管理的 `cbrowser-agent` 实战指南，覆盖会话过期检测、自动重登（联动 Bitwarden / kkmail 与人机协同）、账户余额查询、名下虚拟卡列表及消费/财务明细查询。

> **网络要求**：需要绑定海外（建议美国静态家宽）代理的 Profile 访问；国内直连不可达。

## 1. 会话过期检测与自动重登

`vcc.agency` 会话过期频繁，任何操作前先做验活：

1. **登录态特征**：
    - Cookie：`access_token`
    - `localStorage`：`user`、`current`、`sessionSecret`
    - 同源验活接口：`GET https://vcc.agency/um/user/current`（返回 `{code: 0, content: {...}}` 为有效；HTTP 401 或 `code !== 0`，或打开 `/dashboard` 被重定向至 `/auth/login` / `/login` 判定已过期）。
2. **自动登录流程（联动 `oms`）**：
    - 打开 `https://vcc.agency/auth/login`（或 `/login`），注意页面顶部会加载 **Cloudflare Turnstile**（`challenges.cloudflare.com/turnstile/v0/api.js`），登录接口强校验人机 token（前端逻辑缺 token 报 `Please complete human verification`）。
    - **禁止尝试绕过 Turnstile**：等待 5~8 秒观察 Turnstile 是否自动通过；若停留在勾选/挑战态，立即停手通知用户在 `http://127.0.0.1:56661/session/<profile_id>` 手动点选通过。
    - **凭据填写（零明文落盘）**：通过 `oms` 的 `bitwarden-vault` 读取 `vcc.agency` 登录条目（或页面支持 Google OAuth 走 `/oauth_login/google/callback` 时复用意图账号），用 `jq` 组装 JSON 管道传给 `cbrowser-agent run` 的 `input` 步骤填入邮箱与密码，再 CDP `click` 登录按钮。前端会自动拉取 `/login/public_key` 进行 RSA + AES `sessionSecret` 加密登录，不要手动模拟加密 POST。
    - **两步验证（`/auth/two-step` 或 `/need_verify`）**：
        - 若为 TOTP：用 `bw get totp <item_id>` 动态生成 6 位码填入。
        - 若为邮箱验证码：通过 `oms` 的 `kkmail-skill` 触发同步并检索最新含 `VCC` / `verify` / `code` 的邮件，提取验证码填入提交。

## 2. 查账户总余额与充值记录（推荐同源 API）

在已登录的 `vcc.agency` 标签页内直接 `extract` 调同源 REST API（统一返回 `{code: 0, msg: "成功", content: ...}`）：

- **账户总余额与额度概览**：
    - `GET /bc/api_client/current`
    - 核心字段（位于 `content`）：
        - `balance`：账户总余额（USD）
        - `availableBalance`：可用余额（USD）
        - `fundAmount`：累计总充值金额（Total Deposit）
        - `fundHandleAmount`：加款处理中金额（Adding Funds）
        - `openCardFeeAmount` / `rechargeFeeAmountRate`：开卡费与充值费率
- **最近充值记录**：`GET /bc/api_client/recharge_record`
- **每日消费汇总**：`GET /bc/consume/daily`
- **站内通知**：`GET /bc/api_client_inform?pageNumber=1&pageSize=10&read=false`

## 3. 查名下虚拟信用卡列表与单卡余额

- **关键坑点**：直接裸 `fetch('/bc/api_client/user_bank_card?pageNumber=1&pageSize=10&state=1')` 响应内容受前端 axios 拦截器与 `sessionSecret` 影响，易拿到空/未解密结构。**最稳方案是直接打开 `/bin-manage` 读取前端已渲染并自动拉好余额的表格**。
- **查询步骤**：
    1. 导航至 `https://vcc.agency/bin-manage`，等待表格 `table tbody tr` 渲染且余额列加载完毕（前端会自动并发拉取 `/bc/api_client/card_balance?bankNum=<bankNum>` 填入 `Balance` 列）。
    2. 用 `extract` 解析表头与数据行，标准列顺序：
        `CardNumber`（末 4 位如 `*1234`）、`Organization`（`VISA` / `MASTERCARD`）、`Balance`（如 `10.00 USD`）、`ExpiryDate`（默认掩码 `**/**`）、`CVV`（默认掩码 `***`）、`State`（`valid` 等）、`Remark`、`TotalConsume`、`CreateTime`、`Action`（`Recharge` / `Detail` / `Roll-Out` / `Dispose`）。
    3. **查看单卡完整卡号/有效期/CVV**：仅在用户明确需要时，对目标行点击 `Detail` 按钮打开弹窗提取，严禁将完整卡号、CVV 或有效期写入日志、草稿文件或提交记录。
    4. **翻页**：若卡片多于单页（默认 10 条），通过分页按钮依次切换提取。

## 4. 查订单、消费历史与财务明细

|查询目标|页面路径|对应后台接口参考|
|---|---|---|
|开卡订单|`/open-card-order`|`GET /bc/api_client/open_card?pageNumber=1&pageSize=10`|
|卡片充值订单|`/card-recharge-order`|读取页面表格|
|账户充值订单|`/account-recharge-order`|读取页面表格|
|消费历史（含扣款/退款）|`/consumption-history`|读取页面表格|
|财务明细|`/financial-details`|读取页面表格|

## 5. 安全与资金红线

- **写操作强确认**：开卡、卡片充值（`Recharge`）、余额转出（`Roll-Out`）、销卡（`Dispose` / `Batch Cancel`）均涉及真实资金与不可逆变更，未经用户逐次明确授权严禁点击提交。
- **风控合规**：平台严格限制拒付率/退款率（\<15%），禁止在 Steam/Walmart/Uber/Foodpanda 等受限商户或批量 $0 授权场景测试卡片。
