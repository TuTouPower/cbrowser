---
tid: "t0363"
slug: "settings_dialog_missing_lan_access"
title: "设置弹窗缺失局域网访问开关（仅孤儿设置页有）"
kind: "bug"
created_at: "2026-12-09T18:31:31+08:00"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: ""
note: "LAN 开关仅加在 SettingsPage，实际入口 SettingsDialog 缺同步"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 草稿先行提交（`c9b18f96`），工作区干净后按 task-fix 直修准入判定：状态 draft、根因经静态路径 + 运行中后端 capabilities/bundle 核查确认、单组件嵌入 + 测试补强。
- 红测先行：`t0349_desktop_settings.test.tsx` stub 补 `settings.get/update`，新增桌面弹窗 LAN 开关可见/切换与 container 隐藏用例，修复前 desktop 用例失败。
- 修复：`SettingsDialog.tsx` 网络区块桌面分支嵌入 `LanAccessSettingsSection`（`capabilities.isDesktop` 门控，与 `SettingsPage` 同一组件/同一设置键）。
- 2026-12-09T18:33:06+08:00 | finished: draft -> done (delivery_mode=direct; base=c9b18f96d1fd)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

无（delivery_mode=direct，跳过独立审阅）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：红测修复前 desktop 用例失败；修复后 `npm --prefix src/frontend test -- run t0349_desktop_settings LanAccessSettingsSection t0349_desktop_ui` 6 files / 27 passed（含类型检查）；`npm run design:lint` 0 error / 0 warning，`design:check` 干净；`uv run pytest .repo_template/tests -q -m contract` 408 passed, 1 skipped
- 黑盒：未执行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`（运行时镜像 env 未配置且该套件走 Docker Web UI，不覆盖桌面弹窗渲染）；以运行中后端 capabilities `runtime_mode=desktop` 实测、修复后相关前端用例全绿与打包后 bundle 含开关字符串覆盖
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 设置弹窗网络区块在桌面模式嵌入 LAN 访问开关（与孤儿设置页同一组件），用户从侧栏设置即可开关局域网访问；补弹窗层桌面可见/切换与 container 隐藏测试。

### 长期文档闭环

- specs_index: not_applicable: 仅把已有 LAN 开关组件同步到实际设置弹窗入口，未改变长期规格、接口契约或设置语义
