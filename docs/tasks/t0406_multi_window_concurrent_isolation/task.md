# Task spec

## 背景

- 来源：2026-12-15 用户调研与 `US-thd`（`c63b2d70-8ab7-462e-82f7-09791414dd9b`）实机并发测试；用户指定暂搁（`parked`），后续再行立项实施（注意与偏多用户身份/租约/权限的 `t0367` 区分，本条目聚焦同环境内多 Agent 并发的浏览器多窗口隔离与会话资源隔离）。
- 内容：研究在同一个 CBrowser Profile 容器内由多个 Agent 同时操控不同网站（实测以 Gemini + Google Flow 为例）是否可行，定位现行全链路冲突并沉淀未来改造方向。
    - **现状与实测结论（2026-12-15）**：
        1. **CLI 站点锁与共享状态层冲突**：`cbrowser-agent site` 通过 `ProfileLock`（`src/backend/cbrowser/agent_executor/sites/runtime.py`）按 `profile_id` 加非阻塞排他锁，并发调用不同站点直接失败返回 `profile_lock_conflict`；`cbrowser-agent run` 默认按 `(profile_id, runtime_instance_id)` 共享同一状态文件（`src/backend/cbrowser/agent_executor/state.py`）与全局标量 `active_target_id`，并发调用会互相覆写快照与账本、`@active` 劫持对方标签页、异常退出时的 fail-safe `session.cleanup()` 会关闭对方正在操控的标签页；`CdpClient` 未在 `Target.targetDestroyed`/`Target.detachedFromTarget` 时提前结算挂起 Future，导致被关页一方请求挂死 30s 超时。
        2. **Chromium 单窗口前台与渲染节流冲突**：即使手动隔离 `--state-file`、通过两条受控 CDP WebSocket 隧道并发并显式绑定各自 `target_id`，在同一单窗口 Chrome 内只能有 1 个标签页处于 `visibilityState === "visible"`。实测中并发导航、并发 `Input.insertText`、并发 CDP `Page.captureScreenshot` 可正常分离，但**后台标签页（`visibilityState === "hidden"`）存在两项致命故障**：
            - 未提交过离屏合成帧时，`Input.dispatchMouseEvent` 虽返回坐标却被静默丢弃（DOM 捕获阶段收到 `0` 个鼠标/点击事件，Gemini `+` 菜单与 Flow `More options`/`Projects` 菜单/标签均无法点开，仅在先调用 `Page.captureScreenshot` 或 `Page.bringToFront` 后恢复）。
            - 后台标签页的 rAF/合成器节流会冻结 Angular 流式收尾动画，实测 Gemini 在流式文本结束后仍保持 `aria-busy="true"` 与 Stop 按钮长驻 24.9s～55s+ 不退出，直至 `Page.bringToFront` 后 `0.3s` 内立即转入 `completed`；按 `site gemini` 规约会导致超时报 `submitted_outcome_unknown`。
        3. **沙箱共享窗口、进程配额与交换目录冲突**：`linux_sandbox_driver.py` 设置 `--renderer-process-limit=2`，实测容器中 Gemini 与 Flow 共享同一个网页渲染进程；`RenderWaitTracker` 与 `guest_daemon.py:X11FramebufferReader.set_browser_occluded` 按单一浏览器 PID 操作唯一顶层 X11 窗口（`XIconifyWindow`/`XMapWindow`），任一会话的非等待 CDP 命令都会唤醒整窗；`/exchange/downloads` 按 Profile 扁平共享，`gemini_download.py` 与 `flow_viewer_wait.py` 均靠无主差分 `list_artifacts` 认领新增下载文件，并发下载存在互抢风险；工作台 `/stream/{id}/surface` 单屏流无法同时呈现多个页面。
    - **未来实施方向（多窗口隔离）**：
        1. **会话/锁与目标作用域隔离**：将 `ProfileLock` 与执行器状态文件键从整 Profile 拆细至 `(profile_id, runtime_instance_id, session_key/target_id)`；移除跨调用共享默认 `active_target_id`；`CdpClient` 在 `Target.targetDestroyed` / `Target.detachedFromTarget` 时立即失败唤醒对应 `sessionId` 的挂起 Future。
        2. **真并发多窗口与可见性保障**：仅靠“同窗独占标签页”无法解决后台点击丢事件与 rAF 节流问题，须改为每并发 Agent 独立浏览器窗口（`Target.createTarget(..., newWindow=True)`），配合非遮挡桌面布局（或扩展虚拟屏幕尺寸）使各窗口同时维持 `visibilityState === "visible"`，并评估放开 `--renderer-process-limit=2` 避免同进程阻塞；同时须专项评估分屏/非标准窗口尺寸对 CloakBrowser 窗口/屏幕反指纹一致性的影响（可与 `t0309` 窗口几何管理联动设计）。
        3. **按窗口粒度的 X11 调度、表面流与下载归属隔离**：`guest_daemon.py` 与 `RenderWaitTracker` 改为按窗口/会话句柄独立管理最小化与焦点唤醒；下载监控通过 `Browser.downloadWillBegin`/`downloadProgress` 归属或会话子目录（`/exchange/downloads/<session>/`）隔离跨站点产物认领；工作台表面流评估按窗切分或分窗视图。
    - **复活条件**：确认存在「单 Profile 共享登录态下必须同时并发操控多个站点」的明确产品需求，并完成多窗口尺寸对反指纹风控影响评估后，再复活并拆分子任务推进；当前阶段维持「1 并发 Agent = 1 独立 Profile 容器」实践边界。
