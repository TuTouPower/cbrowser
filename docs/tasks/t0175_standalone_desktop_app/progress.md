---
tid: "t0175"
slug: "standalone_desktop_app"
title: "打包为独立桌面应用（应用目录符号链接安装与容器数据迁移）"
kind: "entry"
created_at: "2026-11-05T02:58:12+08:00"
created_at_source: "git-backfill"
status: "todo"
delivery_mode: ""
resolution: ""
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
note: "用户 2026-12-08 要求立项：桌面端打包、应用目录符号链接安装、容器数据迁移与 OMS 电脑操控端到端验收"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：不办
- 暂搁：用户指定暂搁：当前只做 Docker 版，独立应用以后再立项
- 迁移来源：原 p041
- 2026-12-08T13:44:06+08:00 | revived: parked -> draft; note=用户 2026-12-08 要求立项：桌面端打包、应用目录符号链接安装、容器数据迁移与 OMS 电脑操控端到端验收
- 2026-12-08T13:45:32+08:00 | promoted: draft -> todo (review_level=full)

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
