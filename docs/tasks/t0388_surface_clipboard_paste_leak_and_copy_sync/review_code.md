# Task review t0388（reviewer_focus: 代码）

- task：`t0388_surface_clipboard_paste_leak_and_copy_sync`
- spec：`docs/tasks/t0388_surface_clipboard_paste_leak_and_copy_sync/task.md`
- diff_anchor：`361ddcd79a47e2083f58fe24b86d5c13db3be3b3`
- target：`git diff 361ddcd79a47e2083f58fe24b86d5c13db3be3b3`
- round：1
- reviewed_at：2026-12-14T02:24:00+08:00

reviewed_scope: 57dde65e7e18107f

## Findings

### t0388_code_f0001 - 建连中切换同步，握手后仍使用旧模式

- 严重度：important
- 锚点：AC-0004，开启同步应立即生效。
- 位置：`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:316`、`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:348`、`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:478`、`src/backend/cbrowser/next_core/asgi_ws_streams.py:232`、`src/backend/cbrowser/next_core/surface_stream.py:257`。
- 问题：以 isolated 创建 WebSocket，连接尚未打开时将配置改为 seamless。模式更新因 readyState 非 OPEN 被丢弃，onopen 随后发送初始 isolated。服务端把当前表面模式设回 isolated，导致后续粘贴和回传一直被拦截，直至再次切换或重连。
- 建议：onopen 从最新模式与焦点 ref 读取状态，忽略旧连接回调。

### t0388_code_f0002 - 远端复制在画布失焦后仍可覆盖宿主剪贴板

- 严重度：important
- 锚点：行为缺陷，违反同步仅限聚焦端且失败时不破坏交互的范围约束。
- 位置：`src/frontend/src/features/browser-session/session_pane.tsx:369`、`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:381`、`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:391`、`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:502`。
- 问题：单窗 focused 固定为 true。松开全部按键后转向宿主工具栏或弹窗，blur 因 hadHeld 为假没有通知服务端。延迟到达的 clipboard_update 仍通过 focusedRef 校验，覆盖正在其他控件中使用的宿主剪贴板。若异步写入被拒绝，兜底还会将焦点移回 IME 输入框。
- 建议：写入前和异步拒绝兜底前均检查当前 socket、文档可见性、实际焦点位于画布内及当前模式。失焦或卸载后跳过，避免从宿主控件夺焦。

## 结论

- 本轮新发现：2 条。
- 未进表的提示：检查安全、正确性、契约、资源、架构、异常与文档。净增且达到行数提示阈值的文件包括 `src/backend/cbrowser/next_core/` 下 asgi_ws_streams.py 503 行、docker_backend.py 750 行、guest_daemon.py 1746 行、sandbox_zygote.py 635 行、state_store.py 984 行、surface_stream.py 407 行，以及 `src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx` 786 行。X11 事件循环与快捷键处理分支较多，建议按协议事件拆分。
- 总体判断：主路径完整，建连期热切换与失焦回写仍需修复。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:575` 阻止透传 KeyV，macOS Control+V 按手势读取，`src/backend/cbrowser/next_core/guest_daemon.py:828` 确认选区后合成一次粘贴。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:599` 释放 Meta 并合成远端 Ctrl+C/X，`src/backend/cbrowser/next_core/guest_daemon.py:499` 监听外部选区变化。
- AC-0003：TICK-VALID，re_verified。`src/backend/cbrowser/next_core/asgi_ws_streams.py:362` 回传远端选区，`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:396` 检查安全上下文，失焦问题在 f0002 单列。
- AC-0004：TICK-VOID，re_verified。`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:348` 的旧模式会覆盖建连期间的同步切换，见 f0001。
- AC-0005：TICK-VALID，re_verified。`src/backend/cbrowser/next_core/guest_daemon.py:1326` 和 `src/backend/cbrowser/next_core/asgi_ws_streams.py:372` 仅传输剪贴板帧，未见日志或检查点写入，前端第 581 行按可信按键读取，无轮询与常驻浮层。

coverage = 5 / 5

verdict: FAIL

## Round 2 (2026-12-14T02:30:01+08:00)

reviewed_scope: 3333392df9b92348

### Findings

无新增发现。

### 结论

- t0388_code_f0001 已消除。`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:351-355` 检查当前连接并读取最新焦点、模式。连接中更新不再被初始值覆盖。
- t0388_code_f0002 已消除。`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:313-317` 检查可见性、文档焦点和实际焦点所属区域，第 398–408 行写入及拒绝回调均复核同一开启连接、同步模式与画布焦点，宿主工具栏获焦后跳过回写与兜底。
- 本轮新发现：0 条。复核安全、正确性、协议、资源、异常、文档与架构，未发现新增阻断问题。文件长度提示沿用首轮，NativeSurfaceCanvas.tsx 当前 785 行。核查第 8 轮全部门禁退出码为 0。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:575-592` 对普通粘贴和 macOS Ctrl+V 分流，异步返回复核焦点，`src/backend/cbrowser/next_core/guest_daemon.py:828` 通过 X11 粘贴一次。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:594-604` 将 Cmd+C/X 转为受控 Ctrl 组合，未透传字母。
- AC-0003：TICK-VALID，re_verified。`src/backend/cbrowser/next_core/guest_daemon.py:499` 接收外部复制事件，`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:398-408` 仅在安全且实际聚焦的画布上写回。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:355` 发送当前模式，`src/backend/cbrowser/next_core/asgi_ws_streams.py:253` 和第 366 行按实时配置阻断隔离态双向传输，`src/backend/cbrowser/next_core/state_store.py:31` 将模式归入即时字段。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:581` 仅在可信按键时读取一次，`src/backend/cbrowser/next_core/guest_daemon.py:1326` 通过内存帧传输，未引入明文日志、检查点或常驻浮层。

coverage = 5 / 5

verdict: PASS
