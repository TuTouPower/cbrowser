# Task spec

## 背景

新建与编辑环境弹窗中的代理选择框（`ProfileNetworkSection`）目前仅渲染代理名称，不展示代理当前的探测可用状态、延迟毫秒数或失败原因，用户在数十上百条代理中容易误选不可达或认证失败的节点。由于代理列表接口已返回 `observation_status`、`latency_ms` 与 `observation_error_code`，前端需在不污染名称搜索过滤的前提下，于代理选择器中直观展示实时测速状态与延迟。

## 契约区

### 范围

- 扩展通用 `Select` / `SearchableSelect` 选项结构（`src/frontend/src/shared/ui/Select.tsx`、`SearchableSelect.tsx`）：
    - 为 `SelectOption` 增加可选右侧附属状态渲染字段（如结构化 `badge` / `suffix` 节点与辅助读屏文本 `statusText`），在下拉选项行与选中触发器中清晰展示名称与右侧状态徽标，长名称自动截断且不挤压状态徽标。
    - 保持 `SearchableSelect` 搜索过滤严格只匹配选项 `label`（代理名称），状态文案（如 `"可用"`、`"不可达"`、`"120ms"`、`"未测速"`）不参与搜索关键字命中。
- 在环境表单网络区块（`src/frontend/src/features/profiles/ProfileNetworkSection.tsx`）接入代理状态与延迟展示：
    - 「直连（不使用代理）」选项不展示任何测速状态后缀。
    - `observation_status === "ok"`：以成功色（`text-success`）展示 `{latency_ms}ms`（无延迟值时展示本地化「可用」）。
    - `observation_status === "failed"`：以危险色（`text-danger`）展示具体失败原因（复用 `proxyProbeErrorLabelKey`，如代理不可达、认证失败、出口目标被阻断等），并在 `title` 暴露原始错误码。
    - `observation_status === "pending"`：以弱化色（`text-on-surface-muted`）展示「测速中」；`unknown` 或无观测记录：以弱化色展示「未测速」（严禁误标为可用）。

### 非范围

- 不新增后端接口或修改代理探测调度逻辑。
- 不改变代理选择框提交的 `proxy_id` 数据结构。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：新建与编辑环境的代理下拉列表中，「直连」项不显示状态后缀；代理项按最新观测准确显示状态：`ok` 显示成功色 `{latency_ms}ms`（缺延迟时显示「可用」），`failed` 显示危险色具体失败原因（含错误码 `title`），`pending` 显示「测速中」，`unknown`/无观测显示「未测速」。
- [x] AC-0002：已选中某个代理时，代理选择触发器除代理名称外同步展示其当前状态/延迟信息，且长名称触发器与下拉项均保持单行截断不越界。
- [x] AC-0003：在代理选择框搜索输入关键字（如 `"可用"`、`"不可达"`、`"未测速"`、`"ms"`）时，搜索匹配严格只作用于代理名称 `label`，不会因状态后缀文本误命中无关代理。
- [x] AC-0004：相关前端组件单测、`design:lint`、`design:check`、`test:types` 与生产构建全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。下拉选项四态渲染、触发器回显、搜索过滤隔离与无障碍文本均可通过 Vitest 组件测试验证。

## 上下文区

- 关联 spec：docs/specs/profile_management.md
- 来源：p203（2026-12-05 用户提出：编辑环境代理选择框展示代理可用状态与延迟）

### 有意不测

- 真实代理网络探测往返：由代理测速子系统既有单测与集成测试覆盖。

### 测试策略

- 前端测试（先红后绿）：在 `SearchableSelect.test.tsx` 与 `ProfileForm` / `ProfileNetworkSection` 测试中覆盖 `ok`（有/无延迟）、`failed`（具体错误码映射与 `title`）、`pending`、`unknown` 及「直连」五种选项展示、选中触发器状态回显，以及按状态词搜索零误命中断言。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：Radix `SelectPrimitive.Value` 会提取 `SelectPrimitive.ItemText` 内容投射到触发器，若把后缀放进 `ItemText` 会改变触发器纯文本预期或读屏行为；实现时须将名称放在 `ItemText` 内（或受控渲染触发器附属徽标）并验证 `Select.test.tsx` / `SearchableSelect.test.tsx` 既有契约全绿。
- 回退：回滚 `t128` 合并提交即可恢复原纯名称下拉样式。

### 依赖与约束

- 依赖 `t127`（避免 `i18n.tsx` 并发修改冲突）；严格使用 `DESIGN.md` 语义颜色与间距 token。

### Finalization 时更新的 blueprint

- 无（纯表单选择组件信息增强，不涉及架构边界变更）。
