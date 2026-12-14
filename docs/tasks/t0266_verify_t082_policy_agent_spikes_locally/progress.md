---
tid: "t0266"
slug: "verify_t082_policy_agent_spikes_locally"
title: "本地实证 t082 两项 spike：仅 NET_ADMIN 的完整策略/DNS 能力与暂停/恢复安全行为"
kind: "entry"
created_at: "2026-11-18T15:01:48+08:00"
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
note: "本地真实 Docker/nf_tables（release 20261118212912-a0fed8e）实证两项 spike：Policy Agent 仅 CAP_NET_ADMIN（CapEff=0000000000001000/NoNewPrivs=1）完成双栈策略、DNS 一致性与持久 fail_close（原 fix_ref: main / d052）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main / d052；resolution=resolved；reason=本地真实 Docker/nf_tables（release 20261118212912-a0fed8e）实证两项 spike：Policy Agent 仅 CAP_NET_ADMIN（CapEff=0000000000001000/NoNewPrivs=1）完成双栈策略、DNS 一致性与持久 fail_close；pause 瞬时冻结流量、共享 IPC 替换 Stream 与重启按 desired_state 围栏接管；已记入 d052 并更新 ADR 039
- 迁移来源：原 p132

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：本地真实 Docker/nf_tables（release 20261118212912-a0fed8e）实证两项 spike：Policy Agent 仅 CAP_NET_ADMIN（CapEff=0000000000001000/NoNewPrivs=1）完成双栈策略、DNS 一致性与持久 fail_close（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p132` 已闭环（resolved）：本地真实 Docker/nf_tables（release 20261118212912-a0fed8e）实证两项 spike：Policy Agent 仅 CAP_NET_ADMIN（CapEff=0000000000001000/NoNewPrivs=1）完成双栈策略、DNS 一致性与持久 fail_close（原 fix_ref: main / d052）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p132 迁移
