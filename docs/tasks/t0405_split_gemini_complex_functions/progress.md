---
tid: "t0405"
slug: "split_gemini_complex_functions"
title: "拆分 Gemini 高复杂度函数并递减复杂度存量豁免"
kind: "entry"
created_at: "2026-12-15T18:35:25+08:00"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: ""
note: "来源 t0404 范围外拆分（用户确认另立）：t0402 Round2 code_f0013 按近似 McCabe（含 or/三元）口径仍有 9 函数 CC>=15（download_generated_image/_reply/_create_image/_ensure_gemini_ready/delete_conversation_flow/_select_chat/_scroll_for_more_chats/_send/_send_image），ruff C901 口径已 <=10 达标。t0404 已落 pyproject C901 基线与 39 文件存量豁免清单；本任务按状态机职责继续拆分高复杂度函数并逐文件递减豁免，行为须由现有 38 项靶向测试与实机链路锁定。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 通道：草稿直修（用户确认队列：测试补强类上游已在 t0404 落仓，本条纯行为保持拆分）。
- 基线与目标：按 t0402 Round 2 reviewer 近似 McCabe 口径（base 1 + if/for/while/except/三元/短路运算符/推导 if）量测，拆分前 9 函数 ≥15（峰值 24）。拆分原则：只提取无状态助手（参数校验、载荷组装、单次轮询步、定位/拉取、开对话框、复检判定），不改任何错误码、等待口径与载荷键集。
- 拆分清单：`gemini.py` 提取 `_settle_after_input`、`_completed_turn_payload`、`_resolve_selected_turn`、`_build_reply_payload`、`_validate_create_params`、`_require_generated_turn`；`gemini_dom.py` 提取 `_navigate_for_ready`、`_wait_for_composer`、`_scroll_once`、`_open_delete_dialog`、`_await_deletion_verified`（含 `_recheck_reopened`、`_sidebar_confirms_deleted`）；`gemini_download.py` 提取 `_artifact_keys`、`_make_download_clicker`、`_locate_download_button`、`_pull_and_validate_image`。拆分后四模块最大近似 CC 为 14（`_wait_sidebar_loaded`、`_scroll_for_more_chats`），全部 \<15。
- 存量豁免递减核对：Gemini 四模块自 t0404 基线起不在 39 文件豁免清单内，拆分未新增豁免、无可递减项；清单内其余文件属全仓存量，不在本条 Gemini 范围。
- 实机抽检（US-fae `#88`）：status/send/--no-wait→generating/reply --wait 正常；delete-chat 首呼 verification_failed（动画期点击未命中，复检如实报错）、次呼 deleted=true 且 select 复检 target_not_found，环境收尾于干净新对话（`.scratch/e2e_t0405/01`–`09`）。
- 2026-12-15T18:44:33+08:00 | finished: draft -> done (delivery_mode=direct; base=fa0c8332dcbf)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：靶向 `test_t0402_gemini_probes_js.py` + `test_t0402_gemini_site_cli.py` + `test_t0386_skill_site_contract.py` 45 passed；全量 `tests/unit` 783 passed / 34 subtests passed（基线不变）；近似 McCabe 口径复算四模块全部 \<15（拆分前 9 函数 ≥15、峰值 24）；`uvx ruff check src/backend` All checks passed；`md_format.py --changed --check` PASS；`git diff --check` 无输出。
- 黑盒：US-fae（`#88`）真实 Gemini 网页：status（Pro 登录）、send 同步探针回复、已有对话 `send --no-wait`→generating（turn_count 3）、`reply --wait`→completed（质数列表）、delete-chat 次呼删除成功且 select 复检 `target_not_found`、收尾 new-chat idle；证据 `.scratch/e2e_t0405/`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- Gemini 四模块 9 个高复杂度函数按职责拆分完毕（近似口径全部 \<15、ruff C901 保持达标），行为由 45 项靶向测试、全量 783 单测与实机链路锁定；无错误语义变更。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
