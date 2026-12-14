---
tid: "t0271"
slug: "verify_t075_deploy_ac009_and_gpu_matrix_on_real_stack_locally"
title: "本地真实栈补验 t075 AC-009（双平台字体集隔离 Browser 中英文渲染）与 s026 GPU 能力矩阵实测"
kind: "entry"
created_at: "2026-11-18T20:20:31+08:00"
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
note: "本地隔离真实栈（cb137，release 20261119011954-9af0098）通过全部 7 项补验：双平台（143/371 字体）隔离与官方 Chrome 无头 Viewer 地址栏/中英文可读且零 Skia FATAL/零 .dmp、空目录与错平台挂载失败封闭、en-US/zh-CN CJK 开关 fc-list 与真实汉字成像对照成立、s026 双平台双 seed WebGL/WebGPU 矩阵自洽并回填报告、light/dark 跨页/重启/UI 主题切换隔离、以及含 nvidia 阻塞清单一阶前置校验的迁移与还原演练（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=本地隔离真实栈（cb137，release 20261119011954-9af0098）通过全部 7 项补验：双平台（143/371 字体）隔离与官方 Chrome 无头 Viewer 地址栏/中英文可读且零 Skia FATAL/零 .dmp、空目录与错平台挂载失败封闭、en-US/zh-CN CJK 开关 fc-list 与真实汉字成像对照成立、s026 双平台双 seed WebGL/WebGPU 矩阵自洽并回填报告、light/dark 跨页/重启/UI 主题切换隔离、以及含 nvidia 阻塞清单一阶前置校验的迁移与还原演练
- 迁移来源：原 p137

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：本地隔离真实栈（cb137，release 20261119011954-9af0098）通过全部 7 项补验：双平台（143/371 字体）隔离与官方 Chrome 无头 Viewer 地址栏/中英文可读且零 Skia FATAL/零 .dmp、空目录与错平台挂载失败封闭、en-US/zh-CN CJK 开关 fc-list 与真实汉字成像对照成立、s026 双平台双 seed WebGL/WebGPU 矩阵自洽并回填报告、light/dark 跨页/重启/UI 主题切换隔离、以及含 nvidia 阻塞清单一阶前置校验的迁移与还原演练（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p137` 已闭环（resolved）：本地隔离真实栈（cb137，release 20261119011954-9af0098）通过全部 7 项补验：双平台（143/371 字体）隔离与官方 Chrome 无头 Viewer 地址栏/中英文可读且零 Skia FATAL/零 .dmp、空目录与错平台挂载失败封闭、en-US/zh-CN CJK 开关 fc-list 与真实汉字成像对照成立、s026 双平台双 seed WebGL/WebGPU 矩阵自洽并回填报告、light/dark 跨页/重启/UI 主题切换隔离、以及含 nvidia 阻塞清单一阶前置校验的迁移与还原演练（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p137 迁移
