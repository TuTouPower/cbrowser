---
tid: "t0417"
slug: "gtk3_upload_bookmark_xdg_config"
title: "GTK3 上传书签未遵循 XDG_CONFIG_HOME 导致侧边栏 Uploads 不显示"
kind: "bug"
created_at: "2026-12-21T11:18:08+08:00"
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

- 2026-12-21：`write_gtk3_upload_bookmark` 支持显式 `config_home` 并默认遵循 `XDG_CONFIG_HOME`；浏览器启动改为写入实际 `XDG_CONFIG_HOME=/tmp/.config` 对应的 `gtk-3.0/bookmarks`，并将该配置目录纳入 drop 前属主修正。未重启现有部署容器。
- 2026-12-21T11:18:57+08:00 | finished: draft -> done (delivery_mode=direct; base=ac3f83b6038f)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`PYTHONPATH=src/backend:tests/fixtures .../gate_venv/bin/python -m pytest tests/unit/test_next_core_subsystems.py tests/unit/test_t0372_core_decouple_and_unified_cli.py -q -n 0` 通过（15 passed）；新增 `XDG_CONFIG_HOME` 与显式 `config_home` 书签落点断言。
- 黑盒：真实 `guest_daemon prepare-profile` 进程在临时 `HOME` / `XDG_CONFIG_HOME` 下执行，观测书签写入 `$XDG_CONFIG_HOME/gtk-3.0/bookmarks` 且包含 `file:///exchange/uploads Uploads`、`file:///exchange/downloads Downloads`，旧 `$HOME/.config/gtk-3.0/bookmarks` 未生成；未重启现有核心或沙箱容器。证据：`.scratch/e2e_t0417/live_check.log`、`.scratch/e2e_t0417/targeted_tests.log`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 修复 GTK3 上传书签路径未遵循 `XDG_CONFIG_HOME` 导致沙箱文件选择器侧边栏不显示 `Uploads` 的问题。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
