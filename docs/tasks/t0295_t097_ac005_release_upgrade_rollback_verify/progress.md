---
tid: "t0295"
slug: "t097_ac005_release_upgrade_rollback_verify"
title: "t097 AC-005 本地补验：旧 release 升级收敛与回退"
kind: "entry"
created_at: "2026-11-21T14:15:43+08:00"
created_at_source: "git-backfill"
status: "dropped"
delivery_mode: ""
resolution: "combined"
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
note: "transferred to t0102: 回环媒体和出口隔离修复与升级回退真机验证统一交由 t102 执行"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t102；resolution=transferred；reason=回环媒体和出口隔离修复与升级回退真机验证统一交由 t102 执行
- 暂搁：2026-11-21 本地真机补验部分完成但升级半程受阻：已核实当前运行 release 20261120232230-369d98d 确为两类 Agent 旧形状（3 Profile 共 6 个 policy-agent + 6 个 sandbox，媒体网为可路由 bridge）。尝试从当前源码构建新 release 做真实升级/回退，两次 deploy 均因 apt 源经代理 0.250.250.254:7890 返回 502 Bad Gateway 而构建失败；deploy 在任何状态变更/指针移动前中止，old release 仍为 current、16 个运行中容器未受影响，残留 API 镜像已清理。暂停等待构建网络恢复；且新拓扑媒体入口失效（d054/p164），升级半程的媒体与代理功能恢复须在 p164 实施后一并重验。
- 迁移来源：原 p161

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：待执行时填写
- 黑盒：待执行时填写
- review：待执行时填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。
