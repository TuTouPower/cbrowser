# Task spec

## 背景

`p211` 在本机 `zh_CN` 区域 macOS 与真实 Chromium 浏览器中证实：后端 GeoIP 已将台湾代理准确解析为 `country_code: "TW"`、`country_name: "Taiwan"`，前端 `regionFlagEmoji("TW")` 也正确生成了 Unicode 区域指示符序列 `\u{1F1F9}\u{1F1FC}`（`🇹🇼`），但前端 `--font-ui` 与 `--font-mono` 字体栈未内建自托管国旗字体，直接回退依赖宿主操作系统 Emoji 字体渲染：

1. 在 `zh_CN` 区域或国行 macOS 上，系统 `.AppleColorEmojiUI` 字库在底层将 `u1F1F9_u1F1FC` 字形屏蔽为纯灰缺字豆腐块（实测 Chromium DOM 渲染像素采样 `red=0, blue=0, gray=348`），导致代理管理国家列、卡片视图、国家筛选下拉、代理编辑弹窗出口观测区以及代理名称中自带的 `🇹🇼` 全部显示异常。
2. 在 Windows 客户端上，系统 `Segoe UI Emoji` 缺失全部国家/地区国旗字形，导致所有代理国旗在浏览器中退化显示为双字母代码。

遵循「架构至上、简洁实现、优先复用、拒绝妥协」铁律，与项目既有自托管字体体系保持一致，在前端内建通过 `unicode-range` 精准限定于国旗码位的自托管彩色国旗 WebFont，并前置接入全局 `--font-ui` 与 `--font-mono` 字体栈，一次性从底层根除全站所有国旗字符对宿主系统字体的依赖。

## 契约区

### 范围

- **自托管国旗彩色字体接入与 `unicode-range` 隔离**（`src/frontend/package.json`、`src/frontend/src/styles/globals.css`）：
    - 引入开源国旗彩色字体静态资产并在 `globals.css` 声明本地 `@font-face`（`font-display: swap`，保留完整开源许可与署名注释），使用 `unicode-range` 严格限定仅接管国旗区域指示符及相关标签序列码位（`U+1F1E6-1F1FF`、`U+1F3F4`、`U+E0062-E0063`、`U+E0065`、`U+E0067`、`U+E006C`、`U+E006E`、`U+E0073-E0074`、`U+E0077`、`U+E007F`），绝不调用任何运行时联网脚本或第三方 CDN，确保纯离线打包进入生产静态产物。
- **设计系统全局字体栈统一前置注入**（`src/frontend/scripts/design_tokens.mjs`、`src/frontend/src/styles/design_tokens.css`）：
    - 在 `design_tokens.mjs` 生成 `--font-ui` 与 `--font-mono` 时，将国旗彩色字体族置于主西文字体（`uiFont` / `monoFont`）之后、`system-ui` / `ui-monospace` 及系统回退字体之前，运行 `design:tokens` 同步更新 `design_tokens.css`。
    - 保持 `RegionBadge`、`regionFlagEmoji` 与 `SearchableSelect` 既有组件接口与字符串契约不变，一次性覆盖代理表格国家列、卡片视图、国家筛选下拉、代理新建/编辑弹窗只读观测区、环境表单代理选择器以及代理/环境名称与等宽文本中的国旗字符。

### 非范围

- 不修改后端 GeoIP 解析、代理探测协议、OpenAPI 契约或状态存储结构。
- 不改变沙箱内部隐私浏览器的指纹字体集（`/data/vault` 平台字体集与沙箱 `fontconfig` 隔离策略保持不变，本变更仅作用于 `cbrowser` 管理控制面前端 UI）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：在代理管理页面的表格国家列、卡片视图、工具栏国家筛选下拉列表及代理新建/编辑弹窗只读出口观测区中，包含台湾（`TW`）在内的标准国家/地区均渲染为真实的彩色国旗图形与地区名称（在 `zh_CN` 区域 macOS 真实浏览器渲染下具备非零彩色像素而非灰色缺字豆腐块）；未知地区码仍保持无伪造国旗的统一占位与完整无障碍标签。
- [x] AC-0002：当代理名称、环境名称或等宽文本中包含国旗 Emoji 字符（如代理名称含 `🇹🇼`）时，在代理列表、环境表单代理选择下拉等全站界面中同样渲染为完整彩色国旗图形；普通拉丁字母、数字与中文字体排版保持既有主字体渲染不变，国家筛选仍以标准国家代码作为唯一筛选实体身份。
- [x] AC-0003：前端生产构建产物完整内建国旗字体静态资产，页面加载与国旗渲染全程零外部网络或第三方 CDN 请求；设计系统门禁（`design:lint` / `design:check`）、前端严格类型检查、全量单元与组件测试及生产构建新鲜度校验全部零告警通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。字体栈生成契约、组件无障碍呈现、离线打包产物完整性及真实 Chromium 浏览器在 `zh_CN` macOS 宿主下的彩色像素级渲染与零外部请求均可通过自动化测试独立验证。

## 上下文区

- 关联 spec：docs/specs/ui_design_system.md
- 受影响 spec：`docs/specs/ui_design_system.md`、`docs/specs/proxy_management.md`；finalization 时同步更新。
- 来源：p211（2026-12-06 本机 `zh_CN` macOS CoreText 与真实无头 Chromium 像素采样核实确认宿主系统字体将 `🇹🇼` 屏蔽为纯灰缺字块）

### 有意不测

- 跨物理 Windows 桌面截图对比：Chromium 的 WebFont `@font-face` + `unicode-range` 匹配优先级位于宿主 `system-ui` 之前，已在本机系统字体屏蔽 `🇹🇼` 的真实无头 Chromium 环境通过像素级色彩断言直接验证 WebFont 覆盖系统回退链生效。

### 测试策略

- **设计系统生成单测（TDD 先红后绿）**：
    - 按 `AGENTS.md` 测试铁律处理 `src/frontend/scripts/design_tokens.test.mjs` 中断言旧版无国旗字体 `--font-ui` / `--font-mono` 子串的用例（整体替换/新增覆盖新字体栈顺序契约并写明重构归因），验证主字体在前、国旗彩色字体位于 `system-ui` / `ui-monospace` 之前、CJK 回退在后。
- **前端组件与样式接线单测（Vitest）**：
    - 在 `presentation.test.ts`、`ui.test.tsx` 与代理管理测试中补齐 `"TW"`（`Taiwan`）在 `regionFlagEmoji`、`RegionBadge`、`ProxyListPage`（表格、卡片、国家筛选候选）及 `ProxyFormDialog` 的呈现与无障碍名称断言；校验 `globals.css` 声明本地 `@font-face` `unicode-range` 且不含任何 `http://` / `https://` 远程字体 URL。
- **真实浏览器像素级黑盒验证（Playwright Chromium E2E）**：
    - 新增 `tests/e2e/test_t133_country_flag_font_e2e.py`，启动真实 `create_asgi_app` 托管最新 `src/frontend/dist`，录入台湾（`TW`，含名称带 `🇹🇼`）、日本（`JP`）、美国（`US`）代理观测数据，在真实无头 Chromium 中拦截校验零外部请求，并对代理表格国家列 `RegionBadge`、卡片视图 `RegionBadge`、国家筛选下拉中的台湾选项、代理编辑弹窗出口观测 `RegionBadge` 以及代理名称中的 `🇹🇼` 分别截图做 RGBA 像素采样，断言红/蓝彩色像素均显著大于零（非单色灰框豆腐块）。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：若国旗字体未限制 `unicode-range` 或置于主西文字体之前，可能影响常规数字/空格度量；若误调用运行时脚本，会引入外部 CDN 请求违反零外链门禁。
- 回退：仅静态引入 `.woff2` 字体文件并声明精确 `unicode-range`，不导入运行时脚本，将国旗字体置于主西文字体（`Inter Variable` / `JetBrains Mono Variable`）之后、`system-ui` / `ui-monospace` 之前；若出现异常可单个实现 commit 完整回退。

### 依赖与约束

- 严格遵守 `DESIGN.md` 与 `design:lint` / `design:check` 零豁免门禁，前端构建产物严禁包含外部字体 CDN 或内联脚本。
- 严格遵守 `AGENTS.md` 测试铁律与仓库路径/代际卫生规范。

### Finalization 时更新的 blueprint

- `docs/specs/ui_design_system.md`：在第 1.2 节与第 3 节补充自托管国旗彩色字体（`unicode-range` 限定）前置接入全局字体栈的契约，并在 front matter `tasks` 登记 `t133`。
- `docs/specs/proxy_management.md`：在 front matter `tasks` 登记 `t133` 并同步说明国家徽标与筛选候选依赖自托管国旗字体跨平台一致渲染。
