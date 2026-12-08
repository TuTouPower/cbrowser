---
slug: fingerprint_platform
status: active
tasks: [t0131, t0124, baseline, t0075, t0080, t0081, t0087, t0099, t0100, t0347]
---
# 需求规范：指纹平台与平台字体集 (fingerprint_platform)

本规约定义环境指纹平台选择（`windows` / `macos`）、不可变平台字体集封存与白名单隔离、中文字体开关自动联动、浏览器配色同源同步及平台身份一致性契约。运维导入步骤见 [字体集运维指南](../guides/font_set_operations.md)。

## 1. 运行配置字段与默认派生

1. **指纹平台（`fingerprint_platform`）**：仅支持 `windows`（新建默认）与 `macos`（CloakBrowser 不提供 Linux 指纹平台）；切换平台前端默认联动推荐分辨率（Windows `1920×1080`、macOS `1440×900`）。
2. **后端托管字体集绑定（`font_set_id`）**：
    - 平台专有字体集按内容寻址封存于 `SealedAssetVault`（`/data/vault`），导入后不可修改，系统不提供字体集删除接口。
    - 环境创建与切换平台时由后端自动关联对应平台的默认已封存字体集（`GET /api/v1/font-sets` 返回 `items` 与 `default_font_set_id`），前端表单不暴露手动字体包选择器，仅在「设置 -> 平台字体包」与会话详情栏展示本地化可读名称与引用计数。
3. **中文字体按 `locale` 内部唯一派生**：
    - 领域模型与公开 API 不暴露独立的 `include_cjk_fonts` 字段（旧检查点与 WAL 历史帧中的同名键在反序列化时无损忽略）。
    - 沙箱启动与 `FONTCONFIG_FILE` 生成阶段由后端严格按 `locale == "zh-CN"` 内部唯一派生是否保留中文字体覆盖声明。
4. **双态配色方案（`color_scheme`）与 GPU 自动派生**：
    - `color_scheme` 仅支持 `light`（默认）与 `dark`（与管理后台自身亮暗主题互不影响），启动沙箱时同时作用于网页 `prefers-color-scheme` 与 Chromium 原生窗口外壳主题（`Preferences.browser.theme.color_scheme2`）。
    - GPU 渲染器身份由引擎根据 `fingerprint_seed` 与 `fingerprint_platform` 确定性派生，不暴露手动 GPU 型号字段。
    - 上述字段均属运行配置字段，修改后递增 `current_config_version`，运行中环境标记 `config_pending=true`，重启沙箱后生效且不影响现有 Cookie 与存储。

## 2. 字体分层与 `fontconfig` 白名单隔离

- **零 Linux 特征字体泄漏**：镜像内基础开源字体目录（`/opt/cbrowser-base-fonts`）位于 `fontconfig` 默认扫描路径之外且永不进入环境白名单；沙箱为每个环境独立生成 `FONTCONFIG_FILE`，仅以 `<dir>` 白名单声明挂载的平台字体集目录，不加载 `/etc/fonts/fonts.conf`（Liberation、Nimbus、文泉驿等 Linux 专属字体对网页不可见）。
- **Windows 可变字体光学实例公开**：Windows 环境针对字体集中的 `SegUIVar.ttf` 公开 Text、Display、Small 光学命名实例，匹配真实 Windows 11 网页字体查询行为。
- **中文语言覆盖裁剪**：当环境 `locale != "zh-CN"`（即 `en-US`）时，`FONTCONFIG_FILE` 对 `zh`、`zh-cn`、`zh-tw`、`zh-hk`、`zh-mo`、`zh-sg` 追加 `<selectfont><rejectfont>` 规则，按字体 `lang` 覆盖声明隐藏中文字体面；`locale == "zh-CN"` 时完整暴露绑定集内中文字体（如微软雅黑/宋体或苹方/冬青黑体）。
- **失败封闭**：绑定字体集缺失、目录非法或 `FONTCONFIG_FILE` 生成失败时，沙箱拒绝以系统默认字体降级启动并报告 `font_set_unavailable`。

## 3. 平台信号一致性边界

- 启动后浏览器 `navigator.platform`、`User-Agent`、`navigator.languages` / `Accept-Language` 及 UA Client Hints（`platform` / `platformVersion`）与环境配置的 `fingerprint_platform` 和 `locale` 保持一致（`arm64` 宿主下 Windows `UA` 的 `x64` 与 Client Hints `architecture=arm` 差异按既有技术发现 `d032` 不做半套脚本覆盖）。

## 4. 验收判据摘要

- [x] AC-001：内容寻址字体集封存导入幂等，`GET /api/v1/font-sets` 需登录鉴权并返回各平台列表、完整性状态、引用数与默认集 ID。
- [x] AC-002：创建、克隆与切换平台自动维护合法平台字体绑定，修改平台/语言/配色生成新配置版本且不破坏浏览器会话数据。
- [x] AC-003：`windows` 与 `macos` 环境各自检出对应平台字体且互不串扰，Linux 特征字体不可见，中文字体面严格按 `locale == "zh-CN"` 内部唯一派生开闭。
- [x] AC-004：`color_scheme` 同时驱动网页媒体查询与浏览器原生外壳浅/深色主题。
