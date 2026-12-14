---
tid: "t0375"
slug: "fix_chrome158_exporter_e2e_flush_timeout"
title: "修复 test_t0352 真机 Chrome 158 导出集成测试退出刷盘超时"
kind: "bug"
created_at: "2026-12-12T22:18:32+08:00"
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
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 复现：`tests/integration/test_t0352_chrome_exporter_e2e.py::test_real_chrome158_isolated_profile_discovery_and_extraction` 在 `main` 上因 `flush_proc.communicate(timeout=20)`（`--virtual-time-budget=2000 --dump-dom`）在 Chrome `158.0.8127.109` 打印 `Teardown watchdog expired; recording dump and terminating.` 后超时失败。
- 修复：合并为单实例 `--remote-debugging-port=0` 启动，等待页面写入并请求 `/done` 后经 CDP `Browser.close`（`DevToolsActivePort`）优雅刷盘退出，保持全部 Cookie / LocalStorage / IndexedDB / History 导出与解密断言不变。
- 验证：`env PYTHONPATH=src/backend pytest -q tests/integration/test_t0352_chrome_exporter_e2e.py` 2 passed in 19.51s（含真机 Chrome 158 用例）。
- 2026-12-12T22:19:38+08:00 | finished: draft -> done (delivery_mode=direct; base=e69134c7246d)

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
- 测试：`env PYTHONPATH=src/backend pytest -q tests/integration/test_t0352_chrome_exporter_e2e.py` 2 passed (19.51s)
- 黑盒：无（仅修复集成测试对本机真机 Chrome 158 刷盘退出的驱动方式，未改动生产导入导出逻辑）
- review：无（`delivery_mode=direct`，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 将 `tests/integration/test_t0352_chrome_exporter_e2e.py` 真机 Chrome 158 测试改为单实例经 CDP `Browser.close` 优雅退出并等待刷盘，消除原 `SIGTERM` + `--dump-dom` 二次启动触发 Chrome 158 teardown 挂起导致的 20s 超时。

### 长期文档闭环

- specs_index: not_applicable: 仅修复集成测试对 Chrome 158 无头退出的驱动逻辑，未变更任何长期产品或接口规格契约。
