# Task spec

## 背景

- 现象：以运行中的 `Japan-ttp` 环境（`ce833037-c8a0-4e85-836d-ba76936a4863`，`clipboard_sync=true` / `clipboard_mode=paste_only`）实测 `NativeSurfaceCanvas` 会话剪贴板交互，复现以下缺陷：
    1. 在远端输入框按下 `Command+V`（`Meta+KeyV`），输入框先写入字母 `v`，随后再插入宿主剪贴板文本（实测结果 `'vHOST_PASTED_ABC'`）；在 Chrome 地址栏（Omnibox）按下 `Command+V`，实际粘贴出远端旧剪贴板 `'SELECT_AND_COPY_ME'` 而非宿主剪贴板 `'REAL_HOST_CLIP'`；在远端输入框按下 `Control+V`，则同时粘贴远端 X11 剪贴板与宿主剪贴板（双倍粘贴）。
    2. 在远端浏览器内执行复制操作均无法同步到宿主机剪贴板：按下 `Command+C`（`Meta+KeyC`）不仅不会复制，还会将已选中的输入框内容覆盖为字母 `'c'`；按下 `Control+C` 或点击页面/菜单中的 Copy（如 `document.execCommand('copy')` / 右键菜单 Copy）可将文本写入容器内 X11 `CLIPBOARD`（`OWNER=0x800000`），但宿主机剪贴板始终保持原值不变。
- 影响：所有开启 `clipboard_sync` 的单核远程会话窗格（尤其 macOS 宿主浏览器用户）在粘贴时被注入多余字符 `v` 或在地址栏粘贴错内容/双倍粘贴，且无法通过 `Command+C`、`Control+C`、`Command+X` 或远端页面/右键菜单 `Copy` 将任何内容复制到宿主机剪贴板；与前端 `i18n.tsx`（`formClipboardSyncHelp`）承诺的双向同步能力不一致。受影响文件包括 `src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx`、`src/frontend/src/features/browser-session/session_pane.tsx`、`src/backend/cbrowser/next_core/guest_daemon.py`、`src/backend/cbrowser/next_core/docker_backend.py`、`src/backend/cbrowser/next_core/asgi_ws_streams.py`、`src/backend/cbrowser/next_core/surface_stream.py`、`src/backend/cbrowser/next_core/state_store.py`、`src/backend/cbrowser/next_core/profile_queries.py`、`src/backend/cbrowser/next_core/profile_routes.py`。
- 根因：属产品缺陷（非用户环境或配置问题，`Japan-ttp` 已开启 `clipboard_sync=true` 且控制面运行于安全上下文 `127.0.0.1:56661`）：
    1. **粘贴/快捷键键盘事件透传与截断缺失**：`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:483-491`（`handleKeyDown`）计算 `isClipboardCombo = (ev.metaKey || ev.ctrlKey) && (ev.code === "KeyV" || ev.code === "KeyC")` 仅用于跳过 `PREVENT_HOST_DEFAULT_CODES` 的 `preventDefault()`，仍将 `key_down`（如 `MetaLeft` + `KeyV` / `KeyC`，或 `ControlLeft` + `KeyV`）通过 `emitWire` 发往远端 Linux X11。Linux Chromium 不将 `Super_L + v/c` 识别为粘贴/复制，直接将其当作普通字符输入导致输入框写入 `'v'` 或用 `'c'` 覆盖选中文本；`ControlLeft + KeyV` 则先触发远端 X11 自有剪贴板粘贴，再与宿主 `onPaste` 触发的 `action: "paste"` 叠加成双倍粘贴。
    2. **原生 X11 UI 粘贴竞争与按键冲突**：`src/backend/cbrowser/next_core/guest_daemon.py:512-585`（`X11InputInjector.paste_utf8_text`）在独立连接 `sel_dpy` 调用 `XSetSelectionOwner(..., 0)` 后仅调用 `XFlush(sel_dpy)`（未 `XSync(sel_dpy, 0)`）即通过 `self._dpy` 发送 XTest `ControlLeft+KeyV`；同时当宿主 `KeyV` 尚处于按下态（且 macOS 会吞掉组合键 `KeyV` 的 `keyup`）时，远端 X11 的 `KeyV` 已被占用导致 `XTestFakeKeyEvent(KeyV, press)` 失效或 Chrome 仍读取自身缓存的旧剪贴板（如 Omnibox 复现中的 `'SELECT_AND_COPY_ME'`）。另 `guest_daemon.py:947`（`_cdp_call`）只取 `/json` 首个 `type == "page"` 目标，不覆盖扩展弹窗等非 `page` 焦点目标。
    3. **远端到宿主复制同步全链路缺失**：`state_store.py:129`、`profile_queries.py:44`、`profile_routes.py:117` 与 `session_pane.tsx:370` 将 `clipboard_sync=true` 统一映射为 `"paste_only"` 而非 `"seamless"`；`guest_daemon.py` 缺少监听/读取 X11 `CLIPBOARD` 选区变更（如 XFixes `SelectionNotify` / `XConvertSelection`）的通道；`docker_backend.py`（`_pump_uds`）与 `asgi_ws_streams.py`（`handle_surface_websocket`）未转发沙箱剪贴板变更事件（`surface_stream.py:262` 的 `read_sandbox_clipboard_to_host` 在 `src/` 中无调用方）；`NativeSurfaceCanvas.tsx` 未实现 `onCopy`/`onCut` 拦截及接收远端剪贴板写入宿主机剪贴板。（注：当前 `docs/specs/webrtc_remote_display.md` 与 `docs/blueprint/domain.md` 将单核剪贴板约定为 `onPaste` 单向 `paste_only`，转 `todo` 实施双向同步时需同步更新规约与蓝图。）
    4. **已确认同类位点**：`NativeSurfaceCanvas.tsx:483` 同块逻辑中的剪切组合键 `Command+X`（`Meta+KeyX`）及缺失的 `onCut` 处理（同样会向 Linux X11 发送 `MetaLeft+KeyX` 覆盖选中文本为 `'x'` 且无法回传剪贴板）。另需单列提示（未并入本缺陷确认范围）：其他 macOS `Command` 文本编辑快捷键（如 `Command+A` / `Command+Z`）当前也在 `NativeSurfaceCanvas.tsx` 直接以 `MetaLeft` 透传给 Linux X11，其中 `MetaLeft+KeyA` 现已被 `p195_surface_fullscreen_and_input.test.tsx:142-150` 显式断言。
- 测试缺口：
    1. `src/frontend/src/next_workbench/p195_surface_fullscreen_and_input.test.tsx` 仅测试了普通按键、IME 与 `MetaLeft+KeyA` 抬键释放，未对 `clipboardMode !== "isolated"` 下的 `Meta+KeyV`、`Control+KeyV`、`Meta+KeyC`、`Meta+KeyX` 按键透传抑制以及 `onPaste` / `onCopy` / `onCut` 与远端剪贴板同步事件做断言。
    2. `tests/unit/test_next_core.py:163-165` 仅在内存态 `SurfaceSessionController` 验证了 `PASTE_ONLY` 下的 `explicit_paste_from_host` 与 `read_sandbox_clipboard_to_host() is None`，`tests/unit/test_p195_surface_fullscreen_and_input.py` 仅用桩注入器测键位映射，均未验证真实 Xvfb+Chromium 下 `paste_utf8_text` 的 `XSync`/按键隔离与 X11 `CLIPBOARD` 变更回读，也未覆盖 `docker_backend` / `asgi_ws_streams` 的 `SEAMLESS` 双向通道。
    3. `tests/e2e/test_p192_real_browser_ui_e2e.py` 缺少真实浏览器会话下 `Command+V`（网页输入框与 Omnibox）、`Control+V`、`Command+C`、`Control+C` 与页面/菜单 Copy 按钮的端到端验收测试。
- 线索：`.scratch/repro_clipboard2.py` 与 `.scratch/repro_omnibox.py`（针对 `Japan-ttp` 运行中容器复现网页输入粘贴 `v` 泄漏、`Meta+C` 覆写 `c`、`Ctrl+C`/按钮复制不回传宿主机、Omnibox 粘贴旧值）。

## 契约区

### 范围

- 修复 `NativeSurfaceCanvas` 剪贴板快捷键拦截与事件处理：在 `clipboard_sync` 开启时阻止宿主 `Command+V`、`Control+V`、`Command+C`、`Command+X` 透传字母按键或错误修饰键到远端 X11，消除粘贴泄漏字符 `v`、复制/剪切覆写字符 `c`/`x` 与 `Control+V` 双倍粘贴，并将 macOS `Command+C`/`Command+X` 正确触发远端复制/剪切动作。
- 修复 `guest_daemon` X11 粘贴同步与焦点保护：在向 Chrome 地址栏（Omnibox）等原生 X11 控件粘贴时确保 `XSetSelectionOwner` 同步完成且不被宿主未释放按键干扰，并修复多窗口/扩展弹窗下的聚焦判断与文本注入稳定性。
- 打通 `clipboard_sync=true` 的双向剪贴板同步（`seamless`）：将 `clipboard_sync=true` 默认与补丁归一映射升级为 `seamless`，在容器内监听并读取 X11 `CLIPBOARD` 文本变更（覆盖 `Ctrl+C`、`Cmd+C`、`Cmd+X`、页面 `Copy` 按钮与右键菜单 `Copy`），经 UDS、后端协调与表面流 WebSocket 实时回传至聚焦的安全上下文宿主机浏览器写入本机剪贴板。
- 保持 `clipboard_sync=false`（`isolated`）严格双向隔离（允许远端沙箱内部独立复制/粘贴，阻断跨宿主机与沙箱的双向传输），保持全链路零剪贴板明文日志、零后台读取轮询与零常驻浮层，并同步更新规约/蓝图与自动化测试。

### 非范围

- 不修改非剪贴板类的 macOS `Command` 文本编辑快捷键（如 `Command+A`、`Command+Z` 等），保持已有 `MetaLeft+KeyA` 行为与单测语义不变。
- 不引入后台定时轮询读取宿主机剪贴板，不在非安全明文 LAN HTTP 下绕过浏览器安全上下文限制，也不弹出常驻剪贴板权限提示浮层。
- 不支持图片或富文本二进制剪贴板同步（仅支持 UTF-8 纯文本）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：在开启剪贴板同步的运行中远程会话内聚焦网页输入框或浏览器地址栏后，从宿主机按下 `Command+V` 或 `Control+V` 粘贴纯文本时，远端目标位置仅准确插入宿主机当前剪贴板文本，不输入额外字母 `v`，不发生双倍粘贴，也不在地址栏粘贴出远端陈旧剪贴板文本。
- [x] AC-0002：在开启剪贴板同步的运行中远程会话内于远端输入框选中文本后按下 `Command+C` 或 `Command+X` 时，不会将选中文本替换为字母 `c` 或 `x`，能够正常完成远端复制或剪切，并将对应纯文本同步写入安全上下文宿主机剪贴板。
- [x] AC-0003：在开启剪贴板同步的运行中远程会话内通过 `Control+C`、网页内置复制交互或远端浏览器右键菜单 `Copy` 复制文本后，复制内容实时同步写入安全上下文宿主机剪贴板；若宿主机页面处于非安全 HTTP 上下文则静默跳过写入，不弹出常驻浮层且无未捕获页面错误。
- [x] AC-0004：在关闭剪贴板同步（隔离模式）的运行中会话内，宿主机粘贴文本不会进入远端沙箱，远端复制内容也不会外泄至宿主机剪贴板，而远端沙箱内部自身的复制/粘贴操作仍可独立正常工作；切换剪贴板同步开关即时生效且不产生待应用重启标记。
- [x] AC-0005：剪贴板同步全程不在后端日志、前端日志或状态检查点中记录剪贴板明文内容，不后台轮询读取宿主机剪贴板，且会话画面保持零常驻剪贴板浮层遮挡。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试（前端组件行为由 Vitest + jsdom 验证，服务端状态仲裁与 UDS/WebSocket 协议由 pytest 单元/集成测试验证，X11 选区、Omnibox 粘贴、右键菜单复制及真浏览器安全上下文剪贴板读写由 `CBROWSER_RUN_E2E=1` 容器与无头 Chromium E2E 自动验证）。

## 上下文区

- 关联 spec：docs/specs/webrtc_remote_display.md
- 来源：用户针对 `Japan-ttp` 实机汇报的剪贴板缺陷与 `t0388` draft 复现分析（另涉及 `docs/specs/profile_management.md` 中 `clipboard_sync` 即时字段语义）

### 有意不测

- 跨公网 HTTPS 反向代理或真实物理 macOS 桌面 Safari 手工触发路径：容器 E2E 使用同机回环安全上下文 Chromium 与无头宿主浏览器模拟键盘/剪贴板事件；浏览器原生剪贴板能力门控已覆盖安全上下文判定分支。

### 测试策略

- **前端单测（Vitest）**：在 `src/frontend/src/next_workbench/p195_surface_fullscreen_and_input.test.tsx` 及会话窗格测试中验证 `clipboardMode="seamless"` 与 `"isolated"` 下 `Meta+KeyV/C/X`、`Control+KeyV/C/X` 的键事件拦截/映射、`onPaste` / `onCopy` / `onCut` 处理、远端剪贴板 WS 推送写入及非安全上下文静默跳过（零常驻浮层、零 `readText` 轮询）。
- **后端单测与集成（pytest）**：在 `tests/unit/test_next_core.py`、`tests/unit/test_p195_surface_fullscreen_and_input.py` 与新增/扩展测试中覆盖 `clipboard_sync=True <-> seamless` 映射与热切换不产生 `config_pending`、`SurfaceSessionController` 双向剪贴板门控、UDS/WebSocket 双向剪贴板推送及敏感明文零日志脱敏断言。
- **双镜像真浏览器 E2E（`CBROWSER_RUN_E2E=1`）**：在 `tests/e2e/test_p192_real_browser_ui_e2e.py`（或专属 E2E 用例）对真实 `cbrowser-core` + `cbrowser-zygote` + Chromium 验证：网页输入框与 Omnibox 的 `Cmd+V` / `Ctrl+V`、选中内容 `Cmd+C` / `Cmd+X` / `Ctrl+C` 与页面 Copy 同步回宿主剪贴板、以及 `clipboard_sync=false` 双向隔离。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无（已在 `cbrowser-zygote:2.0.0` 容器内实测确认 `libX11.so.6` 与 `libXfixes.so.3` 可用，且已在 `Japan-ttp` 实测确认 Chrome `SelectionRequest`、`UTF8_STRING`、`execCommand('copy')`、`Ctrl+C` 与 `Meta+KeyV/C` 实际行为）。

### 风险与回退

- 风险：
    1. 宿主机向远端粘贴时，`guest_daemon` 自身通过 `XSetSelectionOwner` 写入 X11 `CLIPBOARD` 也会触发一次 XFixes `SelectionNotify`；若未与外部应用写入区分或去重，可能引发回声循环把刚粘贴进沙箱的文本又推送回宿主机。须在 `guest_daemon` 内忽略自持有窗口（`paste_utf8_text` 临时窗口）引发的 `SelectionNotify` 并在远端读取时按窗口/内容去重防回环。
    2. 非按键触发的远端点击复制（如右键菜单 `Copy` 或网页按钮）到达前端时可能已超出浏览器的同步键盘事件帧，若浏览器页面处于失焦状态或未获得用户手势，异步 `navigator.clipboard.writeText` 可能被拒绝；须在聚焦状态利用点击/按键激活窗口写入并静默兜底失败，不破坏用户交互也不弹阻塞警告。
    3. 修改 `guest_daemon.py` / `NativeSurfaceCanvas.tsx` 后需重建生产镜像 `cbrowser-core` 与 `cbrowser-zygote` 及 `src/frontend/dist` 方可生效于运行中服务。
- 回退：通过标准 Git 单提交回退本次变更并恢复 `clipboard_mode` 原先的 `paste_only` 语义即可回到基线。

### 依赖与约束

- `libX11.so.6` 与 `libXfixes.so.3` 已内置于 `cbrowser-zygote:2.0.0` 基础镜像，无需新增外部 CLI 工具（如 `xclip`/`xsel`）。
- 遵循 `docs/blueprint/conventions.md` 第 4 节隐私隔离规范：严禁在生产日志、SSE 事件或检查点写入明文剪贴板文本；遵守 `docs/specs/webrtc_remote_display.md` 零后台 `readText()` 轮询与零常驻浮层原则；若新增/修改测试用例数，须同步校验 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md`。

### Finalization 时更新的 blueprint

- `docs/blueprint/domain.md`：更新第 2 节三级剪贴板模式说明，将 `clipboard_sync=True` 对齐为双向模式 `seamless`（支持宿主按需粘贴与远端复制同步）并保持 `clipboard_sync=False` 对应 `isolated`。
- `docs/blueprint/frontend.md`：更新第 3 节「输入与剪贴板门控」说明，记录 `Cmd/Ctrl+V/C/X` 快捷键拦截及安全上下文下远端剪贴板回写逻辑。
- `docs/blueprint/decisions/20261205_single_core_cbsf_http_architecture.md`：补充或新增增量 ADR 说明单核表面流剪贴板从单向 `onPaste` 演进为 `clipboard_sync` 门控的双向纯文本同步。
