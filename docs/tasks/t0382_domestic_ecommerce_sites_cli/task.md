# Task spec

## 背景

`assets/skills/cbrowser-agent/sites/` 中已沉淀闲鱼（`xianyu.md`）、淘宝/天猫（`taobao.md`）与京东（`jd.md`）三个国内电商平台的实战经验，包含 MTOP SDK 同源直调、淘宝必须先首页预热再页内跳转的反风控链路、京东实时价与冷启动单次重试、以及三站网页版客服/IM 读写与风控熔断规则。本 task 将这三个国内电商平台的全部文档能力固化为 `cbrowser-agent site` 下的确定性站点适配器与 CLI 命令。

## 契约区

### 范围

- 固化 `xianyu` 适配器（`domestic_direct`）：
    - 只读：`status`（Cookie 与 `/personal` 验活）、`search`（优先 `window.lib.mtop.request` `mtop.taobao.idlemtopsearch.pc.search`，支持价格区间与省市地区过滤，支持 DOM 兜底）、`detail`（`mtop.taobao.idle.pc.detail` + DOM 兜底）、`im-list`（兼容链接与 `#conv-list-scrollable` 列表）、`im-read`（对方信息、关联商品卡与消息气泡清洗过滤）。
    - 交互与发布：`open-chat`（详情页真实 CDP 点击 `聊一聊`）、`im-send`（真实 CDP `input` + 显式 `--confirm` + 发送后 3 秒轮询复检条数增加与末条一致）、`publish`（按类目/表单/成色与 `/exchange` 推送最多 9 张图片注入，默认草稿/待确认，仅 `--publish --confirm` 提交并轮询 `item?id=`）。
- 固化 `taobao` 适配器（`domestic_direct`）：
    - 严格执行反风控导航原则：**绝不直接 `new_page` 打开搜索页/详情页**，统一先打开并停留 `https://www.taobao.com`，确认登录态后再在同标签页内点击或页内 `location.href` 跳转并等待稳定。
    - 只读：`status`（Cookie + 首页顶栏/`my_itaobao`）、`search`（支持 `sale-desc`/`price-asc` 排序、懒加载滚动、CSS Modules 抗 hash 选择器与 3 层祖先 `data-spm-act-id` 兜底）、`detail`（经首页跳转提取标题、价格、销量、店铺、发货地与可用 SKU）、`rates`（JSONP 评价低频拉取）、`cs-read`（网页版旺旺/千牛客服消息读取，支持子 iframe 帧隔离）。
    - 交互：`cart-add`（唯一命中校验 + 单次 CDP `click` + toast 前后对比确认，需 `--confirm`）、`cs-open`（详情页或已买订单真实 CDP `click` + `wait_for_target_count` 捕获窗口，跳过外部客户端唤起提示）、`cs-send`（真实 CDP `input` + `--confirm` + 上屏复检）。
- 固化 `jd` 适配器（`domestic_direct`）：
    - 只读：`status`（Cookie + `home.jd.com`）、`search`（`div[data-sku]` 提取，对非风控且非真实无结果的冷启动 0 卡片空页最多重试 1 次）、`detail`（优先 `p.3.cn/prices/mgets` 实时价 + DOM 回退、规格参数表、`360buyimg` `/jfs/` 高清原图转换与 `pc_item_getWareGraphic` 图文兜底）、`cart-list`（`pcCart_jc_getCurrentCart`）、`cs-read`（`jdcs.jd.com` 消息流读取）。
    - 交互：`cart-add`（`cart.jd.com/gate.action`，需 `--confirm`）、`cs-open`（详情页真实 CDP `click` 联系客服 + 捕获新窗口，或直达 `jdcs.jd.com/index.action?pid=<sku>`；检测 `passport.jd.com` 二次登录门禁立即熔断交人）、`cs-send`（真实 CDP `input` + `--confirm` + 送达复检）。
- 三站接入统一风控熔断（闲鱼 `punish`/`baxia`/`FAIL_SYS_SESSION_EXPIRED`、淘宝 URL/正文/`#nocaptcha`/`#nc_1_wrapper`/`#baxia-dialog-content` 可见检测、京东 `risk_handler`/`passport.jd.com`/频控提示）。

### 非范围

- 不执行真实下单、付款或未经确认的加购/消息发送。
- 不实现其他 11 个站点。
- 不在生产代码中硬编码任何测试 Profile 名称或个人账号信息。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：`cbrowser-agent site list` 注册包含 `xianyu`、`taobao`、`jd` 且网络策略均为 `domestic_direct`；三站所有子命令均支持 `site schema` 自省并强制要求显式 `--profile`。
- [ ] AC-0002：闲鱼适配器在 `search` 与 `detail` 中优先经页面 `window.lib.mtop.request` 调用并在 SDK 缺失时平滑回退 DOM 提取；`im-send` 未传 `--confirm` 时拒绝发送，确认发送后执行 3 秒末条消息一致性复检；`publish` 校验图片数上限为 9 并通过 `/exchange` 上传且未传 `--publish --confirm` 不触发正式发布。
- [ ] AC-0003：淘宝适配器在 `search` 与 `detail` 执行流程中严格先加载 `https://www.taobao.com` 首页预热再在同标签页内跳转目标路由（绝不直接 `new_page` 跳深链）；具备 `data-spm-act-id` 兜底提取与 JSONP 评价解析；命中 `punish` / `baxia` / 可见滑块 DOM 时立即熔断不重试；`cart-add` 与 `cs-send` 未传 `--confirm` 拒绝执行。
- [ ] AC-0004：京东适配器在 `search` 遇到非门禁、非真实无结果的 0 卡片冷启动空页时最多自动重试 1 次；`detail` 优先读取实时价格 API（过滤 `-1.00`）并自动将 `360buyimg.com` 缩略图转为高清原图 URL；`cs-open` 使用真实 CDP `click` 且遇到 `passport.jd.com` 二次登录门禁时立即返回人机协同熔断回执而非尝试撞库登录；`cart-add` 与 `cs-send` 未传 `--confirm` 拒绝执行。
- [ ] [deploy] AC-0005：在指定的国内直连测试环境（`173`）中执行 `xianyu`、`taobao`、`jd` 的只读核心命令（登录态检查与商品搜索/详情提取），均返回合法结构化 JSON 或在触发平台实时风控/二次登录墙时准确返回标准化熔断回执而不重试硬撞，且生产代码中无任何对 `173` 的硬编码。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0005：依赖真实公网电商平台响应与本机沙箱测试环境 `173` 的实时登录态，无法纳入离线确定性单测；替代验证方式为实施期在 `173` 环境逐站运行无破坏只读 CLI 命令并记录脱敏结果，其余 AC-0001 至 AC-0004 全部通过自动化单元测试覆盖。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 来源：无

### 有意不测

- 真实向线上卖家发送 IM/客服消息、真实加购或发布闲置商品：自动测试使用 Mock 会话完整验证真实 CDP 调用顺序、确认门禁与发送后复检逻辑，实机验证仅执行只读检索与状态检查。

### 测试策略

- 为闲鱼（MTOP 载荷构建与 DOM 回退、IM 文本过滤、发送后 3 秒验证、图片数限制）、淘宝（首页预热调用序断言、CSS Modules 与 `data-spm-act-id` 解析、JSONP 解析、可见滑块熔断、toast 对比）与京东（冷启动单次重试边界、`p.3.cn` 与 `-1.00` 回退、高清图正则、`passport.jd.com` 门禁熔断）编写单元测试。
- 在 `173` 环境下执行只读实机验证，并运行 `scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：国内电商页面风控策略敏感，实机探测如未按淘宝首页预热流程或频次过高可能触发滑块。
- 回退：严格执行单次低频只读验证并遇风控即熔断交人；改动隔离在独立站点适配器模块，可按单一提交回退。

### 依赖与约束

- 依赖 `t0380` 提供的站点适配器框架、首页预热辅助、统一风控熔断器与确认门禁。
- 实机测试使用 `173` 环境，确保为国内直连；生产代码零硬编码环境名。

### Finalization 时更新的 blueprint

- `docs/specs/agent_executor.md`：登记本 task 至 front matter `tasks` 清单。
