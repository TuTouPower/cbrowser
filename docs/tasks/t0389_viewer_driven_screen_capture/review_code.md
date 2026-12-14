# Task review t0389（reviewer_focus: 代码）

- task：`t0389_viewer_driven_screen_capture`
- spec：`docs/tasks/t0389_viewer_driven_screen_capture/task.md`
- diff_anchor：`51fb30885dbec049d66c7b23ed7d6ad86cc7229f`
- target：`git diff 51fb30885dbec049d66c7b23ed7d6ad86cc7229f`
- round：3
- reviewed_at：2026-12-14T19:05:52+08:00

## Round 3 (2026-12-14T19:05:52+08:00)

reviewed_scope: 943b135bc0c6844a

## Findings

无。

## 结论

- 前轮 finding 复核：t0389_code_f0005 已消除——finally 改内层 try/finally 结构（`src/backend/cbrowser/next_core/asgi_ws_streams.py:407-432`）：pump 任务先全部 cancel，await 时同时抑制 `CancelledError` 与普通 `Exception`（:419），unsubscribe 按队列存在性守卫（:421-426），detach 与 `set_viewer_count` 回传置于内层 finally 先行保证（:427-432），pump 先行死亡（send 抛 `RuntimeError`）不再中断清理链，队列守卫同时覆盖握手期未订阅即退出的路径。新增回归 `test_surface_ws_pump_send_exception_still_detaches_and_reclaims`（`tests/unit/test_t0389_viewer_driven_capture.py:699-733`）在流中途注入帧使 frame pump 发送抛错、等待其死亡后再断开，断言 `viewer_count==0` 且宽限后停采恰一次；本轮独立单跑该用例与 receive 异常、握手发送失败两用例，3 passed。t0389_code_f0001 仍已消除——attach 起点纳入 try/finally 且清理恒经内层 finally detach 回传；t0389_code_f0002 仍已消除——`X11FramebufferReader._read_lock` 串行全部读屏（`guest_daemon.py:246-250`）；t0389_code_f0003 仍已消除——demand 仅确认送达后更新状态、发送失败告警、回收 3 次退避重试（`sandbox_zygote.py:258-322`）；t0389_code_f0004 仍已消除——测试文件 `type: ignore` 仅余 stub 赋值（:57）与 fake backend arg-type（:262、:369、:525）三类有据项。
- 本轮新发现：0 条
- 未进表的提示：文件过大（`wc -l`）仅提示不建 finding：`src/backend/cbrowser/next_core/guest_daemon.py` 1772 行、`sandbox_zygote.py` 760 行、`docker_backend.py` 753 行、`asgi_ws_streams.py` 521 行、`tests/unit/test_t0389_viewer_driven_capture.py` 737 行。pump 异常 suppress 无日志（`asgi_ws_streams.py:419`）仅作观察：连接正经 receive 侧终止、内层 finally 已保证清理，无可观测行为影响。`handle_surface_websocket` 守卫分支随内层 finally 增加，但仍为线性守卫流，未见漏处理分支。安全面重扫无变化：Origin 校验未改（`asgi_ws_streams.py:307`），`capture_demand` 与既有控制命令同信任面。
- 总体判断：PASS。f0005 真实闭环，全部 AC 实现层成立，无新增 critical / important / minor finding。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。guest 默认停采（`guest_daemon.py:975`）、循环以 demand+clients 双门控（:1294）、启动不发 demand（`sandbox_zygote.py:530`），预览强制新鲜一次读屏不置 demand（`guest_daemon.py:1490-1495`），计数 stub 断言零读屏与预览恰一次。
- AC-0002：TICK-VALID，re_verified。宽限/取消/代次+实例句柄校验/重试主路径成立（`sandbox_zygote.py:297-357`）；异常离开停采由内层 finally 保证（`asgi_ws_streams.py:407-432`），新增 pump 发送失败用例（`test_t0389_viewer_driven_capture.py:699-733`）本轮独立单跑连同 receive 异常/握手失败用例 3 passed。
- AC-0003：TICK-VALID，re_verified。预览新鲜读屏不启循环，keyframe 置 demand 并重置基线（`guest_daemon.py:1611-1615`，off→on 重置见 :1286-1290），WS 接入无条件请求关键帧（`asgi_ws_streams.py:353-359`），全帧像素重构中心像素断言（`test_t0389_viewer_driven_capture.py:156`）。
- AC-0004：TICK-VALID，re_verified。reclaim 仅发送停采信号不触生命周期（`sandbox_zygote.py:309`），免休眠实例标识不变用例（`test_t0389_viewer_driven_capture.py:336`）成立，diff 未触休眠判定、音频、剪贴板与自动化路径。
- AC-0005：TICK-VALID，trust_prior。依赖 `.scratch/e2e_t0389/` 黑盒证据（只读边界未重跑容器，数值已复算）：guest CPU 中位 38.99%→1.84%（降 95.28%，停采连续 60 秒零帧）、容器总 CPU 40.08%→2.51%、同一 guest 进程、重连首帧中心像素 (0,0,255)。

coverage = 4 / 5

verdict: PASS
