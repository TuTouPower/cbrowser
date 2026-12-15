---
tid: "t0404"
slug: "gemini_probe_coverage_and_complexity_baseline"
title: "补强 Gemini 探针 Node 场景与复杂度工具基线"
kind: "entry"
created_at: "2026-12-15T18:06:56+08:00"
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
note: "来源 t0402 Round2 双评审 minor：test_f0006 Node 场景缺禁用/隐藏 stop、隐藏横幅过滤、source-footnote；test_f0007 account/upload-preview/hydration/plus-menu 四探针无 Node 直测；test_f0008 reply error_code 仅真值断言；code_f0013 近似 McCabe 口径仍 9 函数 CC>=15 且仓内无可复算复杂度工具与阈值配置。均为非阻断，实施时不得破坏 t0402 已过审行为测试。详见 cbrowser_t0402 worktree docs/tasks/t0402_gemini_web_cli/review_code.md Round2 / review_test.md Round2。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 通道：草稿直修（用户确认队列与范围）。覆盖 t0402 Round 2 minor 中可小步闭环的三项测试补强（f0006/f0007/f0008）与复杂度工具基线（f0013 配置部分）；按 reviewer 近似口径的 9 函数拆分超出小改动准入，另立 t0405。
- Node 场景补强：status 探针新增禁用 stop、隐藏（opacity 0）stop、隐藏配额横幅被过滤场景（断言 has_stop_button=false、error_signals=[]、分类 completed）；turns 场景新增 source-footnote 剥离断言；新增 account（登录/已登出）、upload-preview（ready/spinner 计数、隐藏配额横幅忽略）、hydration-state（loading/settled）、plus-menu（icon 提取与 lock 禁用）四探针真实执行用例。stub 保真度修正：upload 图片 src 同时作为属性（选择器匹配）与 expando（complete/naturalWidth）。
- 断言收紧：reply 错误态 `error_code == "generation_failed"`（原仅真值）。
- 复杂度基线：`pyproject.toml` 新增 `[tool.ruff]`（C901、max-complexity=10）及 39 个存量文件逐文件豁免清单（基线建立时实测超限文件，随拆分递减）；Gemini 四模块未豁免且实测达标。`docs/blueprint/testing.md` 同步 unit 基线 783 并登记复算命令。
- 2026-12-15T18:35:14+08:00 | finished: draft -> done (delivery_mode=direct; base=3b7c99567b5e)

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
- 结果：全部满足（拆分项按范围确认另立 t0405）
- 测试：`test_t0402_gemini_probes_js.py` + `test_t0402_gemini_site_cli.py` + `test_t0386_skill_site_contract.py` 45 passed；全量 `tests/unit` 783 passed / 34 subtests passed（基线同步 783）；`uvx ruff check src/backend`（仓内配置）All checks passed；`md_format.py --changed --check` PASS；`git diff --check` 无输出。
- 黑盒：无生产运行时逻辑变更（测试、构建配置与文档）；以真实工具复算为载体：ruff 基线检查全绿、Node 真实执行五探针新增场景全绿，证据 `.scratch/e2e_t0404/`（`ruff_baseline.log`、`targeted.log`）；unit 全量计数由 JUnit 实测 783 后才同步基线。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- Gemini 探针 Node 直测覆盖扩至全部八个探针与过滤边角；复杂度基线落仓可复算（ruff C901=10，新代码受约束、存量 39 文件豁免递减）；unit 基线 783。近似口径 CC≥15 函数拆分遗留 t0405。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
