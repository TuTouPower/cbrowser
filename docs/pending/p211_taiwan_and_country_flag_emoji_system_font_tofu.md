---
pid: "p211"
slug: "taiwan_and_country_flag_emoji_system_font_tofu"
status: "closed"
resolution: "transferred"
reason: "已核实根因与范围并转交该 task"
fix_ref: "t133"
---
# p211 代理管理及全站国旗 Emoji 依赖宿主系统字体导致台湾国旗在 zh_CN macOS 显示缺字豆腐块且 Windows 退化为双字母

- 现象：在代理管理页面查看台湾（`country_code: "TW"`，`country_name: "Taiwan"`）节点的国家列、卡片视图、国家筛选下拉列表及代理编辑弹窗出口观测区时，台湾国旗（`🇹🇼`）无法正常显示，渲染为灰白缺字豆腐块（`⍰` / `[X]`），而代理名称中自带的 `🇹🇼` 字符同样显示为缺字豆腐块；在 Windows 客户端访问时全部国家国旗均会退化显示为双字母代码。
- 影响：产品缺陷，已全仓扫描全部国旗 Emoji 与字体栈消费位点，确认影响面并集如下（共 3 类位点）：
    1. **共享 `RegionBadge`（`src/frontend/src/shared/ui/StatusBadge.tsx:86-121`）全部 3 处调用点**：代理列表表格国家列（`ProxyTable.tsx:232-237`）、代理列表卡片视图（`ProxyListPage.tsx:543-548`）、代理新建/编辑弹窗只读出口观测区（`ProxyFormDialog.tsx:472-478`）。
    2. **代理列表工具栏国家筛选下拉选项（`src/frontend/src/features/proxies/ProxyListPage.tsx:266-277`）**：直接将 `regionFlagEmoji(range.country_code)` 拼接进 `SearchableSelect` 的 `SelectOption.label` 文本，在触发器回显与下拉列表中均依赖系统字体。
    3. **全站 `--font-ui` 与 `--font-mono` 文本节点（`src/frontend/scripts/design_tokens.mjs:583-584` -> `src/frontend/src/styles/design_tokens.css:39-40`）**：代理名称（如外部节点导入自带的 `台湾HiNet家宽🇹🇼`）、环境名称、环境表单代理选择器（`ProfileNetworkSection.tsx:35`）、会话环境切换器（`EnvironmentSwitcher.tsx`）与等宽文本组件（`MonoValue`）均未内建国旗彩色字体，完全回退至宿主系统字体。
- 根因：前端字体架构缺失独立国旗彩色字体层，直接裸露依赖宿主操作系统 Emoji 字体渲染 Unicode 区域指示符序列（`U+1F1E6..U+1F1FF`）：
    1. `presentation.ts:121-127` 的 `regionFlagEmoji("TW")` 正确产出 `\u{1F1F9}\u{1F1FC}`，但 `--font-ui`（`"Inter Variable", system-ui, "PingFang SC", ...`）与 `--font-mono` 未包含国旗专用 WebFont，浏览器沿 `system-ui` 与系统字体回退链落入宿主系统 Emoji 字体。
    2. 在 `AppleLocale=zh_CN` 或国行机型的 macOS 上，CoreText / `.AppleColorEmojiUI` 将 `u1F1F9_u1F1FC` 字形屏蔽并绘制为单色灰框缺字图元（实测 DOM 与 Canvas 采样：`red=0, blue=0, gray=348`）；在 Windows 10/11 上，`Segoe UI Emoji` 不包含任何国家/地区国旗字形，导致全部国旗退化为拉丁双字母。
- 测试缺口：现有 `presentation.test.ts`、`ui.test.tsx` 与 `ProxyListPage.test.tsx` 仅在 jsdom 字符码点层断言文本包含 `"🇺🇸"` / `"🇩🇪"` 字符串，既未包含 `"TW"` 用例，也无法在无渲染引擎的 jsdom 中捕获宿主系统字体字形屏蔽导致的像素级缺字豆腐块。应在三层补齐验证：
    1. **设计系统构建单测（`design_tokens.test.mjs`）**：验证 `--font-ui` 与 `--font-mono` 在主字体之后、`system-ui` / `ui-monospace` 之前注入自托管国旗字体族，且 `design:lint` / `design:check` 零告警。
    2. **前端组件与资源接线单测（Vitest）**：覆盖 `regionFlagEmoji("TW")`、`RegionBadge`（`code="TW"`）、`ProxyListPage`（表格、卡片、国家筛选下拉及含 `🇹🇼` 代理名）与 `ProxyFormDialog` 呈现及无障碍标签，校验 `globals.css` 本地 `@font-face` `unicode-range` 声明与离线包零外部 CDN URL。
    3. **真实浏览器像素级黑盒测试（Playwright Chromium E2E）**：在 `zh_CN` macOS 宿主机启动真实单核 ASGI + 生产 `src/frontend/dist`，在真实无头 Chromium 中对代理表格国家列、卡片视图、国家筛选下拉、编辑弹窗及含 `🇹🇼` 的代理名称逐一截图采样像素，断言渲染出真实的红/蓝彩色国旗像素（`red > 0` 且 `blue > 0`）而非纯灰缺字块，且页面全程零外部字体网络请求。
- 线索：`.scratch/repro_tw_flag/repro_chromium_flag.py`（本机 `zh_CN` macOS 真实无头 Chromium 像素复现：`BEFORE Canvas TW: {'red': 0, 'blue': 0, 'gray': 431} DOM TW: {'red': 0, 'blue': 0, 'gray': 348}`；注入自托管 `Twemoji Country Flags` WOFF2 后：`AFTER Canvas TW: {'red': 723, 'blue': 193, 'gray': 0} DOM TW: {'red': 579, 'blue': 154, 'gray': 2}`）
- 处理：t133；resolution=transferred；reason=已核实根因与范围并转交该 task
