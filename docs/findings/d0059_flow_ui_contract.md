---
did: "d0059"
created_at: "2026-12-13T23:27:25+08:00"
slug: "flow_ui_contract"
---
# d0059 Google Flow 走 Angular UI 路由（batchexecute RPC 不透明，不适合直调）

- 来源：s0033 spike（US-thd 只读探测）
- 结论：Flow 前端为 Angular AiSandbox SPA，数据经 `/_/AiSandboxAngularFrontend/data/batchexecute` 的不透明 rpcids 调用；项目路由为 `/project/<uuid>`，composer 为 FLOW-PROMPT-BOX + ProseMirror 提示词框 + FLOW-GENERATE-ICON-BUTTON，当前图像模型显示「🍌 Nano Banana 3」；适配器应 UI 驱动，积分余额在首页/项目页正文未见显式数字。
- 证据：docs/spikes/s0033_flow_contract_probe/report.md（首页项目卡 DOM、项目页侧边栏与 composer 快照、batchexecute 资源清单）。
- 影响：t0385 flow 适配器实现路径（UI 定位/轮询/下载）与 AC-0005 逐项实测口径。
- 实施期补充（t0385，US-thd 实测）：
    - 设置面板为互斥单选组：Image/Video 模式、Frames/Ingredients 输入、画幅、分辨率（360p/720p）、输出数 x1-x4；无时长控件，现行视频模型产出固定 8 秒（ffprobe 实测 8.04s）。
    - 面板打开时正文含 `Generating will use N credits`（视频 48、图片 0），可作提交前费用预估；面板关闭时不可见。积分余额数字在首页/面板/头像路径均未见。
    - Frames 模式 composer 有 Start/End 槽位按钮，点击开媒体选择器，`Upload media` 后出现隐藏 file input（不在 AX 快照），须经 `DOM.querySelector` + `DOM.setFileInputFiles` 按选择器设文件（`DOM.performSearch` 被隧道拒绝）。
    - 视频家族：Omni 1.2 Flash、Veo 3.1 - Lite、Veo 3.1 - Lite [Lower Priority]；播放器 `<video>` 播放签名 `flow-content.google/video/<uuid>` 直链（主机可直取，注册名含像素与音轨）。图片查看器 `Download media` 直下全分辨率 JPG；视频查看器下载为二级格式菜单（270p GIF/720p Original/1080p Upscaled/4K·50 credits），1080p 需服务端处理约 30 秒落盘 `/exchange/downloads`。
    - 格式菜单项在打开动画期点击可落空（分发成功≠激活），须点击至菜单关闭；对话框动画期点击可落背板误触取消。
    - 新生成瓦片先出现乐观临时 asb token，数秒内换为持久 token，资产 ID 须两次连续轮询稳定后认定；图片 token 带 `=s512-rw` 等渲染后缀，资产身份须归一化剥离。
    - 首页项目卡按钮为 `Edit project title`（内联 `input.title-input` + `Save project title`）与 `Delete project`（确认对话框内同名按钮）；首页水合滞后于 DOM 就绪，早期点击可无响应须重试至表单/对话框实际出现。
- 现状：有效
