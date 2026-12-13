# 京东（`jd.com`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site jd <action> --profile <selector>`（`cbrowser-agent site schema jd` 查参数）；下文手工操作仅作兜底与排障参考。

面向京东商品搜索、商品详情/价格提取与咚咚客服沟通的 `cbrowser-agent` 实战指南。

## 1. 登录态与风控检测

- **登录态判定**：
    - Cookie 存在 `pin` 或 `thor`；首页顶栏显示用户名。
    - 验活页面：`https://home.jd.com/`（提取 `pin` cookie 与 `.user-info, #aliveUserName, .user-name`）。
- **风控与门禁信号（命中止步）**：
    - 登录跳转：`passport.jd.com`、`/login.aspx`、标题含 `京东-欢迎登录|京东登录`。
    - 限流：`访问过于频繁|操作过于频繁|请求过于频繁`。
    - 安全验证：`risk_handler|安全验证|安全校验|滑块|captcha|验证中心|京东验证`。
    - 一旦出现安全验证或限流，立即停止操作并交用户在工作台人工处理。

## 2. 搜索商品（已实测验证）

- **路由**：`https://search.jd.com/Search?keyword=<keyword>&enc=utf-8`（实测 0 风控直出 30 条 SKU）。
- **冷启动空页坑**：偶现 0 卡片且无风控提示的瞬态空页，确认非门禁且非真实无结果（`没有找到相关|暂无相关商品`）时最多重试 1 次。
- **稳定选择器**：
    - 商品卡片：`div[data-sku]`，读取 `data-sku` 拼详情链接 `https://item.jd.com/<sku>.html`。
    - 标题：`[class*="_goods_title_container"] span[title], [class*="_goods_title_"] [title]`（回退 `¥` 前文本并去除 `广告/自营/秒杀/PLUS` 标签）。
    - 价格：`[class*="_price_"]`（回退正则 `¥([\d,.]+)`）。
    - 店铺：`[class*="_name_"] [class*="_limit_"], [class*="_shop_"] a, .p-shop a`（或自营标识）。

## 3. 商品详情、实时价格与图文参数（已实测验证）

- **路由**：`https://item.jd.com/<sku>.html`（实测 0 风控完整加载）。
- **实时价格 API（优先）**：
    - 同源请求 `GET https://p.3.cn/prices/mgets?skuIds=J_<sku>&type=1`（`credentials: 'include'`），依次取 `p`（现价）/ `op` / `m`，排除 `-1.00`。
    - 失败回退 DOM：`.J-p-<sku>`、`[class*="price"] [class*="num"]`、`.p-price strong`。
- **规格与参数**：
    - 已选 SKU：`.specification-series-layout` / `.specification-group` 下含 `--selected` / `.selected` 项。
    - 规格参数表：`#SPXQ-title` 区块 `.attrs`、`#parameter2` 或 `.Ptable`。
- **主图与详情图**：
    - 缩略图转高清原图：将 `360buyimg.com` 路径中 `/s\d+x\d+_jfs/` 替换为 `/jfs/`。
    - 图文详情 API 兜底：`GET https://api.m.jd.com/client.action?appid=item-v3&functionId=pc_item_getWareGraphic&client=pc&clientVersion=1.0.0&body={"skuId":"<sku>"}`（解析 `data.graphicContent` 中的图片 URL）。
- **购物车查询与加购**：
    - 查购物车：`GET https://api.m.jd.com/api?appid=JDC_mall_cart&functionId=pcCart_jc_getCurrentCart&body={"serInfo":{"area":"22_1930_50948_52157"}}`（带 `referer: https://cart.jd.com/`）。
    - 加购直达：`https://cart.jd.com/gate.action?pid=<sku>&pcount=1&ptype=1`（仅用户授权时执行）。

## 4. 联系客服与获取客服消息（实测关键发现）

- **触发方式（必须真实 CDP `click`）**：
    - 商品详情页的「联系客服」按钮位于 `.top-shop-btn .top-text`（文本精确为 `联系客服`）或右侧悬浮栏 `客服`。
    - **关键坑点**：在 `extract` 中用 JS `el.click()` 会因缺少真实用户手势而无法弹出新客服标签页；**必须先 `snapshot` 找到「联系客服」的 `ref`，再用 CDP `click` 点击**，随后用 `targets` / `wait_for_target_count` 捕获新弹出的客服窗口。
- **京东客服子域路由与二次登录门禁（实测发现）**：
    - 京东网页版咚咚客服直达地址为：`https://jdcs.jd.com/index.action?pid=<sku>`（带商品上下文 `pid`）。
    - **重要安全边界**：即使主站 `www.jd.com` / `item.jd.com` 已处于登录态，`jdcs.jd.com` 客服子域仍常独立跳转至 `https://passport.jd.com/new/login.aspx?ReturnUrl=https%3A%2F%2Fjdcs.jd.com%2F...` 要求二次登录或扫码确认。
    - 遇到 `passport.jd.com` 二次门禁时，**严禁高频尝试密码撞库**，直接引导用户在 `http://127.0.0.1:56661/session/<profile_id>` 完成扫码登录，登录跳转回 `jdcs.jd.com` 后再继续自动读取聊天记录与发送咨询消息。
- **会话读写**：进入 `jdcs.jd.com` 聊天主界面后，通过 `snapshot` 定位左侧店铺/商品会话、中间消息流（提取机器人/人工客服回复文本；如需转人工可发送「转人工」）及底部输入框，用 CDP `input` + 点击「发送」完成交互，发送后复检消息流末尾确认送达。
