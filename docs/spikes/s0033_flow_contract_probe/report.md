---
slug: "flow_contract_probe"
created_at: "2026-12-13T23:24:48+08:00"
status: "completed"
sid: "s0033"
---

# Spike report: Google Flow 页面路由、内部 API 与模型/积分只读契约探测

## 问题

在 US-thd 测试环境只读核实 Google Flow 当前页面路由、数据形态（内部 API/DOM）、项目与 composer 结构、可用模型与积分显示位置，以及角色库等次要能力入口，为 t0385 的 flow 站点适配器定实现路径（UI 驱动 vs RPC 直调），不执行任何生成（不消耗积分）。

## 成功判据

- 首页与项目页路由、项目卡 DOM 标记、composer 元素（提示词框/模型选择/生成按钮）可定位；
- 数据通道形态明确（RPC 域名与调用方式）；
- 模型名与积分显示位置有实测证据或明确「页面未见」结论。

## 尝试

- 经既有 `cbrowser-agent run` 在 US-thd（`#90`）只读探测：首页加载与正文/资源清单（performance entries）、项目卡 DOM 结构、工作区项目页正文与快照节点（composer、侧边栏、媒体瓦片）。
- 未新建项目、未输入提示词、未触发任何生成（零积分消耗）。

## 证据

- 首页 `https://flow.google.com/`：已登录态，有既有项目卡（`flow-project-card` 自定义元素，内含 `a[aria-label="Open project"][href^="/project/<uuid>"]` 与 `.project-title-text` 项目名、edit/delete 按钮）；`New project` 浮动按钮可定位（button「New project」）。
- 项目页 `/project/<uuid>`：侧边栏含 All media/Images/Videos/Characters/Scenes/Uploads/Library/Tools/Trash；composer 为 `FLOW-PROMPT-BOX`，提示词为 ProseMirror textbox（可访问名「What do you want to create?」）；模型选择当前显示「🍌 Nano Banana 3」；生成入口为 `FLOW-GENERATE-ICON-BUTTON` 与「Add ingredients to the prompt box」按钮；媒体以 FLOW-IMAGE-TILE / FLOW-VIDEO-TILE 渲染，每瓦片含 Favorite/Reuse prompt/More options。
- 数据通道：页面资源显示前端为 Angular（AiSandboxAngularFrontend），数据经 `https://flow.google.com/_/AiSandboxAngularFrontend/data/batchexecute?rpcids=…` 的 Google WIZ RPC（rpcids 不透明、请求体 f.req 未在只读探针中捕获），不适合作为适配器直调契约。
- 积分：首页与项目页正文未见显式积分余额数字（设置入口 `settings_2` 与头像区未展开，余额可能在菜单内，实施期再核）。

## 结论

- t0385 应走 UI 驱动路径（DOM/快照定位项目、composer、模型与生成按钮），RPC 直调因 batchexecute 不透明不可行。
- 生成提交、轮询完成、下载与放大的确切步骤序以实施期在 US-thd 的逐项实测（AC-0005 七步）为准：每步一次、费用上限预检前置、不自动重试。
- 可信度：路由/DOM/登录态已实测；生成链路未实测（本 spike 只读）。

## 是否采纳

- 决定：是
- 理由：UI 路径元素齐备且可定位，足以支撑适配器实现与逐项部署验证。
- 后续 task：t0385
- 无需后续理由：不适用

## 关联 findings

- d0059
