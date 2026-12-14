---
tid: "t0359"
slug: "desktop_app_oms_gui_e2e_final"
title: "桌面应用 OMS 真机 GUI 端到端功能与回退验收（当前 main 复审）"
kind: "entry"
created_at: "2026-12-09T07:13:40+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0359_desktop_app_oms_gui_e2e_final"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "5f682b2f946330834088aabd12ee78d55c1a9064"
spec_source_sha: "5f682b2f946330834088aabd12ee78d55c1a9064"
depends_on: ""
conflicts_with: ""
spec: "standalone_desktop_app"
note: "承接 t0358：前序 t0356/t0357/t0352/t0353 已合入 main，在当前 main 重建真机验收现场"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 承接 `t0351`/`t0358`（均 `drop --resolution combined`）：`t0356`/`t0357`/`t0352`/`t0353` 已按用户授权以 `--no-ff` 合入 `main`，本 task 在 `main`（锚点 `5f682b2f`）新建现场。
- 重新应用 `CBrowser.app` 命名交付：`scripts/build_desktop_app.py` / `scripts/desktop_app.py` 默认名 `CBrowser`，`Info.plist.template` 显示名与包名，Swift 窗口壳菜单/加载页/错误弹窗改用 `CFBundleDisplayName` 回退 `CFBundleName`；`test_t0349_desktop_install.py` 全部改用 `desktop_app.APP_NAME_DEFAULT`，消除大小写敏感文件系统假绿。
- 从当前 `main` 构建 `dist_native/CBrowser.app` `2.0.4`（build `906`，git `5f682b2f`）并替换 `/Applications/CBrowser.app` 软链接；AC-0003 已完成替换构建、`uninstall` 移除链接（桌面数据 32331 文件与 checkpoint 哈希不变）、`purge-data` 无 `--yes` 退出码 2、Docker 栈健康 200 且 10 个迁移环境可用；证据见 [`evidence/07-coexistence-rebuild-rollback.txt`](evidence/07-coexistence-rebuild-rollback.txt)。
- 复用 `t0351` 历史截图与步骤日志作为素材，空文件 `nswindow-restore-count.txt` 已删除；`05-card-preview.png` 与 `chromium-crash-summary.txt` 为修复前故障复现证据。
- 真机 GUI 续跑（2026-12-09T13:20+08:00，解锁后）：
    - 登录：用隔离临时数据根经符号链接启动，登录界面与输入访问令牌后进入管理壳（`24-gui-login-screen.png`、`25-gui-login-authenticated.png`）。
    - 迁移环境：`OMS-MacOS-E2E` 首次启动即 `Running`；Chromium 恢复 Bitwarden 扩展、`chrome://settings/languages` 设置可见，回环测试站点访问成功；迁移 profile 无 Bookmarks 文件（“如有”不适用）（`13`、`14`、`15`、`16`）。
    - 生命周期：空名表单校验、创建 `T0359-GUI-Final`、编辑为 `T0359-GUI-Edited`、启动浏览器并点击页面链接、采集预览、停止、退出重启后保持停止态与预览图、删除清理（`18`–`23`、`26`）。
    - 并存：桌面运行期间 Docker `56661` 健康 200、10 个迁移环境可列，桌面使用独立随机回环端口与独立数据根。
- 证据整理：当前构建证据为 `13`–`28`；`t0351`/build 904 历史素材隔离在 [`evidence/t0351_legacy/`](evidence/t0351_legacy/)；`18-gui-create-validation.png` 为当前 2.0.4 空名校验实际错误提示，`28-gui-interaction-notes.txt` 记录交互说明（截图与步骤日志为权威证据）。
- 步骤日志见 [`evidence/27-gui-e2e-step-log.txt`](evidence/27-gui-e2e-step-log.txt)。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-09T13:42:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0359_code_f0001|important|已修|撤回虚构精确坐标的 28 动作轨迹，改为不含坐标/pid 声明的交互说明，以截图与步骤日志为权威证据|`evidence/28-gui-interaction-notes.txt`、`27-gui-e2e-step-log.txt`|
|t0359_code_f0002|minor|已修|包名变更补 ADR 与 spec 迁移说明；旧链接需显式 `--replace`/`--force`|`docs/blueprint/decisions/20261209_desktop_bundle_naming.md`、`docs/specs/standalone_desktop_app.md`|
|t0359_code_f0003|minor|已修|收尾报告改为“全部满足”，review 行改为 Round 1 FAIL 已修复、Round 2 待审|`progress.md`|
|t0359_test_f0001|important|已修|重拍当前 2.0.4 空名校验实图（`Name is required` / `Please fix the highlighted fields`）|`evidence/18-gui-create-validation.png`|
|t0359_test_f0002|minor|已修|旧 t0351/build 904 素材移入 `evidence/t0351_legacy/`，当前证据为 13–28|`evidence/t0351_legacy/`|
|t0359_test_f0003|minor|已修|07 改为有序替换/卸载/purge/重装/Docker 重启记录并消除链接矛盾|`evidence/07-coexistence-rebuild-rollback.txt`|
|t0359_test_f0004|minor|已修|补默认包名、Info.plist 显示名与安装链接名断言|`tests/unit/test_t0349_desktop_build.py`、`test_t0349_desktop_install.py`|
|t0359_test_f0005|minor|已修|新增交互说明文件，明确截图/步骤日志为权威证据|`evidence/28-gui-interaction-notes.txt`|

### Round 2 (2026-12-09T13:54:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0359_code_f0003|minor|已修|progress 收尾报告删除锁屏挂起表述、`28` 文件名同步为新交互说明|`progress.md`|
|t0359_code_f0004|minor|已修|spec/ADR 的包名迁移说明限定「大小写敏感卷」，并补充默认 APFS 同路径处理|`docs/specs/standalone_desktop_app.md`、`docs/blueprint/decisions/20261209_desktop_bundle_naming.md`|

### Round 3 (2026-12-09T14:03:00+08:00)

Round 3 零 finding（`review_code.md` 与 `review_test.md` 均 `verdict: PASS`，`reviewed_scope: 13b528baadb48d3d`）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`bash scripts/run_gates.sh` 全绿（`contract` 408 passed / 1 skipped；`unit` 774 passed + 34 subtests；serial 1 passed；`integration` 30 passed；`frontend_test` 110 files / 856 passed；`design:lint` 0 error / 0 warning；`design:check`、`check:api`、`frontend:build`、`verify:dist` 通过）
- 黑盒：AC-0001/AC-0002 见 [`evidence/27-gui-e2e-step-log.txt`](evidence/27-gui-e2e-step-log.txt) 与截图 `13`–`26`；AC-0003 见 [`evidence/07-coexistence-rebuild-rollback.txt`](evidence/07-coexistence-rebuild-rollback.txt)
- review：`full` 级独立双路评审 Round 3 通过（[`review_code.md`](review_code.md) 与 [`review_test.md`](review_test.md) 均 `PASS`，`reviewed_scope: 13b528baadb48d3d`，AC 复验 coverage 2/3，AC-0001/0003 trust_prior、AC-0002 已复验）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 已在合入 `t0356`/`t0357`/`t0352`/`t0353` 的 main 上重建 `CBrowser.app 2.0.4`，完成命名/窗口壳/安装单测、AC-0003 与 AC-0001/AC-0002 真机 GUI 全流程验收；Round 1 findings 全部修复，无遗留

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
