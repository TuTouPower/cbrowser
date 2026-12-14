---
tid: "t0261"
slug: "verify_volume_subpath_daemon_semantics_locally"
title: "本地补验：真实 Engine 上验证 volume subpath daemon 语义（t080 AC-001/002/009）"
kind: "entry"
created_at: "2026-11-18T10:02:45+08:00"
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
note: "本地 OrbStack 真实 Docker 与 release 20261118212912-a0fed8e 隔离链路上完成 6/6 正负验证（missing subpath 报错不建目录、Browser/Stream subpath 与 EROFS 只读强制、UDS 重启保活、MountPlanner 逃逸零容器创建拦截），并修复 runtime 卷 gate subpath 校验及运行目录属主（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=本地 OrbStack 真实 Docker 与 release 20261118212912-a0fed8e 隔离链路上完成 6/6 正负验证（missing subpath 报错不建目录、Browser/Stream subpath 与 EROFS 只读强制、UDS 重启保活、MountPlanner 逃逸零容器创建拦截），并修复 runtime 卷 gate subpath 校验及运行目录属主
- 迁移来源：原 p127

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：本地 OrbStack 真实 Docker 与 release 20261118212912-a0fed8e 隔离链路上完成 6/6 正负验证（missing subpath 报错不建目录、Browser/Stream subpath 与 EROFS 只读强制、UDS 重启保活、MountPlanner 逃逸零容器创建拦截），并修复 runtime 卷 gate subpath 校验及运行目录属主（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p127` 已闭环（resolved）：本地 OrbStack 真实 Docker 与 release 20261118212912-a0fed8e 隔离链路上完成 6/6 正负验证（missing subpath 报错不建目录、Browser/Stream subpath 与 EROFS 只读强制、UDS 重启保活、MountPlanner 逃逸零容器创建拦截），并修复 runtime 卷 gate subpath 校验及运行目录属主（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p127 迁移
