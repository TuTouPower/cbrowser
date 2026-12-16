---
tid: "t0407"
slug: "claude_web_cli"
title: "新增 Claude 网页经验站点 CLI"
kind: "entry"
created_at: "2026-12-17T05:08:06+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0407_claude_web_cli"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "5fbb5349a03f1c758f94b4cb463dfe6438654454"
spec_source_sha: "5fbb5349a03f1c758f94b4cb463dfe6438654454"
depends_on: ""
conflicts_with: ""
spec: "agent_executor"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-17T05:13:48+08:00 | promoted: draft -> todo (review_level=full)
- `run-begin` 检出独立 worktree `../cbrowser_t0407`（分支 `t0407_claude_web_cli`），围绕 `https://claude.ai/` 开展正式 spike `s0038` 并沉淀 `d0067`：核实 Composer 模型/`Effort` 菜单（含 `More models` 子菜单与 `Pro`/`Max`/`Ultra` 锁定态）、会话侧边栏/页内菜单、`Files` 抽屉与 `wiggle` 接口，以及 `/exchange` 上传与 `/exchange/downloads` 拉取契约；据此消解 `task.md` 全部 `UNVERIFIED-SPIKE` 并通过 `preflight --require-verified`。
- 新增 `claude_probes.py`、`claude_dom.py`、`claude_download.py`、`claude.py`（注册至 `builtins.py`，共 18 个动作并启用 `concurrent_sessions=True`），提取公共文件头检测至 `image_headers.py` 供 Gemini/Claude 共享；同步更新 `SKILL.md`、`sites/claude.md`、`skill_guide.py`、`docs/specs/agent_executor.md`、`docs/blueprint/automation.md`、`docs/blueprint/testing.md`、`scripts/check_gate_count.py` 与 `tests/unit/test_t0386_skill_site_contract.py`。
- 实测期间定位并修复三处真实兼容细节：1）主菜单子串匹配导致 `"Sonnet 5"` 误命中 `"Sonnet 5.5"`，改为先主/子菜单精确匹配再回退子串；2）`ExecutorSession.press_key` 不支持 `"Control+a"`，重命名全选改为 JS `el.focus(); el.select()` + `Backspace`；3）`SessionError` 将 `"ref_stale"` 置于 `exc.error_code`，补全 `_is_stale_exc` 判断后复测 `delete-chat` 通过。
- Round 1 修复收口：1）`claude_download.py` 移除具名按钮单元素回退，仅对已打开卡片后未具名纯 `"Download"` 按钮开放回退；upload 路径跳过侧边栏猜点直接走 `wiggle_api`；`More options` 下拉菜单优先匹配 `menuitem`/`menuitemradio` 并倒序扫描；2）`_select_target_file` 缺省优先 `output`/`artifact`，`_validate_and_finalize` 同时校验目标文件名与 `--out` 后缀图片魔数；3）`claude_download.py` 以 `_click_if_present` 在 `_retry_stale` 内重定位 ref；4）`claude_dom.py` 采完 `"More models"` 后关闭子菜单再开 `"Effort"`，并将两处 `tierLine` 改为 `lines.slice(1).find(...)`；5）拆分 `claude_actions.py`（277 行）与 `test_t0407_claude_site_files.py`（261 行），补充 `chat-status`/`reply` 全字段/`params_schema`/多标签复用与 `Node` wiggle 下载脚本单测，基线同步调整为 `803`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-17T05:42:17+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0407_code_f0001|important|已修|移除具名按钮单元素回退，upload 跳过侧边栏直走 wiggle，未开卡不触碰侧边栏且下拉菜单倒序优先匹配 menuitem|src/backend/cbrowser/agent_executor/sites/claude_download.py:126-230|
|t0407_code_f0002|minor|已修|缺省目标优先 output/artifact 再回退 inline_card/drawer_file，同时校验目标与 dest 图片魔数|src/backend/cbrowser/agent_executor/sites/claude_download.py:109-114, 241-246|
|t0407_code_f0003|minor|已修|新增 `_click_if_present` 于 `_retry_stale` 内部重跑定位并在抽屉切换与卡片下载统一复用|src/backend/cbrowser/agent_executor/sites/claude_download.py:48-75, 215-228|
|t0407_code_f0004|minor|已修|采样 More models 后经 `_close_submenu_keeping_root` 退出子菜单再开 Effort，且两处 tierLine 改为 `lines.slice(1).find`|src/backend/cbrowser/agent_executor/sites/claude_dom.py:463-489|
|t0407_test_f0001|minor|已修|补充 `chat-status` 四态与错误字段 CLI 用例、`send` `user_prompt` 原样断言及 `reply` `--turn 0`/`--wait`/附件与错误字段断言|tests/unit/test_t0407_claude_site_cli.py:636-705|
|t0407_test_f0002|minor|已修|补充 `anthropic_claude` 别名与 `params_schema.required` 断言、多标签 `select-chat` 复用与避让生成标签、`close-tab --chat`/`last_tab_protected` 及 `pin_fails` 失败断言|tests/unit/test_t0407_claude_site_cli.py:475-496, 580-632, 768-845|
|t0407_test_f0003|minor|已修|抽取 `build_wiggle_download_js` 并在 Node 实测错峰/Files 抽屉/wiggle 下载，另拆 `test_t0407_claude_site_files.py` 覆盖错位拦截、后缀检验、侧边栏菜单优先级与 stale 重定位|tests/unit/test_t0407_claude_probes_js.py:395-445|

### Round 2 (2026-12-17T05:54:57+08:00)

Round 2 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`uvx ruff check src/backend tests/unit/test_t0407_claude_probes_js.py tests/unit/test_t0407_claude_site_files.py`（`All checks passed!`，含全部 `claude*.py` `C901 <= 10`）；`uv run --group gate pytest tests/unit/test_t0407_claude_probes_js.py tests/unit/test_t0407_claude_site_cli.py tests/unit/test_t0407_claude_site_files.py tests/unit/test_t0386_skill_site_contract.py tests/unit/test_t0402_gemini_site_cli.py tests/unit/test_repo_hygiene.py tests/unit/test_t051_generation_hygiene.py`（`71 passed in 94.05s`，含 Claude 20 项单测与 Node JS 探针、Skill 16 站点契约、Gemini 回归及卫生门禁；`tests/unit` 收集 823 用例，`scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` `unit` 基线同步由 783 调至 803）
- 黑盒：在受管隐私浏览器 `overseas_proxy` 测试环境（Free 账号）实测 `https://claude.ai/` 全 18 项动作闭环并将脱敏回执与下载产物归档 `.scratch/e2e_t0407/`（`01_list.json`–`33_final_chats.json`、`e2e_out.txt`、`e2e_split.png`、`e2e_note.txt`）：覆盖 `site list/info/schema`、`status`（`logged_in: true`、`plan: Free`）、`models`（12 模型 + 5 档 `Effort`，选中锁定模型 `Opus 5.5` 返回 `mode_locked`）、`new-chat --incognito` 与 `close-tab`、`new-chat --model "Haiku 5.5" --effort Low` + `send --no-wait` -> `chat-status`（`generating`）-> `reply --wait`（`CLAUDE_E2E_ACK`）、`chats` + `select-chat`（含未命中报 `target_not_found`）、`rename-chat` + `pin-chat`/`--unpin`、长文 `send` + `stop`（`stopped: true`、`stopped_by_user: true`）、`send-image`（识别红蓝双色图）、`send-file` + `files`（列出 `wiggle` 上传/输出与 `dom_card`）+ `download-file`（经 `exchange_downloads` 落盘 12 字节 `E2E_FILE_OK`）、多标签并发 `send`/`tabs`/`reply`/`close-tab`，以及 `delete-chat` 清理临时会话并核验原 4 个历史会话完好保留。
- review：Round 1 `code=FAIL(important 1, minor 3) / test=PASS(minor 3)` → Round 2 `code=PASS(0 new) / test=PASS(0 new)`，`review-status` 核验 `overall=PASS`、`review_scope=ok`、`ac_review=ok`
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 新增内置 Claude 网页站点适配器 `claude`（`claude.py` / `claude_dom.py` / `claude_actions.py` / `claude_download.py` / `claude_probes.py`，复用了抽取自 `image_headers.py` 的图像检测并注册至 `builtins.py`），实现 18 项 CLI 子命令、并发多标签锁、模型/`Effort`/付费锁定拦截（`mode_locked`）、`/exchange` 上传校验与 `Files`/Artifact 下载闭环。
- 同步更新 `SKILL.md`、`sites/claude.md`、`skill_guide.py`、`docs/specs/agent_executor.md`、`docs/blueprint/automation.md`、`docs/blueprint/testing.md`、`scripts/check_gate_count.py`（`unit` 基线 `783 -> 803`）与 `test_t0386_skill_site_contract.py`；新增 `s0038` / `d0067` 并完成 20 项 `t0407` 单测、71 项靶向回归、Ruff `C901 <= 10` 及真实代理账号端到端实测（零未闭环遗留项）。

### 长期文档闭环

- `spec: "agent_executor"` 对应 [`docs/specs/agent_executor.md`](../../specs/agent_executor.md) 及 [`docs/blueprint/automation.md`](../../blueprint/automation.md)、[`docs/blueprint/testing.md`](../../blueprint/testing.md) 均已同步更新；正式 spike [`s0038`](../../spikes/s0038_claude_web_contract_probe/report.md) 结论已固化为 [`d0067`](../../findings/d0067_claude_web_ui_contract.md) 并在本 task 直接落地采纳（无额外遗留 follow-up task）。
