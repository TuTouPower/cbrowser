---
tid: "t0294"
slug: "t097_ac004_orbstack_media_isolation_verify"
title: "t097 AC-004 本地补验：OrbStack 真机媒体与 Stream 隔离矩阵"
kind: "entry"
created_at: "2026-11-21T14:15:43+08:00"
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
note: "2026-11-21 本地 OrbStack 实测完成：隔离矩阵（Gateway 信令、公网/局域网/宿主服务/其它 Profile/IPv6 拒绝）由 internal 拓扑成立；宿主回环 UDP 媒体入口在 internal 网桥上失效（d054），AC-004 整体不通过，回退改造登记 p164。（原 fix_ref: s028）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：闭环（resolved，2026-11-21）。真机验证由 s028 隔离最小拓扑（`docs/spikes/s0028_t097_media_topology_orbstack/report.md`）在目标 OrbStack arm64 / Docker 29.4.0 上完成，全部资源以 `probe-s028*` 前缀隔离并清理，未触碰运行中部署与 t100 worktree。
- 迁移来源：原 p160

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：2026-11-21 本地 OrbStack 实测完成：隔离矩阵（Gateway 信令、公网/局域网/宿主服务/其它 Profile/IPv6 拒绝）由 internal 拓扑成立；宿主回环 UDP 媒体入口在 internal 网桥上失效（d054），AC-004 整体不通过，回退改造登记 p164。（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p160` 已闭环（resolved）：2026-11-21 本地 OrbStack 实测完成：隔离矩阵（Gateway 信令、公网/局域网/宿主服务/其它 Profile/IPv6 拒绝）由 internal 拓扑成立；宿主回环 UDP 媒体入口在 internal 网桥上失效（d054），AC-004 整体不通过，回退改造登记 p164。（原 fix_ref: s028）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p160 迁移
