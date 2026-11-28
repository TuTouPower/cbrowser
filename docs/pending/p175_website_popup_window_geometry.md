---
pid: "p175"
slug: "website_popup_window_geometry"
status: "parked"
reason: "按用户要求暂搁，保留窗口管理重构方案和复现证据"
---
# p175 网站独立弹窗被强制最大化并移除窗口装饰

## 现象

用户 2026-11-28 报告 Apple Support 在线客服流程差异。对照截图显示确认页打开独立聊天小窗并等待客服。隐私浏览器截图显示 Apple 页面在联系人表单上弹出 `Request not submitted`。预期提交成功后，聊天窗在同一远程桌面内独立显示，可交互、可关闭，原页可继续使用。

隔离容器中的合成流程成功创建聊天窗、导航至不同源、经 `window.opener.postMessage` 通知原页，并用 `window.close()` 关闭小窗。实际弹窗却铺满 1280×800 远程桌面，窗口装饰被移除。Apple 的提交错误仍缺该次请求的 HTTP 状态、站点错误码或浏览器失败原因，暂无法确定与窗口显示缺陷的关联。

## 影响与同类位点

- 确认点击时先开空窗再异步导航、异步请求完成后再开窗两条路径均受影响。原页仍在，但被整屏小窗遮住，窗管标题栏和关闭控件消失。普通 `target="_blank"` 链接实测仍在原浏览器窗口内开新标签。
- 同一 Openbox 规则对所有匹配的顶层窗口生效。启动时 `_configure_window` 还会遍历同 PID 的全部可见窗口，并逐个移至原点、改为屏幕尺寸。恢复会话时已有多个窗口和原生对话框的用户影响待单独验证。小窗实测报告的 X11 类型为 `_NET_WM_WINDOW_TYPE_NORMAL`，与普通浏览器窗口同属该类型。
- Selkies 适配层的 `noopener` 包装安装于宿主 Chrome 的 viewer 文档。站点脚本运行于容器内的 CloakBrowser，合成弹窗实测保留 `opener`。原生 JS Dialog 和 CDP popup 归属分别由 p032、p033 追踪。

## 根因

架构根因是将 Profile 的固定远程屏幕分辨率落实为浏览器窗口统一填屏。虚拟显示器的尺寸约束经进程参数、窗管规则和启动期 PID 批量改窗作用于具体应用窗口。以下两处设置已通过新开弹窗对照验证。

1. `BrowserRunner.setup_display` 生成的 Openbox 规则用 `class="*"` 匹配窗口，同时设置 `maximized=yes` 和 `decor=no`。站点点击打开的小窗也被最大化并隐藏窗口装饰。见 `src/backend/cbrowser/runtime_agent/runner.py:409-423`。
2. `BrowserRunner.start` 向 Chromium 传入进程级 `--window-position=0,0` 和 `--window-size=<屏幕尺寸>`。Chromium 使用这两个参数覆盖新窗口尺寸及位置。只移除 Openbox 规则时，小窗仍接近整屏。见 `runner.py:698-710`。 [Chromium 窗口定位实现](https://chromium.googlesource.com/chromium/src/+/77c8de165e38d2772d0b80e0ea1a3e7d6b83bd35/chrome/browser/ui/browser_window_state.cc#156)

同一测试页请求 380×660 的弹窗内容区，位置为 (60, 50)。CDP 外窗测量和 X11 窗口属性如下。

|Openbox 通配规则|Chromium 几何参数|外窗尺寸与位置|状态与窗管装饰|
|---|---|---|---|
|启用|保留|1280×800，(0, 0)|最大化、无装饰|
|移除|保留|1278×777，(1, 18)|普通、带装饰|
|启用|省略|1280×800，(0, 0)|最大化、无装饰|
|移除|省略|380×694，(60, 50)|普通、带装饰|

## 架构方案

将 Profile 定义为固定分辨率的远程桌面。Browser Runner 与 Xvfb 建立虚拟显示器并校验分辨率、DPR、窗管和浏览器就绪。Chromium 负责创建标签页和窗口、维护 opener、恢复会话。Openbox 负责实际尺寸、位置、层叠、焦点和窗框。Selkies 采集整张远程桌面，工作台在同一 Profile 窗格内呈现全部窗口并转发输入。

移除 Chromium 进程级尺寸和位置参数、Openbox 通配最大化和去装饰规则、Runner 按 PID 批量移动和缩放窗口的逻辑。同步更新 readiness 和验收契约，将固定尺寸约束落实到虚拟屏幕及视频帧。主窗、小窗和恢复窗口遵循原生窗口布局。

## 测试缺口

- `tests/e2e/test_browser_runtime_e2e.py::test_ac002_subsystem_readiness_and_geometry` 测主窗几何和 DPR。自动化探针 `tests/fixtures/automation_probe/probe_client.py:65-71` 能发现、加载及关闭 popup，仅断言页面层可用性。Selkies E2E 的 `window.open` 路径覆盖宿主 viewer 复制标签页及身份，缺容器内站点独立窗口验收。
- Browser Runtime E2E 补两条跨源弹窗路径，验证 CDP 独立窗口 ID、X11 尺寸与装饰、与原页通信、关闭后原页仍可交互。同场验证固定屏幕尺寸与 DPR、普通新标签，以及多窗口恢复后的原生布局。
- 工作台黑盒从 viewer 点击进入合成聊天流程，验证流画面内出现小窗、可用指针输入及关闭后回到原页，并确认工作台调整窗格时远程屏幕和采集尺寸保持稳定。Apple 报错验证需要一次用户侧失败请求的脱敏 HTTP 状态和错误码，或浏览器侧请求失败原因。

## 复现

在 OrbStack 隔离容器中用生产 `BrowserRunner` 启动 CloakBrowser `146.0.7680.177.3`、Xvfb、Openbox。当前 `main` 源码和部署所用 Browser 镜像均复现。脚本使用临时 Profile、容器回环测试页和只读引擎缓存。对照仅修改临时容器的 Openbox 配置及探针启动参数。

- `bash .scratch/popup_window_probe/run.sh current_main keep`
- `bash .scratch/popup_window_probe/run.sh deployed_image keep`
- `bash .scratch/popup_window_probe/run.sh current_main omit`

三次均通过探针断言。原始测量在 `.scratch/popup_window_probe/*_keep.log` 和 `.scratch/popup_window_probe/current_main_omit.log`。

- 处理：不办
- 暂搁：按用户要求暂搁，保留窗口管理重构方案和复现证据
