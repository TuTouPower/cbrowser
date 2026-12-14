---
tid: "t0329"
slug: "single_core_surface_fullscreen_and_input_broken"
title: "单核原生画布未铺满全屏且远程浏览器点击交互失效"
kind: "bug"
created_at: "2026-12-04T15:54:37+08:00"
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
note: "统一 ProfileRecord/HardwareProfile/Xvfb/Canvas 分辨率真源与窗口初始最大化几何（保留独立弹窗几何），改为沙箱内 libXtst 全桌面 X11 输入并辅以 Unicode KeySym 与活跃页 CDP 兜底，为 UDS 控制通道补齐写锁与 req_id 多路复用并通过单测与前端单测验证（原 fix_ref: a8c7c1d）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：a8c7c1d；resolution=resolved；reason=统一 ProfileRecord/HardwareProfile/Xvfb/Canvas 分辨率真源与窗口初始最大化几何（保留独立弹窗几何），改为沙箱内 libXtst 全桌面 X11 输入并辅以 Unicode KeySym 与活跃页 CDP 兜底，为 UDS 控制通道补齐写锁与 req_id 多路复用并通过单测与前端单测验证
- 迁移来源：原 p195

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：统一 ProfileRecord/HardwareProfile/Xvfb/Canvas 分辨率真源与窗口初始最大化几何（保留独立弹窗几何），改为沙箱内 libXtst 全桌面 X11 输入并辅以 Unicode KeySym 与活跃页 CDP 兜底，为 UDS 控制通道补齐写锁与 req_id 多路复用并通过单测与前端单测验证（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p195` 已闭环（resolved）：统一 ProfileRecord/HardwareProfile/Xvfb/Canvas 分辨率真源与窗口初始最大化几何（保留独立弹窗几何），改为沙箱内 libXtst 全桌面 X11 输入并辅以 Unicode KeySym 与活跃页 CDP 兜底，为 UDS 控制通道补齐写锁与 req_id 多路复用并通过单测与前端单测验证（原 fix_ref: a8c7c1d）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p195 迁移
