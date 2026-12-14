---
tid: "t0362"
slug: "desktop_paste_access_token"
title: "桌面端登录无法粘贴访问令牌（⌘V 无效）"
kind: "bug"
created_at: "2026-12-09T18:15:16+08:00"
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
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 草稿先行提交（`ed6ff19b`），工作区干净后按 task-fix 直修准入判定：状态 draft、根因已由 `.scratch/paste_repro/` 对照复刻验证、单文件菜单补齐 + 静态断言测试，`verification_policy=project_configured`。
- 红测先行：新增 `tests/unit/test_t0362_desktop_edit_menu.py`（解析 `installMenu()` 断言标准 Edit 项选择器与键位、nil target 走 first responder），修复前 2 failed。
- 修复：`src/desktop/shell/main.swift` `installMenu()` 在 Quit 菜单后补标准 Edit 菜单（Undo/Redo/Cut/Copy/Paste/Select All，动作与键位同复刻 with-edit 模式），不改前端登录页与鉴权逻辑。
- 2026-12-09T18:24:38+08:00 | finished: draft -> done (delivery_mode=direct; base=ed6ff19b2860)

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
- 测试：红测修复前 2 failed；修复后 `uv run pytest tests/unit/test_t0362_desktop_edit_menu.py tests/unit/test_t0349_desktop_build.py tests/unit/test_t0349_desktop_runtime.py tests/unit/test_t0349_desktop_redaction.py tests/unit/test_repo_hygiene.py -q` 34 passed；`uv run pytest .repo_template/tests -q -m contract` 408 passed, 1 skipped；`/usr/bin/swiftc -O` 编译 `main.swift` 成功（Mach-O arm64）；新增测试文件 `ruff check` 与 `ruff format --check` 干净
- 黑盒：未执行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`（运行时镜像 env 未配置且该套件走 Docker Web UI，不覆盖 WKWebView 桌面壳菜单）；菜单机制黑盒证据为 `.scratch/paste_repro/` 对照复刻（with-edit 模式 `mainMenu.performKeyEquivalent matched=true` 且粘贴值填入 password 字段）；真实 `.app` 硬件 ⌘V 与右键粘贴三路径验收未驱动验证，见 `task.md` 测试缺口第 (3) 项
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 桌面壳 `installMenu()` 补标准 Edit 菜单，⌘V 等编辑键位经 mainMenu 路由至 WKWebView first responder，登录/代理等全部文本字段恢复粘贴；新增 `test_t0362_desktop_edit_menu.py` 静态断言菜单项与键位，桌面构建/运行时/脱敏与仓库卫生测试全绿，`main.swift` 编译通过。

### 长期文档闭环

- specs_index: not_applicable: 仅补齐 macOS 标准 Edit 菜单路由与回归测试，未改变长期规格、接口契约或鉴权行为语义
