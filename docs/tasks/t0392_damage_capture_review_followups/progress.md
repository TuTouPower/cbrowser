---
tid: "t0392"
slug: "damage_capture_review_followups"
title: "t0390 双轴评审遗留：关键帧接线测试、基线代次原子性、tick 复杂度与冻结证据补强"
kind: "entry"
created_at: "2026-12-14T19:36:45+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0392_damage_capture_review_followups"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "e98234bd3ce5bb9f3dd8bf2c24c1bd20d8198026"
spec_source_sha: "e98234bd3ce5bb9f3dd8bf2c24c1bd20d8198026"
depends_on: ""
conflicts_with: ""
spec: ""
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-14T21:41:19+08:00 | promoted: draft -> todo (review_level=full)
- 基线原子性：`_baseline_lock` 串行代次检查与置位（`_reset_baseline` 与 `_capture_full_tick` 共用），reset 在锁内清 tracker，关闭检查后置位前重置落入窗口；竞态用例以读屏钩子在在途全屏拍中途注入重置，断言该拍不置 valid、下一拍全读后转有效。
- 收集阶段抽取：`_collect_damage_rects` 收敛 poll-Subtract-再 drain，`_capture_tick` 只保留回退决策与合成骨架。
- handler 路径用例：经 socketpair 真实 daemon + backend 命令发 `request_keyframe`（已启用且静止），断言下一帧全覆盖。
- 容器冒烟（`smoke.log`）：static Xvfb 读回 0、small 0.157 次全屏读回/秒、motion 15.17 帧/秒，与 t0390 最终值一致。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-14T21:48:35+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0392_test_f0001|minor|遗留|handler 用例未断言像素重构相等，双轴 PASS 后按规则旁支承接|t0397|
|t0392_test_f0002|minor|遗留|竞态用例未断言在途帧内容，双轴 PASS 后按规则旁支承接|t0397|

Round 1 代码轴零 finding（PASS）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/unit/test_t0390_damage_capture.py tests/unit/test_t0389_viewer_driven_capture.py tests/unit/test_t0391_background_rendering.py tests/unit/test_p195_surface_fullscreen_and_input.py tests/unit/test_preview_capture.py` 58 passed（含新增 handler 关键帧与竞态原子性用例）。
- 黑盒：真实 zygote 容器（绑定挂载新代码）1920×1080：static Xvfb 读回 0 字节/秒；small 0.157 次全屏读回/秒、4.97 帧/秒；motion 15.17 帧/秒，与 t0390 最终值一致。证据：`.scratch/e2e_t0392/`（smoke.log/t0392smoke.json）。
- review：Round 1 双轴 PASS（代码零 finding；测试 2 minor 断言完整性转旁支 t0397）；全部 AC TICK-VALID。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 基线代次检查与置位同锁原子化，收集阶段抽取后时序不变，handler 关键帧接线有真实路径用例。
- 遗留 minor 2 条转旁支 t0397（见 Round 1 处置表）。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
