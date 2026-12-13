# 闲鱼（`goofish.com`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site xianyu <action> --profile <selector>`（`cbrowser-agent site schema xianyu` 查参数）；下文手工操作仅作兜底与排障参考。

面向二手商品检索、商品信息提取与买卖家 IM 客服沟通的 `cbrowser-agent` 实战指南。

## 1. 登录态与风控检测

- **域名**：`https://www.goofish.com`（国内直连环境，切勿挂海外代理操作国内电商账号）。
- **登录态判定**：
    - Cookie 存在 `unb`、`tracknick`、`_m_h5_tk`（`tracknick` 可能含 unicode 转义）。
    - 访问 `https://www.goofish.com/personal` 若未重定向至 `passport.(taobao|goofish).com` 且正文不含 `请先登录|登录后` 即有效。
- **风控熔断信号**：
    - URL 或正文出现 `验证码|安全验证|异常访问|punish|baxia`。
    - MTOP 返回 `ret[0]` 命中 `FAIL_SYS_SESSION_EXPIRED|SESSION_EXPIRED|FAIL_SYS_TOKEN` 为会话过期。
    - 一旦命中滑块或安全验证，**立即停止一切操作**，交由用户在工作台人工处理。

## 2. 搜索商品与提取商品详情

闲鱼同时支持 **前端 MTOP SDK 同源直调（结构化最强）** 与 **页面 DOM 提取（直观稳健）**。

### 2.1 复用页面内置 `window.lib.mtop.request`（零手写签名）

**核心原则**：绝不手写 `_m_h5_tk` MD5 签名，先打开 `goofish.com` 页面等待 `window.lib?.mtop?.request` 就绪后在 `extract` 内直接调用，由官方 SDK 自动管理签名与令牌续期：

- **搜索商品**：先导航至 `https://www.goofish.com/search?q=<keyword>` 稳定后调用：
    - API：`mtop.taobao.idlemtopsearch.pc.search`（`v: "1.0"`, `type: "POST"`, `ecode: 0`, `sessionOption: "AutoLoginOnly"`）
    - 参数：`pageNumber`, `keyword`, `rowsPerPage: 30`, `fromFilter: true|false`, `searchReqFromPage: "pcSearch"`；可选价格区间 `propValueStr: { searchFilter: "priceRange:<min>,<max>;" }`（元）；可选地区 `extraFilterValue: JSON.stringify({ divisionList: [{ province, city }], excludeMultiPlacesSellers: "0", extraDivision: "" })`。
    - 数据路径：`response.data.resultList[].data.item.main` -> `clickParam.args`（`item_id`, `price`, `p_city`, `wantNum`）+ `exContent`（`title`, `area`, `condition`/`stuffStatus`, `brand`, `fishTags`/`creditText`）。
- **商品详情**：先导航至 `https://www.goofish.com/item?id=<itemId>` 稳定后调用：
    - API：`mtop.taobao.idle.pc.detail`（`v: "1.0"`, `data: { itemId }`）
    - 数据路径：`data.itemDO`（`title`, `desc`, `soldPrice`/`defaultPrice`, `originalPrice`, `wantCnt`, `collectCnt`, `browseCnt`, `itemStatusStr`, `itemLabelExtList`, `imageInfos[].url`）与 `data.sellerDO`（`nick`, `sellerId`, `publishCity`, `xianyuSummary`, `replyRatio24h`, `replyInterval`）。

### 2.2 页面 DOM 轻量提取（已实测验证）

- **搜索结果页**（`https://www.goofish.com/search?q=<keyword>`）：直接选取 `a[href*="item?id="]` 提取链接、商品 ID、标题与价格。
- **商品详情页**（`https://www.goofish.com/item?id=<itemId>`）：
    - 提取卖家名、城市、活跃时间、信用/好评率、价格、邮费、浏览数、描述与属性规格。
    - **发起聊天按钮**：`a[class^="want--"]`（文本为 `聊一聊`），真实 CDP `click` 后即可跳转至与该卖家的 IM 对话页。

## 3. 客服 / 卖家 IM 消息收发（纯 DOM + 真实 CDP）

- **路由**：
    - 会话收件箱：`https://www.goofish.com/im`（已在 `/im` 时尽量复用标签不重载）。
    - 指定会话直达：`https://www.goofish.com/im?itemId=<itemId>&peerUserId=<peerUserId>`。
- **读取收件箱列表**：
    - 优先匹配 `a[href*="/im"]` 或含 `itemId=`/`peerUserId=` 的链接。
    - 若当前版本无 `<a>` 链接，选取 `#conv-list-scrollable [class*="conversation-item"]` 读取对方昵称、未读数（`sup[title]`）、时间与最后一条消息摘要；点开目标会话后可从更新后的 `location.href` 读取 `itemId` 与 `peerUserId`。
- **读取聊天记录**：
    - 顶部对方信息：`[class*="message-topbar"]` 内 `[class*="text1"]`（昵称）、`[class*="text2"]`（脱敏 ID）；关联商品卡 `main a[href*="/item?id="]`。
    - 消息列表：`#message-list-scrollable` 或 `[class*="message-list"]` 内 `[class*="message-row"] [class*="message-text"]`（过滤 `发送` / `闲鱼号` / `立即购买` / `^消息\d*\+?$` 等控件文本）。
- **自动发消息给卖家/客服**：
    1. 从商品详情页点击「聊一聊」或直接打开 `/im` 选中目标会话。
    2. `snapshot` 定位非禁用的 `textarea` 输入框，使用真实 CDP `input` 注入消息文本（规避 React 受控值不更新问题）。
    3. 仅在确认发送内容无误且获用户授权时，定位文本精确为 `发送` 的 `button` 执行 CDP `click`。
    4. **强后置验证**：发送后轮询 3 秒，核对消息列表总条数增加且末条消息文本与发送内容完全一致，防止静默丢包。

## 4. 发布闲置参考

- 入口：`https://www.goofish.com/publish`。
- 顺序：先选择商品分类（类目决定后续动态表单字段）-> CDP `input` 填标题/描述/价格/原价并选成色 -> 宿主机图片先 `cbrowser-agent artifacts push` 推入 `/exchange/uploads/` 再 `set_input_files` 注入 `input[type="file"]`（最多 9 张）-> 确认无误后点击发布并轮询 URL 变为 `item?id=\d+`。
