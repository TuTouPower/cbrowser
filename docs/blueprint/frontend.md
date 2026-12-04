# 前端

前端为 `src/frontend` 下的 React 19.3 + Vite 8 单页应用，由 Caddy 作为静态资源托管，只经 `/api/v1` 与 `/stream/{profileId}/signal` 访问后端。t017 已删除 v1 前端树、旧测试、noVNC 类型与仅其使用的依赖；路由只保留 `react-router` 8 单包实现（t033 由 `react-router-dom` 换包，DOM API 全部由单包导出）。

## 1. 外壳与数据

- 路由（React Router 8 单包，`app/router.tsx`，plan 5.1 / t036）：`/login`、`/`（环境管理）、`/session`（工作台入口）、`/session/:profileId`（工作台会话页，目标由 path param 决定）、`/profiles/:profileId`（重定向到 `config`）、`/profiles/:profileId/{config,files,automation,maintenance}`、`/proxies`（代理管理）、`/settings`（t074 起 `<Navigate to="/" replace />` 旧链接回落，设置改为 `AppLayout` 内宽弹窗）；旧路由 `/?profileId=`、`/profiles/new`、`/automation/:profileId` 直接删除（`/profiles/new` 显式置于 `:profileId` 之前并回落首页 catch-all），导航与环境链接均为真实 `<a href>`；会话失效（401）或登出时跳转 `/login`。t039 已启用全局颜色门禁（见 testing.md）。
- API 客户端（`shared/api/client.ts`）使用 `openapi-typescript` 从 `schemas/openapi/cbrowser_v1.json` 生成的类型（`npm run generate:api`，产物 `shared/api/generated/`），禁止手写与后端重复的响应类型。写方法带 `X-CSRF-Token`（取 `cbrowser_csrf` Cookie）；运行意愿为 `PATCH /api/v1/profiles/{id}/runtime/desired-state`。普通请求默认 30s、上传 5min、长操作 2min 超时；出站三入口（ApiClient 请求、SSE 连接、Artifact 下载链接）统一按最终解析 URL 做同源判定，跨源（含反斜杠/协议相对变体）在附带凭据前拒绝，客户端无可配置的跨源基地址（无 baseUrl/url 配置项，测试以同源夹具接入）；`ApiError` 携带 `errorCode`、`retryable` 与 `details`（统一错误契约，见 conventions.md §7；旧 `detail` 字段已删除）。登出请求失败时本地认证状态与内存 CSRF token 一律清除，各注销调用点显式处置 logout 的 rejection，不产生 unhandled rejection。请求取消分两种语义：调用方外部取消产生不可重试的 `cancelled` 错误，内部超时产生可重试的 `timeout` 错误，请求结束后必须释放外部信号监听。页面与布局经 `ApiClientContext`（`shared/api/client_context.tsx`）取得 `AppProviders` 下发的客户端实例并透传给数据 hooks，禁止在组件中直接引用单例；写操作的幂等键（`Idempotency-Key`）在每次 `mutate`/`mutateAsync` 调用边界生成、该次逻辑动作的自动重试全程复用同一键，复合动作（如应用显示设置的 stop→start）由单次动作键派生各自的操作键；**例外：Profile 创建的幂等键绑定到当前打开的创建弹窗**（见第 7 节），关闭重开复用同一键直至创建成功。SSE 遇 401 停止重连并触发登出，流结束时 flush 解码器残留事件。
- 服务器状态由 TanStack Query 5 管理。SSE 事件 id 为 `<epoch>:<seq>`（epoch 为 API 进程随机值）：同 epoch 且在历史窗口内的 `Last-Event-ID` 只补发缺失事件，其余情况（API 重启、旧格式、超窗口）发送完整初始快照。运行状态经 `GET /api/v1/events`（SSE，事件 `runtime_state`，fetch 流式读取以携带 Cookie）增量合并进查询缓存（含 `last_coordinator_error`）并使 Profile 列表查询失效重取；断线自动重连，前端不保存任何控制状态。SSE 事件类型即生成的 `ProfileRuntimeStatusEvent`：投递前逐字段验证核心字段与状态枚举，畸形或未知事件只进错误通道不投递；连接以代次（generation）隔离，重复 `start` 不新增连接，旧代次不得投递、报错或重连，`stop` 后不得重连。引用数据变更事件（t056 A31）：分组或代理写成功后服务端经同一 SSE 流推送 `groups_changed` / `proxies_changed`（`entity_id` 为变更实体、无实体时为 null），前端使对应列表查询与 Profile 列表查询失效重取；测速作业进度经同一 SSE 流以 `probe_job_progress` 事件推送（载荷为作业状态快照），原「探测不发事件」口径废止。
- 配置待应用状态由后端读模型派生字段 `config_pending` 交付（collection 行的 runtime 投影、runtime 响应、SSE 事件同一口径），前端禁止再用 `current_config_version` 与 `config_version` 比较得出；环境管理表格/卡片、工作台入口、会话页头与详情统一经 `ConfigPendingNotice` 呈现，列表行内的「应用并重启」与会话/详情共用 `useApplyConfigRestart` 单一命令（stop + 以新版本启动 + profile 作用域 pending/error），不各自读原始 mutation state（t106）。
- 运行协调错误（Supervisor 未配置或不可达）经 `useRuntimeSnapshot` 聚合 runtime 查询缓存（随 SSE 更新），在外壳主内容顶部以 `runtime-coordinator-error` 警示横幅（`Banner`）显式展示，运行意愿保持不变。
- `/profiles/:profileId/files` 为 Artifact 管理页：经 `shared/api/client.ts` 的 `artifacts` 方法列出、上传、下载、删除文件，支持图标化的列表/卡片视图切换，写操作带 CSRF。多文件上传顺序执行、首个失败即停止，失败文案须给出已成功数、失败文件名与未处理数（不输出文件内容）。
- 设置页的健康状态只呈现其真实探测对象——Control API 健康检查，并提供退出登录入口。
- `/profiles/:profileId/automation` 为自动化页：经 `automation.status()` 展示授权 WS 端点、运行状态、运行实例、Supervisor 配置状态与 `Authorization: Bearer <cbat_...>` 头格式；不展示任何明文凭证。
- Profile 详情页提供复制与重置面板：复制可选仅配置或含浏览器状态（运行中禁用状态复制并提示停止）；重置面板明确列出将清除的 Cookie、站点数据、缓存、登录状态与指纹身份，并说明保留设置与 Artifact。
- 会话、页头与 Profile 主表单文案经 `i18n.tsx` 的 `t()`（en/zh）；语言偏好存储键为 `cbrowser.locale`，切换时同步 `document.documentElement.lang`。翻译键集由 en 字典派生（`TranslationKey = keyof typeof en`），zh 字典以 `satisfies Record<TranslationKey, string>` 编译期对齐，并有键集相等测试兜底；新增文案必须 en/zh 同步补键。

## 2. 页面独立状态

- 每个 Chrome 标签页独立维护单窗目标（`/session/:profileId`）或分屏成员（`/session?view=split`）。后者在 `sessionStorage` 的 `cbrowser.workbench` 中保存成员、当前窗与已应用的分区。每个环境持有独立 ViewerConnection 与会话阶段。禁止跨标签页共享的 `localStorage.currentProfileId`。
- 页面与布局的动作状态（error/pending）按动作目标 Profile 隔离呈现（`scopeMutationToProfile`）：常驻组件（AppLayout、会话页、详情页）只显示目标为当前 Profile 的动作状态，其他 Profile 的错误、pending 与迟到响应不进入当前视图，本地结果横幅不跨 Profile 携带。
- 同一 Profile 可有多个页面同时连接，全部为 controller；前端不维护租约或唯一控制者状态。
- 页面关闭、刷新或切换目标只关闭自身 PeerConnection 与信令，不调用 Profile stop；只有用户明确停止 Profile 才停止 Browser。
- 详情面板展开状态持久化在 `cbrowser.session.details_open`（刷新后保持），默认收起（t039）。
- 全屏隐私浏览器（专注模式）隐藏导航侧栏与页头，鼠标悬停顶部边缘显示悬浮退出工具条，**不用 Esc 退出**（Esc 与常用组合键留给远端 iframe）；专注状态经 `SessionFocusProvider` 提升到 `AppProviders`（`app/providers.tsx` 的 `AuthProvider` 内）供 `AppLayout` 与会话页共享读取，专注期间不条件卸载 iframe 与 `useBrowserSession`，不重建连接、不中断远端输入（t039）。
- `/session` 会话入口在本标签页无目标时列出运行中环境（真实链接）；侧栏「工作台」导航在本标签页已有目标时回跳该会话（t039）。

### 工作台分屏（t121 单一统一工作台）

- 单窗（`/session/:profileId`）与多窗（`/session?view=split`）共用同一 `UnifiedWorkbench` 外壳（顶栏 `SessionHeader`、动态舞台 `1–6` 格、右侧可折叠 `SessionDetailsPanel` 与 `FocusModeToolbar`）。任何操作使成员数从 `>= 2` 降为 `1`（窗口选择器减选、点窗格移出按钮、菜单「仅保留此窗」）自动归一化至 `/session/:remainingProfileId` 纯净单窗；降为 `0` 返回 `/session` 入口。存续 `SessionPane` 与 `NativeSurfaceCanvas` 始终挂载在同一舞台层级，单多窗互切、放大还原、换位与调比例期间零重挂载。
- 多窗下顶栏与右侧详情面板实时绑定当前聚焦窗格（Active Pane）：环境切换器下拉分为「当前工作台中的窗口（切换焦点）」与「其他环境（替换当前聚焦格）」两区；多窗点击停止按钮先弹出锚定轻量确认浮层（单窗保持一键停止）；详情侧栏顶部展示当前聚焦环境抬头，视口 `>= 1280px` 停靠右侧占位，`< 1280px` 多窗自动切换为右侧悬浮覆盖抽屉。
- 仅 `panes.length >= 2` 渲染极简窗格标题栏（拖拽抓手、状态点、环境名、按需静音/待应用微标、临时放大/还原、移出与更多菜单），临时放大（保留顶栏/详情与还原条）与专注模式（全屏单窗或全屏分屏阵列，不响应 Esc 退出）严格分离。
- 窗口选择器与布局预设均为轻量锚定 `Popover`（移除弹窗草稿布局编辑器）；实屏窗格间隙直接渲染可拖动分隔线（支持指针拖动、双击恢复均分、方向键步进），并支持拖动窗格标题栏至目标中央交换或四边停靠插入（含实时落点预览）。

## 3. Selkies 官方客户端薄适配

- 单核架构（`t125` 清理收口后）已彻底退役历史 Selkies Web 静态资源（`public/selkies/` 及 `jsdb`）、`vite.selkies.config.ts` 与 `selkies_adapter.js` IIFE 适配层。会话页统一通过 `next_workbench/NativeSurfaceCanvas.tsx` 直连同源 `/stream/{profileId}/surface` 二进制 `CBSF/CBAU` 流渲染远端画面、播放 PCM 音频并采集键盘/IME/指针/显式粘贴输入。
- `npm run build` 仅构建单一原生前端包（`check:node && tsc -b && vite build`），`postbuild` 自动执行 `scripts/write_frontend_build_stamp.py` 与 `scripts/verify_frontend_dist.py --check-freshness`，强制校验 `dist/index.html` 模块入口、JS/CSS 产物、设计系统语义类（`.bg-accent`、`--color-accent`、`--color-surface`、无默认调色板泄漏）、构建指纹新鲜度及无 `dist/selkies` 遗留目录。
- 页面可见性只由官方客户端每 Peer `STOP_VIDEO`/`START_VIDEO` 处理（计划 9.3），适配层丢弃 activity/visibility 帧，不向 Gateway 上报。
- 宿主与 iframe 的唯一生产统计契约为 `window.__getWebRTCStats()`；适配层另向父窗口发送 `CBROWSER_PC_STATE`、`CBROWSER_WS_CLOSE`、`CBROWSER_LIFECYCLE_STALE` 与 `CBROWSER_WEB_LOCKS_UNAVAILABLE` 消息。
- 页面不持有任何 Selkies token；controller token 由 Stream Agent 在转发 HELLO 时代注入（d024）。

## 4. 会话阶段与恢复

- 阶段：`checking_runtime`、`runtime_not_ready`、`stopping`、`connecting_signaling`、`signaling_failed`、`web_locks_unavailable`、`ice_failed`、`media_waiting`、`media_no_frames`、`connected`、`reconnecting`、`error`（以 `SessionStage` 类型为唯一权威，不存在 `connecting_ice` 阶段）。运行时检查经统一 API 客户端：401 由鉴权层跳转登录，网络/服务不可达进入带原因的 `runtime_not_ready`；Web Locks 不可用进入专门阶段。阶段呈现分级（t061）：等待态（`checking_runtime`、`connecting_signaling`、`media_waiting`、`reconnecting`）只显示轻量指示，不渲染居中诊断表或操作按钮；故障态（`signaling_failed`、`ice_failed`、`media_no_frames`、`web_locks_unavailable`、`error`）保留诊断与适用重连动作；`runtime_not_ready` 保留启动与查看状态；`stopping` 只显示停止提示与查看状态入口。不出现无解释黑屏，不新增媒体回退通道。
- 会话页加载状态严格区分：加载中、加载失败（显式错误加重试）、Profile 不存在（仅真实 404）、已停止待启动；请求失败不得呈现为已停止。语言切换只改变文案，不得重跑运行时检查或重置已连接会话（效果依赖不含翻译函数身份，经 ref 读取最新翻译）。
- 诊断取自 `RTCPeerConnection` 状态与 `getStats()`（选中候选对类型、RTT、接收字节）。
- Page Lifecycle `freeze`/`resume` 与 bfcache `pageshow` 后检查信令与 PeerConnection，失效则重建 iframe（同一 `client_tab_id`，官方客户端生成新 `resume_key`）；信令 WS 异常关闭时先给官方客户端 5 秒以原 `resume_key` 重连，5 秒恢复检查确认媒体仍健康（`stats.connected`）即收敛回 `connected`、不重建 iframe——诊断快照不变时诊断源不发新信号，健康收敛出口就在此检查内，且受 generation fence 保护，旧代次迟到结果不覆盖当前状态；媒体不健康才重建（t061）。
- ICE：`failed` 立即进入 `ice_failed`；`disconnected` 持续 5 秒（`iceDisconnectGraceMs`）才判失败，期间恢复则不报。
- 宿主只接受来自本会话 iframe（`event.source`）且同源的 postMessage；适配层向父窗口发送时指定具体 origin。
- 显式单窗链接优先显示指定环境。侧栏「工作台」回到本标签页最近的单窗或分屏，无目标时打开选择入口。
- 剪贴板（`t127` 收口）：原生 `NativeSurfaceCanvas` 仅通过浏览器标准 `onPaste` 事件按需读取粘贴文本并受 `clipboard_mode` 隔离门控，不调用 `navigator.clipboard.readText()`；历史 Selkies WebRTC 时代的左下角 `ClipboardPermissionHint` 常驻浮层与 `clipboard_bridge.ts` 已整体移除，已连接会话画面零常驻剪贴板提示遮挡。
- 音频：每页静音按钮通过表面流 `audio_control` 控制 `CBAU` Web Audio 播放；音频状态（`audio_status.ts`）与视频阶段独立：`normal`/`muted`/`no_track`/`no_data`/`unknown`，内容静音不判故障。
- 显示设置：运行时 `config_version` 与 Profile 当前配置版本不同即显示待应用提示与“应用并重启”（经 API stop → running）。该动作带阶段跟踪（按动作键保存 stop 前实例与 start 已发出标记）：自动重试先观测运行时再续跑——stop 已生效不重发不重等、start 已生效而响应丢失时收敛到新实例的 running（不等待 stopped、不停止或重建新实例）、未生效步骤以同一操作键续跑、状态查询持续失败有界报错。
- 会话页画面区由 `SessionPage` 承载：画布铺满并仅保留 `xs`（4px）外边距、不绘制模拟浏览器框（ADR 003/006）。阶段呈现按本节分级矩阵由 `SessionStagePanel` 渲染（等待态轻量指示、故障态居中诊断面板），`connected` 不显示面板；阶段清单以 `SessionStage` 类型为权威（t061）。页头 transport 状态与详情面板统一经单一映射显示本地化文案（ready/recovering/failed/unknown 均有中英文案，未知或缺失值回落本地化「未知」，不显示原始机器码）；环境切换器触发器与下拉列表内每个环境项前均渲染状态指示灯（圆点），触发器不带文字状态徽标，顶栏文字运行状态只出现一次，各环境文字状态徽标保留在下拉条目内（t061+）。
- 详情面板（`SessionDetailsPanel`）右侧 300px、默认收起，分环境 / 代理 / 指纹 / 运行状态四区（全部标签与平台/字体包名称均显示本地化可读文案，不暴露内部 ID），在安全上下文下每个值可复制（t039+，t126）。开关只有页头详情按钮一个：面板内无标题与第二开关，关闭时不渲染、不占宽度（t061）。
- 音频状态与诊断浮层按设计系统构建（`ClipboardPermissionHint` 已于 `t127` 移除）。
- 旧会话页组件（`BrowserSessionPage` / `BrowserSessionView` / `BrowserSessionMount` 及旧测试）整体删除；`data-testid` 全部改 `sess-*` 结构（旧 `browser-session-*` / `session-*` / `diag-*` 弃用），会话 E2E 与组件测试选择器同步改写（t039）。
- 旧页面全部替换后启用全局颜色门禁：`npm run design:lint` 的 `--lint` 经 `runLintSources(sources)` 同时跑尺寸断言与颜色断言，扫描前端源码颜色字面量与默认调色板类发现即失败、无豁免（见 testing.md「t039 全局颜色门禁」）。
- t073：工作台顶栏状态徽标直接显示带主语的本地化文案（`sessHeaderEnv*` / `sessHeaderTransport*`），不再用 `sr-only` 隐藏主语；`SessionDetailsPanel` 左列短词仍用 `sessTransport` / `transportState*` 不受影响。`status-badge-running-*` 指向 success 语义色，环境切换器 running 圆点改 `bg-success`，深色顶栏上彩色文字与语义描边通过 WCAG AA。`SearchField` 改 Flex 组合（外层容器承载边框 / 聚焦高亮，内部图标槽 + 无边框 input），从架构上根除图标与文本重叠。

SSE 消费契约（t022）：快照帧为订阅私有数据，携带 live 基点事件 id（快照时刻最后一条实时事件序号），不进入共享历史；重连以基点 id 经 Last-Event-ID 续传，服务端回放基点之后的实时事件，无缺口无倒退；窗口不足时服务端以全量快照显式重建。Profile 详情页呈现独立的默认搜索初始化状态：`search_defaults.state == "failed"` 时显示与浏览器可用性分离的失败提示与重试按钮（调用 `POST /profiles/{id}/runtime/search-defaults/retry`），不要求重启浏览器。

分层观测消费（t026）：runtime 响应与 SSE 事件携带 `transport` 分层观测（browser/stream/transport 状态与最近错误），前端校验与缓存同步规则与 `search_defaults` 同构：结构不合法的事件整帧拒绝，事件未携带字段时保留缓存值。会话信令呈现区分恢复与失败：首次连接的信令异常关闭（含 1006）在 transport 为 recovering 时呈现恢复中并在有界窗口（默认 30 秒）内轮询运行状态，transport 变 ready 后重连、明确 failed 或窗口耗尽才呈现信令失败；已连接后的断开沿用既有 resume 语义不变。

SSE 按事件类型分发（t040）：`shared/api/sse.ts` 解析 `event:` 行按类型路由，`runtime_state` 走原运行状态通道，新增 `profile_preview` 走 `onPreviewEvent`；`useProfilesQuery.ts` 订阅 preview 事件刷新 runtime 缓存。`profile_preview` 只实时扇出、绝不进入 runtime 事件重放环，SSE 重连后的 runtime 状态重放不受缩略图事件数量影响（AC-003）。`ProfileRuntimeResponse.preview_captured_at` 无预览为 null，首屏据此显示图片或占位，**无值不请求图片**；`EnvironmentCard` 以 `?v=<captured_at>` 作为图片 URL 版本参数触发刷新，404 / onError 回退占位。

## 5. 测试

- Vitest 5（`npm test --prefix src/frontend`，无需 `NODE_OPTIONS`）覆盖 API 客户端、SSE、路由与会话组件；`npm test` 先执行 `test:types`（`tsc -p tsconfig.test.json`）对全部测试文件做严格类型检查，再运行 Vitest。页面与守卫测试在 ApiClient 边界注入每例独立 stub 并走真实 hooks 接线，禁止 mock 数据 hooks 模块、禁止对共享单例做方法赋值；测试夹具与事件字面量须使用生成类型的完整线形状。
- 真实栈 E2E 用构建产物 + 官方 Selkies 资源，经 Caddy/API（启用 Runtime Coordinator）/Supervisor/Gateway/Browser/Stream 与无头 Google Chrome（无 coturn）：`tests/e2e/test_frontend_app_e2e.py`、`test_frontend_session_e2e.py`、`test_frontend_session_vendor.py`。所有浏览器测试必须无头。

## 6. 设计系统与应用外壳（t036, t047, t059+）

- 设计权威：仓库根 `DESIGN.md`（google-labs-code/design.md alpha 格式，YAML front matter）。章节顺序 Overview / Colors（含 `### Modes`）/ Typography / Layout / Elevation & Depth / Shapes / Components / Contrast / Do's and Don'ts。`primary` 与 `brand-*`（logo 渐变三色与 `brand-ink` 墨色）为品牌色，其余颜色角色以 `light-*` / `dark-*` 成对出现且角色集合相同，组件以 `<component>-light` / `<component>-dark` 成对定义；字体、间距、圆角与模式无关只定义一次。Shapes 正文含逐 component 的圆角映射表，Contrast 正文含 components 之外文字 / 图形角色对声明表，两表均为机读门禁输入。组件尺寸规格（控件高度、浮层宽度、图标尺寸阶梯 `icon-xs`–`icon-3xl` 等）写在 components 条目的官方 `height` / `width` / `size` 字段。业务代码只用语义 token，不写颜色字面量。
- 生成与门禁：`npm run design:tokens` 调用 `@google/design.md@0.4.0` 的 `lint()` 读取 `DESIGN.md`，校验角色集合相等、无未解析引用、颜色 token 只能是 `primary`、`brand-*` 或带模式前缀、字体栈由 `body-md` 与 `mono-md` 派生，确定性生成 `src/frontend/src/styles/design_tokens.css`（Tailwind 4 `@theme` 以亮色为默认值、`.dark` 覆盖全部颜色与阴影变量，另含字号、字重、行高、字距、圆角、间距与阴影变量），并按品牌 token 生成 `public/` 下 logo 与 favicon 五件资产（几何不变、仅颜色取 token 值）；产物入库。
- Tailwind 4：`@tailwindcss/vite` 插件，删除 PostCSS / autoprefixer / `tailwind.config.ts`；`@theme` 以 `--color-*: initial` 重置默认调色板，只暴露设计 token。Inter Variable 与 JetBrains Mono Variable 经 `@fontsource` 自托管，中文回退栈按 4.4 节，产物不引用外部字体 / 图标 CDN。
- 主题运行时：偏好 `system` / `light` / `dark`，默认 `dark`；`public/theme_boot.js` 为 `<head>` 中外链经典脚本，首帧前设置 `<html>` 的 `dark` / `light` class 与 `color-scheme`，页面不含内联脚本；`system` 模式监听 `prefers-color-scheme` 变化。UI 主题与 Profile 的 `color_scheme` 互不影响。t074 起权威值持久化于控制面 `settings` 表（`ui.theme` / `ui.locale`，经 `/api/v1/settings` 同步），`localStorage` 的 `cbrowser.theme` / `cbrowser.locale` 降级为首帧防闪烁镜像（见 §9）。
- 应用外壳与视口滚动隔离（t130 加固）：`globals.css` 锁定 `html, body, #root`（`height: 100%; overflow: hidden; overscroll-behavior: none;`），`AppLayout` 外壳（`relative flex h-dvh overflow-hidden`）与 `<main>`（`relative flex min-h-none min-w-none flex-1 flex-col overflow-y-auto`）构成非会话路由的唯一纵向滚动容器，且所有生产组件中 `.sr-only` 元素的直接父节点均显式建立 `relative` 包含块，杜绝绝对定位无障碍节点撑长主滚动高度或拖出根视口黑边。导航侧栏顶部为主导航（环境管理 / 代理管理 / 工作台），底部左下角「设置」按钮直接打开 `SettingsDialog` 宽弹窗（不离开当前页面上下文）；侧栏可折叠为 72px 图标栏（折叠态隐藏折叠按钮，点击左上角品牌图标展开）、200–360px 拖宽（双击重置默认宽度），状态存 `cbrowser.sidebar.width` / `cbrowser.sidebar.collapsed`；窄屏（\<1024px）改抽屉。Runtime Coordinator 错误用全局警示横幅；保留 iframe 焦点守卫（宿主外部点击时 `blur()` iframe）。
- 基础组件在 `src/frontend/src/shared/ui/`：按钮族（primary / secondary / ghost / danger / connect / stop 及 hover / disabled / 小号）、IconButton、Input、Select、SearchField、Checkbox、Switch、StatusBadge、GroupChip、ProtocolChip、RegionCode、Table 原语、EmptyState、Banner、Toast（全局单实例）；Dialog / DropdownMenu / Popover / Tooltip 基于 Radix 原语。
- 登录页按设计系统重做；t074 设置改为宽弹窗（§9），平台字体区块展示人类可读字体包名称与本地化平台名称，完整性不一致时展开异常明细。
- t073：`Colors` 新增成对 `light/dark-success` 与 `light/dark-success-soft`，`Contrast` 表声明 success 对各类 surface 的 text（≥4.5:1）与 graphic（≥3.0:1）校验行；`status-badge-running/transition/error` 的 `textColor` 改指 `*-success` / `*-warning` / `*-danger` 彩色语义文字并加语义描边，`stopped` 保持中性。`Container sizes` 新增 `dialog-sm/md/lg/xl` 梯度（生成器产出 `--container-*` 与 `max-w-dialog-*`）。`Dialog` 新增 `size` prop 与 header 固定、body 内部平滑滚动；`IconButton` 新增 `variant="danger" | "warning"`；基础组件只用语义 token。
- t077：浮层与选择器的职责边界——共享 `Select`/`Popover` 只管“限高为 Radix 可用高度 + 内容区内部滚动 + 定位/碰撞走 Radix”，不替消费方决定候选多少、怎么查；增长型候选（代理/环境/分组/国家/城市）由消费方经 `SearchableSelect` 对完整候选数组做客户端过滤（身份是稳定 ID，显示/排序与之分离），有界枚举才用 `Select`；时区候选是唯一走 Portal 的输入内浮层（锚定输入框，不进 Dialog 滚动区）。表单分区按弹窗实际宽度走容器查询（`@container`，`@[24rem]`/`@[36rem]`），不按外部视口断点；种子用 `seed` 容器 token（5rem）紧凑输入；长值触发器在表单格内 `w-full`（Chrome 里 `<button>` 的 width:auto 按内容定宽，display:flex 也不填满容器）。帮助用可聚焦的 `FieldHelp` 按钮 + Tooltip（focus 打开，Radix 挂 aria-describedby），不向用户展示内部 ID/哈希。

## 7. 环境管理界面（t037+）

- 首页 `/` 由 `features/profiles/EnvironmentListPage.tsx` 承载；`app/router.tsx` 的 `/profiles/:profileId/{config,files,automation,maintenance}` 四个路由统一指向 `ProfileDetailPage`（按 `useLocation().pathname` 渲染对应 Tab），`/profiles/:profileId` 重定向 `config`。
- 数据装配与常驻分页（t130 升级）：列表读服务端集合页（`useProfilesCollectionQuery`，启用 `placeholderData: keepPreviousData` 实现翻页零闪烁，后端分页上限提升至 `200`；底部粘性停靠栏 `env-bottom-dock` 内在 `total > 0` 时常驻渲染共享 `CollectionPagination`，支持 `20 / 50 / 100 / 200` 页容量切换并记忆于 `cbrowser.environments.page_size`、数字页码直达及与上方流式 `BatchActionBar` 无遮挡共存；`page` 在筛选、排序或页容量变化时自动重置为 1；表头全选只选当前页）；分组名、代理名与分组颜色随集合页返回（`ProfileResponse.group_name` / `group_color` / `proxy_name`，行内直接渲染）；筛选下拉与移动分组菜单的选项读有界候选（`useGroupCandidatesQuery` / `useProxyCandidatesQuery`，首 50 条 + 已选值单读回显），不再拉全量分组/代理表；备注 Tooltip 图标与本地化平台/时区（含 `t129` 自动生效时区 `effective_timezone`）由集合页字段渲染；五态与 last activity 来自集合行自带的运行投影（`ProfileCollectionItem.runtime`，经 `projectionToRuntime` 适配行视图），不再按环境逐个请求；全局协调器错误横幅读紧凑 alerts 读模型（`useRuntimeAlertsQuery`）。不向用户展示 `#0001` 内部显示编号。
- `useEnvironmentFilters`（支持搜索、状态、分组、系统平台 `windows`/`macos`、代理 `direct`/具体代理与多维排序：`默认排序` 兼容 `manual`/`default`、`运行状态` `running -> starting -> stopping -> error -> stopped`、`最近活跃` 严格按 `max(last_started_at, last_stopped_at)` 降序且从未运行排后、`按名称 A–Z / Z–A` 与 `创建时间`，并支持环境名与状态列表头点击快捷排序，同步 URL 查询参数）、`useEnvironmentLayout`（localStorage，由图标按钮切换列表/卡片视图）、`useBatchActions` 提交一个冻结目标集的服务端作业（`POST /api/v1/profile-batch-jobs`，`action` 为 start / stop / moveToGroup），提交后立即反馈「已提交 N 项」、进度经 SSE 复用测速作业的读模型与汇总呈现（批量删除仍走既有意图状态机）、`useGroupReorder`（`POST /groups/reorder`）为纯逻辑 / hooks 层；「分组管理」作为独立按钮置于工具栏右侧。
- 共用 `ProfileForm`（`features/profiles/ProfileForm.tsx`）区分元数据字段与运行配置字段，驱动 `ConfigTab` 的待应用判据；种子范围（`100000 – 999999`）通过感叹号图标悬浮 Tooltip 展示，重摇种子使用图标化刷新按钮；选择代理、切换语言或切换系统平台时自动对齐对应的时区、语言、平台字体包（展示可读名称而非 SHA256 哈希）与默认分辨率。t077 起表单分区按弹窗实际宽度走容器查询（`@container`，`@[24rem]` 两列、`@[36rem]` 三列），字段不嵌套半列；代理/分组为可搜索选择；种子输入 `w-seed` 紧凑、刷新按钮在标签行；全部高级布尔选项旁有可聚焦的帮助入口（键盘可读当前语言说明）。t104 起扩展配置由默认关闭的 `allow_extensions` 开关 + 有序受管扩展选择器（`ProfileExtensionsSelector`）取代原逗号文本路径，展示自由模式说明与指纹/本地凭证缓存风险提示。批量移动分组由 `MoveGroupMenu`（锚定到移动按钮的 Popover，搜索 + 内部滚动 + 键盘导航）承载，不再用页面底部固定菜单。
- t073：环境列表与卡片仅在 `profile.timezone` 显式非空时显示时区，隐藏默认 / 自动匹配时区；`env-running-count` 改为带标签的 `runningProfiles` 文案与绿色运行圆点，不再渲染裸数字。`EnvironmentRowActions` 每行仅 1 个带文字主按钮（运行中蓝色「打开」、非运行「启动」），详情 / 编辑 / 复制 / 停止 / 删除收敛为带 `aria-label` 与 `title` 的纯图标按钮，运行态显示 warning 停止、非运行态显示 danger 红色删除。新建 `ProfileCreateDialog` 与编辑 `ProfileEditDialog` 统一用 `Dialog size="lg"` 宽弹窗 + `ProfileForm` 多列布局，编辑走 `diffProfileValues` 差分更新；列表行「编辑」直接唤起编辑弹窗，「配置详情」跳转 `/profiles/:id/config`，详情页页头也提供编辑入口。
- t078（取代 t073 的运行计数与行操作互斥口径）：环境管理页头不再渲染 `env-running-count`，表格删除最后活跃列（相对时间仅卡片保留）；`EnvironmentRowActions` 中停止与删除独立并存，删除在所有状态下固定最右、danger 样式，运行行删除的 title 说明「先停止再删除」、停止在 stopping 态禁用并以 title 说明。单项/批量删除共用 `DeleteEnvironmentsDialog` 居中模态（目标打开时冻结、确认前零请求、进度与逐项结果/失败阶段/重试在弹窗内），原 fixed-bottom 确认条删除；批量删除走 `POST /profile-deletions` 批次端点 + 批次轮询（`useDeletionBatchQuery`），不再逐个单删，完成项自动失效列表缓存并退出选择、失败项保留选择。

## 8. 代理管理界面（t038+；t074 重写）

- `/proxies` 由 `features/proxies/ProxyListPage.tsx`（`p-lg` 统一留白 + 底部粘性常驻 `CollectionPagination` + `keepPreviousData` 零闪烁翻页，页容量存 `cbrowser.proxies.page_size`）承载；`ProxyListToolbar` 提供搜索（名称 / host / 国家名 / 城市 / 地区标签，大小写不敏感）、协议筛选（http / https / socks5）、状态筛选（`all | ok | failed | pending | unknown`）、**独立「国家筛选」「城市筛选」**（城市选项随所选国家联动去重）与多维排序（最新添加 / 延迟从低到高 / 名称正倒序 / 引用环境数 / 可用状态，配合名称、状态、使用环境列表头点击快捷排序），右侧提供批量闪电测速按钮（`Zap` 图标，透传当前 `status` 等全量过滤条件）、图标化列表/卡片视图切换器与「添加代理」主按钮。t077 起国家/城市筛选为可搜索选择（`SearchableSelect`，完整范围客户端过滤），列表内部滚动。`useProxyFilters` 把 `q` / `scheme` / `country` / `city` / `status` / `sort` 存 URL SearchParams、`useProxyLayout` 把 `list` / `card` 存 `localStorage`，刷新后筛选、排序、视图、国家、城市、延迟、状态全部保留；联动筛选须在一次 `setFilters({country, city})` 内原子提交，两次 `setSearchParams` 会同 tick 互相覆盖。

- `ProxyTable` / 卡片展示 **8 列** = 名称（备注以感叹号图标悬浮 Tooltip 展示）/ 协议（`ProtocolChip`）/ 地址（`MonoValue` 的 `host:port`）/ 国家 / 城市 / 状态 / 使用环境 / 操作，**不展示认证列**，也不再把「位置 + 状态」混为一列。状态列：`pending` 显示探测中；`ok` 仅以绿色语义文字显示 `{latency_ms}ms`（无延迟显示「可用」），不显示额外状态数字；`failed` 以红色语义文字显示脱敏 `observation_error_code`；`unknown` 显示中性未测速提示。删除按钮用 t073 的 `IconButton variant="danger"`。

- 错误码本地化（t096）：`shared/presentation.ts` 的 `proxyProbeErrorLabelKey` 把 `geoip_db_missing` / `geoip2_missing` / `geoip_lookup_failed` 映射到各自独立的本地化文案（服务端资源类失败），与 `echo_unreachable` 等「经代理无响应」网络失败区分；未知或缺失码才回落通用「测速失败」。机器码仍作为 `title` 诊断信息保留。

- 使用环境列只渲染 `0 个` / `1 个` / `2 个` 等计数（去掉「查看环境」文案）：`0` 为不可点 `<span>`；`1` 点击经 `useNavigate` 直接进入对应环境配置页；`>=2` 点击先打开 `ProxyUsedByPopover` 列出全部环境（含名称与绿/灰运行点）再点选进入。t077 起该浮层列表内部滚动（共享 Popover 可用高度约束），100 环境下滚轮可达末项。计数与明细取后端并集（`GET /api/v1/proxies/{id}/used-by`，当前配置 ∪ 运行绑定版本，按环境去重，每项标 `current` / `bound` / `both`），明细只在用户点击时读取。t076 起代理列表读服务端集合页（`useProxiesCollectionQuery`，每页 50 条），国家/城市选项由 `GET /api/v1/proxies/countries` 的范围提供（国家值取国家代码）；t094 起批量测速提交服务端作业作用于过滤后全集、分页只作视图，进度由 SSE `probe_job_progress` 驱动。

- 添加 / 编辑用 `Dialog size="lg"`（`ProxyFormDialog`），默认只显示「代理链接」「备注」与只读观测区（国家 / 城市 / 出口 IP / 延迟 / 失败原因）；高级设置默认折叠，链接与高级字段由同一端点值对象双向同步。`SessionDetailsPanel` 的代理位置同步展示国家 · 城市 · 延迟与失败态。

- 单条与批量测速统一提交服务端作业：`ApiClient.probes.createProbeJob`（`POST /api/v1/proxies/probe-jobs`，`proxy_ids` 或 `filters` 二选一，返回 `202` + `job_id`），进度读 `GET /api/v1/proxies/probe-jobs/{job_id}` 并经 SSE `probe_job_progress` 实时更新；**彻底删除 `speedResults` state、`Date.now() - startedAt` 伪测速与 `probingAll` / `probingId` 本地进度状态**，行状态只读 `observation_status === "pending"`、批量进度只读作业读模型。提交后立即反馈「已提交 N 项」（N 取服务端接受项数，零匹配显示 0 项），共用进度组件展示成功 / 部分失败 / 全失败汇总；批量期间行测速按钮禁用，作业终结或单成员完成后按服务端状态解除。首读快照与断线超窗由快照重建 / `resync-required` 补齐，重复与迟到事件按作业 id 与更新时间围栏，稳态进度更新不靠 refetch。延迟只取后端持久化的 `ProxyResponse.latency_ms`；`observation_status === "failed"` 即使 HTTP 200 也提示错误 toast、不误报成功；`ok` 显示成功 toast。环境批量 start / stop / moveToGroup 复用同一提交与进度呈现（批量删除仍走既有意图状态机）。

- t094/t095 前端状态源：作业读模型（`useProbeJobQuery`）是批量进度的唯一权威，SSE 进度事件直接写入该查询缓存并同步失效代理列表——一次 `probe_job_progress` 同时驱动进度条与逐行状态刷新，不靠固定轮询；页面刷新后按 `job_id` 重新读取恢复进度，多标签页与断线重连都以服务端状态收敛，前端不持久化并行进度。运行中进度展示 `processed / total`（`processed = completed + failed`），失败计入已处理数；终态分别展示成功 / 部分失败 / 全失败汇总。t096 起 `geoip_db_missing` / `geoip2_missing` 等资源类失败有独立本地化文案，与网络失败区分，不兜底成通用「测速失败」。

## 9. 网络访问与设置（t042；t054 只读；t074 改为宽弹窗）

- t074 起 `/settings` 不再是独立窄页：侧栏「设置」按钮直接打开 `SettingsDialog`（`Dialog size="lg"`，`AppLayout` 内），不离开当前页面上下文；旧 `/settings` 路由 `<Navigate to="/" replace />`。弹窗分块包括：外观（主题 `system`/`light`/`dark`）与界面语言（`en`/`zh`）；Control API 健康状态 + 退出登录 + 只读网络访问摘要；平台字体包清爽卡片（默认隐去 `source_version` 技术哈希，仅完整性异常时展开 `problems`）；t104 新增受管扩展库区块（`ExtensionLibrarySection`：支持 `.zip`/`.crx` 导入上传、扩展图标/版本/Chromium ID/使用计数及使用中 409 防护）。网络访问区块只读：显示当前访问地址与端口（取 `window.location`），并注明网络配置在部署期确定、运行期不可更改。
- 偏好持久化：`theme` / `locale` 经 `GET /api/v1/settings` 与 `PATCH /api/v1/settings` 读写控制面数据库（`settings` 表）；`AppProviders` 内 `SettingsSync` 在登录后 hydrate、后续变更写服务端（`I18nProvider` / `ThemeProvider` 保持不依赖 auth 与 API client）。未登录页（`/login`）只读写本地，不发 401 请求。清缓存或重新登录后偏好保持。
- 会话静音：`useBrowserSession` 的 `audioMuted` 持久化到按标签页隔离的 `sessionStorage`（key `cbrowser.session.audio_muted.${profileId}`），刷新本标签页保持静音，双标签页打开同 Profile 互不串扰。

## 10. 前端状态一致性（t058）

- Profile 编辑只提交与初始值不同的字段（`ProfileForm` 以差分驱动提交）；字段分类（元数据 / 即时 / 运行配置）以后端 `repository.py` 的三分常量为准，经生成类型同步，前后端逐值一致。
- t076 起 SSE `runtime_state` 事件只原地更新对应环境的运行缓存与摘要缓存（`useProfileEventsSync`，`config_version` / 实例围栏，重复事件无副作用），不使运行查询或列表查询失效、不触发完整列表重取；重连后以服务端快照为准。摘要更新不依赖单环境运行缓存（列表/入口页首次打开时该缓存为空，事件仍按摘要条目围栏更新摘要）；事件携带的启停时间、失败计数与重启拦截同步进两份缓存，预览事件同样原地更新摘要条目的捕获时间（不倒退）。t101 起事件同步以 per-profile「已见最高 revision」水位为统一见证（聚合 runtime 缓存、全部集合页行与客户端持久水位），低于水位的历史事件与同修订同投影的重复事件一律跳过集合页与 alerts 失效；被抑制的事件命中成员行且跨越状态筛选边界时该行保持原样、总数不变，成员与状态由服务端下一次收敛决定，不再就地写回筛选页。
- 会话阶段与错误文案的单一权威是 `runtimeQuery`：`SessionPage` 把 `runtimeQuery.data?.observed_state` 作为唯一 `runtimeState` 传入 `useBrowserSession`。
- 错误边界分层：`ErrorBoundary.componentDidCatch` 经前端日志通道记录；路由内容由 `RouteErrorBoundary` 包裹，随路由切换复位。
