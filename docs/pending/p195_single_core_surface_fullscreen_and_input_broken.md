---
pid: "p195"
slug: "single_core_surface_fullscreen_and_input_broken"
status: "closed"
resolution: "resolved"
reason: "统一 ProfileRecord/HardwareProfile/Xvfb/Canvas 分辨率真源与窗口初始最大化几何（保留独立弹窗几何），改为沙箱内 libXtst 全桌面 X11 输入并辅以 Unicode KeySym 与活跃页 CDP 兜底，为 UDS 控制通道补齐写锁与 req_id 多路复用并通过单测与前端单测验证"
fix_ref: "a8c7c1d"
---
# p195 单核原生画布未铺满全屏且远程浏览器点击交互失效

- 现象：在会话页打开运行中的环境（如 Profile `#94`「188」），浏览器画面仅占据黑色画布区域中间偏左上一小块、四周存在大片黑边未铺满全屏；同时在画布内点击浏览器标签页、地址栏、按钮或网页内容均无响应。
- 影响：所有单核 `NativeSurfaceCanvas` 远程会话视图（单窗、1~6 分屏及专注模式）的画面比例展示与全部鼠标/键盘交互；同类分辨率错配位点亦影响 `src/frontend/src/features/browser-session/session_pane.tsx`、`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx`、`src/frontend/src/next_workbench/WorkbenchSessionPage.tsx`、`src/frontend/src/next_workbench/CleanSlateApp.tsx`、`src/backend/cbrowser/next_core/sandbox_zygote.py`、`src/backend/cbrowser/next_core/docker_backend.py`、`src/backend/cbrowser/next_core/asgi_app.py`、`src/backend/cbrowser/next_core/control_server.py`、`src/backend/cbrowser/next_core/guest_daemon.py`、`src/backend/cbrowser/next_core/linux_sandbox_driver.py`。
- 根因：属产品缺陷，由四层可验证机制叠加导致：
    1. **分辨率真源分裂（画面右下黑边 + 坐标整体偏移）**：`ProfileRecord` 与前端 API 返回 `screen_width=1920, screen_height=1080`（`control_server.py:310`、`session_pane.tsx:282`），但 `sandbox_zygote.py:233` 与 `docker_backend.py:198,280` 忽略该配置、改为使用 `derive_hardware_profile(seed, platform)` 派生出的随机分辨率启动 Xvfb 与 Chromium（实测 Profile `#94` 为 `1366×768`，`#91` 为 `1536×864`）。前端 `<canvas width="1920" height="1080">` 仅左上角 `1366×768` 被绘制，右下 `554×312` 恒黑，且点击坐标被错误放大 `1.406×`。
    2. **Canvas CSS 未按容器等比铺满 & 启动未确保最大化**：`NativeSurfaceCanvas.tsx:344` 仅设 `max-h-full max-w-full object-contain` 缺少 `h-full w-full` 等比拉伸（在大屏上居中缩小留四周黑边）；`build_cloakbrowser_launch_argv`（`linux_sandbox_driver.py:139-152`）未传 `--start-maximized` / `--window-position=0,0`，依赖旧会话恢复时窗口可能未最大化。
    3. **架构级输入缺陷：用单 Tab CDP `Page` 视口注入替代 X11 真实输入**：`guest_daemon.py:405-435` 与 `linux_sandbox_driver.py:185-220` 将鼠标/键盘事件发往单个缓存的 `ws://127.0.0.1:9222/devtools/page/<id>`（`Input.dispatchMouseEvent`），该 CDP 接口只认单个网页渲染视口坐标，完全无法点击浏览器标签栏/地址栏/扩展/窗口按钮；网页内点击也因未扣除 Chrome 顶栏高度（约 88~125px）而严重偏移；`self._cdp_ws` 永久缓存首个 Tab 且从不读取回包（高频 `pointer_move` 易塞满缓冲），切换/新建 Tab 后失联；且 `translate_structured_input_to_cdp` 硬编码 `button="left"`（右键/中键失效）并丢失 `key`/`windowsVirtualKeyCode`/`modifiers`。应改为在沙箱内通过 X11 XTest（鼠标移动/点击/滚轮 + 按键）结合 CDP `Input.insertText`/`imeSetComposition`（仅用于 CJK/IME 文本提交）实现完整桌面级交互。
    4. **UDS 控制通道无锁并发竞态**：`docker_backend.py:472-476` 的 `_send_cmd` 写 JSON 帧后直接 `await handle.reply_queue.get()`，缺少 per-handle `asyncio.Lock`，高频 `pointer_move` 与 `capture_preview`/`request_keyframe`/`write_bytes` 并发时响应错乱或超时。
    - 已确认同类位点：`session_pane.tsx:282`、`CleanSlateApp.tsx:199`、`WorkbenchSessionPage.tsx:277`（硬编码或读错 `screen_width`）；`docker_backend.py:198,280`、`asgi_app.py:126-130`、`sandbox_zygote.py:233`（各处对 `hardware_profile` 与 `prof.screen_width/height` 取值不一致）；`docker_backend.py:472-525` 全部 6 个 `_send_cmd` 调用方共用无锁 `reply_queue`。
- 测试缺口：现有单测仅验证 `translate_structured_input_to_cdp` 返回固定字典结构与 `mapClientPointToRemote` 数学公式，未在真实沙箱中验证：（1）`Profile.screen_width/height`、Xvfb 尺寸、Chromium 窗口几何与前端 `<canvas>` 尺寸四者一致且铺满视口；（2）真实点击浏览器地址栏/新标签按钮/网页按钮后页面或 URL 发生可观察状态变化；（3）右键/滚轮/回车/退格/快捷键/中文 IME 与切 Tab 后输入仍生效；（4）高频 `pointer_move` 与 `capture_preview` 并发下 `_send_cmd` 零错序。需在单测、容器集成测试及真实 Chromium E2E 三层补测。
- 线索：`.scratch/repro_fullscreen_and_click.py`（已实证 Profile `#94` `1920×1080` vs `1366×768` 错配、`--start-maximized` 缺失、右键硬编码 `left` 与活容器 X11 几何 `1365×767`）。
- 处理：a8c7c1d；resolution=resolved；reason=统一 ProfileRecord/HardwareProfile/Xvfb/Canvas 分辨率真源与窗口初始最大化几何（保留独立弹窗几何），改为沙箱内 libXtst 全桌面 X11 输入并辅以 Unicode KeySym 与活跃页 CDP 兜底，为 UDS 控制通道补齐写锁与 req_id 多路复用并通过单测与前端单测验证
