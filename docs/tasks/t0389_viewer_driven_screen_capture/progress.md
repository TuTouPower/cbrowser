---
tid: "t0389"
slug: "viewer_driven_screen_capture"
title: "无人观看时停止持续抓屏，保留常驻浏览器与自动化"
kind: "bug"
created_at: "2026-12-14T18:24:49+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0389_viewer_driven_screen_capture"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "51fb30885dbec049d66c7b23ed7d6ad86cc7229f"
spec_source_sha: "51fb30885dbec049d66c7b23ed7d6ad86cc7229f"
depends_on: ""
conflicts_with: "t0390"
spec: "webrtc_remote_display,runtime_lifecycle"
note: "P0，保留所有现有休眠设置"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 根因（d0060 复核）：guest `_capture_loop` 仅以 core 常驻控制连接（`_clients`）为门控持续读屏/差量，core 侧查看器计数从未回传停采信号。
- 设计：guest 默认停采，`capture_demand` 开启即重置差量基线（完整首帧），`request_keyframe` 亦视为观看需求；`capture_preview` 改为强制一次性新鲜读屏且不开启循环。coordinator `set_viewer_count` 为观看需求权威：>0 取消回收并开启采集，归零后 30 秒宽限（可注入）回传停采，代次+实例句柄校验使过期回调查失效；停采不触碰沙箱生命周期。Docker backend 新增 `set_capture_demand` 命令通道。
- 旧测试处置：p195 UDS 并发测试仅在 arrange 增加 `request_keyframe` 显式需求（断言未改），其余断言原样保留。
- Round 1 评审修复：握手期断开泄漏（attach 起点纳入 try/finally，任何退出路径 detach+回传计数）；预览与采集并发读同一 X11 Display（`X11FramebufferReader` 加锁串行全部读屏）；停采信号失败静默丢失（发送失败记 warning、`_capture_demand_handles` 仅确认送达后更新、reclaim 最多 3 次退避重试、setter 缺失告警）；清理新增测试失效 `type: ignore`。新增回归：receive 异常/重复断开/握手发送失败/坏 Origin、停采重试与耗尽、双环境隔离、关键帧像素断言、观看中预览。
- Round 2 评审修复：pump 任务在 send 上异常退出时中断 finally 清理（await 已失败任务重新抛错跳过 detach）——finally 改内层保证 detach 先行，pump await 同时抑制 `CancelledError` 与普通异常（当前 Python 中前者仅继承 BaseException）；新增流中途 pump 发送失败回归用例。观看中预览用例补排空队列断言与替身边界注释（锁回归以 supp2 黑盒为准）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-14T18:48:08+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0389_code_f0001|important|已修|attach 起点纳入 try/finally，握手期退出也 detach 并回传计数|asgi_ws_streams.py:323; test_t0389:602|
|t0389_code_f0002|important|已修|X11FramebufferReader 加 threading.Lock 串行全部读屏路径|guest_daemon.py:246; test_t0389:433; supp2 并发预览实测|
|t0389_code_f0003|important|已修|发送失败记日志、仅确认送达更新状态、停采最多 3 次退避重试|sandbox_zygote.py:258; test_t0389:453|
|t0389_code_f0004|minor|已修|删除失效 type: ignore（保留 stub 赋值与 fake backend arg-type 两处有据忽略）|test_t0389_viewer_driven_capture.py|
|t0389_test_f0001|minor|已修|新增 receive 异常/重复断开/坏 Origin WS 用例|test_t0389:562,633,664|
|t0389_test_f0002|minor|已修|evidence.md 补基线等价与弃用样本说明，supp2 补容器总 CPU|`.scratch/e2e_t0389/evidence.md`|
|t0389_test_f0003|minor|已修|关键帧像素断言 + 双 profile 隔离断言|test_t0389:170,485|

### Round 2 (2026-12-14T18:59:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0389_code_f0005|important|已修|finally 内层保证 detach 先行，pump await 双抑制 CancelledError 与普通异常|asgi_ws_streams.py:408; test_t0389:699|
|t0389_test_f0004|minor|已修|预览后先排空队列再取帧证明活性，注释明示锁回归以 supp2 黑盒为准|test_t0389:433|

### Round 3 (2026-12-14T19:05:52+08:00)

Round 3 零 finding（代码轴 PASS、测试轴 PASS）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/unit/test_t0389_viewer_driven_capture.py` 15 passed（guest 无需求零读屏/需求启停/预览新鲜一次性/观看中预览/关键帧全帧像素 + coordinator 宽限取消/多查看器/新实例免疫/双环境隔离/停采重试与耗尽/免休眠不变 + surface WS 接线与异常离开/pump 发送失败）；关联回归 `test_p195*`、`test_preview_capture.py`、`test_next_core.py` 通过；全量 `tests/unit` 683 passed、`tests/integration` 23 passed（gate_venv python，round 1 冻结基线）。
- 黑盒：真实 `cbrowser-zygote:2.0.0` 容器绑定挂载本 worktree 新 `next_core` 代码运行 guest_daemon（1920×1080 Xvfb + 容器内 X11 动画窗 10 次/秒红绿交替），宿主经真实 Docker backend TCP 控制通道驱动 demand/keyframe/preview：默认停采 5 秒零帧零写出；动画页需求开 3×20 秒 guest CPU 中位数 38.99%、约 10 帧/秒；需求关连续 60 秒 CPU 中位数 1.84%（降 95.28%）、0 帧；Xvfb wchar 读回速率关 0 字节/秒、开约 14.3 次全屏/秒；停采期预览确定性反映红→绿切换，纯蓝后关键帧重构中心像素 (0,0,255)；同一 guest 进程与控制连接全程不变。Round 2 复验（修复后代码同容器重跑）：采集开启时 10 次并发预览全成功且帧流不间断，容器总 CPU 40.08%→2.51%。证据：`.scratch/e2e_t0389/`（driver.py/supp.py/supp2.py/measurements.json/supplementary.json/supplementary2.json/evidence.md）。
- review：Round 1 代码 FAIL（3 important）/测试 PASS（3 minor）→ 修复后 Round 2 代码 FAIL（1 important：pump 异常中断清理）/测试 PASS（1 minor）→ Round 3 双轴 PASS 零 finding；全部 AC TICK-VALID。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- guest 持续抓取改为显式观看需求门控：无查看器（含常驻启动/仅自动化）零读屏，最后一位查看器离开满 30 秒宽限后停采，停采期预览强制新鲜一次性读屏，重连关键帧恢复完整首帧；沙箱实例、休眠设置与会话不受影响。
- 无遗留 finding；无旁支 draft/finding 新增。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
