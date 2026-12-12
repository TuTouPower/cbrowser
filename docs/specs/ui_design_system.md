---
slug: ui_design_system
status: active
tasks: [t0133, t0132, t0130, t0121, t0119, t0118, baseline, t0075, t0077, t0078, t0079, t0099, t0104, t0108, t0371, t0377]
---
# 需求规范：设计系统、视口滚动隔离与应用外壳 (ui_design_system)

本规约定义以仓库根 `DESIGN.md` 为唯一视觉权威的亮暗双模式光学 token 体系、物理动效与等宽数字交互规范、门禁扫描规则、应用外壳与视口滚动隔离、共享浮层/常驻分页原语、系统设置宽弹窗及统一业务呈现语义。

## 1. `DESIGN.md` 单一权威、光学表面生成与零豁免门禁

1. **双模式语义 Token、光学分层阴影与生成产物**：
    - 仓库根 `DESIGN.md`（`google-labs-code/design.md` alpha 格式）统一定义品牌色（`primary`、`brand-*`）、亮暗成对角色（`light-*` / `dark-*` 集合完全一致）、字体阶梯、间距、同心圆角映射表（`xl 18 -> lg 14 -> md 10 -> sm 6`）、组件尺寸、`## Elevation & Depth` 光学多层发丝阴影（`shadow-card`、`shadow-pill`、`shadow-lg`、`shadow-xl`，浅色微弱 `1px` 光学边线叠加扩散柔影、深色内置微弱顶部内高光替代生硬灰框）及 `## Contrast` WCAG AA 对比度表。
    - `npm --prefix src/frontend run design:tokens` 调用 `@google/design.md@0.4.0` 的 `lint()` 生成 `src/frontend/src/styles/design_tokens.css`（Tailwind 4 `@theme` 重置默认调色板并导出语义变量，Radix 动态 `var()` 高度表达式直接内联防 `:root` 继承失效）与 `public/` 下 5 件品牌图标资产；生成产物入库，禁止手改。
2. **源码与静态资源门禁（`design:lint` / `design:check`）**：
    - `design:lint` 同时校验 `DESIGN.md` 零 error / 零 warning、三类对比度达标（成对组件 >= 4.5:1、单文字角色对四底色 >= 4.5:1、声明图形对 >= 3.0:1）、圆角表一致性，并扫描 `src/` 业务代码拦截一切 Tailwind 默认调色板类、`white`/`black` 类、颜色字面量（hex/rgb/hsl/oklch）及数值型尺寸/间距类。
    - Inter Variable、JetBrains Mono Variable 与通过 `unicode-range` 仅接管国旗区域指示符及标签序列码位（`U+1F1E6-1F1FF` 等）的 `Twemoji Country Flags` 彩色字体统一随构建产物自托管（置于 `--font-ui` / `--font-mono` 主西文字体之后、`system-ui` / `ui-monospace` 回退链之前），`public/theme_boot.js` 首帧前同步 `<html>` 的 `dark` / `light` 类名与 `color-scheme`，零外部字体/图标 CDN、零内联脚本。

## 2. 物理动效编排、应用外壳与共享交互原语

1. **物理弹簧、微交互缓动与无障碍降级（`motion/react` + `@number-flow/react`）**：
    - 顶层 `AppProviders` 统一挂载 `<MotionConfig reducedMotion="user">`，结合 `globals.css` 的 `@media (prefers-reduced-motion: reduce)` 使系统开启「减少动态效果」时位移自动降级为瞬时透明度切换。
    - 全仓禁用 `transition-all` 与交互入口上的 `ease-in` / `ease-in-out`：按钮与可点击控件统一采用强减速曲线 `cubic-bezier(0.23, 1, 0.32, 1)`（`150ms`）与 `.tactile-press`（`active:scale(0.97)`）按压反馈；空间状态切换（侧栏主导航、列表/卡片切换器、详情四标签页、分页当前页、设置语言切换）采用作用域隔离的共享 `layoutId` 滑移胶囊；卡片网格与制品列表增删筛选接入 `popLayout` + `layout="position"` FLIP 滑移归位；动态表单与内联错误区通过 `SmoothHeight`（`ResizeObserver`）平滑伸缩；动态数字统一启用 `tabular-nums` 与 `RollingNumber`（`@number-flow/react`）防水平字宽抖动（真实浏览器由 `relative inline-block` 容器同步渲染 `.sr-only` 轻 DOM 文本并对 `<number-flow-react>` 标 `aria-hidden="true"`，保障 `innerText` 与无障碍可读性）；一键复制按钮具备 `Copy -> Check` 微模糊形变与目标区域 `.copy-sweep-active` 高亮扫光。
    - 远端浏览器画面区保持 `0ms` 零动画干扰且严禁在画面容器上施加持续 `blur` 或高开销滤镜。
2. **视口滚动锁定与无障碍定位包含块**：
    - `src/frontend/src/styles/globals.css` 锁定 `html, body, #root` 为 `height: 100%; overflow: hidden; overscroll-behavior: none;`，全屏与认证视图统一采用 `h-dvh` / `min-h-dvh`；`AppLayout` 外壳（`relative flex h-dvh overflow-hidden`）与 `<main>`（`relative flex min-h-none min-w-none flex-1 flex-col overflow-y-auto`）作为非会话路由的唯一纵向滚动容器。
    - 所有生产组件中包含 `.sr-only`（绝对定位）无障碍节点的直接父元素必须显式设置 `relative` 包含块，防止绝对定位节点撑高外层滚动区导致列表下滑出现底部黑底错位；环境列表与代理列表页面统一使用 `p-lg` 外层留白。
3. **侧栏导航与 `SettingsDialog` 宽弹窗**：
    - 左侧栏顶部放置「环境管理 / 代理管理 / 工作台」真实 `<a href>` 导航，支持 `200–360px` 直接 DOM 样式零抖动拖拽调宽（双击分隔条恢复默认）与 `72px` 折叠态（折叠时隐藏折叠按钮，点击左上角品牌图标展开；`< 1024px` 窄屏切换为弹簧滑入抽屉）。
    - 侧栏左下角「设置」按钮直接在当前页面打开 `SettingsDialog`（`Dialog size="lg"`，访问 `/settings` 自动跳转至 `/`），分区收纳主题（`system`/`light`/`dark`）、界面语言（`en`/`zh`）、空闲自动休眠设置（`IdleSleepSettingsSection`）、控制面健康状态与退出登录、只读访问入口说明、平台字体包卡片及受管扩展库（`ExtensionLibrarySection`）；设置偏好经 `/api/v1/settings` 持久化同步。
4. **Radix 锚点浮层、可搜索选择、CJK 输入法合成与吸底常驻分页（`CollectionPagination`）**：
    - `Popover`、`DropdownMenu`、`Select`、`SearchableSelect` 与 `Tooltip` 统一绑定 Radix 触发器锚点 `transform-origin` 执行微模糊缩放进退场（退场较入场提速约 20%），高度受 `max-h-available-height` 约束并启用内部滚动；固定枚举使用 `Select`，增长型候选（代理/环境/分组/国家/城市）使用基于 `Popover` + `aria-activedescendant` 虚拟高亮的 `SearchableSelect`（打开期间将 DOM 焦点唯一锁定在顶部搜索 `<input>` 上，已选项过滤卸载或指针划过均零次失焦）。
    - 共享 `SearchField` 统一内建 CJK 输入法合成态（`compositionstart` 至 `compositionend`）草稿缓冲与按键隔离，并在 `Dialog`、`Popover`、`SearchableSelect` 与 `TimezoneCombobox` 的捕获阶段拦截合成态 `Escape` 关闭事件；所有输入框严禁拦截 `onPaste`。
    - 环境与代理集合列表底部粘性停靠栏在 `total > 0` 时常驻渲染 `CollectionPagination`（单页与多页均不隐藏），支持 `20 / 50 / 100 / 200` 条/页容量选择器、滑移高亮数字页码直达、上一页/下一页及与上方批量操作栏流式无遮挡叠加。
    - 单项与批量删除等破坏性操作统一使用居中模态 `Dialog`（确认前零请求，就地展示逐项阶段、失败原因与重试入口）。

## 3. 统一业务呈现语义与双语对齐

- 状态、测速故障原因与地区徽标唯一收敛于 `src/frontend/src/shared/presentation.ts`：环境六态（运行中/已停止/启动中/停止中/异常/未知）全界面统一文案，未加载状态显式呈「未知」而不伪装为「已停止」；国家/地区统一由 `RegionBadge` 展示国旗与本地化名称并按规范名称稳定排序，国旗字形统一由自托管 `Twemoji Country Flags` WebFont 跨平台渲染。
- 双语词典（`en` / `zh`）在编译期强制键集完全相等，界面严禁直接裸露后端英文机器枚举码。

## 4. 验收判据摘要

- [x] AC-001：`design:lint` 与 `design:check` 零告警通过，业务源码零颜色字面量、零默认调色板类、零数值型间距尺寸类，构建产物零外部 CDN 与零内联脚本。
- [x] AC-002：根视口 `h-dvh` 锁定与 `.sr-only` `relative` 包含块保障长列表滚到底部无黑边腰斩，`CollectionPagination` 在单页/多页与批量选择态下常驻可见且支持 `20/50/100/200` 容量切换。
- [x] AC-003：侧栏折叠/拖宽、`SettingsDialog` 偏好服务端持久化、Radix 锚点浮层与可打断物理弹簧动效、等宽滚轮数字及双语呈现语义一致。
