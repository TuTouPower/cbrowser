---
tid: "t0347"
slug: "single_core_windows_variable_font_named_instances"
title: "修复单核切换丢失的 Windows 变量字体命名实例 fontconfig 规则"
kind: "bug"
created_at: "2026-12-08T11:40:27+08:00"
status: "dropped"
delivery_mode: ""
resolution: "combined"
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: "fingerprint_platform"
note: "来源：t0135-t0345 兑现度体检；t0276/t0087 的 Segoe UI Variable 扫描规则在单核重写后丢失; dropped(combined): 与 t0346 同根因、同文件，合入 t0346 单一修复 commit"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-08：体检确认单核 `render_profile_fontconfig_xml` 只保留白名单与 CJK 裁剪，t087 的 `_segoe_variable_scan_rules()` 未迁移。TDD 先写 `tests/unit/test_t0347_windows_variable_font_instances.py`，3 例红。
- 实现：新增 `_segoe_variable_scan_rules_xml()` 并在 `platform == "windows"` 时插入 `<match target="scan">` 规则；`render_profile_fontconfig_xml` 增加 `platform` 关键字。生产调用点 `docker_backend.py` 传 `prof.fingerprint_platform`；`guest_daemon.py` 的 `prepare-profile` 增加 `--font-platform` 并透传，保持单一渲染器契约。
- 验证：定向 3 例过；`tests/unit` + `tests/integration` 621 passed / 34 subtests；模板契约 408 passed, 1 skipped；`git diff --check` 与 `md_format.py --check` 干净。
- 边界：真实引擎字体度量（Text/Display/Small 725/718/752）需 Browser 镜像与真实 Runner，本机未配置，按 `[deploy]` 口径记录。
- 2026-12-08T11:46:48+08:00 | dropped (combined): 与 t0346 同根因、同文件，合入 t0346 单一修复 commit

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
- 测试：`PYTHONPATH=src/backend .venv/bin/python -m pytest tests/unit tests/integration -q` → 621 passed / 34 subtests；定向 `tests/unit/test_t0347_windows_variable_font_instances.py` 3 passed；模板契约 408 passed, 1 skipped
- 黑盒：无（真实 Browser 镜像与引擎度量需 Docker/Chrome，本机未配置）
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 恢复 Windows 字体集的 Segoe UI Variable Text/Display/Small 光学命名实例扫描规则，按平台传入渲染器，macOS 不暴露。

### 长期文档闭环

- specs_index: 已登记 `docs/specs/fingerprint_platform.md` 的 `tasks`（t0347）。
