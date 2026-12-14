# Task spec

## 背景

- 来源：用户 2026-12-14 决定整套移除「采集预览」功能（环境卡片相机按钮），仅要求保留草稿，实施另行立项执行。
- 内容：
    - 动机：采集预览在默认列表视图无展示位（点击仅右下角弹「预览已采集」toast）；卡片视图预览图还依赖二次实时抓取，失败时静默隐藏，用户无法确认预览是否存在，功能价值不成立。
    - 删除范围（预览专属链路）：前端环境卡片/列表行的采集预览按钮与 toast、环境表单 `capture_preview` 开关、卡片预览图区域、`capturePreview` API 客户端与变更逻辑、相关 i18n 与生成类型；后端 `capture_preview` 配置字段与即时策略分类、`POST /preview` 采集端点、`GET /preview` 图片端点、协调器与沙箱的 `capture_preview` 调用链、`guest_daemon` 的 `capture_preview` 动作分支、预览 PNG 快照存储与 `preview_captured_at` 运行时投影、SSE `profile_preview` 事件、agent CLI 的 `profiles preview` 命令；配套删除或迁移预览专属测试与夹具（含大量测试夹具中的 `capture_preview` 字段），`profile_preview` spec 置为 retired，并同步 blueprint 中预览相关表述。
    - 不动范围（正常浏览器画面采集与推流）：CBSF/CBAU 表面流、按需远程画面传输、会话内浏览器画面采集与截图能力，包括 `guest_daemon` 的读屏器、`_last_rgba` 帧缓存与 `capture_once_cbsf` 路径，以及 t0389/t0390 的查看器驱动 / 损伤驱动抓屏路径，均不得修改。`encode_rgba_to_png` 与读屏器为预览和正常采集共用，实施时逐个核对调用方，仅删确认无其他调用的预览专属代码，共用工具保留。
    - 验收方向：环境列表与卡片不再出现采集预览按钮、开关与预览图区域；正常打开环境、远程画面与推流行为不变；全仓无预览专属死代码残留（死代码以符号引用扫描为准，不以字符串出现次数为准）。
