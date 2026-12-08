# Task spec

## 背景

管理列表页（环境管理 `/` 与代理管理 `/proxies`）存在三组相互叠加的布局与检索缺陷：(1) `globals.css` 未锁定文档根滚动且 `AppLayout` 至表格的整条祖先链均为 `position: static`，导致表格行内的 `.sr-only`（`position: absolute`）直接以根 `<html>` 为包含块撑高 `document.scrollingElement.scrollHeight` 远超 `100vh`，下滑触底时触发 `window` 滚动把整个 `100vh` 应用壳顶向屏幕上半截，下半截露出空白底并腰斩表格行；(2) 分页栏仅提供「上一页 / 下一页」，硬编码 50 条/页，在单页或切页加载期间（缺少 `keepPreviousData`）直接消失，且勾选环境后被底部悬浮 `BatchActionBar` 遮挡；(3) 代理列表完全缺失状态筛选与排序控件，环境列表默认显示名不副实的「手动排序」、缺少按运行状态排序与表头列排序，且后端 `recent` 排序错误混入配置 `updated_at`。

## 契约区

### 范围

- 根除视口滚动穿透、半屏黑底腰斩与绝对定位隐藏节点越界：
    - 在 `src/frontend/src/styles/globals.css` 对 `html, body, #root` 明确约束 `height: 100%; overflow: hidden; overscroll-behavior: none;`，从根源杜绝外层窗口级滚动条将应用壳顶出视口。
    - 在 `src/frontend/src/app/AppLayout.tsx` 外壳与 `<main>` 建立明确 `relative` 包含块（使用 `h-dvh`），修复非会话页 `<Outlet />` 包裹层使长列表自然由 `<main>` 单一纵向滚动承载而不再锁死首屏高度，为 `ProxyListPage` 补齐与 `EnvironmentListPage` 对齐的页面内边距（`p-lg`），并确保全仓生产组件的 `.sr-only` 直接父容器均具备 `relative` 包含块（含 `ProxyTable.tsx`、`ProfileForm.tsx`、`EnvironmentSwitcher.tsx`、`NativeSurfaceCanvas.tsx`）。
- 重构统一、常驻、不闪烁、不被遮挡的集合分页组件（`CollectionPagination`）：
    - 在 `useProfilesCollectionQuery` 与 `useProxiesCollectionQuery`（`useProfilesQuery.ts`）启用 `placeholderData: keepPreviousData`，消除切页、改每页条数或切换筛选/排序时整表退回 `"加载中…"` 及分页栏瞬间消失的闪烁。
    - 提炼共享分页组件接入 `EnvironmentListPage` 与 `ProxyListPage`：只要 `total > 0`（无论总页数是否为 1）均常驻吸底展示（`sticky bottom-none`），包含总条数、每页显示条数选择器（支持 `20` / `50` / `100` / `200`，按列表持久化至 `localStorage`，切换时重置回第 1 页；同步放宽后端 `control_server.py` 与 `schemas/openapi/cbrowser_v1.json` 的 `page_size` 上限至 `200`）、紧凑页码按钮（含首末页与省略号）及上/下一页按钮。
    - 消除底部遮挡：当环境列表存在勾选行显示 `BatchActionBar` 时，分页栏与批量操作栏在布局上分层避让（例如为列表底部预留充足安全间距或将批量操作栏吸顶/内嵌于吸底控制栈上方），且避开右下角 `Toast` 区域，确保任何状态下分页按钮与每页条数选择器均 100% 可见可点。
- 补齐代理管理与环境管理的状态筛选及多维排序能力：
    - 代理管理页（`/proxies`）与后端 `GET /api/v1/proxies/collection`（含 OpenAPI 契约）：
        - 新增状态筛选 `status`：`all`（全部状态）、`ok`（可用）、`failed`（不可用）、`pending`（测速中）、`unknown`（未测速）；联动支持「测速全部」传入当前 `status` 过滤条件。
        - 新增排序选择器与可点击表头排序（`sort`）：`default`（最新添加，默认）、`latency`（延迟从低到高，仅 `ok` 且有延迟者按数值升序排前，其余排后）、`name`（名称 A–Z / Z–A）、`used_by`（引用环境数从高到低）、`status`（可用 -> 测速中 -> 未测速 -> 不可用）。
    - 环境管理页（`/`）与后端 `GET /api/v1/profiles/collection`（含 OpenAPI 契约）：
        - 将误导性的无交互「手动排序」文案收敛为准确的「默认排序」（兼容 URL 旧参数 `manual` 与 `default`），新增按「运行状态」（`status`：`running` -> `starting` -> `stopping` -> `error` -> `stopped`）排序选项，并支持点击列表表头（名称、状态）快捷切换排序。
        - 修正前后端 `sort=recent`（「最近活跃」）语义：严格按真实运行活跃时间 `max(last_started_at, last_stopped_at)` 降序排列，从未运行过的环境始终排在有运行记录的环境之后，不再用配置编辑时间 `updated_at` 冒充活跃时间。

### 非范围

- 不实现数据库跨页拖拽改写 `sort_order` 的手动拖拽重排功能。
- 不改变分组管理弹窗与扩展列表的内部布局。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`globals.css` 锁定 `html, body, #root` 高度与 `overflow: hidden`，`AppLayout` 外壳与 `<main>` 及全仓 `.sr-only` 直接父元素均具备定位包含块，`ProxyListPage` 与 `EnvironmentListPage` 具备统一页面内边距且仅由 `<main>` 承担纵向滚动，不会因行内 `.sr-only` 节点撑高根文档造成视口上移或半屏截断。
- [x] AC-0002：当 `total > 0`（含单页 `total <= page_size` 及多页场景）时，环境列表与代理列表底部均常驻展示统一分页栏，支持切换每页 `20 / 50 / 100 / 200` 条（持久化记忆并重算页数重置到第 1 页）、页码直达点击与上/下一页；翻页或筛选异步加载期间保留上一页数据与分页栏零闪烁，且勾选环境弹出 `BatchActionBar` 时不遮挡分页栏。
- [x] AC-0003：代理管理页工具栏与后端 `/api/v1/proxies/collection` 完整支持按状态（`all` / `ok` / `failed` / `pending` / `unknown`）筛选及按默认（最新添加）、延迟从低到高、名称、引用数、状态排序（含表头快捷排序），筛选或排序变更自动重置页码至第 1 页。
- [x] AC-0004：环境管理页工具栏与后端 `/api/v1/profiles/collection` 支持按运行状态（运行中优先）、最近活跃（仅比较真实启停时间，未运行环境排后，不受配置编辑 `updated_at` 干扰）、名称、最新创建、默认顺序排序（含表头名称/状态快捷排序），状态筛选与排序组合准确生效。
- [x] AC-0005：OpenAPI 契约与前端生成类型同步（`npm run check:api` 通过），相关前后端单元/集成测试、`design:lint`、`design:check`、`test:types` 与生产构建全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。根样式与包含块约束、常驻分页栏（单页/多页/切页保数/页容量持久化/批量栏共存）、代理与环境多维筛选排序及后端集合接口契约均可通过 pytest 与 Vitest 自动验证。

## 上下文区

- 关联 spec：docs/specs/proxy_management.md
- 来源：p204（2026-12-05 用户截图反馈与复现：列表下滑半屏截断、分页不好用无每页条数且偶发消失/被挡、缺少状态筛选与排序）

### 有意不测

- 超过 10,000 条记录的游标分页改造：当前单机管理规模在百至千级，服务端切片配合 `20–200` 页容量已满足性能与交互需求。

### 测试策略

- 后端测试（先红后绿）：新增集合查询测试覆盖 `/api/v1/proxies/collection` 的 `status` 四态过滤、`latency` / `used_by` / `name` / `status` / `default` 排序、`page_size=200` 分页，以及 `/api/v1/profiles/collection` 的 `sort=status`、修正后 `sort=recent`（未启动编辑备注不排前）与 `page_size=200`。
- 前端测试（先红后绿）：对旧“单页隐藏分页栏”断言按新常驻分页语义更新并注明来源 `p204/t130`；新增测试覆盖 `20/50/100/200` 每页条数切换与持久化、页码直达点击、异步在途切页保持旧数据与分页栏可见、勾选行显示 `BatchActionBar` 时分页栏无遮挡共存、代理状态筛选与排序交互、环境状态排序与表头点击排序，以及 `.sr-only` 包含块与 `globals.css` 根滚动锁定检查。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：`EnvironmentListPage.test.tsx` 与 `ProxyListPage.test.tsx` 中可能存在断言 `total <= 50` 时 `queryByTestId("*-list-pager")` 为 `null` 或断言旧排序文案 `"Manual order"` 的既有测试；按 `AGENTS.md` TDD 规则，因产品契约变更使旧断言失效时须保留说明或整体替换为新语义测试，严禁静默弱化断言，同时须同步中英文 `i18n.tsx` 与生成 API 类型。
- 回退：回滚 `t130` 合并提交即可恢复变更前列表与集合接口契约。

### 依赖与约束

- 依赖 `t129`（共享 `EnvironmentTable.tsx`、`control_server.py`、`schemas/openapi/cbrowser_v1.json` 与 `i18n.tsx`）。
- 严格遵循 `DESIGN.md` 语义 token（零硬编码颜色或尺寸越权）。

### Finalization 时更新的 blueprint

- `docs/blueprint/frontend.md`：同步更新管理列表视口滚动隔离、常驻分页栏（含每页条数与页码直达）及代理/环境筛选排序交互说明。
