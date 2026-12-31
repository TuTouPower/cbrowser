> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# 前端架构

前端为 `src/frontend/` 下的 React 19.3 + TypeScript 5.9.3 + Vite 8（Rolldown）+ Tailwind CSS 4 + Radix UI + `motion/react` + `@number-flow/react` 单页应用，由 `cbrowser-core` 统一作为同源静态资源托管，仅通过同源 `/api/v1/*`、`/api/v1/events` SSE 与 `/stream/{profileId}/surface` 二进制 WebSocket 与后端交互。

各页面功能与视觉细则以对应专题文档为唯一权威：设计系统与应用外壳见 [设计系统与应用外壳规约](../specs/ui_design_system.md)，环境管理见 [Profile 管理规约](../specs/profile_management.md)，代理库见 [代理库界面规约](../specs/proxy_management.md)，工作台与表面流见 [远程画面流传输与多窗工作台规约](../specs/webrtc_remote_display.md)。

## 1. 路由、同源数据层与实时事件同步

1. **路由结构（`react-router` 8 单包，`app/router.tsx`）**：
    - 唯一生产构建入口为 `index.html` -> `src/main.tsx`（`t0371` 已彻底清理平行 `CleanSlateApp` 原型与废弃 `SettingsPage.tsx`，字体集名称格式化抽离至 `features/settings/fontSetDisplayName.ts` 由 `SettingsDialog` 与 `SessionDetailsPanel` 共享）；`/login`（登录页）、`/`（环境管理列表/卡片）、`/proxies`（代理库列表/卡片）、`/files`（全局环境文件管理页）、`/session`（工作台入口页，精确筛选 `status=running_exact` 运行环境）、`/session/:profileId` 及 `/session?view=split`（1–6 窗统一工作台）、`/profiles/:profileId/{config,files,automation,maintenance}`（详情四标签页，`/profiles/:profileId` 自动跳转至 `config`，`/settings` 自动跳转至 `/`）；系统设置由侧栏左下角按钮触发 `SettingsDialog` 宽弹窗承载，主导航包含环境管理、代理管理、文件与工作台四个入口。
2. **同源 API 客户端（`shared/api/client.ts`）**：
    - 契约类型由 `npm run generate:api` 从 `schemas/openapi/cbrowser_v1.json` 生成至 `shared/api/generated/cbrowser_v1.d.ts`（`npm run check:api` 门禁防漂移），禁止手写重复接口响应类型。
    - 出站三通道（HTTP 请求、SSE 连接、Artifact 下载链接）均按最终解析 URL 强制执行同源判定，跨源目标在附带 Cookie 或 `X-CSRF-Token` 前直接拒绝；客户端不提供跨源 `baseUrl` 配置，测试通过 `ApiClientContext` 注入独立同源桩。
    - 写请求自动携带幂等键 `Idempotency-Key`（同一次逻辑动作自动重试复用同一键；新建环境弹窗打开期间固定复用同一键防连击重复创建）。错误统一解析为携带 `errorCode`、`retryable` 与 `details` 的 `ApiError`。
3. **TanStack Query 5 与 SSE 围栏同步（`shared/api/sse.ts`）**：
    - 订阅 `GET /api/v1/events`（携带 `Last-Event-ID: <epoch>:<seq>` 支持断线续传），按 `event:` 类型分发 `runtime_state`、`groups_changed`、`proxies_changed`、`probe_job_progress`、`artifacts_changed`、`import_bindings_changed` 与 `pending_downloads_changed`。
    - 运行状态按每环境单调递增的 `state_revision` 水位去重防倒退：迟到修订与同修订重复帧无副作用跳过，有效变更原地更新运行缓存与集合行投影；SSE 返回 401 时立即停止重连并清理本地登录态。

## 2. 视口滚动隔离、物理动效原语与设计系统约束

1. **视口滚动包含边界**：
    - `styles/globals.css` 锁定 `html, body, #root` 为 `height: 100%; overflow: hidden; overscroll-behavior: none;`，全站根视口统一采用 `h-dvh` / `min-h-dvh`；`AppLayout` 外壳（`relative flex h-dvh overflow-hidden`）与 `<main>`（`relative flex min-h-none min-w-none flex-1 flex-col overflow-y-auto`）构成非会话页面的唯一纵向滚动容器。
    - 全仓生产组件中所有 `.sr-only` 绝对定位无障碍节点的直接父容器均显式建立 `relative` 包含块，防止无障碍节点逃逸撑长滚动区或产生底部黑边错位。
2. **物理动效与光学原语层（`shared/ui/MotionPrimitives.tsx` & `shared/ui/cn.ts`）**：
    - `cn` 基于 `clsx` + `extendTailwindMerge` 感知 `DESIGN.md` 自定义字号与光学阴影令牌（`shadow-card`、`shadow-pill`、`shadow-lg`、`shadow-xl`）。
    - 全局挂载 `<MotionConfig reducedMotion="user">`，统一封装可打断物理弹簧（`SPRING_SNAPPY` / `SPRING_GENTLE` / `SPRING_CRISP`）、强减速曲线（`cubic-bezier(0.23, 1, 0.32, 1)`）、`Presence` 退场生命周期适配器、`SmoothHeight`（`ResizeObserver` 零跳变高度容器）、`RollingNumber`（`@number-flow/react` 等宽滚轮数字）及 `CopyFeedbackButton`（图标微模糊形变 + 目标高亮扫光）。
3. **集合零闪烁翻页与吸底常驻分页**：
    - 环境与代理集合查询统一启用 `placeholderData: keepPreviousData`；列表底部粘性停靠栏在 `total > 0` 时常驻渲染共享 `CollectionPagination`（支持 `20 / 50 / 100 / 200` 条/页容量切换并分别记忆于 `localStorage`，支持共享 `layoutId` 页码滑移直达，并与批量操作栏 `BatchActionBar` 同栈无遮挡共存）。
4. **设计系统与双语编译门禁**：
    - 仓库根 `DESIGN.md` 生成 `styles/design_tokens.css`（Tailwind 4 `@theme` 变量与 `.dark` 覆盖）及 `public/` 品牌图标，`public/theme_boot.js` 首帧前同步主题类名且零内联脚本；`npm run design:lint` 对业务源码执行零豁免颜色字面量、默认调色板类与尺寸数值类扫描。
    - 双语词典（`i18n.tsx`）以英文键集派生 `TranslationKey` 并由 `satisfies` 编译期强制中英对齐；安全上下文能力（`canWriteClipboard`）在局域网明文 HTTP 下自动静默关闭一键复制入口；`shared/logging.ts` 的 `redactLogText` 在前端日志环形缓冲写入前屏蔽 Cookie、`Bearer` 令牌与 `password`/`token`/`secret` 键值。

## 3. 原生 `CBSF/CBAU` 画布与 1–6 窗统一工作台

- **原生画布解码与零延迟合成**：会话舞台统一通过 `next_workbench/NativeSurfaceCanvas.tsx` 连接同源 `/stream/{profileId}/surface` 二进制 WebSocket，直接解码 `CBSF` 脏矩形画面帧绘制到锁死远端物理分辨率的 `<canvas>`（画面容器零动画干扰、零持续模糊滤镜），并通过 Web Audio 播放 `CBAU` PCM 音频流（按标签页在 `sessionStorage` 独立记忆静音状态）。
- **输入与按需粘贴门控**：直接采集鼠标、滚轮、键盘与原生 IME 组合完成文本提交远端；剪贴板通过浏览器标准 `onPaste` 事件按环境 `clipboard_mode` 按需向远端发送文本，同步开启时，Cmd+C/X 映射至远端 Ctrl+C/X。macOS 的 Ctrl+V 不触发原生粘贴事件，仅在可信按键时通过安全上下文读取一次宿主剪贴板，检查焦点、连接与同步模式后发送，拒绝授权时跳过。仅聚焦的双向会话在安全上下文接收远端复制文本并写入宿主剪贴板；写入失败（非安全上下文、权限拒绝或写入/兜底复制均失败）在应用内显示 3 秒自动消失的 Toast 并提示原因与改用 `127.0.0.1`/HTTPS，失焦窗格与隔离模式不提示。隔离时快捷键仅操作远端剪贴板。前端不后台读取 `navigator.clipboard.readText()`。
- **单一统一工作台（`UnifiedWorkbench`）**：单窗（`/session/:profileId`）与多窗（`/session?view=split`，保存在本标签页 `sessionStorage` 的 `cbrowser.workbench`）共用同一顶栏 `SessionHeader`、动态舞台（`1–6` 格）与右侧 300px 可折叠 `SessionDetailsPanel`；单多窗切换、拖拽标题栏换位/停靠、分隔线调比例、临时放大与全屏专注模式（顶部边缘悬停弹簧呼出退出条，不响应 `Esc` 退出）全程保持画布组件零重挂载。

## 4. 构建与前端验证入口

- `npm --prefix src/frontend test`：依次执行 `check:node`（Node 26 LTS 校验）、`test:types`（`tsconfig.test.json` 严格类型检查，含 `noUncheckedIndexedAccess`）与 Vitest 5 组件/状态套件。
- `npm --prefix src/frontend run build`：纯离线构建单页生产包，`postbuild` 自动生成 `build-stamp.json` 并调用 `scripts/verify_frontend_dist.py --check-freshness` 校验入口模块、设计系统语义类与构建戳新鲜度。

## 5. 环境文件批量管理与全局文件页

- 单环境文件标签页（`ProfileFilesTab`）与会话详情侧边栏共享同一批量操作组件：列表/卡片勾选、当前列表全选、已选计数、批量 ZIP 下载、复制/移动目标环境选择（单环境排除当前环境）、带数量与文件名的删除确认、逐项结果展示；成功后移除已选项，失败项保留可重试，接口错误显示可读 Banner。
- 全局文件页（`/files`，主导航「文件」）按服务端分页读取跨环境文件集合，支持文件名搜索、环境筛选与来源筛选；跨分页与筛选保留选择集合并显示已选数量，支持清空与四项批量操作；复制/移动已位于目标环境的项由后端报告跳过且不产生副本。
- `artifacts_changed` SSE 事件同时失效单环境文件列表与全局文件集合查询，保证单环境与全局视图及操作结果一致；新交互具备可访问名称并支持键盘聚焦操作，中英文文案同步。
- 浏览器下载自动投递由已登录根组件挂载的 `usePendingDownloadDeliverer` 完成：首次挂载、`pending_downloads_changed` SSE、窗口重新聚焦/可见/联网与低频轮询时读取 `/api/v1/pending-downloads`；逐项原子领取、携带 `X-Download-Claim` 同源读取完整字节并校验大小、通过临时 `<a download>` 触发宿主 Chrome 默认下载目录保存、确认后删除沙箱临时副本；领取冲突或已消费跳过，流失败或大小不符释放领取并延迟重试，不触发半截宿主保存；多标签页通过后端领取租约保证单次保存，管理页未打开时下载在沙箱暂存并在下次打开后自动投递。

## 6. Chrome 导入来源展示与解绑

- 独立桌面应用退役（`t0376`）后，管理界面不再在环境列表工具栏或详情页展示触发导入命令的桌面按钮；宿主机导出通过 `cbrowser-agent` CLI 与专用回环导入端口 `56662` 完成。
- 环境详情配置页继续展示 `ImportSource` 绑定（浏览器、profile 标识、Chrome 版本、源平台、最后导入时间与各类型 imported/skipped/failed 计数），并提供显式解绑（仅删除绑定，保留环境与数据）；跨平台与出口变化风险以 warning banner 提示。
- `import_bindings_changed` SSE 事件触发绑定详情与列表缓存刷新；API 类型由 OpenAPI 生成类型派生，禁止手写重复响应结构。
