# Task review t0407（reviewer_focus: 测试）

- task：`t0407_claude_web_cli`
- spec：`docs/tasks/t0407_claude_web_cli/task.md`
- diff_anchor：`5fbb5349a03f1c758f94b4cb463dfe6438654454`
- target：`git diff 5fbb5349a03f1c758f94b4cb463dfe6438654454`
- round：1
- reviewed_at：2026-12-17T05:40:42+08:00

reviewed_scope: 4bec40725cfce62c

## Findings

### t0407_test_f0001 - `chat-status` 缺 CLI 级单测且 `send` / `reply` 缺少原样回显、分字段与错误态单测断言

- 严重度：minor
- 锚点：AC-0003（`chat-status` 区分四态、`send` 原样透传 `--prompt`、`reply` 分离返回 `user_prompt`/`reply`/`thinking`/`turn_statuses`/附件与错误信息）
- 位置：`tests/unit/test_t0407_claude_site_cli.py:489, 495, 616-645, 840-844`；`src/backend/cbrowser/agent_executor/sites/claude.py:357-359, 466-529`
- 问题：
    1. 测试文件顶部注释声明覆盖全部 18 个动作，但 `chat-status` 仅出现在 `schema claude` 动作列表断言（`489`、`495` 行），`run_site_command(["claude", "chat-status", ...])` 在全文件零调用（分类器 `classify_chat_status` 四态已由 `541-545` 行、`_JS_STATUS_PROBE` 已由 `tests/unit/test_t0407_claude_probes_js.py:295-335`、实机 CLI 已由 `.scratch/e2e_t0407/11_chat_status.json` 分别覆盖，故不阻断）。
    2. `test_send_stop_reply_and_timeout_no_retry`（`619-634` 行）发送含换行文本 `prompt = "Line1\nLine2 verbatim"` 后未断言 `out["data"]["user_prompt"] == prompt`；`reply` CLI 单测仅检查 `--all` 下的 `stopped_by_user`/`len(turns)`（`631-633` 行）与空会话 `target_not_found`（`842` 行），未断言 `reply` 输出的 `user_prompt`、`reply`、`thinking`、`turn_statuses`、`uploaded_files`、`artifacts`、`error_code`/`error_message`，亦未覆盖 `reply --turn` 与 `reply --wait`。
- 建议：
    - 补充 `claude chat-status` CLI 单测覆盖 `idle`/`generating`/`completed`/`error` 与 `--chat` 参数；在 `send` 与 `reply` 用例中补全 `user_prompt` 原样回显、`thinking`/`turn_statuses`/`artifacts`、`--turn`/`--wait` 及 `state == "error"` 错误字段断言。

### t0407_test_f0002 - `schema` 参数细节、`select-chat` 多标签复用与 `close-tab` 末标签/`--chat` 子分支未触达

- 严重度：minor
- 锚点：AC-0001（`schema claude` 参数 schema 与别名）、AC-0002（`new-chat --temp`、`chats --limit`、`select-chat` 优先复用已开标签、`pin-chat` 复核失败）、AC-0003（`close-tab` 末标签保护与 `--chat` 定位）
- 位置：`tests/unit/test_t0407_claude_site_cli.py:146, 475-496, 587-610, 705-757`；`src/backend/cbrowser/agent_executor/sites/claude_dom.py:361-400, 956-973`；`src/backend/cbrowser/agent_executor/sites/claude.py:650-672`
- 问题：
    1. `test_claude_registered_in_registry_and_schema`（`475-496` 行）仅核对 18 个动作名与 `read`/`write` 级别，未校验别名 `anthropic_claude` 解析及关键动作的 `params_schema` 属性/必填项（如 `select-chat.required == ["chat"]`、`rename-chat.required == ["title"]`、`send.required == ["prompt"]`、`download-file.required == ["out"]`）。
    2. `MultiTabClaudeSession`（`705-757` 行）与 `ParallelTabSession`（`874-977` 行）未运行 `select-chat`，使 `ensure_chat_target` 复用已开标签（`_find_tab_for_chat`）及不中断生成中标签（`_should_open_new_tab_for_chat`）缺少单测；`MultiTabClaudeSession.close_target`（`735-741` 行）仅模拟 `user_tab_protected` 未模拟 `last_tab_protected`，且 `close-tab --chat`、`chats --limit`、`new-chat --temp` 与 `FakeClaudeSession.pin_fails`（`146` 行已定义未赋值）均未在单测触发。
- 建议：
    - 补充 `anthropic_claude` 与核心 `params_schema` 必填项断言，并在多标签测试夹具中补齐 `select-chat` 复用已开标签/避让生成中标签、末标签保护、`close-tab --chat` 与 `pin_fails` 失败用例。

### t0407_test_f0003 - JS 探针未覆盖可见错误横幅、`Files` 抽屉 DOM 兜底及内联 Wiggle 下载脚本

- 严重度：minor
- 锚点：AC-0003（`error` DOM 信号采集）、AC-0004（`Files` 抽屉与下载兜底）
- 位置：`tests/unit/test_t0407_claude_probes_js.py:295-389`；`tests/unit/test_t0407_claude_site_cli.py:451-452`；`src/backend/cbrowser/agent_executor/sites/claude_download.py:41-66, 142-201, 204-229`
- 问题：
    1. `tests/unit/test_t0407_claude_probes_js.py` 在 `_JS_STATUS_PROBE` 中仅测试了隐藏错误容器（`display: "none"`）被忽略（`329-334` 行），未在 Node 验证可见 `[data-testid="failed-send-status-region"]`/`[role="alert"]` 被 `_JS_STATUS_PROBE` 与 `_JS_UPLOAD_PREVIEW` 采集，也未覆盖 `_JS_FILES_PROBE` 的 `[data-chat-files-list]` 与 `dom_card` 纯 DOM 兜底分支（实机 `dom_card` 已在 `.scratch/e2e_t0407/24_files.json` 验证）。
    2. `claude_download.py:204-229` 的内联 JS `__CLAUDE_WIGGLE_DOWNLOAD__` 未纳入 `claude_probes.py`，在 `FakeClaudeSession.extract`（`451-452` 行）中直接返回模拟值而无 Node 执行校验；`list_session_files` 展开 `Files` 抽屉及 `_try_ui_download` 的 `_open_card_for_file`/`_trigger_sidepane_more_download` 兜底分支亦未在单测触达。
- 建议：
    - 在 `tests/unit/test_t0407_claude_probes_js.py` 补充可见错误横幅与 `Files` 抽屉/内联卡 DOM 场景，按需抽取或直测 wiggle 下载脚本及侧边栏 `More options` 下载回退分支。

## 结论

- 改测方向复核：唯一修改既有测试文件 `tests/unit/test_t0386_skill_site_contract.py` 的两处改动均严格对应 spec 契约——内置站点总数断言由 `15` 同步增至 `16`（`46` 行），并将本次测试环境名加入 `BANNED_PATTERNS` 去硬编码守卫（`25` 行），无「迁就实现」的改测或断言弱化。危险模式扫描中：`test_t0407_claude_probes_js.py`（5 项）、`test_t0407_claude_site_cli.py`（10 项）与 `test_t0386_skill_site_contract.py` 无恒真断言、无删减/注释断言、无 `# type: ignore`/`# noqa` 静默错误、无 `if ...: assert` 条件跳过，也未越界 mock 自身核心状态机（唯一 `pytest.skip` 为 `node` 缺失防护且当前环境 `node` 26.13.0 实跑全过）；同时以 `tests/unit/test_t0407_claude_probes_js.py` 实跑了 `claude_probes.py` 全部 9 条 JS 探针，补齐了 `FakeClaudeSession` 对 `__CLAUDE_*__` 短路的覆盖。
- 本轮新发现：3 条（均为 `minor`：`t0407_test_f0001`–`f0003`；0 条 `critical` / `important`）。
- 未进表的提示：
    - `.scratch/e2e_t0407/` 黑盒实测证据交叉核查：`01_list.json`–`33_final_chats.json` 完整覆盖 16 站点注册、`claude` 18 项子命令、Free 套餐 `models` 12 模型 + 5 档 `Effort` 及 `Opus 5.5` 返回 `mode_locked`、`new-chat --incognito` 与 `--model "Haiku 5.5" --effort Low`、`send --no-wait` → `chat-status`（`generating`）→ `reply --wait`（`CLAUDE_E2E_ACK`）、`chats`/`select-chat`/`target_not_found`、`rename-chat`/`pin-chat`/`--unpin`、长响应 `send` + `stop`（`stopped_by_user: true`）、`send-image`（`e2e_split.png` 实测为 32x32 RGBA PNG，模型准确识别红蓝分割）、`send-file`（`e2e_note.txt` 含 `TOKEN_E2E=987654` 生成下载 `e2e_out.txt`）、`files` + `download-file`（`.scratch/e2e_t0407/e2e_out.txt` 实测 12 字节且 SHA-256 `5b8883f7a845e2086ee6326a6b614665db85a167403f8d7cfb01555b65e021c8` 与 `25_download_file.json` 一致）、双标签并发 `send`/`tabs`/`reply`/`close-tab` 及 3 个临时会话 `delete-chat` 清理后 `33_final_chats.json` 仅余原 4 条脱敏 `<user_chat>` 历史会话。账号、历史标题与本地家目录已脱敏（`<redacted>`/`<user_chat>`/`<home>`），证据真实一致。
    - 门禁基线与卫生守卫：`scripts/check_gate_count.py:13` 与 `docs/blueprint/testing.md:53` 的 `unit` 最小用例数基线均由 `783` 同步调至 `798`（与 AST 盘点新增 `5 + 10 = 15` 项单测完全一致）；`pyproject.toml` 未给 `claude*.py` 放宽 `C901 <= 10`；只读扫描全部新增与改动源码/文档/单测均未检出测试环境名或 `prf_...` ID 硬编码泄漏。
    - 并发审查边界说明：按本次只读/轻量边界未并发重跑 `test_t0407_claude_site_cli.py`、全量 `tests/unit` 或 `uvx ruff check`，已通过重跑 `tests/unit/test_t0407_claude_probes_js.py`（5 passed in 0.57s）、只读执行 `tests/unit/test_t0386_skill_site_contract.py` 静态断言及全量源码/AST 核查确认。
- 总体判断：6 项 AC 均具备真实可信的测试或实机黑盒证据支撑且无未解决 blocking finding，仅有 3 条覆盖扩展建议类 `minor` finding，本轮评审判 PASS（后续可在 `progress.md` 处置表转遗留草稿或顺手补全，无需为 `minor` 改动破坏已审范围）。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已查证 `tests/unit/test_t0407_claude_site_cli.py` 注册/schema/门禁断言并只读运行 `load_registry` 核验 `claude`（aliases=`claude_ai`/`anthropic_claude`、`overseas_proxy`、18 动作）及 `tests/unit/test_t0386_skill_site_contract.py` 静态合约检查。
- AC-0002：TICK-VALID，re_verified。已查证 `tests/unit/test_t0407_claude_site_cli.py` 对 `status`/`models`/`mode_locked`/`new-chat`/`chats`/`select-chat`/`rename-chat`/`pin-chat`/`delete-chat` 与 `verification_failed` 断言，并重跑 `tests/unit/test_t0407_claude_probes_js.py`（5 passed in 0.57s）实测账号、模型菜单与会话探针 JS。
- AC-0003：TICK-VALID，re_verified。已查证 `tests/unit/test_t0407_claude_site_cli.py` 对 `tabs`/`close-tab`/并发多标签并行等待、`send`/`stop`/`submitted_outcome_unknown` 不重试与 `classify_chat_status` 四态断言，并重跑 `tests/unit/test_t0407_claude_probes_js.py`（5 passed）实测流式与轮次分离 JS 探针（`chat-status` CLI/部分 `reply` 断言扩展记 `minor` `t0407_test_f0001`）。
- AC-0004：TICK-VALID，re_verified。已查证 `tests/unit/test_t0407_claude_site_cli.py` 对图片格式校验、空文件/上传超时、单/多附件上传、`files` 与 `download-file`（`exchange_downloads`/`wiggle_api`/魔数校验清理）断言，并重跑 `tests/unit/test_t0407_claude_probes_js.py`（5 passed）实测上传预览与 `Files` JS 探针。
- AC-0005：TICK-VALID，re_verified。已只读运行 `tests/unit/test_t0386_skill_site_contract.py` 全部静态合约与去硬编码断言，重跑 `tests/unit/test_t0407_claude_probes_js.py`（5 passed），并核对 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` 基线 `783 -> 798` 精确对应新增 15 个单测（未并发重跑 CLI 全量套件与 `ruff`）。
- AC-0006：TICK-VALID，trust_prior。依赖实施侧留档 `.scratch/e2e_t0407/`（`01_list.json`–`33_final_chats.json`、`e2e_split.png`、`e2e_note.txt` 与 12 字节 `e2e_out.txt` SHA-256 核对一致，末尾核验仅余原 4 条历史会话），未在本轮重连真实测试环境与外部站点。

coverage = 5 / 6

verdict: PASS

## Round 2 (2026-12-17T05:54:57+08:00)

reviewed_scope: 84e3da96ea0a5d10

## Findings

Round 2 零新 finding。

## 结论

- 前轮 finding 复核：
    - `t0407_test_f0001`（minor）：已消除。`tests/unit/test_t0407_claude_site_cli.py:636-698` 新增 `chat-status` 四态（`idle` / `generating` / `completed` / `error`，含 `error_code` / `error_message` 与 `--chat` 参数）CLI 单测，补全 `send --no-wait` 对多行 `user_prompt` 的原样回显断言（`651`、`667` 行），并在 `reply --chat ... --turn 0 --wait` 与错误态 `reply` 用例中逐字段断言 `user_prompt`、`reply`、`thinking`、`turn_statuses`、`uploaded_files`、`artifacts` 与 `error_code`/`error_message`（`670-698` 行）。
    - `t0407_test_f0002`（minor）：已消除。`tests/unit/test_t0407_claude_site_cli.py:481, 494-497` 补充 `anthropic_claude` 别名解析及 `select-chat`/`rename-chat`/`send`/`download-file` 的 `params_schema.required` 断言；`592-597, 624-630` 补齐 `new-chat --temp`、`chats --limit 2` 与 `pin_fails -> verification_failed`；`768-848` 在 `MultiTabClaudeSession` 补充 `select-chat` 复用已开标签且不中断生成中标签（`817-832` 行）、`close-tab --chat`（`841-842` 行）及 `last_tab_protected` 末标签保护（`804-805, 845-847` 行）。
    - `t0407_test_f0003`（minor）：已消除。`src/backend/cbrowser/agent_executor/sites/claude_probes.py:712-736` 抽取 `build_wiggle_download_js`，并在 `tests/unit/test_t0407_claude_probes_js.py:395-445` 新增 Node 实测覆盖可见错误横幅（`_JS_STATUS_PROBE` 与 `_JS_UPLOAD_PREVIEW`）、`Files` 抽屉与内联卡 DOM 兜底（`_JS_FILES_PROBE`）及 `build_wiggle_download_js` 真实 `fetch`/`arrayBuffer`/`btoa` 流程；同时新增 `tests/unit/test_t0407_claude_site_files.py`（4 项单测，结合 `claude_probes.py:264`）覆盖防误点错位拦截、目标/目标文件后缀双魔数校验、`Files` 抽屉切换、`More options` 菜单项优先级、`ref_stale` 重试及子菜单关闭竞态。
- 改测方向复核：无「迁就实现」的改测。既有 `tests/unit/test_t0386_skill_site_contract.py` 维持 Round 1 合法变更（16 站点计数与 `US-zkc` 禁词正则）；本轮新增与拆分测试全部围绕行为契约收紧断言并锁定 Round 1 代码轴修复（`claude_download.py` 防错位/魔数/`ref_stale` 与 `claude_dom.py`/`claude_probes.py` 子菜单关闭与 `tier_hint`），`scripts/check_gate_count.py:13` 与 `docs/blueprint/testing.md:53` 的 `unit` 基线同步由 `783` 增至 `803`（精确匹配 `6 + 10 + 4 = 20` 项新增单测，无调低阈值）。危险模式扫描：`test_t0407_claude_probes_js.py`（6 项）、`test_t0407_claude_site_files.py`（4 项）、`test_t0407_claude_site_cli.py`（10 项）与 `test_t0386_skill_site_contract.py` 无恒真断言、删减/注释断言、静默错误或条件跳过弱化（`test_t0407_claude_site_files.py:232` 的 `assert self.stale_polls == 0` 位于点击 `trig-effort` 分支内作前置不变量守卫且确被触发）；轻量重跑 `tests/unit/test_t0407_claude_probes_js.py` + `tests/unit/test_t0407_claude_site_files.py` 共 `10 passed in 1.55s`（无跳过），只读执行 `test_t0386_skill_site_contract.py` 静态断言与 `test_repo_hygiene` 路径泄漏检查全过。
- 本轮新发现：0 条
- 未进表的提示：
    - Round 2 拆分出的 `src/backend/cbrowser/agent_executor/sites/claude_actions.py` 与 `tests/unit/test_t0407_claude_site_files.py` 均已纳入 `git add -N` 与仓库卫生只读检查，未见个人环境或本机路径泄漏；`test_t0407_claude_site_cli.py`（10 项）与全量 `tests/unit`、`uvx ruff check` 遵守并发审查边界未在 worktree 并发重跑，已做完整代码/AST 与前轮修复差分复核。
    - `.scratch/e2e_t0407/` 实机证据在 Round 1 已完整核验（本次仅改动代码与单测侧补强且不改变既有 18 项契约），结论沿用。
- 总体判断：Round 1 全部 3 条 `minor` 已消除且锁定了代码轴修复，零新 finding，AC-0001 至 AC-0006 打勾均成立，本轮判 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已复核 `tests/unit/test_t0407_claude_site_cli.py:475-522`（含新增 `anthropic_claude` 与 `params_schema.required` 断言）及只读运行 `tests/unit/test_t0386_skill_site_contract.py` 静态合约检查，16 站点注册与门禁契约成立。
- AC-0002：TICK-VALID，re_verified。已复核 `tests/unit/test_t0407_claude_site_cli.py:553-634, 768-848`（含 `--temp`、`--limit`、`pin_fails`、`select-chat` 多标签复用与 `tier_hint` 收紧）并重跑 `tests/unit/test_t0407_claude_probes_js.py` + `tests/unit/test_t0407_claude_site_files.py`（10 passed in 1.55s）。
- AC-0003：TICK-VALID，re_verified。已复核 `tests/unit/test_t0407_claude_site_cli.py:636-708, 768-848, 962-1068` 补全的 `chat-status` 四态与错误态 CLI、`send` 原样 `user_prompt`、`reply` 全字段/`--turn`/`--wait`/`error` 及 `close-tab --chat`/末标签保护断言，并重跑 `tests/unit/test_t0407_claude_probes_js.py`（含可见错误横幅，6 passed）。
- AC-0004：TICK-VALID，re_verified。已重跑 `tests/unit/test_t0407_claude_probes_js.py` + `tests/unit/test_t0407_claude_site_files.py`（10 passed in 1.55s），实测验证上传错误横幅、`Files` 抽屉/内联卡 DOM、`build_wiggle_download_js`、防误点拦截、目标与 `--out` 双后缀魔数检验、`More options` 优先级与 `ref_stale` 恢复。
- AC-0005：TICK-VALID，re_verified。已只读复跑 `tests/unit/test_t0386_skill_site_contract.py` 静态合约与 `test_repo_hygiene` 路径泄漏检查，重跑 `test_t0407_claude_probes_js.py` + `test_t0407_claude_site_files.py`（10 passed），并核对 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` `unit` 基线同步至 `803`（精确匹配 `783 + 20`；未并发重跑 `test_t0407_claude_site_cli.py` 与 `ruff`）。
- AC-0006：TICK-VALID，trust_prior。沿用 Round 1 对 `.scratch/e2e_t0407/`（`01_list.json`–`33_final_chats.json`、`e2e_split.png`、`e2e_note.txt` 与 12 字节 `e2e_out.txt` SHA-256 一致、末尾仅余原 4 条历史会话）实机黑盒证据的核查结论，未重连真实外部服务。

coverage = 5 / 6

verdict: PASS
