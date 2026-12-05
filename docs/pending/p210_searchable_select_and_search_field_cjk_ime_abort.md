---
pid: "p210"
slug: "searchable_select_and_search_field_cjk_ime_abort"
status: "closed"
resolution: "transferred"
reason: "已核实根因与范围并转交该 task"
fix_ref: "t132"
---
# p210 可搜索下拉框与全局搜索框在中文输入法（微信/系统 IME）下抢焦打断组词、闪空列表并误吞按键

- 现象：在新建/编辑环境弹窗打开「代理」可搜索下拉框（`SearchableSelect`），使用微信中文输入法（或 macOS 系统中文输入法）输入拼音搜索中文代理名时，敲下第一个字母候选词框即闪退消失，输入框只留下裸英文字母且立即失去焦点，无法输入汉字；在列表页工具栏搜索框敲拼音组词期间也会提前用英文字母改写 URL 查询并发起无效请求导致表格闪空。
- 影响：产品缺陷，已全仓扫描全部搜索与组合框位点，确认影响面并集如下（共 3 类 12 处位点）：
    1. **共享 `SearchableSelect`（`src/frontend/src/shared/ui/SearchableSelect.tsx`）全部 6 处调用点**（均出现首字母失焦打断 IME 组词 + 预编辑闪空 + 按键冲突）：新建/编辑环境「代理选择」（`ProfileNetworkSection.tsx:131`）与「分组选择」（`ProfileForm.tsx:350`）、环境列表工具栏「分组筛选」与「代理筛选」（`EnvironmentListToolbar.tsx:102, 123`）、代理列表工具栏「国家筛选」与「城市筛选」（`ProxyListToolbar.tsx:138, 148`）。
    2. **共享 `SearchField`（`src/frontend/src/shared/ui/Input.tsx:29-59`）其余 5 处调用点**（未缓冲 IME 合成态即向外触发 `onChange`，且部分外层键盘处理器未守卫 `isComposing`）：环境列表关键字搜索 `env-search`（`EnvironmentListToolbar.tsx:84`，拼音预编辑串直接写 `URLSearchParams` 并触发服务端重查）、代理列表关键字搜索 `proxy-search`（`ProxyListToolbar.tsx:107`，同上）、批量移动分组菜单（`MoveGroupMenu.tsx:48-84, 103`，`Enter` 与 `ArrowDown`/`ArrowUp` 未守卫 `isComposing`，选词时直接抢走焦点到分组按钮或误提交移动）、会话环境切换器（`EnvironmentSwitcher.tsx:210`）与工作台多窗选择器（`window_picker.tsx:79`，拼音预编辑期间实时过滤中文名称导致闪空，按 `Escape` 取消预编辑会误关 `Popover`）。
    3. **时区组合框 `TimezoneCombobox`（`src/frontend/src/features/profiles/TimezoneCombobox.tsx:114-147`）**：虽为 IANA 英文时区选择器且使用 `Popover` 未丢焦点，但 `handleKeyDown` 未守卫 `event.nativeEvent.isComposing`（及 `keyCode === 229`），中文输入法未切换时按 `Enter`、`ArrowDown`/`ArrowUp`、`Escape` 会误选首项或误关弹层。（注：`NativeSurfaceCanvas.tsx:614-631` 远端画面输入已具备完整 `onCompositionStart/Update/End` 与 `isComposing` 守卫，无此缺陷。）
- 根因：产品代码架构选型错误与 IME 合成生命周期缺失（非浏览器或输入法环境问题）：
    1. **`@radix-ui/react-select` 焦点劫持机制**：`SearchableSelect.tsx:100-168` 将文本 `<SearchField>` 嵌套进非输入型的 `@radix-ui/react-select`（`SelectPrimitive.Content`）。当用户敲入首个拼音字母（如 `'r'`）触发 `setSearch("r")` 时，当前已选项（如 `"直连"`）因不匹配 `'r'` 从 DOM 卸载，使 Radix `Select` 内部 `selectedItem` 状态由元素变为 `null`，立即触发其内部 `useEffect([isPositioned, focusSelectedItem]) -> focusFirst([null, content]) -> content.focus()`，强行将 DOM 焦点从 `<input>` 抢到 `<div role="listbox">`（同时触发 `<input>` `onBlur` 将 `focusSearchRef.current` 置 `false`；鼠标划过任意 `SelectItem` 也会触发 `item.focus()`）。浏览器一旦在 IME 合成中途对 `<input>` 触发 `blur`，操作系统即刻强制中止微信/系统中文输入法合成会话，候选窗闪退、仅残留裸字母。
    2. **缺少 IME 合成态（`compositionstart` / `compositionend`）受控草稿缓冲**：`SearchField` 与 `SearchableSelect` 在 `isComposing === true` 期间将拼音预编辑串（如 `"riben"`）直接作为已提交查询词向外派发，导致候选列表或 URL/服务端查询按英文字母过滤中文条目而整屏闪空。
    3. **缺少 `isComposing`（及 `keyCode === 229`）键盘事件隔离**：`SearchableSelect`、`MoveGroupMenu`、`TimezoneCombobox` 及 `Popover` 内搜索框的 `onKeyDown` 未在输入法合成态下放行并停止向浮层冒泡 `Enter`、`ArrowUp`/`ArrowDown`、`Escape`、`Home`/`End`。
- 测试缺口：现有 `SearchableSelect.test.tsx`、`ProfileForm.test.tsx`、`MoveGroupMenu` 与列表工具栏单测全部使用 `fireEvent.change(input, { target: { value: "Tokyo" } })` 直接注入英文最终字符串，既未触发 `compositionstart -> input(isComposing: true) -> compositionend` 合成序列，也未在已选项被过滤卸载后断言 `document.activeElement === searchInput`（旧测试第 114 行甚至反向锁死了 Radix `Select` 把 DOM 焦点移出搜索框的行为）。应在两层补齐回归验证：
    1. **组件单测层（Vitest）**：将 `SearchableSelect` 重构为基于 `@radix-ui/react-popover` + `aria-activedescendant` 的纯正 Combobox（DOM 焦点恒留 `<input>`），并在 `SearchField` 统一内建 IME 合成缓冲与按键隔离；覆盖中文拼音合成全过程零 `blur`、合成期间不提前过滤/不改写 `URLSearchParams`、`compositionend` 后精准过滤中文项、`isComposing` 下 `Enter`/`ArrowDown`/`Escape` 不误提交不关窗，以及覆盖 `MoveGroupMenu`、`EnvironmentListToolbar`、`ProxyListToolbar`、`EnvironmentSwitcher`、`TimezoneCombobox`。
    2. **真实浏览器黑盒层（Playwright Chromium E2E）**：在真实 Chromium 页面打开编辑环境代理下拉与工具栏搜索框，派发 `compositionstart -> pre-edit input -> compositionend('日本')` 与鼠标悬停，断言全程 `0` 次 `INPUT_BLURRED`、`document.activeElement` 始终为搜索 `<input>` 且中文候选准确命中。
- 线索：`.scratch/repro_ime_searchable_select/repro_ime.py`（真实 Chromium 复现输出：`1. Toolbar SearchField during IME composition: {'urlSearchDuringComposing': '?q=riben', 'activeTag': 'INPUT'}`；`2. Proxy SearchableSelect after 1st IME pre-edit key 'r': {'events': ['INPUT_BLURRED'], 'activeTag': 'DIV', 'activeRole': 'listbox', 'inputVal': 'r'}`）
- 处理：t132；resolution=transferred；reason=已核实根因与范围并转交该 task
