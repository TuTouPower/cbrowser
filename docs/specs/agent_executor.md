---
slug: agent_executor
status: active
---
# 需求规范：Agent 执行器与控制面统一 CLI（`cbrowser-agent`）

本规约定义宿主端统一 CLI `cbrowser-agent`（入口定义位于 `pyproject.toml` `[project.scripts]`，实现位于 `src/backend/cbrowser/agent_executor/`，操作指南位于 `assets/skills/cbrowser-agent/SKILL.md`）的控制面子命令、受控 CDP 自动化会话自举、动作程序协议、跨调用状态账本、`ref` 存活校验与隧道安全过滤契约。

## 1. CLI 双面入口与凭据边界

1. **控制面管理子命令（`control_client.py`）**：
    - 提供 `skill`（输出内置自包含手册，别名 `schema`）、`status`、`profiles`（`list` / `get` / `create` / `update` / `start` / `stop` / `restart` / `delete`，其中 `profiles create --os` 限定 `windows` / `macos`）、`proxies`（`list` / `add` / `probe` / `delete`）、`tokens`（`list` / `issue` / `revoke`）、`artifacts`（`list` / `push` / `pull` / `delete`）与 `chrome-import`（`discover` / `export`）子命令，统一在 `stdout` 输出结构化 JSON。
    - `<profile>` 选择器统一支持精确 `profile_id`（`prf_...`）、展示序号（`#1` 或纯数字）及唯一环境名称（重名时返回 `409 ambiguous_profile_name` 拒绝猜测）。
    - 登录会话缓存在 `~/.cache/cbrowser/admin_session.json`（`0600` 原子写），写请求自动附带 `Cookie: cbrowser_session`、`X-CSRF-Token` 与同源 `Origin`，直连本机回环时强制关闭环境代理继承（`trust_env=False`）。
    - `tokens issue --save-to <path>` 将新签发的 `cbat_` 明文令牌以 `0600` 原子写入目标文件，并从 `stdout` JSON 回执中剥离明文字段。
    - `artifacts push` 上传宿主机文件后返回容器内对应的只读路径 `sandbox_path: "/exchange/uploads/<name>"`，供 `set_input_files` 直接引用。
    - `artifacts list` 合并列出该环境持久 Artifact 与 `state=pending` 的待投递浏览器下载（`pending_download=true`、`direction=download`）；`artifacts pull` 对待投递项执行一次性领取、同源内容读取、完整大小校验与确认删除，失败时释放领取。管理页面自动投递与 CLI 拉取通过服务端领取租约互斥，已被管理页面领取/消费的项不重复保存，CLI 返回冲突或不存在错误。
2. **受控浏览器动作执行（`run` 子命令及顶层兼容参数）**：
    - 支持 `cbrowser-agent run --profile <selector>`（或顶层 `cbrowser-agent --profile <selector>`）从 `stdin` 或 `--program-file` 读取顶层含 `"version": 1` 的 JSON 动作程序，在 `stdout` 输出 JSON 执行回执。
    - **免手填参数自动自举**：当未显式传入 `--endpoint` 或 `--runtime-instance` 时，CLI 携带 `Bearer <cbat_...>` 调用 `POST /api/v1/automation/profiles/{selector}/session`，自动唤醒未启动/休眠沙箱并获取实时 `profile_id`、`runtime_instance_id` 与受控 CDP WebSocket URL；显式传入 `--endpoint` 与 `--runtime-instance` 时直接连接目标 WebSocket。
    - **凭据传入与脱敏**：仅支持 `--token-file <path>`（非 `0600` 时向 `stderr` 输出权限告警）、环境变量 `CBROWSER_AGENT_TOKEN` 或自动连接模式下的默认令牌文件（`$CBROWSER_TOKEN_FILE` 或 `~/.config/cbrowser/agent_token`），不设 `--token` 命令行参数；CLI 输出与错误统一脱敏令牌明文。
3. **统一 Chrome 导入子命令与兼容别名（`chrome_import_ops.py`）**：`cbrowser-agent chrome-import` 统合 `discover` 与 `export` 全流程，内置组合校验前置、按 `prf_`/`#N`/唯一名称解析目标并预检 `stopped`、`ControlPlaneClient` 会话复用及作业终态轮询；`scripts/import_chrome_to_container.py` 与 `cbrowser.chrome_exporter` 共用同一编排与校验底座（`scripts/import_chrome_to_container.py` 仅作兼容转发别名，凭据只经文件与显式确认旗标传入）。调用方为 skill 时按 `assets/skills/cbrowser-agent/SKILL.md` §2.4 执行。
4. **支持动作步骤与稳定错误码**：
    - 支持步骤：`targets`、`new_page`、`adopt`、`navigate`、`snapshot`、`click`、`input`、`press_key`、`wait_for`、`extract`、`screenshot`、`set_input_files`、`dialog_wait`、`dialog_answer`、`permission`、`wait_for_target_count`、`cleanup`。
    - 稳定错误码：`ref_stale`、`target_not_found`、`step_timeout`、`tunnel_rejected`、`cdp_error`、`invalid_program`、`connection_failed`、`control_revoked`、`dialog_not_open`、`dialog_timeout`、`cancelled`、`internal_error`。

## 2. 跨调用状态文件、激活页与页面所有权账本

1. **状态文件绑定（`state.py`）**：
    - 默认保存在 `~/.cache/cbrowser/agent-executor/<profile>_<runtime>.json`（`0600` 原子写），仅存储快照 `ref` 映射、页面账本元数据与 `active_target_id`，不含任何凭据或 Cookie。
    - 严格绑定 `(profile_id, runtime_instance_id)`；跨实例、跨环境、版本不符或损坏的状态文件在加载时整体丢弃重置。
2. **激活受管页解析（`@active`）**：
    - `new_page` 与 `adopt` 成功后将该 `target_id` 记录为当前会话的 `active_target_id`（目标销毁或清理关闭时自动清除）。
    - 页面级动作步骤显式传入 `targetId` 时按指定目标执行；传入 `"@active"` 或省略 `targetId` 时自动绑定当前存活的 `active_target_id`（若当前无激活页则报 `invalid_program`）。
3. **页面来源、管理权与清理权三分离（`ledger.py`）**：
    - 会话启动时先执行 `Target.getTargets` 建立基线（既有页记为 `user`），再叠加存活持久化账本，最后开启 `Target.setDiscoverTargets`。
    - 仅本次会话经 `createTarget` 新建的页面（以及满足受管 `openerId` + 5 秒动作窗口 + 账本来源三方证据的弹窗页）拥有 `cleanable=true`；`adopt` 仅授予操作管理权，永不授予清理权。
    - 正常成功退出保留受管页供后续调用续用，异常失败或取消时自动执行安全清理，任务收尾通过显式 `cleanup` 步骤关闭可清理页；清理操作永不关闭最后一个剩余页面标签（返回 `last_tab_protected`）。

## 3. DOM/无障碍快照、`ref` 严格校验与可信输入

- **帧隔离快照（`refs.py`）**：组合 `Page.getFrameTree`、`DOM.getDocument`（`depth=-1, pierce=True`）与 `Accessibility.getFullAXTree` 生成 `f<frame_index>e<seq>` 引用；帧归属以穿透 DOM 树槽位映射为准，子帧中无 AX 节点的交互元素一并纳入快照。
- **动作前逐项存活校验**：消费 `ref` 时逐项校验 `runtime_instance_id`、页面存活、`frameId` 与 `loaderId` 未发生导航变更、`DOM.resolveNode` / `describeNode` 签名一致及 `isConnected === true`；任一失配立即返回 `ref_stale` 要求重拍 `snapshot`。
- **可信输入与截图**：`click`、`input`、`press_key` 统一走原始 CDP `Input` 域（不注入合成 DOM 事件或全局探测变量）；`set_input_files` 先在当前会话请求 `DOM.getDocument` 再推送节点绑定文件；`screenshot` 调用 `Page.captureScreenshot` 将 PNG 落盘至宿主机路径。

## 4. 弹窗感知分发与服务端 CDP 安全过滤围栏

- **Dialog 感知分发（`dialogs.py`）**：`attach` 阶段提前启用 `Page` 域监听；`click` 与 `press_key` 分发期间并发轮询弹窗状态，若按键/按下即触发 JS 模态弹窗阻塞渲染线程则立即返回弹窗信息并标注 `release_skipped: true`，由调用方通过 `dialog_answer`（`accept` / `dismiss`）显式应答；`permission` 步骤固定返回需真人介入回执。
- **服务端受控 CDP 过滤（`next_core/cdp_automation.py:CdpTunnelFilter`）**：
    - 始终以稳定 CDP 错误（`-32000`，前缀 `cbrowser tunnel:`，客户端映射为 `tunnel_rejected`）拒绝 `Browser.close`、`Browser.setDownloadBehavior`、`Page.setDownloadBehavior`、`Emulation.set*` 全族、`Network.emulateNetworkConditions` 与 `Network.setUserAgentOverride`，保护沙箱生命周期、Artifact 下载对账与 CloakBrowser 内核级反指纹一致性。
    - 在隧道层维护观测页面集合作为最后一页保护兜底（拒绝关闭唯一剩余页面的 `Target.closeTarget` / `Page.close`），并按连接登记 `Page.addScriptToEvaluateOnNewDocument`，在客户端断开时自动发送 `Page.removeScriptToEvaluateOnNewDocument` 清理残留脚本。
    - 拦截隧道带内控制的 `Cbrowser.setRenderWait` 信号交由控制面协调全部活跃会话仲裁等待降耗，不透传给浏览器；遇到非等待安全 CDP 方法（如 `Input.*`/`Page.captureScreenshot`/`Page.navigate`/`DOM.getContentQuads`）或 WebSocket 断开时自动退出当前连接的等待态并同步恢复可见渲染后再转发；`ExecutorSession` 在 `click`/`input_text`/`press_key`/`screenshot`/`navigate`/`new_page`/`set_input_files*`/`set_intercept_file_chooser`/`cleanup`/`close` 前先确保退出等待态。

## 5. 站点适配器框架与 `cbrowser-agent site` 子命令（t0380）

- **命令面**：`site list`、`site info <site>`、`site schema [site]` 与 `site <site> <action> --profile <selector> [params...]` 统一在 `stdout` 输出 `{"ok": true, "data": ...}` / `{"ok": false, "error": {"code", "message", "details"?}}` 信封；未知站点返回 `site_not_found` 且退出码非零。动作参数经 `--params '<json>'`、`--param k=v` 或自由 `--name value` 传入，保留字标志（`--profile`、`--adapter-dir`、`--confirm`、`--publish`、`--allow-network-policy-mismatch` 等）不进入业务参数。
- **注册与发现**：类型化 `SiteAdapter`（名称/别名、网络策略、动作表）与 `ActionDef`（`read`/`draft`/`write`/`auth` 安全等级、参数 schema、确认要求、handler）构成注册表契约；内置适配器自动注册，外部 Python 适配器模块经 `--adapter-dir` 或 `CBROWSER_SITE_ADAPTER_DIR` 加载并按同名/别名覆写内置版，目录缺失或模块加载失败返回 `adapter_load_failed`，不写仓库文件。
- **强制门禁**：动作执行强制显式 `--profile`（`profile_required`，永不读站点配置、永不猜测）；网络策略预检核对环境代理绑定（`domestic_direct` 要求无代理、`overseas_proxy` 要求有代理），不匹配返回 `network_policy_mismatch`，仅 `--allow-network-policy-mismatch` / `--skip-network-policy-check` 显式放行；不可逆写/公开发布动作未确认返回 `confirmation_required`；默认同 Profile 并发执行由串行排他锁拒绝（`profile_lock_conflict`），声明 `concurrent_sessions` 的适配器（如 `gemini`）持共享级 Profile 锁并仅对短临界区（切标签/选模型/输入提交）加 UI 互斥锁，通过受锁文件合并（`merge_save_state`）隔离多标签状态，但与非并发适配器之间仍严格互斥。
- **公共执行底座**：严格复用 `ExecutorSession` 受控 CDP 会话、页面账本与 `/exchange` 文件桥（禁止裸 CDP/Playwright/Cookie 导出）；`about:blank` 域名等待、Cloudflare `Just a moment`/`Attention Required` 脱离等待、首页预热后再页内导航、同源 `fetch` 安全封装（`JSON.parse` 前将 16 位以上整数 ID 转字符串，空体/非 JSON 返回结构化结果）；风控熔断器命中验证码/滑块/Turnstile/`punish`/`baxia`/`risk_handler`/429/二次登录墙立即中止不重试，错误含稳定码、信号摘要与 `http://127.0.0.1:<port>/session/<profile_id>` 协同链接。
- **配置与凭据**：非身份站点配置默认 `~/.config/cbrowser/sites.json`，经 `cbrowser.shared.atomic_write` 以 `0600` 原子写并拒绝任何 `profile`/`profile_id` 键（`invalid_site_config`），支持 `--config` 覆写路径；凭据仅经可配置提供者接口（Bitwarden/kkmail/环境变量适配）按别名注入，本仓库不硬编码条目名或路径，全部输出经脱敏器清洗（凭据值、卡号/CVV、订阅链接零明文）。
- **内置站点适配器（t0381）**：`douyin`（消费端+创作者中心：SSR DOM 搜索/详情/评论、`sec_uid` 严格校验、`max_cursor` 分页与定时作品本地过滤、26 项指标大整数保真、话题/热点/合集/POI、私信读取、真实 CDP 点赞/回复/私信与「先附件后正文、默认草稿」上传）、`bilibili`（只读：WBI 签名（64 位重排表、`%20` 编码、`w_rid`）、view 付费权益预检、字幕/AI 总结/UP 信息、收藏夹；不暴露下载与发评论/点赞动作，与 `yt-dlp` 分工）、`zhihu`（search_v3 过滤穿插卡、`/feeds` 读回答、19 位 ID 保真、`paging.next` 同源改写、Comment v5、专栏 DOM 与懒加载图片优先级、默认草稿的写文章与需确认的写回答/评论/发想法）。三站均为 `domestic_direct`，共用 §5 框架门禁与风控熔断；`40362`、`-101/-111/-403/-352`/412 等信号即熔断交人。
- **内置电商站点适配器（t0382）**：`xianyu`（MTOP SDK 同源直调优先、SDK 缺失回退 DOM；详情 MTOP `item.main.exContent` 解析；IM 列表/读取与真实 CDP 发送后尾行复检；发布默认待确认、`--publish --confirm` 才提交且图片上限 9 张经 `/exchange` 推送）、`taobao`（严格先首页预热停留再页内 `location.href` 跳转、绝不直接深链打开搜索/详情；CSS Modules 抗 hash 选择器与 `data-spm-act-id` 三层祖先兜底；JSONP 评价解析；`punish`/`baxia`/可见滑块 DOM 熔断；加购唯一按钮单次点击 + toast 复检、客服真实点击开窗并复检上屏，均需 `--confirm`）、`jd`（搜索冷启动空页最多重试 1 次；详情优先 `p.3.cn` 实时价并过滤 `-1.00`、360buyimg 缩略图转高清原图；加购经 `gate.action` 后复检购物车；客服真实 CDP 点击或直达 `jdcs`，`passport.jd.com` 二次登录墙立即熔断）。三站均为 `domestic_direct`，写动作未经 `--confirm` 拒绝执行。
- **内置电商客服读取子帧作用域与 JS 覆盖补强（t0387）**：`cs-read` 在主帧消息容器为空时按 `Page.getFrameTree` 枚举子帧，逐帧以独立 world 执行同一容器选择器 JS 提取文本，删除硬编码控件名称表与快照回退（静态 chrome 不再穿透为消息）；`jd` `cart-list` 丢弃无 `Id`/`skuId` 的条目；补 `jd` `status` 的 cookie/用户元素判据、`taobao` `status` 的 tracknick/正文双判据、wangwang path-segment 锚定与 spm 三层祖先 JS 的真实执行回归。
- **内置海外站点适配器（t0383）**：`twitter`（GraphQL `queryId` 自页面 bundle 动态提取、最高码率 MP4 与 `?name=orig` 原图、发推/回复先附件后正文且提交超时绝不重试）、`youtube`（只读：`SAPISIDHASH`、括号平衡解析 `ytInitialPlayerResponse` 不触发播放、`pot=` 字幕按 `v` 校验截获；不提供下载/评论/点赞）、`linux_do`（Cloudflare 等待与 429 熔断、Discourse JSON API、登录遇 Turnstile 熔断、发帖/回帖默认待确认）、`v2ex`（Cloudflare 熔断、公开 JSON API、登录遇图形验证码停手、一次性 `once` 校验与每日签到复核）、`reddit`（搜索/信息流/帖子评论树隔离父子正文；写操作严格止步草稿：标题经 Shadow DOM 宿主点击后逐字 CDP 输入、`Save Draft` 保存并以 `draft` 参数/按钮翻转复检，无任何最终提交动作）。五站均为 `overseas_proxy`，共用 §5 框架门禁。
- **内置海外工具站点适配器（t0384）**：`vcc`（别名 `vcc_agency`；登录前置 Turnstile 检测熔断且不手写 RSA/AES 登录 POST；余额/充值/每日消费/通知同源 API；卡片列表默认掩码卡号/有效期/CVV、详情揭示须 `--reveal-detail --confirm` 且原始值经框架输出脱敏零落盘；五类订单按路由表提取；未登录业务码映射 `login_wall` 熔断；无任何资金写动作）、`flower`（别名 `flower_yt`；域名参数/配置可覆盖、Cloudflare 等待与过期表单检测、凭据登录零明文、有效服务过滤、套餐流量提取且全部订阅链接强制脱敏、无重置/续费/付款动作）。两站均为 `overseas_proxy`，凭据仅经可配置提供者按别名注入。
- **内置海外生成站点适配器（t0385）**：`flow`（别名 `google_flow`；UI 驱动，数据面为不透明 `batchexecute` RPC 故不直调，见 `docs/findings/d0059_flow_ui_contract.md`）。`models` 双家族枚举（图片模式与视频模式的模型家族菜单分开采样，含下线标记）；`status`/`account` 登录态核验；`balance` 页面无积分余额数字时诚实返回 `{balance: null, available: false}`。项目管理命令全覆盖（列表/新建/重命名/删除/默认项目读写本地配置/内容列表），未指定项目且无默认项目直接报错绝不自动新建，删除先报告资产计数。`image`（文生图与 1~12 张参考图图生图）与 `video`（Frames 模式首帧/尾帧槽位上传，缺失时回退 Ingredients 上传）严格原样透传提示词、模型必填并回显菜单实际生效全名；隐藏文件输入经会话按 CSS 选择器设文件（`DOM.querySelector` + `DOM.setFileInputFiles`）。`video` 提交前以页面可见预估文案（`Generating will use N credits`）做 `--max-cost` 预检：预估不可见或超限即拒绝且 `charge_status=not_charged`；平台无时长控件（现行模型固定 8 秒），回执回报 ffprobe 实测时长/分辨率与原生音轨校验。`upscale` 走查看器 `1080p Upscaled` 格式下载，`download` 按规范化资产 ID 下载不触发新生成（视频优先取播放器签名 CDN 直链并校验魔数，图片走查看器浏览器下载经 `/exchange/downloads` 拉取；格式菜单点击须以菜单关闭为准防动画落空），`assets-find`/`assets-list`/`assets-delete` 支撑下载失败找回；生成瓦片须连续两次轮询 token 稳定才认定资产（防乐观临时 token），资产 ID 归一化剥离图片渲染后缀。四类错误码（`risk_rejected`/`safety_rejected`/`transient_error`/`submitted_outcome_unknown`，已提交超时绝不自动重试）与三态 `charge_status` 贯穿生成/放大回执；次要能力 `video-extend`/`video-refs`/`characters-*` 按平台实际支持工作或明确 `unsupported_capability`；等待期降耗（`t0396`）经 `flow_wait` 在 `_wait_new_tile`（`generation` 期）与 `_download_via_viewer` 格式点击闭单后且 Toast/下载尚未点击前（`download_ready` 期）申请 `render_wait`，保持 `candidate_seen >= 2`、超时恢复后再查兜底与异常/取消/断线/点击下载前同步恢复。
- **Skill 站点索引与兜底闭环同步（t0386）**：`assets/skills/cbrowser-agent/SKILL.md` 与内置 `skill_guide.py` 手册同步覆盖 `cbrowser-agent site list/info/schema` 与全部固化站点（显式 `--profile`、默认 JSON 信封、确认/网络策略门禁、单 Profile 串行），明确固化命令优先、手工 `run` 流程仅作兜底；新增「临时目录先执行再汇报」故障兜底闭环（先在系统临时目录写新版临时脚本/Skill 或经 `--adapter-dir` 覆写完成当前任务，事后统一汇报原缺陷与已验证修复，严禁原地改仓库生产脚本或半途放弃）与「站点经验沉淀工作流」五步（探路验证→去硬编码审查→契约设计→实现与实机验证→同步清理）；新增 `sites/flow.md` 子文档并清零子文档中的个人环境硬编码（如 `sites/reddit.md` 固定环境名改显式 `--profile` 约定）；契约由 `tests/unit/test_t0386_skill_site_contract.py` 守护（注册表 × SKILL.md × `sites/` × `site list/schema` 一致、无硬编码残留）。
- **内置海外 Google Gemini 网页适配器（t0402）**：`gemini`（别名 `google_gemini`，`overseas_proxy`；UI 驱动并结合 Angular DOM 状态探针，见 `docs/findings/d0066_gemini_web_ui_contract.md`）。覆盖账户状态与 Pro/Ultra 订阅/模式可用性、思考程度（`Thinking level`）及锁定判定（`status`/`models`）、多标签并发会话追踪与安全单标签关闭（`tabs`/`close-tab`/`--target`/`--new-tab`，结合短临界区 UI 锁与按目标归属的并发状态合并）、新建对话与切换模式（`new-chat`）、侧边栏历史滚动分页枚举与标题/ID 唯一解析（`chats`/`select-chat`，优先复用已开标签且不打断生成中标签，标题冲突拒猜报错 `ambiguous_chat`）、流式生成四态诊断（`chat-status`：精准区分 `idle`/`generating`/`completed`/`error`，忽略空闲隐藏占位 `<chat-loading-animation>`）、原样多行文本发信与非阻塞派发/续读（`send`/`reply`，提交后超时报错 `submitted_outcome_unknown` 且绝不自动重试）、基于 `input[type="file"][accept*="image/*"]` 的单/多图上传预览就绪发送（`send-image`）、基于 `+` → `image_create` 工具与官方 `download-generated-image-button` → `/exchange/downloads` 魔数/尺寸校验取回生成原图的 AI 生图闭环（`create-image`/`download-image`）以及对话删除清理（`delete-chat`）；写操作强制 `--confirm`，同步补充 `sites/gemini.md` 与 SKILL/blueprint/contract 契约同步。
- **内置海外 Claude 网页适配器（t0407）**：`claude`（别名 `claude_ai`、`anthropic_claude`，`overseas_proxy`；UI 驱动结合 `data-testid`/Base UI 探针与同源只读 REST/Wiggle 接口，见 `docs/findings/d0067_claude_web_ui_contract.md`）。覆盖登录与套餐等级、当前模型与思考强度（`Effort`）及 `Upgrade` 锁定判定（`status`/`models`，选定锁定模型报错 `mode_locked`）、多标签并发追踪与安全关标签（`tabs`/`close-tab`/`--target`/`--new-tab`）、新建/无痕对话与模型/Effort 切换（`new-chat` `--incognito`/`--model`/`--effort`/`--mode`）、历史/置顶会话枚举与标题/UUID 解析（`chats`/`select-chat`）、重命名/置顶/删除（`rename-chat`/`pin-chat`/`delete-chat`）、流式四态诊断与中止（`chat-status`/`stop`，结合 `chat-input-stop`、`data-is-streaming` 与 `message-actions` 防工具期 Stop 闪烁误判）、原样文本发送与非阻塞轮询（`send`/`reply`，分离正文与思考/工具摘要，超时报 `submitted_outcome_unknown` 不重试）、经 `/exchange` 与统一 `input[data-testid="file-upload"]` 上传图片与任意本地文件（`send-image`/`send-file`/带附件 `send`）以及会话 `Files` / Artifact 枚举与下载取回（`files`/`download-file`）；写操作强制 `--confirm`，同步更新 `sites/claude.md` 与 SKILL/blueprint/contract 契约。
