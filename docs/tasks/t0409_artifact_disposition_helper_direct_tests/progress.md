---
tid: "t0409"
slug: "artifact_disposition_helper_direct_tests"
title: "补充 Artifact 响应头构造器直接单测覆盖"
kind: "entry"
created_at: "2026-12-21T07:29:13+08:00"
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
note: "来源 t0408 review minor t0408_gen_f0001：_attachment_content_disposition 的引号/控制字符/空白回退分支未被单测直接触达"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-21：在 `tests/unit/test_t0408_artifact_download_filename.py` 增加 `attachment_content_disposition` 直接单测，覆盖引号、反斜线、CR/LF 控制字符、全空白回退及 UTF-8 `filename*` 解码；同时将上传清洗路径用例改名为 `test_artifact_download_keeps_sanitized_metadata_safe_in_header` 准确描述覆盖面。
- 2026-12-21T09:54:44+08:00 | finished: draft -> done (delivery_mode=direct; base=a2beefa3dd62)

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
- 测试：`PYTHONPATH=src/backend:tests/fixtures .../gate_venv/bin/python -m pytest tests/unit/test_t0408_artifact_download_filename.py -q -n 0` 通过（8 passed）；`uvx ruff check tests/unit/test_t0408_artifact_download_filename.py` 通过；`python3 .repo_template/scripts/md_format.py --changed` 无改动，`git diff --check` 通过。
- 黑盒：真实 `python3 -m cbrowser.next_core.cli serve --insecure-http` 进程与临时数据根；HTTP 登录后创建环境、上传中文文件名 `中文 报告.md` 并下载，观测响应头为纯 ASCII、`filename*` 解码为 `中文 报告.md`、响应体字节一致；证据：`.scratch/e2e_t0409/live_check.log`、`.scratch/e2e_t0409/live_result.json`、`.scratch/e2e_t0409/live_server.log`、`.scratch/e2e_t0409/targeted_tests.log`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 直接覆盖响应头构造器的引号、反斜线、CR/LF 与全空白回退分支，并让上传清洗路径用例名称与覆盖面一致。

### 长期文档闭环

- 无。
