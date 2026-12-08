# Task review t132（reviewer_focus: 通用）

- task：`t132_searchable_select_combobox_and_cjk_ime_support`
- spec：`docs/tasks/t132_searchable_select_combobox_and_cjk_ime_support/task.md`
- diff_anchor：`8d381e8586e3beb4b0eadd97c46227cac04bd9d7`
- target：`git diff 8d381e8586e3beb4b0eadd97c46227cac04bd9d7`
- round：1
- reviewed_at：2026-12-06T04:32:09+08:00

reviewed_scope: 74681b88f7d23d45

## Findings

### t0132_gen_f0001 - SearchField 在 onChange / onCompositionEnd 提前改写 syncedPropRef，与 React Router startTransition 冲突导致列表搜索框连续输入丢字、光标错位及上屏瞬间闪空

- 严重度：critical
- 锚点：AC-0002
- 位置：`src/frontend/src/shared/ui/Input.tsx:99-105`、`src/frontend/src/shared/ui/Input.tsx:135-143`、`src/frontend/src/shared/ui/Input.tsx:153-157`
- 问题：`SearchField` 在 `onCompositionEnd`（137 行）与 `onChange`（155 行）尚未等到外部受控 `value` prop 真正更新前，便提前将 `syncedPropRef.current` 改写为刚派发的 `committed` / `next`，同时在离散事件的 `SyncLane` 中调用 `setDraftValue(next)`。而在环境列表工具栏（`EnvironmentListToolbar.tsx:84` `env-search`）与代理列表工具栏（`ProxyListToolbar.tsx:107` `proxy-search`）中，外部 `onChange` 经 `useSearchParams()` 调用 `<RouterProvider>`，React Router 默认在 `React.startTransition`（`TransitionLane`）内调度状态更新。React 先刷新的 `SyncLane` 重绘时，父级传入的 `value` 仍是更新前的旧值（如 `""`），而 `syncedPropRef.current` 已被提前设为新值，导致 99 行 `value !== syncedPropRef.current` 误将旧 `value` 判定为外部重置，当场把 `draftValue` 与 `lastEmittedRef.current` 擦回旧值。独立在真实 Chromium 对生产构建产物实测复现：1）在 `[data-testid="env-search"]` 连续输入 `"tokyo"` 时前 4 个字符逐次被擦回空串，最终输入框与 URL 仅剩 `"o"`（`?q=o`）；2）在 `"ac"` 中间（`a|c`）插入 `"xy"` 时因值被回滚导致光标跳到末尾，结果错乱为 `"acy"`（`?q=acy`）；3）中文输入法 `compositionend("东京")` 提交瞬间 `draftValue` 在 `SyncLane` 先闪回旧值，若紧接继续输入后续字符会丢失刚上屏的汉字；此外渲染期内直接读写 `useRef`（99-101 行）在 React 19 `StrictMode` / 并发中断重渲染下也不满足幂等性，且 138-142 行 `{ ...event }` 展开 `SyntheticEvent` 会丢失原型方法（`preventDefault` / `stopPropagation`）。现有单测 `ControlledToolbarHarness` 仅用同步 `useState` 模拟受控态，未能覆盖 URL `TransitionLane` 受控路径。
- 建议：改用 React state（如 `const [prevValue, setPrevValue] = useState(value)`）追踪上一次父级实际传入的 `value` prop，严禁在 `onChange` / `onCompositionEnd` 中提前修改该基准值；仅当 `!composing && value !== prevValue` 时更新 `prevValue`，且仅当新 `value` 与 `lastEmittedRef.current` 不一致（真正的外部重置/赋值，而非自身已派发值的延迟回显）时才覆盖 `draftValue` 与 `lastEmittedRef.current`；`onCompositionEnd` 派发 `ChangeEvent` 时保留事件原型方法或直接读取底层 `<input>` 触发受控回调；补充挂载 `<RouterProvider>` + `useSearchParams` 的组件单测及真实 Chromium 连续打字、中间插字与上屏后续写断言。

### t0132_gen_f0002 - SearchableSelect 展开后再次点击触发器按钮无法收起浮层，且外部点击关窗时无条件把焦点抢回触发器

- 严重度：important
- 锚点：行为缺陷：可搜索下拉框打开后二次点击触发器按钮会在 pointerdown 关窗后被同次点击的尾随 click 立即重开，点击弹窗内其他输入框关窗时焦点被强行拉回触发器
- 位置：`src/frontend/src/shared/ui/SearchableSelect.tsx:96-103`、`src/frontend/src/shared/ui/SearchableSelect.tsx:135-150`、`src/frontend/src/shared/ui/SearchableSelect.tsx:196-209`、`src/frontend/src/shared/ui/SearchableSelect.tsx:291-302`
- 问题：存在三处指针与焦点状态机缺陷：1）当下拉框已处于打开态（`open === true`）且用户再次点击触发器按钮意图收起时，`onPointerDown`（138-139 行）先置 `pointerToggledRef.current = true`，紧接着调用 `handleOpenChange(false)`，但 `handleOpenChange`（100 行）在 `!next` 分支立刻将 `pointerToggledRef.current = false` 清零并关闭浮层；随后同一次鼠标点击释放产生的 `click` 事件到达 `onClick`（145-150 行），此时 `pointerToggledRef.current` 已为 `false` 且 `open` 已为 `false`，遂执行 `handleOpenChange(true)` 将下拉框当场重新打开（真实 Chromium 实测连点两次分组筛选触发器后 `[role="listbox"]` 仍保持打开）；2）`PopoverPrimitive.Content` 的 `onCloseAutoFocus`（196-199 行）无条件执行 `triggerRef.current?.focus()`，未区分键盘/选值关窗与外部指针交互关窗，导致用户在表单弹窗中直接点击另一个 `<Input>` 收起下拉框时，DOM 焦点被强行从新点击的输入框抢回触发器按钮；3）候选项鼠标 `onPointerUp`（293-294 行）置 `pickedByMouseUpRef.current = true` 后同步调用 `commitOption` 卸载浮层，浏览器合成的 `click` 不会再命中已卸载节点，`pickedByMouseUpRef.current` 残留为 `true`，下次重开后若通过辅助技术或脚本直接触发选项 `.click()`（无前置 `pointerDown`）会被误吞一次。
- 建议：在 `onPointerDown` 调用 `handleOpenChange(!open)` 之后再置 `pointerToggledRef.current = true`（或不在 `handleOpenChange` 内清零该标记，改由尾随 `onClick` 消费清零）；在 `handleOpenChange` 中重置 `pickedByMouseUpRef.current = false`；在 `onInteractOutside` 中记录非触发器的外部交互标记 `interactedOutsideRef`，使 `onCloseAutoFocus` 仅在非外部点击关窗时将焦点归还 `triggerRef.current`。

### t0132_gen_f0003 - Dialog 缺少捕获阶段 IME 合成态 Escape 守卫，在弹窗内 TimezoneCombobox 列表收起态取消输入法预编辑会误关整个环境弹窗

- 严重度：important
- 锚点：AC-0003
- 位置：`src/frontend/src/shared/ui/Dialog.tsx:39-45`、`src/frontend/src/features/profiles/TimezoneCombobox.tsx:170-245`
- 问题：`Popover.tsx`、`SearchableSelect.tsx` 与 `TimezoneCombobox.tsx` 均仅在各自 `PopoverPrimitive.Content` 上挂载了 `onEscapeKeyDown={preventDismissWhileImeComposing}`，但 Radix `DismissableLayer` 仅在当前最高层浮层已挂载时才接管 `document` 捕获阶段的 `Escape` 监听。在新建/编辑环境弹窗（`ProfileCreateDialog` / `ProfileEditDialog`，底层为 `Dialog.tsx`）内操作 `TimezoneCombobox` 时，一旦时区候选弹层处于未展开态而焦点仍在时区 `<input>` 内（例如先按一次非合成态 `Escape` 收起时区列表后继续在输入框组词，或点击时区框后列表未展开即进入 `compositionstart` / `keyCode === 229`），此时最高层 `DismissableLayer` 是 `DialogPrimitive.Content`（`Dialog.tsx:39`）。由于 `DialogPrimitive.Content` 未配置 `onEscapeKeyDown={preventDismissWhileImeComposing}`，捕获阶段早于 `<input>` 冒泡 `handleKeyDown` 触发 `onDismiss`，按 `Escape` 取消输入法预编辑会直接关闭整个环境新建/编辑弹窗并丢失未保存表单内容（真实 Chromium 实测复现 `dialogVisible` 变为 `False`）。
- 建议：在 `src/frontend/src/shared/ui/Dialog.tsx` 的 `DialogPrimitive.Content` 上统一挂载 `onEscapeKeyDown={preventDismissWhileImeComposing}`（同步更新 `docs/specs/ui_design_system.md` 第 2.3 节对应描述），并补充弹窗内 `TimezoneCombobox` 列表收起态下合成态按 `Escape` 不关闭外层 `Dialog` 的回归测试。

### t0132_gen_f0004 - SearchableSelect 在父组件重绘传入新 options 数组引用时重置 activeIndex，导致键盘或悬停高亮项跳变并误选错误候选

- 严重度：important
- 锚点：行为缺陷：全站 6 处 SearchableSelect 调用点均每次渲染内联构造 options 数组，父级因 SSE 状态快照或表单状态重绘时会重置虚拟高亮索引，按 Enter 误提交首项或旧已选项
- 位置：`src/frontend/src/shared/ui/SearchableSelect.tsx:77-86`
- 问题：`SearchableSelect.tsx:78-86` 的 `useEffect` 将 `filtered` 与 `value` 列入依赖数组 `[open, query, filtered, value]`。而全站全部 6 处调用点（`EnvironmentListToolbar.tsx:55,66`、`ProxyListToolbar.tsx:77,82`、`ProfileForm.tsx`、`ProfileNetworkSection.tsx:111`）均在每次渲染时内联创建新的 `options` 数组字面量，进而使 `filtered = useMemo(..., [options, query])` 每次父组件重绘（例如 SSE 运行时/测速快照推送触发列表或弹窗重绘）都生成新引用并重跑该 `useEffect`，把用户通过 `ArrowDown` 或鼠标移动选中的 `activeIndex` 强行重置回 `0`（有搜索词时）或旧 `value` 所在项（无搜索词时），此时按 `Enter` 会提交错误的候选项。
- 建议：仅在弹层刚打开（`open` 由 `false` 变为 `true`）时将 `activeIndex` 初始化为当前已选项索引（无已选项则为 `0`），以及在 `query` 字符串实际变化时将 `activeIndex` 重置为 `0`；候选数组长度缩短时的越界保护继续交由 115-116 行已有的 `clampedActiveIndex` 处理，避免因 `options` / `filtered` 引用重算而冲掉当前高亮位置。

### t0132_gen_f0005 - 虚拟高亮与合成态按键单测存在少量名实不一致及按键分支未断言

- 严重度：minor
- 锚点：AC-0001 / AC-0003
- 位置：`src/frontend/src/shared/ui/SearchableSelect.test.tsx:118-135`、`src/frontend/src/shared/ui/t132_cjk_ime_and_searchable_select.test.tsx:350-356`
- 问题：1）`SearchableSelect.test.tsx:118` 用例标题声明验证 `"ArrowDown and ArrowUp move virtual highlight across filtered items..."`，但用例体内仅派发了 `ArrowDown` 与 `Enter`，未派发从第 2 项移回第 1 项的 `ArrowUp`（`t132_cjk_ime_and_searchable_select.test.tsx:192` 也仅在索引已为 `0` 时按 `ArrowUp` 测了上界夹紧）；2）`t132_cjk_ime_and_searchable_select.test.tsx:350-356` 对 `TimezoneCombobox` 的合成态按键隔离仅派发了 `ArrowDown`、`Enter`、`Escape`，未覆盖 `AC-0003` 列出的 `ArrowUp`、`Home`、`End`（非合成态下 `TimezoneCombobox` 的 `Home`/`End` 会跳转 `activeIndex`）。
- 建议：在 `SearchableSelect.test.tsx` 中补齐 `ArrowDown` 到第 2 项后再 `ArrowUp` 回到第 1 项的 `aria-activedescendant` 断言，并在 `TimezoneCombobox` 合成态测试中补齐 `ArrowUp`、`Home`、`End` 不改变 `aria-activedescendant` 的断言。

## 结论

- 本轮新发现：5 条（1 critical，3 important，1 minor）
- 未进表的提示：`src/frontend/src/features/profiles/TimezoneCombobox.tsx:233-237` 既有 `onPointerDownOutside` 读取了 Radix 自定义事件的 `event.target`（指向 `PopoverContent`）而非 `event.detail.originalEvent.target`，在 `deferPointerDownOutside` 下会导致鼠标点击 `TimezoneCombobox` 输入框释放时把刚在 `onFocus` 打开的下拉列表立即关闭（需再打字或按方向键才重开），属历史遗留行为观察。
- 总体判断：将 `SearchableSelect` 迁移至 `Popover` + `aria-activedescendant` 虚拟高亮及统一 `SearchField` 合成缓冲的架构方向正确，但因 `SearchField` 提前写入 `syncedPropRef` 破坏了 React Router `startTransition` 受控搜索框输入、`SearchableSelect` 二次点击触发器与父级重绘高亮状态机存在回归、以及 `Dialog` 缺失捕获阶段合成态 `Escape` 守卫，本轮判 FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立运行 Vitest（`SearchableSelect.test.tsx` 与 `t132_cjk_ime_and_searchable_select.test.tsx`）及真实 Chromium E2E（`tests/e2e/test_t132_real_browser_ime_e2e.py`），验证打开下拉框自动聚焦搜索 `<input>`、已选项被过滤隐藏与指针划过选项时零次 `blur`、方向键移动虚拟高亮与回车/点击选值（含同值重选触发 `onOptionSelect`）及 `Escape` 关窗归还触发器焦点成立（二次点击触发器与父级重绘重置高亮的衍生缺陷已分别记入 `t0132_gen_f0002` / `t0132_gen_f0004`）。
- AC-0002：TICK-VOID，re_verified。独立在真实 Chromium 对生产构建产物实测列表工具栏搜索框（`env-search`），证实 `Input.tsx` 提前改写 `syncedPropRef` 与 React Router `startTransition` 冲突，导致连续打字 `"tokyo"` 丢字变为 `"o"`（`?q=o`）、中间插入字符错位，以及 `compositionend` 上屏瞬间在 `SyncLane` 闪回旧值（`t0132_gen_f0001`），单测仅用同步 `useState` 未能覆盖该受控路径。
- AC-0003：TICK-VOID，re_verified。独立在真实 Chromium 实测环境弹窗（`Dialog`）内的 `TimezoneCombobox`，证实其下拉列表未展开时外层 `DialogPrimitive.Content` 缺少捕获阶段 `onEscapeKeyDown` 合成态拦截，合成态按 `Escape` 会直接关闭整个环境新建/编辑弹窗浮层（`t0132_gen_f0003`）。
- AC-0004：TICK-VALID，re_verified。独立运行 `design:lint`（0 error / 0 warning）、`design:check`、`test:types`、全量 Vitest（102 文件 809 用例通过）、`scripts/verify_frontend_dist.py` 及 `tests/e2e/test_t132_real_browser_ime_e2e.py` 当前均通过（修复上述阻塞 finding 后须撤回打勾、重新构建 `dist` 并重跑全量门禁复验）。

coverage = 4 / 4

verdict: FAIL

## Round 2 (2026-12-06T04:46:59+08:00)

reviewed_scope: 668398e528f1a2df

### Findings

无

### 结论

- 前轮 finding 复核：
    - `t0132_gen_f0001`（critical）：**已消除**。`src/frontend/src/shared/ui/Input.tsx:108-203` 移除了渲染期 `useRef` 读写与提前改写 `syncedPropRef` 的缺陷，改为通过 `useLayoutEffect` + 有界 `pendingEmitsRef` 队列精确区分 React Router `startTransition`（`TransitionLane`）延迟回显与真正的外部重置，并在 `onCompositionEnd` 直接转发真实 `SyntheticEvent` 实例以保留 `preventDefault` / `stopPropagation` 原型方法；由 `src/frontend/src/shared/ui/t132_cjk_ime_and_searchable_select.test.tsx:373-457`、`tests/e2e/test_t132_real_browser_ime_e2e.py:160-195` 及独立真实 Chromium 实测（`tokyo` 连续输入零丢字、`a|c` 中间插字 `xy -> axyc`、`compositionend("东京")` 零空串闪烁与续写 `"主力"`）验证通过。
    - `t0132_gen_f0002`（important）：**已消除**。`src/frontend/src/shared/ui/SearchableSelect.tsx:87-171,204-223` 将 `pointerToggledRef.current = true` 移至 `handleOpenChange(!open)` 之后并在 `onClick` / `onKeyDown` 消费清零，在开关切换与选值提交时重置 `pickedByMouseUpRef.current = false`，并通过 `interactedOutsideRef` 与 `openRef` 确保外部点击其他输入框关窗时不抢夺新焦点；由 `t132_cjk_ime_and_searchable_select.test.tsx:459-537`、`tests/e2e/test_t132_real_browser_ime_e2e.py:201-211` 及独立 Chromium 实测（触发器连点两次开合状态 `True -> False`）验证通过。
    - `t0132_gen_f0003`（important）：**已消除**。`src/frontend/src/shared/ui/Dialog.tsx:43` 在 `DialogPrimitive.Content` 上挂载了 `onEscapeKeyDown={preventDismissWhileImeComposing}`，`src/frontend/src/shared/ui/Input.tsx:59-85` 为普通 `Input` 同步维护 `data-ime-composing`，`src/frontend/src/features/profiles/TimezoneCombobox.tsx:233-239` 修正了 `event.detail.originalEvent.target` 读取，`docs/specs/ui_design_system.md:29` 同步更新；由 `t132_cjk_ime_and_searchable_select.test.tsx:539-594`、`tests/e2e/test_t132_real_browser_ime_e2e.py:212-221` 及独立 Chromium 实测（新建与编辑环境弹窗内 `TimezoneCombobox` 列表收起态下合成态按 `Escape` 弹窗保持打开）验证通过。
    - `t0132_gen_f0004`（important）：**已消除**。`src/frontend/src/shared/ui/SearchableSelect.tsx:87-103,234-237` 移除了依赖 `filtered` / `value` 引用的 `useEffect`，改为仅在弹层打开时定位当前已选项索引、在搜索词输入变化时重置为 `0`，父组件重绘传入新 `options` 引用不再冲掉当前虚拟高亮索引；由 `t132_cjk_ime_and_searchable_select.test.tsx:496-509` 验证通过。
    - `t0132_gen_f0005`（minor）：**已消除**。`src/frontend/src/shared/ui/SearchableSelect.test.tsx:128-140` 已补齐 `ArrowDown` 后再 `ArrowUp` 回退虚拟高亮的断言，`src/frontend/src/shared/ui/t132_cjk_ime_and_searchable_select.test.tsx:352-366` 已补齐 `TimezoneCombobox` 合成态 `ArrowUp`、`Home`、`End` 不改变 `aria-activedescendant` 的断言。
- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：前轮全部 5 条 finding（含 1 条 critical 与 3 条 important 阻塞项）均已从根因彻底修复，代码、契约文档、组件单测与真实 Chromium E2E 全链路复验一致且未引入新问题，本轮判 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立运行 `SearchableSelect.test.tsx`、`t132_cjk_ime_and_searchable_select.test.tsx` 及真实 Chromium E2E（`tests/e2e/test_t132_real_browser_ime_e2e.py`），确认打开任意可搜索下拉框后搜索 `<input>` 恒保 DOM 焦点（零次 `blur`）、上下方向键双向移动虚拟高亮且父组件重绘不丢失高亮、回车/点击选值（含同值重选触发 `onOptionSelect`）、二次点击触发器正常收起、外部点击不抢焦及 `Escape` 关窗归还触发器焦点全部成立。
- AC-0002：TICK-VALID，re_verified。独立运行 `RouterUrlSearchHarness` 单测、`tests/e2e/test_t132_real_browser_ime_e2e.py` 及真实 Chromium 探针，确认全部 `SearchField` 与 `SearchableSelect` 在中文输入法预编辑期间显示实时拼音但不提前过滤中文候选或改写 URL，`compositionend` 汉字上屏瞬间零空串闪烁并立即准确过滤/更新查询，连续打字与中间插字及外部清空重置均同步无误。
- AC-0003：TICK-VALID，re_verified。独立运行 Vitest 套件与真实 Chromium 实测，确认 `SearchableSelect`、`MoveGroupMenu`、浮层 `SearchField`、`TimezoneCombobox` 及外层 `Dialog` / `Popover` 在输入法合成态（`isComposing` 或 `keyCode === 229`）下按 `Enter`、`ArrowUp`/`ArrowDown`、`Escape`、`Home`/`End` 均不会误选候选、不会抢走输入框焦点，也不会关闭下拉框或外层模态弹窗浮层。
- AC-0004：TICK-VALID，re_verified。独立运行 `design:lint`（0 error / 0 warning）、`design:check`、`test:types`、全量前端单测（102 文件 812 用例全部通过）、`scripts/verify_frontend_dist.py` 构建新鲜度校验及 `tests/e2e/test_t132_real_browser_ime_e2e.py` 真实 Chromium E2E 全部通过。

coverage = 4 / 4

verdict: PASS
