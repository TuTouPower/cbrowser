# FlowerCloud 机场（`flower.yt`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site flower <action> --profile <selector>`（`cbrowser-agent site schema flower` 查参数）；下文手工操作仅作兜底与排障参考。

面向 FlowerCloud（WHMCS 客户中心）的 `cbrowser-agent` 实战指南，覆盖 Cloudflare 自动等待、会话过期检测、Bitwarden 联动自动登录，以及套餐有效期、余额与流量额度查询。

> **网络要求**：需绑定海外代理（如美国节点）访问；直连易超时或被阻断。备选历史域名（以 Bitwarden 中记录为准）结构同为 WHMCS `clientarea.php`。

## 1. Cloudflare 挑战等待（避坑必看）

打开 `https://flower.yt/clientarea.php` 时，首次访问常触发 Cloudflare `Just a moment...` JS 自动验证（约 3~6 秒后自动跳转回客户中心）：

- **正确等待方式**：在 `wait_for` 步骤里显式排除 CF 标题，**严禁在 `extract` 内 `setTimeout` 硬等**（页面自动跳回时会销毁执行上下文导致 `Inspected target navigated or closed` 并触发自动清理）：
    ```json
    {
      "action": "wait_for",
      "expression": "location.hostname.includes('flower.yt') && document.readyState === 'complete' && !/just a moment|attention required/i.test(document.title)",
      "timeoutMs": 20000
    }
    ```
- 若超时仍停留在 CF 人工勾选 Turnstile 界面，立即停手并通知用户在工作台 `http://127.0.0.1:56661/session/<profile_id>` 手动通过。

## 2. 登录态检测与自动登录（实测验证通过）

`flower.yt` 的 PHP Session 有效期短，极易掉登录：

1. **过期判定**：访问 `https://flower.yt/clientarea.php` 后，页面出现 `form[action*="dologin.php"]` 及输入框 `#inputEmail`、`#inputPassword`（且 `body.login`），即表示未登录或会话已过期。
2. **自动登录步骤（联动 `bitwarden-vault`）**：
    - `snapshot` 获取 `#inputEmail`（邮箱）、`#inputPassword`（密码）与登录按钮（`button.c-btn` / `button[type="submit"]`）的 `ref`。
    - 从 Bitwarden 查询 `flower.yt` 对应条目，使用 `jq` 经 stdin 管道将凭据注入 `cbrowser-agent run`（全程不打印、不落盘明文密码）：
        ```bash
        export BW_SESSION="$(cat ~/.local/state/my_file/bitwarden/session)"
        ITEM_ID="$(bw list items --search flower.yt | jq -r '.[0].id')"
        U="$(bw get username "$ITEM_ID")"
        P="$(bw get password "$ITEM_ID")"
        jq -n --arg tid "$TARGET_ID" --arg u "$U" --arg p "$P" \
          --arg r1 "$EMAIL_REF" --arg r2 "$PASS_REF" --arg r3 "$BTN_REF" '{
          version: 1,
          steps: [
            {action: "adopt", targetId: $tid},
            {action: "input", ref: $r1, text: $u},
            {action: "input", ref: $r2, text: $p},
            {action: "click", ref: $r3}
          ]
        }' | cbrowser-agent run --profile <profile>
        unset U P
        ```
    - 登录后等待页面重新加载，复核 `document.querySelector('#inputEmail') === null` 且出现「可用余额 / 产品服务」即确认登录成功。
    - 若未来站点启用邮箱验证码或二次验证，联动 `oms` 的 `kkmail-skill` 检索最新验证邮件提取验证码填入。

## 3. 查询账户余额、有效套餐与流量额度

### 3.1 客户中心概览（`/clientarea.php`）

直接读取页面文本提取：

- **可用余额**（`可用余额` 区块，如 `￥0.00CNY`）
- **未付款账单数**与**已激活的产品/服务**名称及到期时间。

### 3.2 定位有效服务 ID（`/clientarea.php?action=services`）

在已登录页内同源 `fetch('/clientarea.php?action=services', {credentials: 'include'})` 并用 `DOMParser` 解析 `table tbody tr`：

- 过滤状态列包含 `有效的` 或 `Active` 的服务行（忽略 `已删除` / `已取消` 历史订单）。
- 从行内 `a[href*="productdetails"]` 或 `tr[onclick]` 中提取 `clientarea.php?action=productdetails&id=<service_id>`。

### 3.3 提取实时流量额度与重置日期（`/clientarea.php?action=productdetails&id=<service_id>`）

导航或同源 `fetch` 该详情页后提取结构化字段：

- **当前套餐**：套餐名称（如 `Global Acceleration Max`）
- **到期日**与付费周期（如 `到期日: YYYY/MM/DD (月付)`）
- **下次重置日**（如 `下次重置日: YYYY/MM/DD`）
- **流量使用**：总用量格式 `<已用>GB / <总额度>GB`（如 `120.50GB / 1000GB`），以及拆分的 **上传**（GB）与 **下载**（GB）。

## 4. 安全边界

- **禁止外泄订阅链接**：产品详情页包含 Clash / Trojan / Surge / Shadowrocket 等多种客户端订阅链接，提取页面正文时应对所有 `https://...` 订阅 URL 脱敏处理，严禁写入日志、仓库或公开输出。
- **禁止自动重置与付款**：严禁未经用户明确确认点击「重置订阅」「流量重置」「续费套餐」或支付未付款账单。
