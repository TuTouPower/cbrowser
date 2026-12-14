---
tid: "t0354"
slug: "chrome_import_failure_injection_tests"
title: "Chrome 导入失败注入与回滚测试加固"
kind: "entry"
created_at: "2026-12-08T19:22:42+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0354_chrome_import_failure_injection_tests"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "2ef74bc035a62946cee610dbd1a4154ea9bfed04"
spec_source_sha: "2ef74bc035a62946cee610dbd1a4154ea9bfed04"
depends_on: ""
conflicts_with: ""
spec: "chrome_data_import"
note: "t0177 review test f0008/f0009 遗留：旧回滚用例非判别性、缺写中断/损坏快照/畸形 NDJSON/磁盘满失败注入"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-09T14:20:02+08:00 | promoted: draft -> todo (review_level=full)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-09T14:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0354_test_f0001|critical|已修|直接强化两条旧回滚用例：失败/取消后断言导入的 Bookmarks 不存在；抑制回滚时必失败|`tests/unit/test_t0177_chrome_import.py`|
|t0354_test_f0002|important|已修|切换失败用例补 `is_fenced=False` 与 workspace 清空断言|`tests/unit/test_t0354_chrome_import_failure_injection.py`|
|t0354_test_f0003|important|已修|切换失败改为只让 stage→target 的 `os.replace` 抛错，命中原位恢复分支并保留 sentinel|`tests/unit/test_t0354_chrome_import_failure_injection.py`|
|t0354_test_f0004|important|已修|Cookie 用例增加正确 host 计数、错误 host 拒绝与读回调用断言，拒绝“只看 bool(cookies)”|`tests/unit/test_t0354_chrome_import_failure_injection.py`|
|t0354_code_f0001|minor|已修|读回改为每批一次 `Storage.getCookies`，本地 `(domain,name,path)` 集合比对，避免 O(N×M)|`src/backend/cbrowser/next_core/chrome_import_cdp.py`|
|t0354_code_f0002|minor|已修|复用 `test_t0177_chrome_import._new_request`，删除重复 async helper|`tests/unit/test_t0354_chrome_import_failure_injection.py`|

### Round 2 (2026-12-09T14:40:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0354_test_f0005|minor|已修|畸形 NDJSON 用例补 `_fences` 为空与 workspace 清空断言|`tests/unit/test_t0354_chrome_import_failure_injection.py`|
|t0354_test_f0006|minor|已修|Cookie 读回补 name/path 负例（存储 name/path 不匹配时记 failed）|`tests/unit/test_t0354_chrome_import_failure_injection.py`|

### Round 3 (2026-12-09T14:50:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0354_test_f0007|minor|已修|补 3 条 Cookie 批量用例，断言整批仅 1 次 `Storage.getCookies` 读回|`tests/unit/test_t0354_chrome_import_failure_injection.py`|

### Round 4 (2026-12-09T14:58:00+08:00)

Round 4 零 finding（`review_code.md` 与 `review_test.md` 均 `verdict: PASS`）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：`bash scripts/run_gates.sh` 全绿（`contract` 408 passed / 1 skipped；`unit` 779 passed + 34 subtests；serial 1 passed；`integration` 30 passed；`frontend_test` 110 files / 856 passed；`design:lint` 0 error / 0 warning）
- 黑盒：无（本 task 为确定性失败注入测试；真实 Chrome 链路由 t0353 覆盖）
- review：`full` 级独立双路评审 Round 4 通过（`review_code.md` 与 `review_test.md` 均 `PASS`，`reviewed_scope` 与当前 worktree 一致；AC-0001/0002/0003 全部 TICK-VALID，coverage 3/3）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 直接强化旧回滚用例并补失败注入、切换映射与静默 Cookie 批次读回；Round 1 findings 已修

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。

- `docs/specs/chrome_data_import.md` 已登记 `t0354`；失败注入与静默 Cookie 读回纳入导入回归。
