# Task review t0391（reviewer_focus: 代码）

- task：`t0391_background_rendering_cpu`
- spec：`docs/tasks/t0391_background_rendering_cpu/task.md`
- diff_anchor：`a03d86784fd7b39815708154dd3c98436097b29c`
- target：`git diff a03d86784fd7b39815708154dd3c98436097b29c`
- round：5
- reviewed_at：2026-12-14T21:19:17+08:00

reviewed_scope: 8728702d4b298c23

## Round 5 (2026-12-14T21:19:17+08:00)

reviewed_scope: 8728702d4b298c23

## Findings

无。

## 结论

- 前轮 finding 复核（Round 5 为纯 scope 重渲染确认审）：Round 4 代码轴零 finding，本轮无待复核的未决 finding；f0010/f0011/f0012 三项修复重新逐行核实仍成立——上传增量在 `src/backend/cbrowser/next_core/asgi_app.py:332-334`，外层 `try` 起于 `:342`，覆盖读 body（`:343`）、解析段（`:347-352`，`UnicodeDecodeError` 并入 400 后 `return`）、handler 与响应发送（`:354-402`），`finally`（`:403-404`）经 `_release_upload`（`:336-340`，计数标记防重复减）释放；`_window_map_state` 查询失败回哨兵 -1（`src/backend/cbrowser/next_core/guest_daemon.py:513-518`），engage 仅在查询成功且状态 0/1 时确认（`:599`）、restore 仅在状态 2 时确认（`:617`），销毁窗口场景逐轮轮询至超时回 False 由 core 下 tick 重试，不再假确认。guest keyframe 以 `demand_ok` 填充回执且仅成功时重置基线（`guest_daemon.py:2141-2144`），backend 回 bool（`src/backend/cbrowser/next_core/docker_backend.py:748-750`），core 回退路径对 `False` 不登记并告警（`src/backend/cbrowser/next_core/sandbox_zygote.py:289-292`，登记仅在 `:308-312`），ws 路径对 `False` 与异常分别告警（`src/backend/cbrowser/next_core/asgi_ws_streams.py:361-368`），回执链闭环。本轮按当前 worktree 重算指纹为 `8728702d4b298c23`，与 Round 4 报告一致，生产代码与测试等交付内容自 Round 4 冻结后未改动，仅 `progress.md` 测试/黑盒行与处置表文字更新（按指纹规则排除），不影响实现层判定。
- 本轮新发现：0 条。
- 未进表的提示：文件过大——`src/backend/cbrowser/next_core/guest_daemon.py` 2300 行、`src/backend/cbrowser/next_core/sandbox_zygote.py` 870 行超 800 行门槛且本 task 净增，`src/backend/cbrowser/next_core/docker_backend.py` 769 行、`src/backend/cbrowser/next_core/asgi_ws_streams.py` 530 行、`src/backend/cbrowser/next_core/asgi_app.py` 411 行超 400 行提示线且本 task 净增，按降级规则只在此列出；圈复杂度——`set_browser_occluded`（`guest_daemon.py:520-626`）手算 CC≈13 达 ≥10 提示线；安全扫描：本轮未触及代码路径，无新增外部输入拼接执行面、凭据落盘或越权面。
- 总体判断：新 scope 下全部 AC 打勾在实现层判定不变，f0010/f0011/f0012 修复与上传计数外层 finally 均真实成立，无未解决 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。五信号与隧道引用全零才 engage、信号缺失不 engage（`sandbox_zygote.py:368-378`），上传在途全程计数且解析异常必经外层 finally 释放（`asgi_app.py:333`、`asgi_app.py:342-404`），交付内容指纹与 Round 4 一致未变。
- AC-0002：TICK-VALID，re_verified。diff 仅窗口映射切换与内存记录清理（`sandbox_zygote.py:636`、`:678`），无停启沙箱、页面重载、实例标识或休眠设置写入路径，指纹一致未变。
- AC-0003：TICK-VALID，re_verified。input/CDP/预览/观看需求均先同步恢复、失败拒绝执行（`guest_daemon.py:1923-1924`、`:1969-1970`、`:2004-2005`、`:2025-2026`），keyframe/demand 回执闭环（`guest_daemon.py:2141-2144`、`docker_backend.py:748-750`、`sandbox_zygote.py:289-292`、`asgi_ws_streams.py:361-368`），per-profile 锁与记录按 profile_id 隔离。
- AC-0004：TICK-VALID，trust_prior。依赖部署证据 `.scratch/e2e_t0391/verify2_result.json`：cgroup CPU 中位 192.56%→3.17%（−98.35%，超 20% 门槛）、GPU 线程 174.09%→0.0% 与渲染线程 5.23%→0.30% 同向下降、遮蔽 60 秒心跳 59/推送 60/计时器 59 且令牌不变、两轮点击循环生效、静止页遮蔽无额外轮询、10 次同脚本任务比值 0.730≤110%，本轴未重跑部署测量。

coverage = 3 / 4

verdict: PASS
