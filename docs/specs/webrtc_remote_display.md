---
slug: webrtc_remote_display
status: active
---
# 需求规范：远程画面流传输、原生输入与多窗工作台

本规约定义单核架构下同源二进制 `CBSF/CBAU` WebSocket 表面流、原生画布 `NativeSurfaceCanvas` 键鼠/IME/按需粘贴交互以及 `1–6` 窗统一工作台 `UnifiedWorkbench` 的行为契约。前端实现概览见 [前端架构](../blueprint/frontend.md)。

## 1. 同源二进制 `CBSF/CBAU` 表面流协议与会话授权

1. **同源 WebSocket 通道（`WS /stream/{profileId}/surface`）**：
    - 握手升级前由 `cbrowser-core` 强制校验有效 `cbrowser_session` 登录会话、`Origin` 允许源白名单（不符以 `4401` 关闭）及目标环境存在性（不存在以 `4404` 关闭）；接入时若目标沙箱尚未启动则自动拉起沙箱并下发首条文本元数据 `{"type": "surface_info", "width": W, "height": H}` 及完整关键帧请求。
2. **三态画面帧（`CBSF`）与压缩音频帧（`CBAU`）**：
    - 远端物理分辨率由环境绑定配置决定（默认 `1920×1080`，客户端窗口缩放或分屏几何变化绝不篡改远端浏览器视口尺寸；运行中修改分辨率产生 `config_pending=true`，点击「应用并重启」后生效）。
    - 服务端 `SurfaceSessionController`（`next_core/surface_stream.py`）将虚拟屏幕像素编码为零 Base64 的二进制 `CBSF` 帧：画面无变化时为静止零帧（`STATIC_ZERO_FRAME`），局部变化发送 zlib 压缩无损脏块（`LOSSLESS_DIRTY_TILES`），连续大区域变化切换区域运动模式（`REGIONAL_MOTION`）。
    - **变化驱动区域采集**：观看期间沙箱以根窗口 `XDamage` 事件（根坐标矩形，覆盖托管子窗口）决定读回范围——静止时零像素读回，局部变化仅读取与变化相交的分块并与客户端最终像素一致，读屏期间再次变化由下一 tick 的事件接续；事件清除采用「先 Subtract 后读屏再轮询」时序，关键帧/重新接入走完整首帧；DAMAGE 不可用时回退整屏差量路径（行为不变、仅失去零读屏收益）。
    - 远端音频编码为带可听峰值标志位的二进制 `CBAU` PCM 帧；每标签页静音开关通过 `audio_control` 控制并独立持久化于本标签页 `sessionStorage`（`cbrowser.session.audio_muted.${profileId}`），环境配置 `mute_audio=true` 时服务端直接抑制音频帧下发。
    - **查看器驱动采集（停采不 shutdown）**：沙箱内持续读屏/分块比较/编码仅在存在真实查看器时运行；常驻启动、仅自动化连接或仅控制连接均不触发持续抓取。首位查看器接入开启采集并下发完整首帧（静止画面亦然），最后一位查看器离开满 30 秒宽限后停止周期性读屏、比较与编码，宽限期内重新接入取消回收；浏览器、实例标识、休眠配置、音频、剪贴板与自动化保持可用。

## 2. 原生画布（`NativeSurfaceCanvas`）、输入与按需粘贴门控

- **原生 `<canvas>` 渲染**：工作台直接挂载 `<canvas>` 解码绘制 `CBSF` 脏块并按远端物理分辨率精确映射指针坐标，不绘制模拟外层浏览器地址栏或标签栏。
- **键鼠、IME 与失焦按键释放**：直接采集鼠标移动/点击、滚轮、键盘按键及宿主输入法组合完成文本（`TEXT_COMMIT`）转发至沙箱；查看器切换焦点或断开连接时，`SurfaceSessionController` 自动合成并释放未松开的修饰键/鼠标按键防止远端卡键。
- **三级剪贴板隐私门控与纯净画面**：
    - `NativeSurfaceCanvas` 监听浏览器标准 `onPaste` 事件，在 `clipboard_mode` 允许（默认 `seamless`）时将用户主动粘贴的纯文本经 `action: "paste"` 提交远端；`isolated`（`clipboard_sync=false`）模式下阻断跨端粘贴和复制。macOS 的 Ctrl+V 不触发原生粘贴事件，仅在可信按键时通过安全上下文读取一次宿主剪贴板，检查焦点、连接与同步模式后发送，拒绝授权时跳过。仅 `seamless` 向聚焦端发送 `clipboard_update`，安全上下文允许写回宿主剪贴板；写回失败（非安全上下文、剪贴板权限拒绝或写入/兜底复制均失败）时在应用内显示 3 秒自动消失的 Toast 说明原因并提示改用 `127.0.0.1` 或 HTTPS，失焦窗格与 `isolated` 模式不提示。切换立即生效，不要求重启。
    - 前端不调用后台 `navigator.clipboard.readText()` 轮询读取宿主机剪贴板，已连接会话画面保持零常驻浮层遮挡（所有工具栏浮层均为用户点击或悬停按需呼出）。

## 3. 1–6 窗单一统一工作台（`UnifiedWorkbench`）

1. **工作台入口与单/多窗统一舞台**：
    - 本标签页尚无会话目标时，访问 `/session` 打开工作台入口页，通过 `GET /api/v1/profiles/collection?status=running_exact` 精确列出当前处于 `running` 态的就绪环境供一键打开（无运行中环境时展示清晰空状态并引导前往环境管理启动）。
    - 单窗（`/session/:profileId`）与多窗分屏（`/session?view=split`，分屏成员与布局保存在本标签页 `sessionStorage` 的 `cbrowser.workbench`，不跨标签页污染）共用同一 `UnifiedWorkbench` 外壳（顶栏 `SessionHeader`、动态舞台 `1–6` 格、右侧 300px 可折叠 `SessionDetailsPanel` 与 `FocusModeToolbar`）。
    - 任何减窗操作使分屏成员数从 `>= 2` 降至 `1` 时自动归一化路由至 `/session/:remainingProfileId` 纯净单窗，降至 `0` 时返回 `/session` 入口；单多窗切换、拖拽窗格标题栏中央交换/四边停靠、拖动实屏分隔线调比例（双击恢复均分、方向键步进）期间，存续 `NativeSurfaceCanvas` 保持零重挂载、不中断画面与输入。
2. **多窗焦点联动、专注模式与会话阶段呈现**：
    - 多窗模式下顶栏环境切换器、状态徽标、待应用提示与右侧详情栏（`< 1280px` 自动转为右侧悬浮抽屉）实时绑定当前聚焦窗格；多窗点击顶栏停止按钮先弹出轻量锚定确认浮层，移出窗格或关闭浏览器标签页只断开本页连接、绝不停止底层浏览器沙箱。
    - **全屏专注模式**：隐藏侧栏与顶栏使画面铺满视口，鼠标悬停顶部边缘呼出退出工具条，**不响应 `Esc` 退出**（保留 `Esc` 给远端网页交互），进出专注模式零重挂载。
    - **分级阶段呈现**：等待态仅渲染轻量加载指示，故障态渲染可诊断重连面板，已连接态（`connected`）隐藏一切等待遮罩。

## 4. 验收判据摘要

- [x] AC-001：同源 `/stream/{id}/surface` 在会话或 `Origin` 非法时以 `4401` 拒绝，合法接入后正常传输二进制 `CBSF` 画面与 `CBAU` 音频并精确映射键鼠/IME 输入。
- [x] AC-002：`/session` 入口页通过 `status=running_exact` 准确展示全部运行中环境；`UnifiedWorkbench` 支持 1–6 窗自由分屏、拖拽换位与分隔线调比例且画布零重挂载。
- [x] AC-003：剪贴板仅经用户主动粘贴 按 `clipboard_mode` 受控提交，会话画面零常驻浮层遮挡；`seamless` 写回宿主剪贴板失败时显示 3 秒自动消失应用内 Toast，专注模式悬停顶边退出且不劫持 `Esc`。
- [x] AC-004：关闭或刷新外部标签页仅断开当前查看器连接，不停止运行中的浏览器沙箱。
- [x] AC-005：无人观看（含常驻启动与仅自动化）时持续抓屏为零，最后一位查看器离开满 30 秒后周期性读屏/比较/编码全部停止；重新接入恢复完整首帧，沙箱实例与休眠设置不变。
- [x] AC-006：观看期间画面静止时像素读回与新增帧为零，局部变化仅读取相交分块且最终像素与整屏参考一致，读中再脏不漏最终状态，连续运动帧率不低于整屏采集基线的 90%。
