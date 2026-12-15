# Task review t0402（reviewer_focus: 代码）

- task：`t0402_gemini_web_cli`
- spec：`docs/tasks/t0402_gemini_web_cli/task.md`
- diff_anchor：`f23938780a30d26df20fdd54bf122431cd8a29d1`
- target：`git diff f23938780a30d26df20fdd54bf122431cd8a29d1`
- round：1
- reviewed_at：2026-12-15T16:12:55+08:00

reviewed_scope: 7eb73f06091bb7da

## Findings

### t0402_code_f0001 - `new-chat` 与 `--new-chat` 在当前已位于 `/app` 时跳过导航，无法退出临时对话或清空旧对话

- 严重度：important
- 锚点：AC-0002 / 规格范围（`new-chat` 打开干净新对话页面 `/app`，`send --new-chat` 新建对话）及可观测行为缺陷
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:751-754`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1180-1181`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1558-1580`
- 问题：`_ensure_gemini_ready` 在传入 `target_url` 时判断 `if current != target_url: await ctx.open_page(target_url)`。然而 Gemini 网页的临时对话（`new-chat --temp` 及临时对话中的多轮交互）以及未提交的附件/工具状态均停留在 `https://gemini.google.com/app`（即 `GEMINI_HOME`）。当页面已处于 `GEMINI_HOME` 时，`_new_chat` 或 `_prepare_conversation` 的 `new_chat` 分支会跳过 `open_page(GEMINI_HOME)`：1）先执行 `new-chat --temp` 再执行不带 `--temp` 的 `new-chat` 时不会重置临时模式，后续 `send` 仍留在临时对话中；2）在临时对话产生轮次后调用 `new-chat` 会原封不动保留旧轮次并返回 `state="completed"`（`gemini.py` 末次修改后的实机产物 `.scratch/e2e_t0402/45a_temp_chat.json` → `45b_normal_chat.json` → `45c_final_send.json` → `45f_clean_idle.json` 直接复现了该现象）；3）连续两次调用 `new-chat --temp` 会再次点击 `gemini_chat_temp` 切换钮，反而把临时模式关闭。
- 建议：为 `_ensure_gemini_ready` 增加 `force_reload: bool = False` 参数并在 `_new_chat` 与 `_prepare_conversation(new_chat=True)` 传入 `force_reload=True`（或显式点击新对话按钮并校验 `user_turns == 0` 与临时状态复位），确保每次 `new-chat`/`--new-chat` 都打开干净非临时 `/app` 页面。

### t0402_code_f0002 - `_wait_for_submission_ack` 在已有对话续发时立即命中旧轮次 `completed` 状态，导致 `--no-wait` 失效

- 严重度：important
- 锚点：AC-0003（`send` 支持 `--no-wait` 即时返回 `generating` 状态）及可观测行为缺陷
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:1088-1103`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1699-1714`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1849-1859`
- 问题：`_wait_for_submission_ack` 的收敛条件包含 `or last_status.get("state") in ("generating", "completed", "error")`，而未像 `_wait_turn_completed`（`gemini.py:1137`）那样对 `completed` 要求 `(turns_advanced or pre_count == 0)`。在已有完成轮次的对话（`--chat <id>`，`pre_count >= 1`）中调用 `send --no-wait` 或 `send-image --no-wait` 时，新 `<user-query>` 尚未挂载前 `last_status.get("state")` 仍为上一轮的 `"completed"`，导致首轮轮询即提前返回并把上一轮的 `state="completed"`、`turn_count=pre_count` 当作本次提交回执返回给调用方。此外 `_send_image` 的 `no_wait` 分支（`gemini.py:1850-1859`）未像 `_send`（`gemini.py:1701-1706`）那样对 `state == "error"` 抛出 `SiteError`。
- 建议：在 `_wait_for_submission_ack` 中将 `completed` 判据限制为 `int(last_status.get("user_turns") or 0) > pre_count`（或 `pre_count == 0`），并在 `pre_count > 0` 时仅当 `user_turns > pre_count` 或出现新 `generating`/`error`（如 `has_stop_button`/`has_busy_markdown`）才确认提交；同步补齐 `_send_image` `no_wait` 的 `state == "error"` 异常上抛。

### t0402_code_f0003 - `--chat` 切入已有对话在 `_prepare_conversation` / `_chat_status` / `_reply` / `_download_image` 缺少轮次水合等待

- 严重度：important
- 锚点：AC-0002 / AC-0003（`chat-status`、`reply`、`send`、`send-image`、`create-image`、`download-image` 通过 `--chat` 指定对话时的行为准确）
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:767-776`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1184-1190`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1676-1680`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1744-1757`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1973-1979`
- 问题：`_ensure_gemini_ready` 仅等待 `div.ql-editor[role="textbox"]` 渲染并休眠 `min(0.5, ctx.poll_interval)`（默认 `0.25s`）即返回。Gemini Angular SPA 导航至 `/app/<cid>` 时输入框先于历史消息异步加载完成——`_select_chat`（`gemini.py:1634-1645`）为此专门写了最长 `2.5s` 的轮次水合轮询，但其余四处 `--chat <cid>` 导航均未复用该等待：1）`_prepare_conversation` 切到目标对话后历史轮次若晚于 `0.25s` 挂载，`_send` / `_send_image` / `_create_image` 会读到 `pre_count == 0`，随后历史轮次水合完成使 `user_turns > 0` 且 `state == "completed"`，触发 `_wait_turn_completed`（`turns_advanced or pre_count == 0`）在新请求完成前误把旧回复直接返回；2）`_chat_status --chat <cid>` 会误报 `state="idle"`；3）`_reply --chat <cid>`（含 `--wait`，因 `state == "idle"` 跳过等待）与 `_download_image --chat <cid>` 会直接抛出 `target_not_found`。
- 建议：把 `_select_chat` 的轮次水合等待抽成共享辅助函数，在 `_ensure_gemini_ready` 导航到 `/app/<cid>` 后或各 `--chat` 入口统一等待历史轮次/错误信号水合后再读取 `pre_count`、状态或轮次。

### t0402_code_f0004 - 快照定位依赖被 `refs.py` 剥离的 `data-test-id` / `data-icon` 属性，导致 `_delete_chat` 失去语言无关性且 `_detect_dom_control_label` 优先返回不可匹配属性

- 严重度：important
- 锚点：规格范围（全链路使用语言无关 DOM 锚点）及可观测行为缺陷
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:729-738`、`src/backend/cbrowser/agent_executor/sites/gemini.py:818-840`、`src/backend/cbrowser/agent_executor/sites/gemini.py:916-919`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1424-1442`、`src/backend/cbrowser/agent_executor/sites/gemini.py:2054-2090`（对照 `src/backend/cbrowser/agent_executor/refs.py:80-106`）
- 问题：`refs.py:_DISPLAY_ATTR_KEYS` 仅向 `snapshot_nodes()` 保留 `id`、`class`、`type`、`placeholder`、`contenteditable`、`data-testid`、`data-cid`、`data-comment-id`、`aria-pressed`、`aria-label`、`href`、`name`、`role`、`title`，真实 CDP 快照**不会包含** `data-test-id`（双连字符）和 `data-icon`。受此影响：1）`_delete_chat` 的 `_find_delete_item`（`2057-2069`）与 `_find_confirm`（`2085-2089`）在生产环境 `data-test-id` 恒未命中后未调用 `_detect_dom_control_label` 探测 DOM 文本/标签，直接退回硬编码 `"删除"` / `"Delete"`，在非中英文 Gemini 界面下彻底失效；2）`_detect_dom_control_label`（`735`）按 `aria-label || data-test-id || innerText` 取值，当控件只有 `data-test-id` 与可见文本而无 `aria-label` 时会返回快照中不存在的 `data-test-id` 字串并掩盖 `innerText`；3）`_find_dl_nodes`（`1431-1442`）缺少 `role == "button"` / `tag == "BUTTON"` 约束，若容器节点携带相同无障碍名称将使 `flat_dl_idx` 偏移。（另注：`tests/unit/test_t0402_gemini_site_cli.py:145-186` 的 `FakeSession` 向快照注入了 `data-test-id` 与 `data-icon`，掩盖了生产快照退回路径。）
- 建议：移除 `_detect_dom_control_label` 中对 `data-test-id` 的返回（优先 `aria-label` 与文本，使之可匹配真实快照 `name`/`aria-label`）；在 `_delete_chat` 中通过 `[data-test-id="delete-button"]`、`[data-test-id="confirm-button"]` 先行提取 DOM 实渲染文本/`aria-label` 再映射快照 `ref`；为 `_find_dl_nodes` 补充 `button` 角色/标签过滤，并清理对快照中永不出现的 `data-test-id`/`data-icon` 的无效前置分支。

### t0402_code_f0005 - `_delete_chat` 对侧边栏未展示的老对话误判 `deleted=true`，且删除校验失败时仍以 `ok: true` 成功退出

- 严重度：important
- 锚点：AC-0003 / 规格范围（`delete-chat` 删除指定或当前对话并校验删除完成）及可观测行为缺陷
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:2116-2150`
- 问题：1）确认删除弹窗关闭后，`gemini.py:2117-2119` 只要看到 `state.get("hasList") and not state.get("hasItem")` 就立即判定 `deleted = True` 并退出轮询。但侧边栏 `conversations-list` 初始仅渲染最近约 31–32 条对话；通过 `--chat <cid>` 直接打开第 33 条及之后的老对话时，删除前 `hasList` 即为 `True` 且 `hasItem` 已为 `False`，一旦关闭确认框就会在删除尚未完成（甚至删除失败、页面仍停留在 `/app/<cid>`）时立即误报 `deleted: True`。2）当等待超时且复检判定 `deleted == False` 时（如 `.scratch/e2e_t0402/39_delete_chat.json` 所记录），`gemini.py:2146-2150` 仍正常返回 `{"ok": true, "data": {"deleted": false, ...}}`（退出码 `0`），未按失败报错。
- 建议：点击删除确认前先记录 `cid` 是否实际存在于当前 `conversations-list` DOM，仅当确认前存在且确认后从列表消失（或 URL 离开 `/app/<cid>`、或重载 `/app/<cid>` 证实不存在）时才认定 `deleted = True`；当最终 `not deleted` 时抛出 `SiteError("verification_failed", ...)`。

### t0402_code_f0006 - `_enable_image_create_tool` 将任意已激活工具的“取消选择”芯片误判为生图工具已就绪

- 严重度：important
- 锚点：AC-0003（`create-image` 语言无关激活 `image_create` 工具）及可观测行为缺陷
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:1199-1211`
- 问题：`_enable_image_create_tool` 入口先在快照中匹配任意包含 `"取消选择"` 或 `"Deselect"` 的按钮（`1199-1203`），随后又在 DOM 探针中匹配宽泛的 `input-area-v2 toolbox-drawer-item button[aria-pressed="true"]`（`1208`）。若当前对话输入框已激活其他工具（如 Deep Research、Canvas 等同样渲染“取消选择…”或 `aria-pressed="true"` 芯片的工具），该方法会直接提前返回而不打开 `+` 菜单启用 `image_create`，导致 `create-image` 在错误工具下发出文本提示词并失败。
- 建议：删除宽泛的 `"取消选择"`/`"Deselect"` 与通用 `button[aria-pressed="true"]` 早退分支，仅根据 `input-area-v2` 内携带 `mat-icon[fonticon="image_create"]` / `mat-icon[data-mat-icon-name="image_create"]` 的激活芯片判定生图工具已启用。

### t0402_code_f0007 - `_JS_MODES_PROBE` 在真实 Gemini DOM 下将模式 `description` 混入 `name` 且 `description` 恒为空串

- 严重度：minor
- 锚点：规格范围（`models` 返回名称、描述、当前选中、锁定/可用状态）
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:320-322`、`src/backend/cbrowser/agent_executor/sites/gemini.py:407-415`
- 问题：`_extractFormattedText` 刻意跳过 `DIV` 的换行（`if (isBlock && tag !== 'DIV') pushNewline()`），导致 `gem-menu-item[role="menuitemradio"]` 内嵌套的标题与描述 `<div>` 在 `_clean(el)` 中被合并为单行（如实机产物 `.scratch/e2e_t0402/02_models.json`、`30_fresh_models.json` 中 `"name": "日常帮助 4 Hydrogen", "description": ""`），`lines.slice(1)` 永远为空。
- 建议：在 `_JS_MODES_PROBE` 中按块级子节点或行提取标题与描述，避免 `description` 在真实页面上恒为空串（同时 `FakeSession` 的 `__GEMINI_MODES_PROBE__` 应与真实 DOM 行为一致）。

### t0402_code_f0008 - `_chats --limit 0` 因假值 `or 32` 绕过参数校验，且 `_reply` 在错误态下缺失顶层错误摘要字段

- 严重度：minor
- 锚点：边界条件与输出契约一致性（`--limit >= 1` 校验；`reply` 返回错误摘要）
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:1602-1604`、`src/backend/cbrowser/agent_executor/sites/gemini.py:1776-1790`
- 问题：1）`limit = int(params.get("limit") or 32)` 会把显式传入的 `--limit 0` 转成 `32`，使紧随其后的 `if limit < 1: raise SiteError("invalid_params", ...)` 对 `0` 失效；2）当页面处于 `state == "error"` 且存在已渲染轮次时，`_reply` 返回的顶层字典未携带 `status_info.get("error_message")` / `error_code`（仅单张生图占位错误落在 `generated_images[i].error`）。
- 建议：改用 `params.get("limit") is None` 判断默认值以拦住 `--limit 0`；在 `_reply` 返回载荷中当 `status_info` 含 `error_message` / `error_code` 时一并透出。

### t0402_code_f0009 - `gemini.py` 16 个新增函数圈复杂度达到 `>= 15` 阈值

- 严重度：minor
- 锚点：圈复杂度标准（新建函数 CC >= 15）
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:214`（`classify_chat_status` CC=29）、`741`（`_ensure_gemini_ready` CC=16）、`806`（`_locate_button` CC=18）、`867`（`_select_mode` CC=27）、`933`（`_collect_chats` CC=33）、`1005`（`_resolve_chat_id` CC=17）、`1106`（`_wait_turn_completed` CC=20）、`1195`（`_enable_image_create_tool` CC=30）、`1326`（`_fresh_download_names` CC=15）、`1342`（`_download_generated_image` CC=55）、`1618`（`_select_chat` CC=23）、`1683`（`_send` CC=21）、`1737`（`_reply` CC=24）、`1830`（`_send_image` CC=18）、`1883`（`_create_image` CC=24）、`2020`（`_delete_chat` CC=37）
- 问题：上述 16 个新建函数近似 McCabe 圈复杂度均达到或超过 15（最高 `_download_generated_image` CC=55、`_delete_chat` CC=37、`_collect_chats` CC=33），将导航准备、轮次水合、按钮定位、轮询与下载/删除状态机耦合在单函数内，并已伴随 `--chat` 水合遗漏（`f0003`）与删除验证误判（`f0005`）等分支漏处理。
- 建议：参照同目录下 `flow.py` 与 `flow_wait.py`/`flow_viewer_wait.py` 的拆分模式，将纯解析工具、DOM 探针/按钮定位、下载找回和对话管理动作拆分为职责单一的小模块与低复杂度辅助函数。

## 结论

- 本轮新发现：9 条（critical 0、important 6、minor 3）
- 未进表的提示：
    - 文件过大（按降级规则不进 finding 表）：`src/backend/cbrowser/agent_executor/sites/gemini.py`（2343 行，已达实现源码 ≥ 800 阈值）、`tests/unit/test_t0402_gemini_site_cli.py`（906 行，已达测试源码 ≥ 600 阈值），建议随 `f0009` 按职责拆分模块。
    - 圈复杂度 10–14 函数提示（不进 finding 表）：`src/backend/cbrowser/agent_executor/sites/gemini.py` 中 `_parse_jpeg_dimensions`（13）、`_normalize_image_paths`（13）、`_download_image`（13）、`_new_chat`（12）、`_upload_images_to_composer`（12）、`_find_dl_nodes`（12）、`_find_delete_item`（12）、`_parse_webp_dimensions`（10）、`parse_image_dimensions`（10）。
    - 其他观察：`gemini.py:1309` 使用 `p.read_bytes()[:64]` 会把整张待上传图片先读入内存一次；`gemini.py:301-323` 的 `_extractFormattedText` 对 `<li><p>...</p></li>` 会在序号 `"1."` 后插入多余换行（如 `.scratch/e2e_t0402/37c_reply_wait.json` 输出 `"1.\nPython"`）；`.scratch/e2e_t0402/01_status.json` 与 `30_fresh_status.json` 本地临时实测证据未做邮箱账号脱敏（属 gitignore `.scratch/`，未入库）。
- 总体判断：存在 6 个阻塞性代码实现缺陷（`t0402_code_f0001`~`f0006`）及多条 AC 复验不成立（`TICK-VOID`），当前判定 FAIL。
- 系统性 follow-up：无（`refs.py:_DISPLAY_ATTR_KEYS` 为 `t0381` 既定快照契约，跨站点适配器应遵循该契约而非修改框架；本次无跨 task 基础设施遗留）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `src/backend/cbrowser/agent_executor/sites/builtins.py:34` 与 `gemini.py:2162-2343` 确认 `gemini`（别名 `google_gemini`、`network_policy="overseas_proxy"`）及 12 个动作 schema、`--profile` 强制门禁与标准 JSON 信封实现完整，且 `test_t0402_gemini_site_cli.py` 与 `test_t0386_skill_site_contract.py` 单测通过。
- AC-0002：TICK-VOID，re_verified。审查 `src/backend/cbrowser/agent_executor/sites/gemini.py` 发现 `chat-status`（`1676-1680`）与 `reply`（`1744-1757`）在 `--chat <cid>` 导航后缺失 `select-chat` 同款轮次水合等待（`f0003`，可能导致误报 `idle` 或 `target_not_found`），且 `new-chat` 在已位于 `/app` 时跳过重载导致旧轮次与临时模式残留（`f0001`）。
- AC-0003：TICK-VOID，re_verified。审查 `src/backend/cbrowser/agent_executor/sites/gemini.py` 发现 `send --no-wait` 在已有对话续发时立即命中上一轮 `completed` 状态（`f0002`）、`--chat` 切入续发缺轮次水合（`f0003`）、`create-image` 误将任意工具芯片当成生图已激活（`f0006`）、`delete-chat` 缺失语言无关 DOM 桥接且对第 33 条后老对话误判 `deleted=true` 并在失败时仍返回 `ok: true`（`f0004`、`f0005`）。
- AC-0004：TICK-VALID，re_verified。逐项比对 `assets/skills/cbrowser-agent/SKILL.md`、`sites/gemini.md`、`src/backend/cbrowser/agent_executor/skill_guide.py`、`docs/specs/agent_executor.md`、`docs/blueprint/automation.md`、`tests/unit/test_t0386_skill_site_contract.py`、`scripts/check_gate_count.py` 与 `docs/blueprint/testing.md`，确认契约同步、`md_format.py --check` 通过、源码与文档零个人环境硬编码残留，且运行 `test_t0402_gemini_site_cli.py`、`test_t0386_skill_site_contract.py`、`test_repo_hygiene.py`、`test_t051_generation_hygiene.py` 共 30 passed（依只读禁重跑全量规则未重跑 `scripts/run_gates.sh`）。
- AC-0005：TICK-VOID，trust_prior。依赖 `.scratch/e2e_t0402/` 实机产物核查：`35_compass.jpg`（2048x2048、1,274,004 字节）与 `36_compass_rescue.jpg`（同 SHA-256）、`34_send_image_multi.json` 等确为真实产图/识图回执，但 `30_`–`44b_` 均生成于 `gemini.py` 末次修改（`15:48:46`）之前，而末次修改后唯一的实测序列 `45a`–`45f` 直接暴露了 `45b`/`45c` 未退出临时模式、`45e_final_delete.json` 清理失败（`target_not_found: 'None'`）及 `45f_clean_idle.json` `new-chat` 返回 `state="completed"` 等故障，无法支撑 AC-0005 闭环打勾。

coverage = 4 / 5

verdict: FAIL

## Round 2 (2026-12-15T17:49:57+08:00)

reviewed_scope: dde63ac1a0637037

## Findings

### t0402_code_f0010 - `--chat` 定向在 `_switch_to_chat_param` / `prepare_conversation` 忽略落地与水合结果，无效 ID 可让 `chat-status` 返回首页 `idle`、让发送类动作在首页新建对话并报成功，已位于目标页时亦跳过水合

- 严重度：important
- 锚点：AC-0002 / AC-0003（`chat-status` 准确区分四态、`send` 等按 `--chat` 指定对话）及可观测行为缺陷
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:170-182`、`src/backend/cbrowser/agent_executor/sites/gemini.py:283-285`、`src/backend/cbrowser/agent_executor/sites/gemini.py:294-303`、`src/backend/cbrowser/agent_executor/sites/gemini_dom.py:198-200`、`src/backend/cbrowser/agent_executor/sites/gemini_dom.py:484-499`
- 问题：1）直连 ID/URL 无效时 `_ensure_gemini_ready(target_url=/app/<cid>)` 内 `wait_chat_hydrated` 在重定向到 `/app` 后立即返回（`gemini_dom.py:220-221` 判据 `extract_chat_id(landed_url) != cid`），但其结果被丢弃（`gemini_dom.py:200`），`_switch_to_chat_param` 与 `prepare_conversation` 均不校验落地 `chat_id`/轮次/错误信号即返回调用方。实机留档 `.scratch/e2e_t0402/38e_invalid_chat_id.json` 证明无效 ID 落地为 `https://gemini.google.com/app`；在此状态下 `chat-status --chat <无效ID>` 返回首页 `idle`（`ok: true`），`send`/`send-image`/`create-image --chat <无效ID>` 则在首页读到 `pre_count=0` 并照常输入提交、在错误的新对话中完成并返回成功——与任务的对话完全无关（`_select_chat` 在 `gemini.py:269-272` 有落地校验，定向发送路径没有）。2）当页面已位于目标 `/app/<cid>` 时 `_switch_to_chat_param:178-181` 与 `prepare_conversation:493-496` 以 `acct.chat_id == cid` 跳过导航、连带跳过水合等待；冷恢复/刚被外部导航到该 URL 且历史轮次未挂载时，`chat-status` 误报 `idle`、`send` 读到 `pre_count=0`（`_select_chat:266` 的二次等待上限还只有 `min(2.5, wait_timeout)`，与 `_ensure_gemini_ready` 的 15s settled 判据不一致，慢加载的有效会话可被误报 `target_not_found`）。
- 建议：`_switch_to_chat_param` 与 `prepare_conversation` 复用 `select-chat` 的落地校验：导航后若落地 `chat_id != cid`、或 settled 后仍无轮次且无 generating/error 信号，抛 `target_not_found`；已在目标 cid 时也调用 `wait_chat_hydrated`（15s settled 口径）再读状态/轮次，并统一 `_select_chat` 的二次等待上限。

### t0402_code_f0011 - `_delete_chat` 对侧边栏外老对话重开后仅采样一次 `turns==0`（约 0.25s）即判删除成功，删除失败时可假报 `deleted: true`

- 严重度：important
- 锚点：AC-0003（`delete-chat` 删除并校验删除完成）及 `t0402_code_f0005` 残留
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini_dom.py:660-710`，关键 `src/backend/cbrowser/agent_executor/sites/gemini_dom.py:697-705`
- 问题：侧边栏误判已用 `was_in_sidebar` 门控（`gemini_dom.py:662-664,694`）、失败以 `verification_failed` 抛出（`gemini_dom.py:710`），但侧边栏外老对话（Round 1 f0005 的核心场景）的兜底核验不可靠：确认框关闭 2s 后 `open_page(/app/<cid>)` 重开，仅 `sleep(_sleep_step(ctx, 1.0))` 即查 `document.querySelectorAll('user-query, model-response').length`，`turns==0` 即判 `deleted=True`。`_sleep_step` 取 `min(1.0, max(0.02, poll_interval))`，`poll_interval` 默认 0.25（`runtime.py:640`），实际采样约 0.25s；而冷导航历史拉取滞后数秒有实施记录与实机留档（`progress.md:43`、`gemini_dom.py:209-212` 水合注释），删除实际失败、会话仍存在时重开后 0.25s 内同样是 0 轮次 → 假报删除成功。重开前当前页的对话轮次这一现有证据也未被利用。
- 建议：重开后改用 `wait_chat_hydrated` 的 settled 判据（轮次出现 / `.load-turn-error` / settled 判空）再判删除，或在重开前先查当前页轮次仍在即判未删；仅 settled 且 0 轮次时认定 `deleted=True`。

### t0402_code_f0012 - `_wait_for_submission_ack` 到期直接返回上一状态，`--no-wait` 在提交未被确认时仍报 `submitted: true` 并透传/捏造 `state` 与 `turn_count`

- 严重度：important
- 锚点：AC-0003（`send --no-wait` 即时返回 `generating`、超时报 `submitted_outcome_unknown` 不重试）及 `t0402_code_f0002` 残留
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini.py:55-73`、`src/backend/cbrowser/agent_executor/sites/gemini.py:150-167`、`src/backend/cbrowser/agent_executor/sites/gemini.py:301-302`、`src/backend/cbrowser/agent_executor/sites/gemini.py:374-375`
- 问题：提交确认已正确限制为「轮次推进，或 `pre_count==0` 时的 generating/completed/error，或 generating+stop/busy」（`gemini.py:62-69`），但循环到期时无条件 `return last_status`（`gemini.py:70-71`），`_finish_no_wait` 仅拦截 `state == "error"`、其余一律返回 `submitted: True` 并透传 `state`、`turn_count = user_turns or pre_count + 1`（`gemini.py:159-167`）。已有对话续发且提交未注册（或新的 `<user-query>` 挂载超过约 10s）时，`send`/`send-image --no-wait` 在轮次未推进的情况下返回旧轮次的 `state="completed"`（或新对话的 `idle`）假回执：调用方据此认为提示词已提交并可能把旧回复当成本次结果。同步 `send` 路径后续由 `_wait_turn_completed` 兜底报 `submitted_outcome_unknown`，不受此到期分支影响。
- 建议：在 `no_wait` 分支确认 ack 满足轮次推进或 generating+stop/busy，未满足时抛 `submitted_outcome_unknown`（details 带 `pre_count` 与最新状态）；同步路径不依赖该返回值，可只在 `_finish_no_wait` 入口校验，避免改变同步行为。

### t0402_code_f0013 - `t0402_code_f0009` 部分残留：拆分后仍有 9 个函数按本提示词口径圈复杂度 ≥ 15

- 严重度：minor
- 锚点：圈复杂度标准（新建函数 CC ≥ 15）
- 位置：`src/backend/cbrowser/agent_executor/sites/gemini_download.py:103`（`download_generated_image` CC≈24）、`src/backend/cbrowser/agent_executor/sites/gemini.py:319`（`_reply` ≈24）、`src/backend/cbrowser/agent_executor/sites/gemini.py:392`（`_create_image` ≈24）、`src/backend/cbrowser/agent_executor/sites/gemini_dom.py:156`（`_ensure_gemini_ready` ≈20）、`src/backend/cbrowser/agent_executor/sites/gemini_dom.py:660`（`delete_conversation_flow` ≈20）、`src/backend/cbrowser/agent_executor/sites/gemini.py:257`（`_select_chat` ≈17）、`src/backend/cbrowser/agent_executor/sites/gemini_dom.py:416`（`_scroll_for_more_chats` ≈17）、`src/backend/cbrowser/agent_executor/sites/gemini.py:288`（`_send` ≈16）、`src/backend/cbrowser/agent_executor/sites/gemini.py:359`（`_send_image` ≈16）
- 问题：单文件已拆为 `gemini.py`/`gemini_dom.py`/`gemini_probes.py`/`gemini_download.py`，Round 1 的 55/37/33 峰值消除，但按与 Round 1 同口径的近似 McCabe（含短路 `or`/三元）复算仍有 9 个函数 ≥15；`progress.md` 自称的「ruff C901 ≤10 全过」在本仓无 ruff 配置、gate venv 无 ruff/radon 可复算，与提示词口径不一致。复杂度本身不 blocking，仅作未彻底消除记录。
- 建议：将复杂度工具与阈值配置写进仓库（以便复算一致），后续按下载找回/删除状态机/水合等待继续拆分；本轮不阻断。

## 结论

- 前轮 finding 复核：
    - `t0402_code_f0001`：已消除。`gemini_dom.py:169` 的 `force_reload` 在 `_new_chat`（`gemini.py:212-213`）与 `prepare_conversation`（`gemini_dom.py:490`）强制重载 `/app`；实机 `.scratch/e2e_t0402/51a-51e` 证明临时对话发轮次后普通 `new-chat` 回到 `idle` 且 `user_turns=0`、空对话 `reply` 报 `target_not_found`，重复 `--temp` 的切换钮误关路径一并消除。
    - `t0402_code_f0002`：主路径已修，到期分支残留见 `t0402_code_f0012`。
    - `t0402_code_f0003`：导航切入路径已消除（`gemini_dom.py:198-200` 统一 15s settled 水合，实机 `53b/53c` 冷导航 `chat-status`/`reply --chat` 读回 `completed`），同址跳过与落地校验残留见 `t0402_code_f0010`。
    - `t0402_code_f0004`：已消除。`_detect_dom_control_hints`（`gemini_dom.py:93-117`）只返回 `aria-label`/可见文本、永不返回快照中不存在的 `data-test-id`（对照 `refs.py:80-95` 的保留键）；删除/确认经实时 DOM hints 桥接（`gemini_dom.py:639-657`）、下载钮限 button 角色/标签（`gemini_download.py:66`）。
    - `t0402_code_f0005`：主路径已修，重开复检残留见 `t0402_code_f0011`。
    - `t0402_code_f0006`：已消除。仅以 `input-area-v2` 内 `image_create` 图标芯片判已激活（`gemini_dom.py:515-521`），宽泛「取消选择」早退已删，菜单项图标优先（`gemini_dom.py:502-510`）。
    - `t0402_code_f0007`：已消除。模式探针按标题/描述块提取（`gemini_probes.py:377-385`），实机 `53j_models.json` 四个模式 `name`/`description` 均已分离。
    - `t0402_code_f0008`：已消除。`--limit` 改 None 判默认（`gemini.py:246-249`，实机 `50_limit0.json` 报 `invalid_params`）；`reply` 错误态透出顶层 `error_code`/`error_message`（`gemini.py:351-353`）。
    - `t0402_code_f0009`：部分消除，残留见 `t0402_code_f0013`（minor）。
- 本轮新发现：4 条（critical 0、important 3、minor 1），编号 `t0402_code_f0010`–`f0013`。
- 未进表的提示：
    - 文件过大（按降级规则不进 finding 表）：`src/backend/cbrowser/agent_executor/sites/gemini.py` 488 行、`gemini_dom.py` 710 行、`gemini_probes.py` 685 行（均达实现源码 ≥400 建议拆分阈值、未达 800）；`tests/unit/test_t0402_gemini_site_cli.py` 1512 行（达测试源码 ≥1200 阈值，建议随后续轮次按动作拆文件）；`tests/unit/test_t0402_gemini_probes_js.py` 366 行未超阈值。
    - 圈复杂度 10–14 函数（近似口径，不进表）：`_wait_turn_completed`、`_new_chat`、`wait_chat_hydrated`、`select_mode`、`_wait_sidebar_loaded`、`resolve_chat_id`、`upload_images_to_composer`、`classify_chat_status` 等。
    - 其他观察：`gemini_dom.py:642` 确认钮 hints 选择器用逗号组合多路选择器，`querySelector` 按文档序首命中而非选择器序，非中英文界面下若首命中为取消钮类元素可能取错 hints（实机 `53g` 中文路径通过，未见可观测失败，不计 finding）；安全面已扫（`evaluate` 拼接的 `cid`/selector 均 `json.dumps` 或常量/整数、提示词经 CDP 输入非 JS 拼接、生产代码零个人环境硬编码残留），无 finding。
- 总体判断：Round 1 的 6 个 important 中 f0001/f0004/f0006 已真实消除、f0002/f0003/f0005 主路径已修但失败路径仍有残留（f0010–f0012），且 AC-0002/AC-0003 打勾不成立，本轮 FAIL。
- 系统性 follow-up：无。集成唯一失败（Chrome 158→159 版本断言）已遗留 `t0403`，不在本轮 finding 内。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `src/backend/cbrowser/agent_executor/sites/builtins.py:9,34` 与 `gemini.py:465-488` 确认 `gemini` 注册、别名 `google_gemini`、`network_policy="overseas_proxy"` 及 12 动作 schema 完整，`--profile` 强制与 JSON 信封由框架与 targeted 单测覆盖；本轮定向重跑 `test_t0402_gemini_site_cli.py`+`test_t0402_gemini_probes_js.py`+`test_t0386_skill_site_contract.py` 共 38 passed。
- AC-0002：TICK-VOID，re_verified。导航切入与四态判别在代码与实机 `53b/53c` 成立，但 `chat-status --chat` 在无效直连 ID 时返回首页 `idle`、已位于目标页冷加载时跳过水合（`t0402_code_f0010`），打勾不成立。
- AC-0003：TICK-VOID，re_verified。确认门禁、`--no-wait` 主路径（`52b/52c` 实机 generating）、魔数校验与 `download-image` 补下（`53e/53f2` 同 SHA）成立，但无效 `--chat` 发送类动作在首页新建对话（`t0402_code_f0010`）、删除重开复检可假报删除（`t0402_code_f0011`）、ack 到期假回执（`t0402_code_f0012`），打勾不成立。
- AC-0004：TICK-VALID，re_verified。逐项核对 SKILL/站点文档/spec/blueprint/注册契约同步与零硬编码残留（diff 与 grep 核查），targeted 单测 38 passed；全量门禁留档 `.scratch/gate_evidence_t0402/` 8 套件通过，`integration` 唯一失败 `logs/integration.log:103` 为范围外 Chrome 158→159 版本断言（遗留 `t0403`），`unit` 776 用例达基线。
- AC-0005：TICK-VALID，trust_prior。依赖 `.scratch/e2e_t0402/` 修复后留档在最终代码上复验：`50_limit0` 错误诊断、`51a-51e` temp 进出与清零、`52b/52c` 已有对话 `send --no-wait`→`generating`、`53b/53c` 冷导航水合 `completed`+读回、`53d` `send-image` 准确识图、`53e` 生成 2048×2048 JPEG（1,475,537 字节、魔数/尺寸校验）与 `53f2` 补下同 SHA-256、`53g/53h` 删除后 `select-chat` 复检 `target_not_found`、`53j` 模式名描分离、`53i` 干净新对话收尾，逐项步骤均有客观产物。

coverage = 4 / 5

verdict: FAIL

## Round 3 (2026-12-15T18:13:30+08:00)

reviewed_scope: 1a2ce139a5bdc3ca

## Findings

无。本轮零新 finding（编号 `t0402_code_f0014` 起未启用）。

## 结论

- 前轮 finding 复核（以当前 diff/代码为准，不采信处置表自称）：
    - `t0402_code_f0010`（important）：已消除。`--chat` 全部入口统一走 `ensure_chat_target`（`src/backend/cbrowser/agent_executor/sites/gemini_dom.py:236-265`）：导航后经 `wait_chat_hydrated` 水合，再校验落地 `chat_id`、`.load-turn-error` 与 settled 空对话（落地不一致或空轮次且 `idle` 即抛 `target_not_found`）；已在目标页时亦无条件再水合（`gemini_dom.py:247-249`），`_switch_to_chat_param`（`src/backend/cbrowser/agent_executor/sites/gemini.py:196-207`）、`prepare_conversation`（`gemini_dom.py:523-525`）与 `_select_chat`（`gemini.py:289-291`，同口径 15s 上限）均复用之。单测 `tests/unit/test_t0402_gemini_site_cli.py:1534`（无效 ID 四动作不落首页、发送未建轮次）与 `:1551`（已在目标页仍水合）锁定该行为；实机 `.scratch/e2e_t0402/54a_status_invalid.json`、`54b_send_invalid.json`、`54c_delete_invalid.json` 三者均报 `target_not_found`（landed `/app` 时）。
    - `t0402_code_f0011`（important）：已消除。删除复检不再有 0.25s 单次采样：开菜单（`gemini_dom.py:708`）与开对话框（`gemini_dom.py:717`）后各有 0.45s 稳定等待，重开 `/app/<cid>` 后经 `wait_chat_hydrated(timeout=15.0)` 的 settled 判据复检（`gemini_dom.py:735-743`），侧边栏消失与离 URL 两路主判保持 `was_in_sidebar` 门控，未证实即抛 `verification_failed`（`gemini_dom.py:748`）。单测 `test_t0402_gemini_site_cli.py:1464-1478` 以水合延迟锁定失败路径；实机 `54g_delete_valid.json`/`54j_delete_retry.json` 两次未删成均正确报 `verification_failed` 而非假报成功（`54i`/`54k` 证实会话 2 轮次仍在），加入稳定等待后 `55c_eps_delete.json`、`55d_gamma_cleanup.json`、`55g_zeta_delete.json` 连续三条 CLI 删除成功，Beta 会话经手动删除链路后由 `54t_verify_after_manual.json` 复检为已消失。
    - `t0402_code_f0012`（important）：已消除。`_ack_confirmed`（`gemini.py:150-158`）只在轮次推进、`generating`+stop/busy、或新对话（`pre_count==0`）的 `generating/completed` 时确认；`_finish_no_wait`（`gemini.py:161-193`）未确认即抛 `submitted_outcome_unknown`（details 带 `pre_count` 与最新状态），不再透传旧 `state` 或捏造 `turn_count`，`error` 仍先行上抛，同步路径仍由 `_wait_turn_completed` 兜底不依赖 ack 返回值。单测 `test_t0402_gemini_site_cli.py:1097-1112` 锁定旧 `completed`、新对话 `idle`、无信号 `generating` 三种过期 ack 均抛 `submitted_outcome_unknown`，且确认路径 `turn_count=pre+1`；实机 `54e_nowait_valid.json` 返回新轮次 `generating`、`turn_count=2`，`54f_reply_wait.json` 读回 `completed`。
    - `t0402_code_f0013`（minor）：未消除，同意按处置表遗留 `t0404`。拆分后四个实现文件为 `gemini.py` 509 行、`gemini_dom.py` 748 行、`gemini_probes.py` 685 行、`gemini_download.py` 171 行，R2 的 9 个高复杂度函数结构未变（本轮仅新增 `ensure_chat_target` 与稳定等待），仍属建议拆分级；非阻塞，不因其单独 FAIL。
- 本轮新发现：0 条（critical 0、important 0、minor 0）。
- 未进表的提示：
    - 文件过大（按降级规则不进 finding 表）：`src/backend/cbrowser/agent_executor/sites/gemini_dom.py`（748 行，达实现源码 ≥400 建议阈值、未达 800）、`gemini_probes.py`（685 行）、`gemini.py`（509 行）；`tests/unit/test_t0402_gemini_site_cli.py`（1567 行，达测试源码 ≥1200 阈值，建议后续按动作拆文件）。
    - 残留观察（均未见可观测失败，不计 finding）：删除重开复检在 `wait_chat_hydrated` 15s 到期且仍加载中、0 轮次时与 settled 判空不可区分（`gemini_dom.py:229-230,741`），窗口已由 0.25s 收窄至 15s settled 口径且有 2 次正确失败/3 次成功实机对照；未带 `--chat` 的当前页路径（`prepare_conversation` 尾分支 `gemini_dom.py:526-527`、`_status`）仍只等编辑器出现加 ≤0.5s settle，外部冷导航已被领养到 `/app/<cid>` 且历史未水合的窗口期可误报 `idle`（需两次 CLI 调用间外部改页，实机未复现）；确认钮 hints 的逗号选择器按文档序首命中风险与 Round 2 观察相同（`gemini_dom.py:673`），55 系列实机通过。安全面已复扫新代码（`cid` 经 `json.dumps` 拼接、落地 ID 来自十六进制正则、提示词经 CDP 输入非 JS 拼接、gemini 生产/文档零个人环境硬编码残留），无 finding。
- 总体判断：Round 2 三个 important（f0010–f0012）经代码、单测与 54/55 实机证据独立核实已真实消除，修复过程未引入新的阻塞缺陷；仅余 minor `t0402_code_f0013` 已遗留 `t0404`，本轮 PASS。
- 系统性 follow-up：无新增。`t0403`（integration Chrome 159 断言范围外失败）与 `t0404`（f0013 及测试轴 minor）沿用既有遗留。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `src/backend/cbrowser/agent_executor/sites/builtins.py:9` 与 `gemini.py:486-509` 确认 `gemini` 注册、别名 `google_gemini`、`network_policy="overseas_proxy"` 及 12 动作 schema 完整；本轮定向重跑 `test_t0402_gemini_site_cli.py`+`test_t0402_gemini_probes_js.py`+`test_t0386_skill_site_contract.py` 共 40 passed。
- AC-0002：TICK-VALID，re_verified。`chats` 滚动/过滤、`select-chat` 精确/标题/重名/未命中、`chat-status` 四态与 `reply` 清洗在代码与单测中成立；f0010 修复后无效 `--chat` 不再回落首页 `idle`（`gemini_dom.py:257-264`、单测 `:1534`、实机 `54a`），已在目标页亦水合（单测 `:1551`），打勾成立。
- AC-0003：TICK-VALID，re_verified。确认门禁、`--no-wait` 过期 ack 不再假报成功（`gemini.py:170-183`、单测 `:1097-1112`、实机 `54e/54f`）、`send-image` 预览门控、`create-image` 语言无关激活加魔数校验与 `download-image` 补下成立；删除复检走 settled 判据加稳定等待且失败抛 `verification_failed`（`gemini_dom.py:735-748`、实机 `54g/54j` 正确失败与 `55c/55d/55g` 连续成功），打勾成立。
- AC-0004：TICK-VALID，re_verified。逐项核对 SKILL/站点文档/`skill_guide.py`/spec/blueprint/注册契约同步与零硬编码残留；本轮定向单测 40 passed；全量留档 `.scratch/gate_evidence_t0402/manifest.json` 9 套件中 8 套件通过，`integration` 唯一失败为 `test_t0352_chrome_exporter_e2e.py` Chrome 159 硬编码断言（范围外，遗留 `t0403`）。
- AC-0005：TICK-VALID，trust_prior。依赖 `.scratch/e2e_t0402/` 54/55 系列留档（只读核对）：`54a-54c` 无效 `--chat` 错误诊断、`54e/54f` `send --no-wait`→`generating`→`reply --wait` `completed`、`54g/54j` 删除未成时正确报 `verification_failed` 且 `54i/54k` 证实会话仍在、`54t` 手动删除后复检消失、`55c/55d/55g` 稳定等待后三条 CLI 删除成功；前轮 `50_-53_` 系列（识图、产图落盘加补下同 SHA、冷导航水合、模式拆分）与本轮共同覆盖 AC-0005 全部七步。

coverage = 4 / 5

verdict: PASS
