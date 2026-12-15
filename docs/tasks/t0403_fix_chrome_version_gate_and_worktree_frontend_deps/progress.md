---
tid: "t0403"
slug: "fix_chrome_version_gate_and_worktree_frontend_deps"
title: "修复 test_t0352 真机 Chrome 版本断言与 worktree 门禁前端依赖衔接"
kind: "bug"
created_at: "2026-12-15T17:11:35+08:00"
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
note: "来源 t0402 Round1 test review t0402_test_f0003：tests/integration/test_t0352_chrome_exporter_e2e.py:480 硬编码 startswith(158.)，宿主机 Chrome 已升 159.0.8154.59 致 integration 24/25 且 scripts/run_gates.sh 无法整体绿；worktree src/frontend 缺 node_modules 致前端 5 套件无法在 worktree 复验。须独立立项修复，不得在 t0402 越界改动。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 复现（红）：`test_real_chrome158_isolated_profile_discovery_and_extraction` 在宿主机 Chrome `159.0.8154.59` 上断言 `startswith("158.")` 失败（`.scratch/e2e_t0403/repro_red.log`）。
- 修复：断言改比对 profile `Last Version` 文件实值（导出器 `_detect_chrome_version` 同源读取，`chrome_host_snapshot.py:77`）并校验四段数字格式，与宿主机 Chrome 版本解耦。
- 前端依赖衔接：`.worktreeinclude` 登记 `/src/frontend/node_modules`，`run-begin` 的 `link_local_files` 整目录软链回主仓 worktree（`.repo_template/scripts/repo_task/worktrees.py:31`）；临时 worktree 实测：无软链时 `design:lint` 失败exit 1，软链后 `design:lint` 0 error 且 vitest 829 passed（`.scratch/e2e_t0403/wt_*.log`），随后规范移除临时 worktree。
- 2026-12-15T18:23:56+08:00 | finished: draft -> done (delivery_mode=direct; base=5170250d5637)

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
- 测试：复现红：单用例 1 failed（`159.0.8154.59` vs `158.`）；修复后单用例 1 passed、`tests/integration` 全套 25 passed、`test_t0352_chrome_host_exporter.py`+`test_t0177_chrome_import.py` 26 passed（gate venv，`PYTHONPATH=src/backend`）；`md_format.py --changed --check` PASS；`git diff --check` 无输出。
- 黑盒：真实宿主机 Chrome 端到端集成测试（启动真机 Chrome→导出 bundle→断言版本传播）转绿；临时 worktree 前端门禁：无 `node_modules` 时 `design:lint` exit 1，登记路径软链后 `design:lint` 0 error / 0 warning、vitest 104 files/829 tests passed；证据 `.scratch/e2e_t0403/`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 版本断言与宿主机 Chrome 版本解耦；`.worktreeinclude` 登记前端 `node_modules` 软链，worktree 门禁无需手工安装依赖。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
