---
pid: "p203"
slug: "proxy_selector_status_latency"
status: "closed"
resolution: "transferred"
reason: "已核实范围并转交该 task"
fix_ref: "t128"
---
# p203 编辑环境代理选择框展示代理可用状态与延迟

- 来源：用户提出（2026-12-05，编辑环境弹窗的代理下拉目前只显示名称，无法判断目标代理是否可达、延迟多少，容易选到不可用代理）。
- 内容：在新建/编辑环境的代理选择框中，于代理名称后追加该代理的当前测速状态：
    1. `observation_status=ok`：显示 `{latency_ms}ms`，无延迟值时显示“可用”；
    2. `observation_status=failed`：显示具体失败原因（复用 `proxyProbeErrorLabelKey`，如“不可达 / 认证失败 / 出口被阻断”），`title` 保留错误码；
    3. `observation_status=pending`：显示“探测中”；`unknown` / 无观测记录：显示“未测速”；
    4. “直连（不使用代理）”项不显示状态。
        数据已由 `GET /api/v1/proxies` 返回，字段为 `observation_status`、`latency_ms`、`observation_error_code`，无需后端变更；文案与颜色语义复用 `src/frontend/src/features/proxies/ProxyListPage.tsx` 的 `ProxyStatusText` 与 `shared/presentation.ts` 的 `proxyProbeErrorLabelKey`。
- 实现建议：`SelectOption` 目前只有 `label`，`SearchableSelect` 直接按 `label` 过滤；不要把状态拼进 `label`，否则会污染搜索匹配与选中触发器显示。可给 `SelectOption` 增加可选 `suffix`/`badge`（或 `renderSuffix`），仅在列表项渲染，搜索仍只匹配代理名称；选中触发器是否同步显示状态由交互评审决定（建议显示，便于确认已选代理的可用性）。状态颜色：ok 用成功色、failed 用危险色、pending/unknown 用弱化色；failed 必须给出原因而不是笼统“失败”。下拉状态应随 `useProxiesQuery` 的测速刷新自动更新。
- 验收边界：未探测/无观测不得显示为“可用”；直连项不显示状态；长名称 + 状态 + 失败原因不得撑破下拉或遮挡；键盘导航与屏幕阅读器需能同时读出名称与状态；状态文本不得参与搜索匹配；200+ 代理规模下过滤与滚动仍满足 t077 几何要求。
- 影响范围：仅前端展示与 `Select`/`SearchableSelect` 的可选渲染扩展，无 API/数据库变更。涉及 `src/frontend/src/features/profiles/ProfileNetworkSection.tsx`、`src/frontend/src/shared/ui/Select.tsx`、`src/frontend/src/shared/ui/SearchableSelect.tsx`、`src/frontend/src/i18n.tsx`、`src/frontend/src/shared/presentation.ts`；测试补 `ProfileForm` / `ProfileNetworkSection` 的下拉项状态、失败原因、直连无状态与搜索不受状态文本影响。
- 线索：`ProfileNetworkSection.tsx` 的 `proxyOptions` 仅由 `proxies.map((item) => ({ value: item.id, label: item.name }))` 构建；`SearchableSelect.tsx:59-61` 按 `option.label` 过滤；`ProxyListPage.tsx:89-118` 已有完整状态渲染可复用。截图显示下拉仅列名称。
- 处理：t128；resolution=transferred；reason=已核实范围并转交该 task
