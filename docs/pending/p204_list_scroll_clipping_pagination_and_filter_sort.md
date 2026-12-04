---
pid: "p204"
slug: "list_scroll_clipping_pagination_and_filter_sort"
status: "closed"
resolution: "transferred"
reason: "已核实范围并转交该 task"
fix_ref: "t130"
---
# p204 管理列表下滑视口上移腰斩、分页栏消失与遮挡缺页容量，以及状态筛选与排序缺失

- 现象：
    1. 在管理列表（代理管理页与环境管理页共用外壳）向下滚动时，偶发整个界面（含左侧导航栏底部的「设置」入口与右侧数据表格）被整体顶向浏览器视口上半截，下半截露出大片深色空白底（`--color-background`）；严重时表格末行在半屏水平线处被硬截腰斩，分页栏随之消失在截断线外。
    2. 分页栏仅提供「上一页 / 下一页」，没有每页显示条数设置（固定硬编码 50 条）与页码直达；在总条数不超过单页容量或翻页/筛选请求处于加载态时分页栏直接消失；在环境列表勾选任意行后，底部悬浮的批量操作栏（`BatchActionBar`）与右下角通知（`Toast`）也会遮挡流式排在最底部的分页控件。
    3. 代理管理列表缺少按探测状态（可用 / 不可用 / 测速中 / 未检测）筛选及按延迟、名称、引用数、创建时间排序的能力；环境管理列表默认排序文案为「手动排序」（`manual`）但界面无任何手动调整顺序交互，缺少按运行状态排序与表头列点击排序，且「最近活跃」（`recent`）排序在环境从未启动时错误回退到配置修改时间 `updated_at`。
- 影响：所有使用环境管理页（`/`）与代理管理页（`/proxies`）浏览、筛选、排序及翻页多条记录的用户；当列表超过一屏或存在被引用代理/勾选环境时，直接破坏滚动浏览、翻页可达性与高频检索效率。
- 根因：均属产品实现与布局契约缺陷，分为三组可验证机制及同类位点：
    1. **视口滚动穿透与绝对定位隐藏节点脱离裁剪容器（主因）**：
        - `src/frontend/src/styles/globals.css:10-20` 未对 `html, body, #root` 约束 `height: 100%; overflow: hidden; overscroll-behavior: none;`；`src/frontend/src/app/AppLayout.tsx:219`（`<div class="flex h-screen overflow-hidden">`）、`:259`（`<main class="... overflow-y-auto">`）及表格外框均为 `position: static`。
        - `src/frontend/src/features/proxies/ProxyTable.tsx:220-224` 对 `used_by_count > 0` 的代理行渲染 `<span className="sr-only">`（Tailwind 编译为 `position: absolute` 且无 `top/left`），其整条祖先链至根 `<html>` 均无 `position: relative`。按 CSS Position 规范，`position: static` 的 `overflow: hidden / auto` 容器不是绝对定位后代的包含块且不裁剪它，导致第 N 行的 `.sr-only` 节点直接落在该行初始文档纵坐标（如 `y > 2000px`），撑高 `document.documentElement.scrollHeight` 远超 `100vh`；用户下滑到底或滚轮穿透时触发 `window.scrollY > 0`，将整个 `100vh` 的 `AppLayout` 顶出视口上半截，造成半屏黑底与表格行腰斩。
        - 已确认同类位点：`src/frontend/src/features/profiles/ProfileForm.tsx:527`、`src/frontend/src/features/browser-session/EnvironmentSwitcher.tsx:168,306`、`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:633` 均存在直接父容器未声明 `relative` 的 `.sr-only`；此外 `AppLayout.tsx:264,274` 用两层 `flex min-h-none flex-1 flex-col`（`min-height: 0px`）包裹非会话页 `<Outlet />`，锁死了包裹层高度，且 `ProxyListPage.tsx:419` 缺少页面内边距（对比 `EnvironmentListPage.tsx:388` 的 `p-lg`），`EnvironmentTable.tsx:218` 与 `ProxyTable.tsx:64` 仅写 `overflow-x-auto`（CSS 自动将 `overflow-y` 计算为 `auto`）。
    2. **分页栏条件隐藏、切页无占位数据闪烁与底部浮层遮挡**：
        - `src/frontend/src/features/profiles/EnvironmentListPage.tsx:425` 与 `src/frontend/src/features/proxies/ProxyListPage.tsx:600` 均以 `{totalPages > 1 && (...)}` 包裹分页栏：单页或调大每页条数覆盖全部记录后分页栏消失（无法再改回小页容量）；同时 `src/frontend/src/features/profiles/useProfilesQuery.ts:141`（`useProfilesCollectionQuery`）与 `:993`（`useProxiesCollectionQuery`）未设置 `placeholderData: keepPreviousData`，每次翻页或改筛选在 `isPending` 期间 `total` 归零（`totalPages = 1`），整表闪回 `"加载中…"` 且分页栏瞬间消失。
        - `EnvironmentListPage.tsx:117,141` 与 `ProxyListPage.tsx:183,189` 硬编码 `page_size: 50`，后端 `src/backend/cbrowser/next_core/control_server.py:733,1081` 与 `schemas/openapi/cbrowser_v1.json` 亦缺少更大每页档位与统一分页选择交互；底部 `src/frontend/src/features/profiles/BatchActionBar.tsx:32`（`fixed bottom-lg left-1/2`）与 `src/frontend/src/shared/ui/Toast.tsx:40`（`fixed bottom-lg right-lg`）在未做吸底栏布局或底部避让内边距的情况下直接覆盖页面底部分页区。
    3. **代理与环境列表的状态筛选及排序能力缺口**：
        - 代理管理页：`src/frontend/src/features/proxies/ProxyListToolbar.tsx`、`useProxyFilters.ts`、`schemas/openapi/cbrowser_v1.json` 与 `src/backend/cbrowser/next_core/control_server.py:1074-1109`（`GET /api/v1/proxies/collection`）完全缺失 `status`（`ok` / `failed` / `pending` / `unknown`）筛选参数及排序控件（按延迟、名称、状态、引用数、创建时间排序）。
        - 环境管理页：`src/frontend/src/features/profiles/EnvironmentListToolbar.tsx:71-76` 默认暴露无实际拖拽/排序入口的 `"手动排序"`（`manual`），缺少按状态（运行中优先）排序及表头列排序；后端 `control_server.py:761` 中 `sort == "recent"` 使用 `p.runtime.last_started_at or p.updated_at` 排序，把从未启动但修改过配置的停止环境排在已运行过的环境之前，且忽略了 `last_stopped_at`。
- 测试缺口：
    1. 现有前端组件测试（`EnvironmentListPage.test.tsx`、`ProxyListPage.test.tsx`、`AppLayout.shell.test.tsx`）运行于无真实 CSS 布局计算的 jsdom，既无法感知 `.sr-only` 在全 `static` 祖先链下撑高 `document.scrollingElement.scrollHeight`，也未断言 `html/body` 禁止外层滚动及 `BatchActionBar` 出现时的分页栏可见性；切页测试使用同步/微任务立即决议的假 Promise，掩盖了真实网络延迟下缺少 `keepPreviousData` 导致的分页栏消失闪烁。
    2. 现有前后端契约与集合查询测试未覆盖自定义 `page_size` 持久化与切换、单页场景下分页容量控件持续可见、代理列表状态筛选与多维排序，以及环境列表 `recent` / 状态排序的真实时间序语义。
    3. 应补测：前端单元/组件测试验证吸底常驻分页栏（含总条数、`20/50/100/200` 每页条数选择、页码跳转、`keepPreviousData` 切页零闪烁、勾选批量栏共存不遮挡）、所有 `.sr-only` 父容器具备定位包含块且 `globals.css` / `AppLayout` 锁定文档根滚动；前后端联合测试覆盖代理状态筛选与排序、环境状态/最近活跃排序及 OpenAPI 契约同步。
- 线索：`.scratch/repro_bug/repro_bugs.py`（已复现 `/api/v1/proxies/collection?status=ok` 完全忽略状态过滤返回未检测项、`page_size=200` 被截断为 `100`、以及 `/api/v1/profiles/collection?sort=recent` 将从未启动仅编辑备注的环境排在已启动环境之前）与 `.scratch/repro_bug/repro_frontend_dom.py`。
- 处理：t130；resolution=transferred；reason=已核实范围并转交该 task
