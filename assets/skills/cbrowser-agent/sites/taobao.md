# 淘宝 / 天猫（`taobao.com` / `tmall.com`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site taobao <action> --profile <selector>`（`cbrowser-agent site schema taobao` 查参数）；下文手工操作仅作兜底与排障参考。

面向淘宝与天猫商品搜索、商品信息提取及客服沟通的 `cbrowser-agent` 实战指南。

## 1. 登录态与严格反风控规则

淘宝/天猫对直接深链跳转与高频抓取极为敏感，**必须严格遵守以下规则**：

1. **绝不直接 `new_page` 打开详情页/搜索页/购物车**：
    - 实测直接 `new_page` 跳 `detail.tmall.com/item.htm?id=...` 易立即触发加载后二次重定向（疑似 `punish` / 安全校验跳转）。
    - **正确做法**：先打开并停留 `https://www.taobao.com`（等待 2~3 秒确认首页完全加载、登录态正常），再在**同一标签页内通过点击商品链接或页内 `location.href = targetUrl` 跳转**，补齐同源 Referer 与首页风控上下文，加载后等待 5~8 秒再提取。
2. **登录态判定**：
    - Cookie 含 `tracknick`；首页顶栏显示用户名（无「亲，请登录」）。
    - 深度验活可访问 `https://i.taobao.com/my_itaobao`，确认未跳 `login.taobao.com/member/login` 且页面含有效 `userId`。
3. **风控熔断检测（命中即停，严禁自动重试）**：
    - **URL 信号**：路径含 `/punish`、`/captcha`、`/verify`，或 query 含 `_____tmd_____`、`x5sec`。
    - **标题/正文信号**：命中 `安全验证|滑块验证|访问受限|账号异常|账户异常|亲，小二正忙|captcha|security verification`。
    - **DOM 信号**：`#nocaptcha`、`#nc_1_wrapper`、`#baxia-dialog-content` 处于可见态（宽/高 > 0 且祖先无 `display:none` / `visibility:hidden`）。
    - 命中上述任一信号立即熔断，通知用户在工作台 `http://127.0.0.1:56661/session/<profile_id>` 人工处理。

## 2. 搜索商品（已实测验证）

- **路由**：从首页跳转至 `https://s.taobao.com/search?q=<keyword>`（可选排序 `&sort=sale-desc` 销量降序 / `&sort=price-asc` 价格升序）。
- **懒加载**：向下滚动 2~3 屏触发卡片完整渲染。
- **CSS Modules 抗 hash 选择器**：
    - 商品链接：`a[href*="item.taobao.com"], a[href*="detail.tmall.com"]`
    - 卡片容器：`[class*="doubleCard--"]`
    - 标题：`[class*="title--"]`
    - 价格：`[class*="priceInt--"]` + `[class*="priceFloat--"]`
    - 销量：`[class*="realSales--"]`
    - 店铺：`[class*="shopName--"]`（清洗前缀 `\d+年老店`、`回头客[\d万]+`）
    - 地域：`[class*="procity--"]`
    - **`item_id` 兜底取法**：若卡片无显式 `href`，沿卡片向上遍历最多 3 层父节点读取 `data-spm-act-id`（10+ 位数字），拼 `https://item.taobao.com/item.htm?id=<itemId>`。

## 3. 商品详情、评价与加购

- **商品详情**（`https://item.taobao.com/item.htm?id=<id>` 或天猫详情页，务必经首页页内跳转进入）：
    - 标题：`[class*="mainTitle--"]`（回退 `document.title`）。
    - 价格、销量、店铺名、发货地、SKU 规格优先从主内容区 `innerText` 与规格容器 `[class*="skuItem--"]` / `[class*="valueItem--"]` 联合提取（过滤 `disabled` / `gray` 不可选规格）。
- **评价读取（同源/JSONP）**：
    - 从详情页提取 `sellerId`（店铺/卖家 ID），可按需请求 `https://rate.tmall.com/list_detail_rate.htm?itemId=<id>&sellerId=<sid>&order=3&currentPage=1&append=0&content=1&needFold=0`（JSONP 回调解析 `rateDetail.rateList`），注意低频请求。
- **加购校验原则**：确认命中唯一「加入购物车」按钮才执行单次 CDP `click`，并用前后对比新增 toast 文本（`成功加入购物车|已加入购物车` vs `请选择|请先选择`）判定结果。

## 4. 联系客服与获取客服回复

- **发起客服聊天**：
    - **路径 A（商品详情页）**：在详情页通过 `snapshot` 定位「客服 / 联系客服 / 旺旺」按钮并执行真实 CDP `click`（不可用 JS `.click()`，易被浏览器拦截弹窗或丢失手势），随后用 `wait_for_target_count` 捕获弹出的网页版旺旺/千牛客服窗口（或页内客服浮层）。
    - **路径 B（已买到的宝贝订单页）**：经首页进入「已买到的宝贝」找到目标订单，点击「和我联系 / 联系卖家」进入对应订单售后客服会话。
- **读写客服消息**：
    - 在网页版客服窗口内，先用 `snapshot` 区分左侧会话列表、中间聊天记录区（提取历史与最新客服回复文本，注意部分客服窗口位于子 `iframe`，`snapshot` 会自动按 `f1e*` 帧隔离编号）及底部输入框。
    - 发送消息时使用真实 CDP `input` 填入文案，确认获授权后点击「发送」或 `press_key: "Enter"`；发送后复检聊天记录区末尾确认消息上屏，并定时轮询读取客服新回复。
    - 若点击客服时弹出「打开阿里旺旺客户端」外部协议提示框，取消客户端唤起并选择「网页版客服 / 在浏览器中继续聊天」。
