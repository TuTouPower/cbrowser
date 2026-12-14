---
tid: "t0396"
slug: "flow_wait_rendering_cpu"
title: "降低 Flow 生成与下载等待阶段的软件渲染开销"
kind: "entry"
created_at: "2026-12-14T21:45:18+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0396_flow_wait_rendering_cpu"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "094b221f451e67c5a55b10b88767ba81232fa4ce"
spec_source_sha: "094b221f451e67c5a55b10b88767ba81232fa4ce"
depends_on: ""
conflicts_with: "t0393"
spec: "agent_executor,runtime_lifecycle"
note: "P0，仅对明确等待阶段降耗，保留常驻及自动化会话保护"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 先在 `cbrowser-zygote:2.0.0` 容器完成 Spike `s0036`（[report.md](../../spikes/s0036_flow_background_wait_contract/report.md) / [d0065](../../findings/d0065_flow_background_wait_rendering.md)），实测证实持续 CDP 只读轮询下 iconify 遮蔽可将 Chrome 总 CPU 降约 99.5%（软件渲染线程 0%），且修复 `guest_daemon.py` 在 `IsViewable`（`map_state == 2`）前调用 `XSetInputFocus` 导致的 `BadMatch`。
- 协议与仲裁设计：在 `cdp_rpc.py` 抽取共享 `WAIT_SAFE_CDP_METHODS` 与 `cdp_requires_window_restore`，经 CDP WebSocket 带内指令 `Cbrowser.setRenderWait`（单调 `seq`）在 `asgi_ws_streams.py` 拦截并由新建 `render_wait_policy.py`（`RenderWaitTracker`）协调全部活跃自动化会话及查看器/音频/上传/下载信号仲裁；非安全 CDP、并发连接、查看器、可听音频（`DockerSandboxBackend` 即时回调）、上传或下载均同步触发退出恢复。
- 客户端与 Flow 拆分：在新建 `flow_wait.py` 收口 `_wait_new_tile`（`generation` 期，保持 `candidate_seen >= 2` 与超时恢复后可见复查防漏）与 `_download_via_viewer`（仅在已选格式且菜单已关闭、Toast/下载未触发前进入 `download_ready` 期）；`ExecutorSession` 在全部交互/导航/截图/上传/关闭动作前先退出等待态。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-15T00:25:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0396_code_f0001|important|已修|preview 回退重遮蔽同步保留并恢复 `wait_mode`|`guest_daemon.py:2006-2016`|
|t0396_code_f0002|important|已修|`open_cdp_tunnel` 建连前先同步恢复并在外层 `finally` 注销后复核|`sandbox_zygote.py:456-478`|
|t0396_code_f0003|important|已修|禁止吞并 `CancelledError`，退出恢复失败时跳过假可见复查且保持无重试|`flow_wait.py:92-198`|
|t0396_code_f0004|minor|已修|仅 `applied` 或 `stale` 时更新 `_render_wait_active`，补齐子帧/弹窗退出|`session.py:123-154,802,862`|
|t0396_code_f0005|minor|已修|`clear_tunnel_wait_if_active` 按 `self.rendered` 覆盖全部残余遮蔽|`render_wait_policy.py:271-278`|
|t0396_code_f0006|minor|已修|合并 `_sync_profile_downloads` 重复逻辑|`asgi_app.py:173-190`|
|t0396_code_f0007|minor|已修|`_schedule_background_sync` 登记并回收任务强引用|`sandbox_zygote.py:146,317-325`|
|t0396_code_f0008|minor|已修|拆出 `flow_viewer_wait.py` 及 WS/HTTP/daemon 辅助函数降低 CC|`flow_viewer_wait.py` / `asgi_ws_streams.py` / `asgi_app.py` / `guest_daemon.py`|
|t0396_test_f0001|important|已修|双等待场景改用完全对称注入时序与单独 toast/tile 发现延迟并硬断言 `<=1` 轮询|`live_benchmark_ac0005.py:525-700`|
|t0396_test_f0002|minor|已修|补齐 `risk_rejected`/`safety_rejected`/直下/`unsupported`/子帧弹窗/`restore_failed`|`test_t0396_wait_error_recovery.py`|
|t0396_test_f0003|minor|已修|补齐真实 ASGI 在途上传 POST 打断等待及 `pid_b -> pid_a` 反向隔离|`test_t0396_wait_lifecycle_integration.py` / `test_t0396_render_wait_arbitration.py`|

### Round 2 (2026-12-15T00:48:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0396_code_f0009|minor|遗留|既有超阈值函数 `set_browser_occluded` 新增 `if viewable:` 分支使 CC 16→17，拆分待建私有恢复设焦辅助函数|t0400|
|t0396_test_f0004|minor|遗留|清理 `test_t0396_wait_error_recovery.py` 未使用占位与辅助字段、修正注释并补 `_download_via_viewer` `transient_error` 超时单测|t0400|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`PYTHONPATH=src/backend ../cbrowser/.scratch/gate_venv/bin/python -m pytest -o cache_dir=.scratch/pytest_cache_t0396 tests/unit tests/integration`（分 `not serial` 与 `serial` 两阶段执行，全部通过）；另跑通 `.repo_template/tests -m contract`（389 passed, 1 skipped）与 `test_t0396*`/`test_t0391*`/`test_t0372*`/`test_t0386*`/`test_t0370*`。
- 黑盒：同机隔离 `cbrowser-zygote:2.0.0` 容器 + 本地工作树 `next_core` 与独立回环 ASGI Hub（`.scratch/e2e_t0396/live_benchmark_ac0005.py`，run_id `be65c6ee`）驱动真实 CloakBrowser 对 1920x1080 连续动画页在**完全对称的结果注入时序与轮询频率**下完成两阶段 3x20s 对照压测：generation wait 沙箱 Chrome CPU 中位数 331.14% → 2.24%（-99.32%）、软件渲染线程 299.50% → 0.00%（-100.0%，Core CPU 0.33% → 0.30%），同注入时序发现延迟 2.348s vs 3.802s（+1.454s \<= 2.0s 单次轮询间隔）；download_ready wait 沙箱 Chrome CPU 中位数 156.63% → 1.89%（-98.79%）、软件渲染线程 126.63% → 0.00%（-100.0%，Core CPU 0.78% → 0.76%），完整 `_download_via_viewer` 对照下 `Download` Toast 发现延迟 0.307s vs 0.604s（+0.297s \<= 1.0s 单次轮询间隔，E2E 耗时 5.551s vs 5.337s）并在 `/exchange/downloads` 对账取回完整 90144/90143 字节 MP4；退出等待后首点 `CLICKS:1`、截图 23495 字节（`restored_screen.png` 可见当前态）、超时保持 `submitted_outcome_unknown`/`unknown` 无重试且断线后新会话正常可见点击 `CLICKS:2`。证据目录：`.scratch/e2e_t0396/ac0005_report.json`、`.scratch/e2e_t0396/restored_screen.png`。
- review：Round 1 全部 11 条 code/test finding 修复后，Round 2 独立双轴评审均通过（`code=PASS`、`test=PASS`、`overall=PASS`，0 critical / 0 important，2 minor 已转记 [t0400](../t0400_flow_wait_review_followups/task.md)）。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 新增 `render_wait_policy.py` 与 `flow_wait.py`，保持原有大文件净增行数可控并零破坏现有 `t0391` 空闲遮蔽与 `t0385` Flow 契约；全量单测、集成及隔离容器基准对照均通过。
- Spike 闭环：[`s0036`](../../spikes/s0036_flow_background_wait_contract/report.md) 已完成，结论沉淀于 [`d0065`](../../findings/d0065_flow_background_wait_rendering.md)，契约已落地本任务，无需基于 spike 新建功能 follow-up task；Round 2 评审 2 条非阻塞 `minor` 整理项已登记旁支草稿 [`t0400`](../t0400_flow_wait_review_followups/task.md)。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
