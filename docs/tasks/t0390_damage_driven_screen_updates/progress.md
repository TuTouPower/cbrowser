---
tid: "t0390"
slug: "damage_driven_screen_updates"
title: "观看时按画面变化区域采集，消除静止全屏扫描"
kind: "entry"
created_at: "2026-12-14T18:24:50+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0390_damage_driven_screen_updates"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "788fc1455580552dc55073a9cb20d296323c49b0"
spec_source_sha: "d1119eb260018c526b057298d85131c7ab243428"
depends_on: ""
conflicts_with: "t0389"
spec: "webrtc_remote_display"
note: "P0，独立验证静止和局部更新开销"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- Spike s0034/d0061：根窗口 RawRectangles XDamage 以根坐标上报托管子窗口绘制；先 Subtract 后读屏再轮询的时序经实测不丢读中变化；子矩形 XGetImage 读回正确。改造前基线（真实容器，t0389 代码）：static guest CPU 30.84%、15.25 次全屏读回/秒；small 29.96%、15.50 次/秒；motion 15.37 帧/秒。
- 设计：每拍 poll（≤40ms 收集窗）→有事件时 Subtract 并立即再 drain → 展开至分块网格收集受影响分块 → 按行连续 run 分组区域读回 + `TileDiffTracker.diff_region_rgba` 仅比对受影响分块；受影响分块过半或 DAMAGE 不可用/无 poll 接口回退整屏差量；基线重置（enable/keyframe/新连接）后首拍整屏关键帧。轮询的 XPending/XNextEvent 与全部读屏同受同一 `_read_lock` 串行（含预览线程）。
- Round 1 修复：回退节拍以实际 `damage_available` 为准（不可用时基线永不置位、保持 1/25 秒节拍，poll 运行期失效即清基线）；基线代次计数器防重置与在途全屏拍竞态；tile run 分组替代单包围盒读回并抽纯函数 `_damage_tiles`/`_tile_run_rects` 降圈复杂度；补已启用关键帧/跨块精确 run/Subtract 次数/回退节拍回归；spike 文档证据引用订正（版本与 unmap 事件指第一轮日志、删除 CRC 兜底表述）；motion 停止冻结后整帧像素不一致 0（supplementary_freeze.json）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-14T19:28:10+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0390_code_f0001|important|已修|基线置位与节拍改以实际 damage_available 为准，poll 失效清基线走全屏拍|guest_daemon.py pacing/full_tick; test_t0390 fallback|
|t0390_code_f0002|minor|已修|按行连续 tile run 分组多次区域读回替代单包围盒|guest_daemon.py `_tile_run_rects`; test_t0390 edge/multi+cross|
|t0390_code_f0003|minor|已修|基线代次计数，拍内代次未变才置 valid|guest_daemon.py `_baseline_generation`|
|t0390_code_f0004|minor|已修|抽 `_damage_tiles`/`_tile_run_rects` 纯函数，主流程保留时序骨架|guest_daemon.py|
|t0390_test_f0001|minor|已修|已启用静止显式重置关键帧全覆盖用例|test_t0390 keyframe_while_enabled|
|t0390_test_f0002|minor|已修|跨块精确 run 与多矩形精确读回断言|test_t0390 cross/edge|
|t0390_test_f0003|minor|已修|fake 记录 subtract 次数，非空拍恰一次/空拍零次断言|test_t0390 fake+static/small|
|t0390_test_f0004|minor|已修|evidence 明示 guest 进程 CPU 口径与基线单窗边界|`.scratch/e2e_t0390/evidence.md`|
|t0390_test_f0005|minor|已修|motion 停止冻结后整帧不一致像素 0 实测|supplementary_freeze.json|
|t0390_test_f0006|minor|已修|版本/unmap 引用指第一轮日志，删除 CRC 兜底表述|report.md/d0061|

### Round 2 (2026-12-14T19:36:07+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0390_code_f0005|minor|遗留|检查-置位非原子残余窗口收窄至字节码间隔，双轴 PASS 后按规则旁支承接|t0392|
|t0390_code_f0006|minor|遗留|采集拍函数复杂度 15 达阈值，随同旁支一并抽收集阶段|t0392|
|t0390_test_f0007|minor|遗留|已启用关键帧仅直调重置方法覆盖，未经 handler 接线|t0392|
|t0390_test_f0008|minor|遗留|冻结证据经全窗填充收敛，敏感度残余|t0392|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/unit/test_t0390_damage_capture.py` 8 passed（静止零读屏/小区域仅相交分块且像素等于参考/跨块精确 run/边缘与多矩形 run/读中再脏次拍收敛/已启用关键帧全帧/DAMAGE 不可用回退整屏且保持节拍/Subtract 次数）；回归 test_t0389（15）、test_p195、test_preview_capture 通过；全量 `tests/unit tests/integration` 720 passed（gate_venv python，round 1 基线）。
- 黑盒：真实 zygote 容器（绑定挂载新代码）1920×1080 Xvfb + X11 动画窗三场景，经真实 backend 控制通道驱动：static guest CPU 中位数 1.94%（基线 30.84%，降 93.7%；口径为 guest 进程 CPU，基线每场景 1 窗）、Xvfb 读回 0 字节/秒；small 读回 1.30MB/s（基线 128.6MB/s，降 99.0%）、约 5 帧/秒；motion 14.6–14.9 帧/秒（基线 15.37 的 95%+），停止冻结后重构屏与独立预览整帧不一致像素 0；keyframe+差量帧客户端重构与独立预览 5 采样点像素全等。证据：`.scratch/e2e_t0390/`（baseline.json/final.json/supplementary_pixel.json/supplementary_freeze.json/evidence.md、spike_probe2.log）。
- review：Round 1 代码 FAIL（1 important 回退节拍）/测试 PASS（6 minor）→ 修复后 Round 2 双轴 PASS（代码 2 minor、测试 2 minor 收窄残余）；全部 AC TICK-VALID。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 观看期采集改为 XDamage 事件驱动：静止零读屏、局部变化仅区域读回受影响分块、读中再脏次拍收敛、扩展不可用整屏差量回退且节拍不变。
- 遗留 minor 4 条转旁支 t0392（见 Round 2 处置表）。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
