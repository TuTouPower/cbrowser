---
tid: "t0190"
slug: "e2e_stream_container_start_baseline"
title: "E2E stream 容器启动基线故障导致全量 E2E 大面积失败"
kind: "bug"
created_at: "2026-11-10T08:08:30+08:00"
created_at_source: "git-backfill"
status: "dropped"
delivery_mode: ""
resolution: "obsolete"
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
note: "非产品缺陷：E2E stream 启动失败根因为生产栈占用 30000/10.251 与 Docker 瞬时错误，清理环境后 t049/t050 多轮 E2E 稳定启动 stream"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：resolution=obsolete；reason=非产品缺陷：E2E stream 启动失败根因为生产栈占用 30000/10.251 与 Docker 瞬时错误，清理环境后 t049/t050 多轮 E2E 稳定启动 stream；剩余为高负载超时 flake；Docker 原始错误文本诊断缺口拆到 p059
- 迁移来源：原 p056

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
