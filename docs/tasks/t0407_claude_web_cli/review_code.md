# Task review t0407（reviewer_focus: 代码）

- task：`t0407_claude_web_cli`
- spec：`docs/tasks/t0407_claude_web_cli/task.md`
- diff_anchor：`5fbb5349a03f1c758f94b4cb463dfe6438654454`
- target：`git diff 5fbb5349a03f1c758f94b4cb463dfe6438654454`
- round：1
- reviewed_at：2026-12-17T05:42:17+08:00

reviewed_scope: 4bec40725cfce62c

## Findings

### t0407_code_f0001 - `download-file` 在单内联按钮或已打开侧边栏场景下可能误下无关文件

- 严重度：important
- 锚点：AC-0004（`download-file` 将目标文件或 Artifact 拉取落盘至 `--out`）及可观测行为缺陷：请求下载某目标文件时可能静默写入完全不同的文件内容并伪报目标元信息
- 位置：`src/backend/cbrowser/agent_executor/sites/claude_download.py:111-125, 159-201`
- 问题：
    1. `_find_download_trigger_ref`（`111-125` 行）在遍历全部 `dl_btns` 均未命中 `_matches_file_label(..., target_name)` 后，于第 `124` 行执行 `return str(dl_btns[-1]["ref"]) if len(dl_btns) == 1 else None`。当会话内存在 1 个内联产出下载按钮（如 `.scratch/e2e_t0407/23_send_file.json` 与 `24_files.json` 中同时有 `e2e_out.txt` 的 `button[aria-label="Download E2e out"]` 及上传文件 `e2e_note.txt`、`e2e_split.png`）时，调用 `download-file --file e2e_note.txt --out out.txt` 会回退点击 `Download E2e out`，从 `/exchange/downloads` 拉取 `e2e_out.txt` 并静默写入 `out.txt`（回执却标 `name: "e2e_note.txt"`、`remote_path: "/mnt/user-data/uploads/e2e_note.txt"`），同时阻塞后续 `_fetch_wiggle_file_bytes`（`274-281` 行）正确取回上传文件；若目标为图片文件（如 `e2e_split.png`）则会因下载到文本而被图片魔数校验误杀报错 `download_failed`。
    2. `_try_ui_download`（`194` 行）在 `_find_download_trigger_ref` 与 `_open_card_for_file(ctx, target_name)` 均未命中目标时，仍无条件调用 `_trigger_sidepane_more_download(ctx)`；若页面右侧留有先前打开的无关 `[data-testid="chat-side-pane"]`（含 `More options` 按钮），会误触该侧边栏菜单下载其他文件。
    3. `_trigger_sidepane_more_download` 内 `_find_dl_item`（`159-164` 行）按正序匹配 `role in ("menuitem", "button")` 且名称含 `"download"` 的节点，若对话正文中已有其他文件的内联 `button[aria-label="Download ..."]`，会优先误点正文按钮而非位于 DOM 末端的 `More options` 下拉 `menuitem`。
- 建议：
    1. 移除 `_find_download_trigger_ref` 第 `124` 行对具名 `Download <other>` 按钮的 `len(dl_btns) == 1` 无条件兜底（仅允许无文件名后缀的纯 `"Download"` 按钮或确认刚打开目标卡片后的单按钮匹配）；对于 `kind == "upload"` 且 `path` 以 `/` 开头的目标，若页面无直接匹配按钮则跳过 UI 点击直接走 `_fetch_wiggle_file_bytes`。
    2. 仅当 `_open_card_for_file(ctx, target_name)` 成功打开目标卡片且未找到直接按钮时，才调用 `_trigger_sidepane_more_download(ctx)`。
    3. `_find_dl_item` 改为倒序扫描并优先匹配 `role in ("menuitem", "menuitemradio")`，避免被对话正文的 `role="button"` 抢占。

### t0407_code_f0002 - `download-file` 缺省选中目标时优先命中无扩展名与无路径的 `inline_card` 重复项

- 严重度：minor
- 锚点：边界条件（未传 `--file`/`--index` 时 `wiggle_api` 兜底与图片魔数校验退化）
- 位置：`src/backend/cbrowser/agent_executor/sites/claude_probes.py:624-705`、`src/backend/cbrowser/agent_executor/sites/claude_download.py:100-101, 236-239, 276`
- 问题：`_JS_FILES_PROBE` 按 `entry.path || entry.id || entry.name` 去重（`625` 行），先录入 `wiggle` 条目（`name: "e2e_out.txt"`、`path: "/mnt/user-data/outputs/e2e_out.txt"`、`kind: "output"`），末尾再追加同文件的 `dom_card` 条目（`name: "E2e out"`、`path: "E2e out"`、`kind: "inline_card"`，见 `.scratch/e2e_t0407/24_files.json`）。当用户省略 `--file` 与 `--index` 时，`_select_target_file`（`claude_download.py:100-101`）取 `outputs[-1]` 会优先选中末尾的 `inline_card`：其 `remote_path` 不以 `/` 开头导致 UI 下载未触发时无法回退 `wiggle_api`（`276` 行）；且 `_validate_and_finalize`（`236-237` 行）用 `Path(str(target.get("name") or dest.name)).suffix.lower()` 取后缀，因 `target["name"]` 无扩展名而跳过 `ext in _IMAGE_EXTS` 校验（即使 `--out` 指定 `.png`）。
- 建议：`_select_target_file` 缺省选择时优先筛选 `kind in ("output", "artifact")` 的条目（仅在无此类条目时回退 `inline_card`）；`_validate_and_finalize` 对 `target.get("name")` 与 `dest.name` 任一扩展名命中 `_IMAGE_EXTS` 均执行 `looks_like_image` 校验。

### t0407_code_f0003 - `claude_download.py` 中 `_retry_stale` 包装固定 `ref` 无法真正从过期重渲染恢复

- 严重度：minor
- 锚点：错误处理（`ref_stale` 瞬态重渲染重试失效）
- 位置：`src/backend/cbrowser/agent_executor/sites/claude_download.py:47-65, 180-186`
- 问题：`list_session_files`（第 `55`、`64` 行）与 `_try_ui_download`（第 `181`、`185` 行）在 `_retry_stale` 外部预先解析出 `ref` 字符串，再执行 `await _retry_stale(lambda: ctx.click_ref(dl_ref))`。若点击瞬间因 React 重渲染触发 `ref_stale`，后续重试仍发送同一个失效 `ref` 字符串而无法重新定位新节点（对比 `claude_dom.py:71-88` 的 `_click_located` 在 `_retry_stale` 内部重跑 `locate_fn()`）。
- 建议：将上述 4 处点击改为在 `_retry_stale` 回调内部重新快照并定位节点 `ref`（或复用 `_click_located`）。

### t0407_code_f0004 - 模型子菜单连续切换存在旧菜单竞态，且 Effort `Max` 被误填 `tier_hint`

- 严重度：minor
- 锚点：边界条件与模型元数据准确性
- 位置：`src/backend/cbrowser/agent_executor/sites/claude_dom.py:453-479`、`src/backend/cbrowser/agent_executor/sites/claude_probes.py:337, 373`
- 问题：
    1. `collect_models_and_effort`（`claude_dom.py:470-478`）先打开 `"More models"` 子菜单使页面存在 2 个 `[role="menu"]`，随后未关闭子菜单即刻调用 `open_submenu(ctx, "Effort")`。`open_submenu`（`460-467` 行）只要检测到 `menus.length >= 2` 且 `items` 非空即返回，若菜单切换渲染滞后一帧，可能把尚未卸载的 `"More models"` 条目当成 `effort_levels` 返回。
    2. `_JS_MODEL_MENU_PROBE`（`claude_probes.py:337`）与 `_JS_SUBMENU_PROBE`（`claude_probes.py:373`）执行 `lines.find((ln) => /^(pro|max|ultra|pro, max, or ultra)$/i.test(ln))` 时未跳过 `lines[0]`（项标题本身），导致 Effort 档位 `"Max"` 被错误填入 `"tier_hint": "Max"`（见 `.scratch/e2e_t0407/05_models.json:156-163`）。
- 建议：在 `collect_models_and_effort` 采样完 `"More models"` 后先按一次 `Escape` 收起子菜单再打开 `"Effort"`；并将两处 JS 探针的 `tierLine` 查找改为 `lines.slice(1).find(...)`。

## 结论

- 本轮新发现：4 条（important 1 条，minor 3 条）
- 未进表的提示：
    - 文件行数超标（按降级规则仅提示不进 finding 表）：`src/backend/cbrowser/agent_executor/sites/claude_dom.py` 1000 行（实现源码 >= 800 阈值，建议后续拆分为导航就绪、模型/Effort 切换、会话列表与变更子模块）；`src/backend/cbrowser/agent_executor/sites/claude.py` 717 行（>= 400 阈值）；`src/backend/cbrowser/agent_executor/sites/claude_probes.py` 708 行（>= 400 阈值）；`tests/unit/test_t0407_claude_site_cli.py` 977 行（测试源码 >= 600 阈值，测试层面由 test reviewer 评判）。
    - 函数圈复杂度提示：全部 `claude*.py` 已通过 `uvx ruff check --select C901`（`max-complexity = 10`）；其中 `claude_dom.py:757` `normalize_file_paths` 与 `claude_download.py:174` `_try_ui_download` 达到 `CC = 10`（>= 10 提示阈值），建议后续顺带简化分支。
- 总体判断：存在 1 条阻断性 `important` 缺陷（`t0407_code_f0001`，`download-file` 在单内联按钮/残留侧边栏下误下其他文件），须修复后重审。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已核对 `src/backend/cbrowser/agent_executor/sites/builtins.py:6,36` 与 `src/backend/cbrowser/agent_executor/sites/claude.py:687-717`，`CLAUDE_ADAPTER` 正确注册别名、海外代理策略及全部 18 个动作参数 schema，走统一 `cli.py` `--profile` 门禁与 JSON 信封输出。
- AC-0002：TICK-VALID，re_verified。已核对 `claude.py:251-355, 567-598`、`claude_dom.py:324-400, 424-750, 888-1000` 与 `claude_probes.py:264-453`，登录/套餐/模型/Effort/锁定 `mode_locked`、无痕新建、会话枚举过滤与冲突/缺失诊断，以及 `--confirm` 重命名/置顶/删除与状态复核均完整实现。
- AC-0003：TICK-VALID，re_verified。已核对 `claude.py:83-218, 357-530, 601-673, 696`、`claude_dom.py:823-886` 与 `claude_probes.py:101-180, 455-569`，多标签并发锁、`tabs`/`close-tab` 保护、四态流式诊断、`send` 原样透传与 `--no-wait`/超时 `submitted_outcome_unknown` 不重试、`stop` 与 `reply` 分离结构均已实现。
- AC-0004：TICK-VOID，re_verified。上传与 `files` 清单链路完整，但 `claude_download.py:111-125, 159-201` 在存在单个内联下载按钮或已开侧边栏时会对不匹配目标静默下载错位文件并覆写 `--out`（见 `t0407_code_f0001`），不满足 `download-file` 准确落盘目标文件的要求。
- AC-0005：TICK-VALID，re_verified。已核对 `SKILL.md`、`sites/claude.md`、`skill_guide.py`、`docs/specs/agent_executor.md`、`docs/blueprint/automation.md`、`docs/blueprint/testing.md`、`scripts/check_gate_count.py` 与 `tests/unit/test_t0386_skill_site_contract.py` 同步更新，正则检索确认生产源码/Skill/单测零个人环境硬编码残留，`md_format.py --check` 通过且 `uvx ruff check --select C901`（及 `F,W,B,UP`）全部通过（单测执行结果由测试评审轴覆盖）。
- AC-0006：TICK-VALID，trust_prior。真实网页 E2E 依赖外部登录账号与浏览器沙箱环境无法在本 worktree 重跑；已逐项查验 `.scratch/e2e_t0407/` 留档的 `01_list.json`–`33_final_chats.json` 脱敏回执及 `e2e_out.txt`（12 字节 `E2E_FILE_OK`）等产物，覆盖全套动作且末尾核验原 4 个历史会话完好保留。

coverage = 5 / 6

verdict: FAIL

## Round 2 (2026-12-17T05:54:47+08:00)

reviewed_scope: 84e3da96ea0a5d10

### Findings

Round 2 零新 finding

### 结论

- 前轮 finding 复核：
    - `t0407_code_f0001`（`important`）：**已消除**。`src/backend/cbrowser/agent_executor/sites/claude_download.py:126-144, 186-231` 已取消 `_find_download_trigger_ref` 对具名 `Download <other>` 按钮的 `len(dl_btns) == 1` 回退，仅在 `_open_card_for_file` 成功打开目标卡片后允许 `allow_generic_single=True` 匹配纯 `"Download"` 按钮及调用 `_trigger_sidepane_more_download`；`kind == "upload"` 且 `path` 以 `/` 开头而无直接按钮匹配时短路退出 UI 点击以交由 `_fetch_wiggle_file_bytes` 取回；`_find_dl_item` 已改为 `reversed(m_nodes)` 优先匹配 `("menuitem", "menuitemradio")`。
    - `t0407_code_f0002`（`minor`）：**已消除**。`claude_download.py:112-116` 缺省优先选取 `kind in ("output", "artifact")` 条目后再回退 `("inline_card", "drawer_file")`；`245-248` 行同时检查 `target.get("name")` 与 `dest.suffix` 是否命中 `_IMAGE_EXTS`。
    - `t0407_code_f0003`（`minor`）：**已消除**。`claude_download.py:46-54, 66-76, 148-161, 168-182, 219-229` 新增 `_click_if_present`，将 `locate_fn()` 与 `ctx.click_ref(ref)` 统一纳入 `_retry_stale` 重试体内执行，确保 `ref_stale` 后重拍快照恢复。
    - `t0407_code_f0004`（`minor`）：**已消除**。`claude_dom.py:463-487` 新增 `_close_submenu_keeping_root` 在采集 `"More models"` 后按 `Escape` 等待子菜单退出（若根菜单一并关闭则自动重开）再开启 `"Effort"`；`claude_probes.py:338, 374` 改为 `lines.slice(1).find(...)` 跳过首行名称，同时 `build_wiggle_download_js`（`712-736` 行）改用 `json.dumps` + `encodeURIComponent` 安全构造 URL。
- 本轮新发现：0 条
- 未进表的提示：
    - 文件行数提示（按降级规则不进 finding 表）：拆出 `src/backend/cbrowser/agent_executor/sites/claude_actions.py`（277 行）后，`claude_dom.py` 已从 1000 行降至 757 行（低于 800 行 `important` 阈值）；`claude_dom.py`（757 行）、`claude_probes.py`（736 行）、`claude.py`（719 行）处于实现源码 `>= 400` 提示区间；`tests/unit/test_t0407_claude_site_cli.py`（1068 行）处于测试源码 `>= 600` 提示区间（由测试评审轴覆盖）。
    - 函数圈复杂度检查：全部 `claude*.py` 通过 `uvx ruff check --select C901`（`max-complexity = 10`）且经 `max-complexity = 9` 复测均无超标函数（`All checks passed!`）。
- 总体判断：Round 1 全部 finding（含 blocking 项 `t0407_code_f0001`）已在代码与 diff 中核实消除，新拆分模块职责清晰且无新引入缺陷，全部 AC 在代码层成立，判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已核对 `src/backend/cbrowser/agent_executor/sites/builtins.py:6,36` 与 `src/backend/cbrowser/agent_executor/sites/claude.py:689-719`，`CLAUDE_ADAPTER` 正确注册别名、海外代理策略及全部 18 个动作参数 schema，走统一 `cli.py` `--profile` 门禁与 JSON 信封输出。
- AC-0002：TICK-VALID，re_verified。已核对 `claude.py:253-357, 569-600`、`claude_dom.py:317-393, 417-757`、`claude_actions.py:165-277` 与 `claude_probes.py:265-454`，登录/套餐/模型/Effort/锁定 `mode_locked`、无痕新建、会话枚举过滤与冲突/缺失诊断，以及 `--confirm` 重命名/置顶/删除与状态复核均完整实现。
- AC-0003：TICK-VALID，re_verified。已核对 `claude.py:85-220, 359-532, 603-675, 698`、`claude_actions.py:100-163` 与 `claude_probes.py:102-181, 456-570`，多标签并发锁、`tabs`/`close-tab` 保护、四态流式诊断、`send` 原样透传与 `--no-wait`/超时 `submitted_outcome_unknown` 不重试、`stop` 与 `reply` 分离结构均已实现。
- AC-0004：TICK-VALID，re_verified。已核对 `claude.py:430-448, 534-566`、`claude_actions.py:33-98` 与 `claude_download.py:57-296`，文件校验与 `/exchange` 上传预览门控、`files` 清单枚举、`download-file` 严格匹配目标文件拉取 `/exchange/downloads` 或 `wiggle_api` 并按目标/落盘扩展名校验图像魔数与非空字节均已闭环修复。
- AC-0005：TICK-VALID，re_verified。已核对 `SKILL.md`、`sites/claude.md`、`skill_guide.py`、`docs/specs/agent_executor.md`、`docs/blueprint/automation.md`、`docs/blueprint/testing.md`、`scripts/check_gate_count.py` 与 `tests/unit/test_t0386_skill_site_contract.py` 同步更新，正则检索确认生产源码/Skill/单测零个人环境硬编码残留，`md_format.py --check` 通过且 `uvx ruff check --select F,W,B,UP,C901` 全通过（单测执行结果由测试评审轴覆盖）。
- AC-0006：TICK-VALID，trust_prior。真实网页 E2E 依赖外部登录账号与浏览器沙箱环境无法在本 worktree 重跑；已逐项查验 `.scratch/e2e_t0407/` 留档的 `01_list.json`–`33_final_chats.json` 脱敏回执及 `e2e_out.txt`（12 字节 `E2E_FILE_OK`）等产物，覆盖全套动作且末尾核验原 4 个历史会话完好保留。

coverage = 5 / 6

verdict: PASS
