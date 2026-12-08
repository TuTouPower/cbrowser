---
slug: profile_preview
status: active
tasks: [baseline, t0113, t0117]
---
# 需求规范：环境实时缩略图 (profile_preview)

本规约定义环境卡片视图的实时画面缩略图即时策略、容器内完整显示抓取、无缓存鉴权读取、撤销清除及隐私隔离契约。采集实现见 [浏览器沙箱运行时](../blueprint/browser_runtime.md)，安全隐私边界见 [安全与凭证边界](../blueprint/security.md)。

## 1. 即时策略与采集范围

1. **即时开关（`capture_preview`）**：
    - `capture_preview` 属于即时策略字段（新建默认 `true`），修改后立即生效并推进运行态 `state_revision`，不递增 `current_config_version`，不产生 `config_pending`，无需重启沙箱。
2. **容器内整屏抓取与纯进程内校验**：
    - 仅当目标环境正在运行且 `capture_preview=true` 时，协调器经沙箱内 `guest_daemon` 从该环境独立的虚拟屏幕（`:99` Xvfb，包含浏览器标签栏、地址栏与当前可见网页内容，绝不读取宿主机桌面）采集画面并生成纯进程内编码的图像字节（单核架构直接返回校验通过的 PNG 字节，共享文件辅助模块 `src/backend/cbrowser/preview.py` 亦保留基于 `_verify_jpeg_bitstream` 霍夫曼熵流扫描与 Pillow 解码的零子进程校验实现，不依赖 `jpeginfo` 外部工具）。
    - 截图操作不切换或激活远端标签页，不改变页面 `visibilityState` 或输入焦点。

## 2. 鉴权读取、前端占位与事件更新

1. **无缓存鉴权二进制端点**：
    - `GET /api/v1/profiles/{profileId}/preview` 强制校验有效管理员登录会话；未登录返回 `401`，环境不存在、未运行、`capture_preview=false` 或尚无可用缩略图时返回 `404`（错误响应不含任何宿主机文件路径或图像字节）。
    - 成功响应固定携带 `Cache-Control: no-store`，防止包含登录态画面的私密缩略图被浏览器磁盘缓存或中间代理留存。
2. **前端按需加载与卡片呈现**：
    - 运行投影字段 `preview_captured_at` 无值（`null`）时，环境卡片直接渲染语义占位图，**不发起**预览图片请求。
    - 有值时卡片按等比缩放完整展示整张浏览器画面（不同宽高比留白，不裁切标签栏与地址栏），并以 `?v=<captured_at>` 作为查询版本参数触发刷新；收到 SSE `profile_preview` 瞬态帧（仅实时扇出，不进入运行状态重放环）且时间戳严格前进时更新预览，图片加载失败自动回退占位图。

## 3. 撤销、重置、克隆与隐私边界

|用户动作|缩略图状态结果|
|---|---|
|关闭 `capture_preview`|立即停止采集并清除已存预览，读取端点随即返回 `404`|
|停止环境（`stop`）|停止后续采集，已生成的最后捕获时间戳按运行状态投影管理|
|重置环境（`reset`）或删除环境（`delete`）|彻底清除旧预览状态与关联快照残留|
|带浏览器状态克隆（`include_browser_state=true`）|新克隆环境不继承源环境的实时预览画面|

- **隐私脱敏**：缩略图视同 Cookie 级敏感数据，图像内容与存储路径严禁写入日志、错误响应或公开未鉴权端点。

## 4. 验收判据摘要

- [x] AC-001：运行中且允许预览的环境采集独立 Xvfb 完整浏览器画面（含标签栏与地址栏），不读取宿主机屏幕且不改变页面焦点。
- [x] AC-002：`GET /api/v1/profiles/{id}/preview` 强制会话鉴权并下发 `Cache-Control: no-store`，关闭预览或无画面时返回 `404`。
- [x] AC-003：前端在 `preview_captured_at` 为空时不发图片请求，SSE `profile_preview` 不挤占运行状态重放缓冲。
- [x] AC-004：重置、删除与状态克隆严格隔离或清除预览，日志与错误响应零路径/图像泄漏。
