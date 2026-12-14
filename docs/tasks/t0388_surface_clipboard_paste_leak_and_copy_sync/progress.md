---
tid: "t0388"
slug: "surface_clipboard_paste_leak_and_copy_sync"
title: "修复远程画布粘贴漏字、macOS 剪贴板快捷键与双向复制同步缺失"
kind: "bug"
created_at: "2026-12-14T01:25:12+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0388_surface_clipboard_paste_leak_and_copy_sync"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "10"
diff_anchor: "361ddcd79a47e2083f58fe24b86d5c13db3be3b3"
spec_source_sha: "361ddcd79a47e2083f58fe24b86d5c13db3be3b3"
depends_on: ""
conflicts_with: ""
spec: "webrtc_remote_display"
note: "budget: verify_limit: 5->10; 用户批准将黑盒验证上限提高至 10 轮"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-14T01:37:44+08:00 | promoted: draft -> todo (review_level=full)

- 接管 agy 原 worktree。补齐通用输入通道隔离回归（红转绿），修复同毫秒重复复制被去重，独立 Xvfb 双端连续传输通过。

- 门禁证据 `.scratch/gates2/manifest.json`。契约 416 通过 1 跳过，单元 651、集成 23、前端 843 通过，生产构建通过。

- 4 次独立浏览器调试及 1 次完整镜像黑盒验证已用完 5 轮。macOS 真 Chromium 的 Meta 组通过（输入框、剪切复制、网页复制、地址栏），Control+V 组远端输入为空；隔离段未执行。另有 X11 捕获耗时 5243.71 ms 超过 5000 ms。未改阈值，未派审。

- 恢复入口：用户批准提高 verify_limit 后，主仓 task.py recovery inspect t0388，按 recovery.md 恢复。检查 macOS Control+V 是否触发原生 paste；补充用户手势下的粘贴和去重验证，重建测试镜像再跑完整门禁。

- 2026-12-14T02:15:31+08:00 | budget: verify_limit: 5->10; 用户批准将黑盒验证上限提高至 10 轮

- 第 6 轮：独立 Chromium 按键探针确认 MacIntel 的 Control+V 仅触发键盘事件，Meta+V 触发原生 paste。补充可信按键读取与异步焦点、会话、模式复核。真实浏览器专项通过（.scratch/test.log）。

- 第 7 轮：.scratch/gates3 中 13 项 E2E 全过，含输入框和地址栏双键、剪切、网页复制、隔离；X11 性能门槛通过。页面复制与菜单复制共用 XFixes 外部选区通知，未单独点击右键菜单。环境列表批量重试断言一次失败，未修改该测试，npm --prefix src/frontend test 单独复跑 843 项全过（.scratch/frontend_retry.log）。严格 preflight 与 doctor 通过。

- 第 8 轮：建连与失焦回归红转绿，重建两镜像后完整门禁通过，见 .scratch/gates4/manifest.json。

## Review 处置

### Round 1 (2026-12-14T02:25:07+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0388_code_f0001|important|已修|建连完成时读取最新焦点与模式，覆盖连接期间的切换。|src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:355|
|t0388_code_f0002|important|已修|写回及权限拒绝后的回退均复核连接、可见性与真实焦点，失焦即放弃。|src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:398|

### Round 2

Round 2 零 finding。首轮两项已修复并复审通过。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：完整门禁通过，契约 416 通过、1 跳过，后端单元 651、集成 23、前端 844 全过，构建、设计与依赖检查通过。
- 黑盒：CBROWSER_RUN_E2E=1 scripts/run_gates.sh 通过 13 项。真实 Chromium、ASGI 核心与 Zygote 容器验证输入框、地址栏、复制剪切和隔离，另有独立 core 镜像测试。
- review：Round 2 code/test PASS，首轮两项已修，无遗留。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 同步模式下主动粘贴仅提交一次，外部选区复制仅回写聚焦的安全宿主页。隔离模式保留沙箱内部快捷键，开关热切换。

### 长期文档闭环

- specs_index：docs/specs/webrtc_remote_display.md 已登记 t0388，同步 domain、frontend、ADR 053 和测试门禁基线。
