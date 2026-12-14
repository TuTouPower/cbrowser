---
tid: "t0133"
slug: "self_hosted_country_flag_font"
title: "内建自托管彩色国旗字体彻底消除宿主系统字体屏蔽与缺字退化"
kind: "entry"
created_at: "2026-12-06T07:03:52+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0133_self_hosted_country_flag_font"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "7d1449c98104b5feb3358138a18c248bb9d020f2"
spec_source_sha: "7d1449c98104b5feb3358138a18c248bb9d020f2"
depends_on: ""
conflicts_with: ""
spec: "proxy_management,ui_design_system"
note: "来源 p211：自托管 unicode-range 国旗彩色字体并前置注入 --font-ui/--font-mono，消除 macOS zh_CN 屏蔽台湾国旗与 Windows 国旗缺字退化"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 按 TDD 先红后绿在 `src/frontend/scripts/design_tokens.test.mjs`（按 `AGENTS.md` 测试铁律整体移除断言旧版无国旗字体 `--font-ui` / `--font-mono` 子串的失效旧用例并写明归因，新增覆盖新字体栈顺序契约用例）与 `src/frontend/src/features/proxies/t133_country_flag_font.test.tsx` 建立先行失败测试。
- 在 `src/frontend/package.json` 固定引入 `country-flag-emoji-polyfill@0.1.10`（仅静态引用 `dist/TwemojiCountryFlags.woff2` 字库资产，不调用其默认访问公网 CDN 且仅检测 `🇨🇭` 的运行时脚本），在 `src/frontend/src/styles/globals.css` 声明本地 `@font-face`（`unicode-range` 严格限定于 `U+1F1E6-1F1FF` 及标签国旗码位，保留 MIT / CC-BY-4.0 完整署名注释），并在 `src/frontend/scripts/design_tokens.mjs` 将 `"Twemoji Country Flags"` 置于 `--font-ui` 与 `--font-mono` 主西文字体之后、`system-ui` / `ui-monospace` 回退链之前，重新生成 `design_tokens.css`。
- 在编写 `tests/e2e/test_t133_country_flag_font_e2e.py` 进行真实无头 Chromium 几何与像素校验时，捕获并一并根因修复了 `src/frontend/src/shared/ui/StatusBadge.tsx`（`RegionBadge`）第 115 行的潜在隐患：Tailwind 4 在定义了 `--spacing-none: 0px` 时会将 `leading-none` 编译为 `line-height: 0px`，导致 `<span role="img" aria-label={displayName}>` 在真实浏览器中高度坍缩为 `0px`；将其修正为 `inline-flex items-center` 后，无障碍节点几何尺寸正常且全站 6 处呈现位点像素采样均确认具备真实的红/蓝彩色像素。
- 运行 `tests/e2e` 时既有旧容器/静音用例漂移已由既有待办 `p207`、`p208` 跟踪，未混入旁支修改。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-06T07:37:40+08:00)

Round 1 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh` 全绿（`protocol_drift_check`、`requirements_check`、`contract` 394 条、`unit` 602 条、`integration` 10 条、`design:lint` 0 error / 0 warning、`design:check`、`frontend_test` 103 文件 815 条、`frontend_build` + `verify:dist` 全部通过）
- 黑盒：真实单核 ASGI + 生产构建产物 `src/frontend/dist` + 真实无头 Chromium E2E（`tests/e2e/test_t133_country_flag_font_e2e.py`、`tests/e2e/test_t132_real_browser_ime_e2e.py`、`tests/e2e/test_t131_real_browser_ui_e2e.py` 全部通过，在 `zh_CN` macOS 宿主上验证代理表格国家列、卡片视图、国家筛选下拉及触发器、代理编辑弹窗出口观测区、代理/环境名称与 `--font-mono` 中的 `🇹🇼` 均渲染真实红/蓝彩色像素，未知码 `XX` 保持无伪造国旗占位，且全程零外部网络/CDN 请求）
- review：`single` 级独立通用评审（[`review_general.md`](review_general.md)）Round 1 零 finding，`verdict: PASS`（`reviewed_scope: 83abedff40c8626b`，`coverage = 3 / 3`）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 在前端静态接入开源 `country-flag-emoji-polyfill@0.1.10` 的 `TwemojiCountryFlags.woff2` 彩色国旗字体（通过 `unicode-range` 严格限定于国旗区域指示符与标签序列码位，零运行时脚本与零外链 CDN），并在 `design_tokens.mjs` 将 `"Twemoji Country Flags"` 置于 `--font-ui` 与 `--font-mono` 主西文字体之后、`system-ui` / `ui-monospace` 之前，彻底消除 `zh_CN` macOS 屏蔽台湾国旗及 Windows 缺失国旗字形的问题。
- 同步修复 `RegionBadge`（`StatusBadge.tsx`）中 `leading-none` 被 `--spacing-none: 0px` 映射为 `line-height: 0px` 导致 `[role="img"]` 零高度坍缩的问题。
- 遗留观察引用：既有 `tests/e2e` 旧用例历史漂移见 `p207`、`p208`。

### 长期文档闭环

- 已在 `docs/specs/ui_design_system.md` 与 `docs/specs/proxy_management.md` 的 front matter `tasks` 清单登记 `t133`，并同步更新自托管彩色国旗字体与跨平台国旗呈现契约说明。
