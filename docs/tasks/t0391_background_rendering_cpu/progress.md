---
tid: "t0391"
slug: "background_rendering_cpu"
title: "降低常驻浏览器后台软件渲染开销并保护活跃任务"
kind: "entry"
created_at: "2026-12-14T18:24:51+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0391_background_rendering_cpu"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a03d86784fd7b39815708154dd3c98436097b29c"
spec_source_sha: "d1119eb260018c526b057298d85131c7ab243428"
depends_on: "t0389"
conflicts_with: ""
spec: "runtime_lifecycle"
note: "P1，先验证独立收益和行为保真，禁止调整休眠策略"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- Spike s0035/d0062：iconify 后 visibility=hidden、rAF 停、timer 1Hz 继续、Chrome CPU 163.8%→0.15%，恢复后首次点击生效。机制定为窗口遮蔽；guest 侧 input/CDP 打开/预览/观看需求均先同步恢复。
- 实现：reader 以 `_NET_WM_PID` 定位浏览器根子窗口（WM frame）执行 iconify/恢复（恢复映射全部 pid 窗口并激活最深 client）；core `_sync_background_rendering` 在停采回收后、查看器接入、CDP tunnel 进出与 supervisor 评估点复核五信号门控（viewer/automation/audio/download/upload 全空才遮蔽，信号缺失不遮蔽），仅确认送达更新状态。
- 黑盒定位坑：XFlush 未设 argtypes 在 guest 进程触发指针截断崩溃（已补声明）；遮蔽目标误选子窗口时页面不 hidden（改为根子窗口目标）；恢复仅映射 frame 时点击落到桌面（改为全映射并激活 client）。
- Round 1 修复：送达确认改为校验 guest 回执 `applied/occluded`（backend 返回 bool，core 仅确认后更新记录，失败不清记录下 tick 重试，per-profile 同步锁串行）；CDP 隧道引用计数计入活动（含导入路径）且 guest `cdp_send` 先恢复；`active_uploads` 接通 artifacts 上传路由在途计数（镜像 downloads 的真实写入）；reader 安装非终止 X 错误处理器并检查 XQueryTree 状态、PID 按返回 format 解读且 finally 释放属性缓冲；恢复有界等待 client viewable 并周期重发映射/激活/聚焦，恢复失败时 input/CDP/preview 拒绝执行；遮蔽期预览改走 CDP 截图强制合成当前帧（失败回退恢复读屏）；XWindowAttributes 按 Xlib.h 真实字段序修正。
- Round 2 修复：上传计数移至 ASGI 读 body 前并跨 handler 返回后减（在途接收全程可观察，门控级用例断言接收中途不遮蔽）；engage 后有界确认窗口离开 viewable（失败不记状态下 tick 重试）；`set_capture_demand` 恢复失败返回 False 不启用，core 据此不登记句柄，`forward_input` 对拒绝回执告警；补 cdp_open/cdp_send/preview 恢复失败用例、实例与休眠设置前后快照断言；verify2 驱动补阈值硬断言。
- Round 3 修复：上传计数外层 try/finally 覆盖 body 解析段（非法 UTF-8 400 且计数归零有回归）；map_state rc 失败回哨兵 -1，engage 仅查询成功且 0/1 时确认；request_keyframe 回执按 demand 结果（失败不重置基线），backend 回 bool，core 回退路径据此不登记，ws 拒绝告警。最终代码完整重跑 verify2（verify2_final7.log，硬断言实际执行全过）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-14T20:11:07+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0391_code_f0001|important|已修|backend 校验回执 applied/occluded，core 仅确认后更新并加同步锁|docker_backend.py; sandbox_zygote.py `_send_background_rendering`|
|t0391_code_f0002|important|已修|隧道引用计数计入活动，guest cdp_send 先恢复|coordinator `open_cdp_tunnel`; guest_daemon cdp_send|
|t0391_code_f0003|important|已修|artifacts 上传路由在途计数接通 active_uploads 生产写入|asgi_media_routes.py; test 上传路由用例|
|t0391_code_f0004|important|已修|非终止 X 错误处理器 + XQueryTree 状态检查，BadWindow 按无匹配|guest_daemon reader init|
|t0391_code_f0005|minor|已修|PID 按返回 format 解读并 finally 释放属性缓冲|guest_daemon `_window_pid`|
|t0391_code_f0006|minor|已修|恢复有界等待 client viewable 并周期重发映射激活聚焦|guest_daemon `set_browser_occluded`|
|t0391_test_f0001|important|已修|上传经真实路由、叠加退出、sig 缺失未知态用例|test_t0391 stacked/upload/route|
|t0391_test_f0002|important|已修|guest cdp_open 经真实 backend 隧道恢复用例|test_t0391 guest cdp_open|
|t0391_test_f0003|important|已修|容器内 fetch 心跳与 SSE 推送双计数器 + 令牌不变|verify2_result.json|
|t0391_test_f0004|important|已修|cgroup 总量与渲染线程分列、10 次自动化对基线硬比值、静止 3 窗|verify2_result.json|
|t0391_test_f0005|important|已修|冻结纯蓝预览像素、双轮循环点击、双环境单测|verify2_result.json; test dual|
|t0391_test_f0006|minor|已修|回收断言改轮询等待|test_t0391 poll-wait|

### Round 2 (2026-12-14T20:50:16+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0391_code_f0007|important|已修|上传计数提前到读 body 前、响应后减，在途全程 await 可观察|asgi_app.py; test upload-in-flight gate|
|t0391_code_f0008|minor|已修|engage 后有界确认离开 viewable，失败不记状态|guest_daemon set_browser_occluded|
|t0391_code_f0009|minor|已修|capture_demand 恢复失败不启用并回 ok False，core 不登记，forward_input 拒绝告警|guest_daemon/docker_backend/sandbox_zygote|
|t0391_test_f0007|minor|已修|coordinator 用例前后快照 runtime_instance_id 与 idle 设置|test stacked|
|t0391_test_f0008|minor|已修|verify2 驱动落盘前阈值硬断言（降幅/比值/计数/像素/点击）|verify2_driver.py|
|t0391_test_f0009|minor|已修|遮蔽侧静止 3 窗中位已备，映射侧 1 窗在证据中如实标注|evidence.md|
|t0391_test_f0010|minor|已修|cdp_open/cdp_send/preview 恢复失败拒绝用例|test guest restore-failure|

### Round 3 (2026-12-14T20:59:24+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0391_code_f0010|important|已修|解析段并入外层 try/finally，UnicodeDecodeError 并入 400|asgi_app.py; test malformed utf8|
|t0391_code_f0011|minor|已修|map_state rc 失败回哨兵 -1，engage 仅成功查询 0/1 确认|guest_daemon `_window_map_state`|
|t0391_code_f0012|minor|已修|keyframe 回执按 demand 结果，backend/core 回退/ws 告警闭环|guest_daemon/docker_backend/sandbox_zygote/asgi_ws_streams|
|t0391_test_f0011|minor|已修|capture_demand guest+core 两层失败拒绝用例|test_t0391|
|t0391_test_f0012|minor|已修|最终代码完整重跑 verify2（final7，硬断言实际执行）|verify2_final7.log|

### Round 4 (2026-12-14T21:13:01+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0391_test_f0013|minor|遗留|backend 翻译层失败模式未断言，双轴 PASS 后按规则旁支承接|t0394|

Round 4 代码轴零 finding（PASS）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/unit/test_t0391_background_rendering.py` 17 passed（guest 遮蔽/demand·CDP·输入·预览恢复与四路径失败拒绝（含 capture_demand）/预览 CDP 截图 + core 停采后遮蔽与查看器恢复、automation/audio/download 门控、叠加逐个退出、未知态、双环境隔离、CDP tunnel 入口恢复、artifacts 上传路由信号与在途门控、畸形 UTF-8 计数归零、demand 拒绝不登记）；回归 t0389/t0390/p195/preview/next_core/integration 全绿；全量 `tests/unit tests/integration` 734 passed（gate_venv python，round 1 基线）。
- 黑盒：真实 zygote 容器（绑定挂载最终代码 + CloakBrowser 146，完整重跑 `verify2_final7.log` 且驱动硬断言全过）：动画页沙箱 cgroup CPU 中位数 192.56% → 遮蔽 3.17%（降 98.35%），gpu 线程 174.09%→0.0%、renderer 5.23%→0.30%；遮蔽 60 秒 fetch 心跳 59、SSE 推送 60、timer 59 继续推进且令牌不变；两轮遮蔽→点击循环 `__clicks` 0→1→2，10 次同脚本繁忙计算恢复后中位 5.0ms vs 映射基线 6.85ms（比值 0.730）；冻结纯蓝后遮蔽期预览中心像素 (0,0,255) 且仍 hidden；静止页遮蔽 3 窗 guest CPU 中位 1.35% 无额外轮询。证据：`.scratch/e2e_t0391/`（verify2_result.json/evidence.md、spike_driver.log 见 spikes/s0035）。
- review：Round 1 双轴 FAIL（代码 4 important/测试 5 important）→ Round 2 测试 PASS（4 minor）/代码 FAIL（1 important 上传门控）→ Round 3 测试 PASS（2 minor）/代码 FAIL（1 important 解析段泄漏）→ Round 4 双轴 PASS（测试 1 minor 遗留 t0394）；全部 AC TICK-VALID。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 无活动常驻环境经窗口遮蔽进入浏览器原生后台节流，CPU 降幅超 97%，五信号门控与恢复先于交互闭环。
- 遗留 minor 1 条转旁支 t0394（见 Round 4 处置表）。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
