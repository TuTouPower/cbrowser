---
tid: "t0142"
slug: "stream_agent_selkies_resume"
title: "Agent 隧道重连未触发 Selkies 官方 RESUMED"
kind: "entry"
created_at: "2026-11-01T06:42:31+08:00"
created_at_source: "git-backfill"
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
note: "p008: Stream Agent 在 viewer 隧道关闭/Gateway 断线后保留 upstream 至 10s resume 窗口，同 tab_id/resume_key 重连由 Selkies RESUMED 接管"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：871ac3b；resolution=resolved；reason=p008: Stream Agent 在 viewer 隧道关闭/Gateway 断线后保留 upstream 至 10s resume 窗口，同 tab_id/resume_key 重连由 Selkies RESUMED 接管；新增 tests/unit/test_stream_resume.py 与 d025
- 迁移来源：原 p008

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：p008: Stream Agent 在 viewer 隧道关闭/Gateway 断线后保留 upstream 至 10s resume 窗口，同 tab_id/resume_key 重连由 Selkies RESUMED 接管（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p008` 已闭环（resolved）：p008: Stream Agent 在 viewer 隧道关闭/Gateway 断线后保留 upstream 至 10s resume 窗口，同 tab_id/resume_key 重连由 Selkies RESUMED 接管

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p008 迁移
