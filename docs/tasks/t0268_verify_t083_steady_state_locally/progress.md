---
tid: "t0268"
slug: "verify_t083_steady_state_locally"
title: "本地补验 t083 AC-009：4 Profile 稳态 10 分钟零 churn/exec/字体正文读取"
kind: "entry"
created_at: "2026-11-18T19:41:51+08:00"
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
note: "已于合入后代码（release 20261119011954-9af0098，并修复 scripts/steady_state_probe.py 容器发现与 --rchar 自测口径分离）在独立隔离栈 cb134 上完成真机验证：4 个隔离 Profile（2 macOS + 2 Windows）暖机后采样完整 600 s 稳态窗口（119 轮 API 轮询），policy_helper_churn_events=0、policy_agent_churn_events=0、stack_execs=0、measurement_execs=0（exec_stage_events=0）、non_probe_execs=[]、restart_count_deltas={}、lifecycle_by_container={}、font_audit_logs=[]（api rchar_delta=12,090,240 B（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=已于合入后代码（release 20261119011954-9af0098，并修复 scripts/steady_state_probe.py 容器发现与 --rchar 自测口径分离）在独立隔离栈 cb134 上完成真机验证：4 个隔离 Profile（2 macOS + 2 Windows）暖机后采样完整 600 s 稳态窗口（119 轮 API 轮询），policy_helper_churn_events=0、policy_agent_churn_events=0、stack_execs=0、measurement_execs=0（exec_stage_events=0）、non_probe_execs=[]、restart_count_deltas={}、lifecycle_by_container={}、font_audit_logs=[]（api rchar_delta=12,090,240 B；supervisor rchar_delta=586,795,287 B），实例无重启，Cookie/localStorage/DOM 与下载产物保持完整，主栈受保护 Profile #22/#23/#24/#26 无变更。
- 迁移来源：原 p134

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：已于合入后代码（release 20261119011954-9af0098，并修复 scripts/steady_state_probe.py 容器发现与 --rchar 自测口径分离）在独立隔离栈 cb134 上完成真机验证：4 个隔离 Profile（2 macOS + 2 Windows）暖机后采样完整 600 s 稳态窗口（119 轮 API 轮询），policy_helper_churn_events=0、policy_agent_churn_events=0、stack_execs=0、measurement_execs=0（exec_stage_events=0）、non_probe_execs=[]、restart_count_deltas={}、lifecycle_by_container={}、font_audit_logs=[]（api rchar_delta=12,090,240 B（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p134` 已闭环（resolved）：已于合入后代码（release 20261119011954-9af0098，并修复 scripts/steady_state_probe.py 容器发现与 --rchar 自测口径分离）在独立隔离栈 cb134 上完成真机验证：4 个隔离 Profile（2 macOS + 2 Windows）暖机后采样完整 600 s 稳态窗口（119 轮 API 轮询），policy_helper_churn_events=0、policy_agent_churn_events=0、stack_execs=0、measurement_execs=0（exec_stage_events=0）、non_probe_execs=[]、restart_count_deltas={}、lifecycle_by_container={}、font_audit_logs=[]（api rchar_delta=12,090,240 B（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p134 迁移
