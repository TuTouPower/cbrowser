# Task spec

## 背景

`p210` 在真实 Chromium 中证实系统全部可搜索下拉框（`SearchableSelect`）与全局搜索输入框（`SearchField`）在微信中文输入法及系统中文输入法下存在三重缺陷：

1. **可搜索下拉框首字母即抢夺焦点并打断中文输入法合成**：`SearchableSelect` 将文本搜索框嵌入 `@radix-ui/react-select` 内部，当敲入首个拼音字母导致默认选中项（如「直连」「全部」）被卸载时，`Select` 内部焦点效应强行将 DOM 焦点从 `<input>` 移至外层 `<div role="listbox">`（鼠标划过选项亦会触发选项 `.focus()`），致使 `<input>` 在拼音合成中途 `blur`，操作系统强制中止输入法候选窗、仅留下裸英文字母。
2. **拼音预编辑串直接触发过滤与 URL/接口变更**：`SearchField` 与 `SearchableSelect` 未区分输入法合成态（`compositionstart` 至 `compositionend`），敲拼音组词期间直接用英文字母过滤中文条目或改写 `URLSearchParams` 请求服务端，导致下拉列表与管理表格在选词上屏前整屏闪空。
3. **缺少 `isComposing` 键盘事件隔离**：`SearchableSelect`、`MoveGroupMenu`、`TimezoneCombobox` 与浮层内搜索框在输入法合成态下未隔离 `Enter`、`ArrowUp`/`ArrowDown`、`Escape`、`Home`/`End`，导致选词操作误触发首项提交、焦点跳走或关闭弹层。

遵循「架构至上、简洁实现、优先复用、拒绝妥协」铁律，将 `SearchableSelect` 重构为恒保输入框焦点的纯正组合框模型，并在共享 `SearchField` 及关联组合框统一建立完整的 CJK 输入法合成生命周期契约。

## 契约区

### 范围

- **重构 `SearchableSelect` 为恒定输入框焦点的虚拟高亮组合框**（`src/frontend/src/shared/ui/SearchableSelect.tsx`）：
    - 移除 `@radix-ui/react-select` 嵌套输入实现，复用项目已有 `@radix-ui/react-popover` + `aria-activedescendant` 虚拟高亮列表构建，保持 `SearchableSelectProps` 外部签名与触发器样式/后缀展示零破坏变更，一次性覆盖全站全部 6 处调用点（新建/编辑环境的代理与分组选择、环境列表的分组与代理筛选、代理列表的国家与城市筛选）；
    - 弹层打开期间 DOM 焦点始终唯一保留在搜索 `<input>` 上：候选条目增删重绘、默认已选项被过滤隐藏、鼠标悬停移动或点击滚动区域均不得触发 `<input>` `blur`；上下方向键在保持输入框焦点的前提下循环或夹紧移动高亮候选，回车选中当前高亮项（默认首项），`Escape` 关闭弹层并将焦点归还触发器；支持重复点选当前已选值触发 `onOptionSelect` 且仅在值实际变化时触发 `onValueChange`，搜索仅匹配 `option.label` 而不匹配状态后缀文本，浮层高度继续受 `max-h-available-height` 约束并支持内部滚动。
- **在共享 `SearchField` 内建统一的 IME 合成态缓冲与按键隔离契约**（`src/frontend/src/shared/ui/Input.tsx`）：
    - 在 `SearchField` 内部维护合成态草稿缓冲：当收到 `onCompositionStart` 进入中文/CJK 组词态时，输入框受控展示实时预编辑文本，但暂停向外部受控调用方派发未上屏的预编辑 `onChange`；待 `onCompositionEnd` 汉字正式上屏（或非合成态普通输入/清空）时立即同步派发最新值，消除全部 11 处 `SearchField`（含 `env-search`、`proxy-search`、`EnvironmentSwitcher`、`window_picker`、`MoveGroupMenu` 及 6 处 `SearchableSelect`）在敲拼音期间的闪空与无效 URL/API 抖动；
    - 当外部受控 `value` 在非合成态变化（如点击「清除筛选」或重开弹层置空）时，自动同步内部显示值；
    - 在合成态（`isComposing` 为真或 `keyCode === 229`）期间拦截 `onKeyDown` 中的控制键（`Enter`、`ArrowUp`、`ArrowDown`、`Escape`、`Home`、`End`）向父级浮层或列表处理器传播，确保输入法选词与取消预编辑绝不误提交或误关浮层。
- **同步加固 `MoveGroupMenu` 与 `TimezoneCombobox` 的 IME 按键守卫**（`src/frontend/src/features/profiles/MoveGroupMenu.tsx`、`src/frontend/src/features/profiles/TimezoneCombobox.tsx`）：
    - 在 `MoveGroupMenu` 的搜索/列表键盘处理器与 `TimezoneCombobox` 的组合框键盘处理器中统一守卫 IME 合成态（`nativeEvent.isComposing` 或 `keyCode === 229`），防止合成期间误移动焦点、误选时区/分组或误关弹层。

### 非范围

- 不修改后端 API、状态存储模型或远程浏览器 `NativeSurfaceCanvas`（该组件已具备独立的远端 IME 合成帧协议）。
- 不新增任何第三方前端运行时依赖。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：打开任意可搜索下拉框（含新建/编辑环境的代理与分组选择、环境/代理列表的筛选下拉）后，搜索输入框自动获得并持续保持 DOM 焦点；当输入文本使当前已选项从列表中被过滤隐藏、候选列表动态变化或鼠标在候选项上移动时，搜索输入框零次失焦（`document.activeElement` 始终保持为该输入框），上下方向键移动高亮项并可通过 `Enter` 或点击完成选中（含重复选择当前项触发 `onOptionSelect`），`Escape` 关闭浮层并归还触发器焦点。
- [x] AC-0002：在全部可搜索下拉框及所有搜索输入框（含环境/代理列表工具栏关键字搜索、批量移动分组菜单、会话环境切换器、多窗选择器）中使用中文输入法组词时，`compositionstart` 至 `compositionend` 预编辑期间输入框正常显示实时拼音草稿，但不会提前用未上屏拼音过滤掉中文候选项，也不会提前改写列表页 URL 查询参数或触发未上屏拼音检索；`compositionend` 汉字上屏后立即按上屏中文准确过滤候选或更新查询。
- [x] AC-0003：在可搜索下拉框、批量移动分组菜单、浮层搜索框与时区组合框处于输入法合成态（`isComposing` 为真或 `keyCode === 229`）期间，按 `Enter`、`ArrowUp`/`ArrowDown`、`Escape`、`Home`/`End` 均不会触发候选项选中、不会抢走输入框焦点，也不会关闭当前打开的下拉框或浮层。
- [x] AC-0004：设计系统门禁（`design:lint` / `design:check` 零告警）、前端严格类型检查、全量单元与组件测试、生产构建新鲜度校验及真实 Chromium 浏览器中文输入法合成端到端验证全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。输入框恒定焦点、`aria-activedescendant` 键盘高亮与选值语义、中文输入法 `compositionstart -> input(isComposing) -> compositionend` 全周期缓冲与按键隔离均可通过 Vitest 组件测试与 Playwright 真实无头 Chromium E2E 自动验证。

## 上下文区

- 关联 spec：docs/specs/ui_design_system.md
- 来源：p210（2026-12-06 真实 Chromium 复核确认 `SearchableSelect` 内部抢焦打断中文输入法及全局 `SearchField` 缺少 IME 合成态缓冲与按键隔离）

### 有意不测

- 不同操作系统第三方输入法皮肤渲染差异：浏览器遵循标准 W3C UI Events Composition 事件模型（`compositionstart` / `compositionupdate` / `compositionend` 与 `InputEvent.isComposing` / `KeyboardEvent.isComposing`），自动化测试通过标准合成事件序列在 Vitest 与真实 Chromium 双层验证。

### 测试策略

- **组件单测（TDD 先红后绿）**：
    - 对 `SearchableSelect.test.tsx` 中锁死旧版将 DOM 焦点移出搜索框的失效旧用例按 `AGENTS.md` 铁律整体删除并写明重构归因，保留其余有效契约用例（全量过滤、后缀隔离、同值重选 `onOptionSelect`、`Home`/`End` 光标保留、`max-h-available-height`、`Escape` 焦点归还）；
    - 新增 IME 与组合框专项单测：验证已选项被过滤消失及鼠标悬停选项时 `document.activeElement` 始终为搜索 `<input>`（零 `blur`）、`ArrowDown`/`ArrowUp` 切换高亮项并由 `Enter` 提交、中文合成 `compositionstart -> r -> ri -> riben -> compositionend("日本")` 期间不闪空且上屏后精准命中中文代理、合成期间 `Enter`/`ArrowDown`/`Escape` 不误提交不关窗，以及 `SearchField`（受控外部清空同步、URL 搜索框合成期不提前触发 `onChange`）、`MoveGroupMenu` 与 `TimezoneCombobox` 的 `isComposing` 键盘隔离。
- **真实浏览器黑盒测试（Playwright Chromium E2E）**：
    - 在 `tests/e2e/test_t131_real_browser_ui_e2e.py`（或独立 `test_t132_real_browser_ime_e2e.py`）启动真实 `create_asgi_app` + 生产构建产物 `src/frontend/dist`，在真实 Chromium 中测试列表工具栏搜索框与编辑环境弹窗代理下拉框的中文输入法合成完整链路，断言零次 `blur`、合成期 URL 不抖动、上屏「日本」后精准筛出中文代理并选中保存。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：既有组件测试通过 `getByRole("combobox")`、`getByRole("option", { name })`、`pointerDown + pointerUp` 或 `click` 操作 `SearchableSelect`，若 ARIA 角色或点击提交事件不对称会导致测试或交互回归。
- 回退：触发器按钮保持 `role="combobox"`，候选项保持 `role="option"` 并通过 `aria-labelledby` 仅关联 `option.label`（不混入右侧状态后缀），同时兼容鼠标 `pointerUp` 与键盘/辅助技术 `click` 去重提交；跑通全量 100+ 前端测试文件确认零回归。

### 依赖与约束

- 严格遵守 `DESIGN.md` 设计系统门禁（零硬编码颜色字面量、零默认调色板类、零数值型尺寸间距类，隐藏无障碍节点直接父元素须带 `relative`）。
- 严格遵守 `AGENTS.md` 测试铁律（失效旧测试整体删除并写明理由，禁止就地篡改旧测试预期）。

### Finalization 时更新的 blueprint

- `docs/specs/ui_design_system.md`：在第 2.3 节补充 `SearchableSelect` 恒保搜索框焦点的组合框模型与 `SearchField` 统一中文输入法合成态（IME Composition）缓冲及按键隔离契约，并在 front matter `tasks` 登记 `t132`。
