---
tid: "t0124"
slug: "profile_edit_ux_and_save_restart"
title: "重构环境编辑弹窗排版、时区语言字体联动与运行中保存并重启操作"
kind: "entry"
created_at: "2026-12-04T22:49:59+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0124_profile_edit_ux_and_save_restart"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "907e9ac604d3510a9b3ab208cdee87f62f41fb2a"
spec_source_sha: "907e9ac604d3510a9b3ab208cdee87f62f41fb2a"
depends_on: ""
conflicts_with: ""
spec: "fingerprint_platform,profile_management"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 按 TDD 先红后绿在 `ProfileForm.test.tsx`、`ProfileForm.t124.test.tsx` 与 `ProfileEditDialog.test.tsx` 先行更新契约变更断言并补齐 `AC-001`..`AC-005` 单元测试，确认红灯后实施代码。
- `ProfileForm.tsx` 与独立拆分的 `ProfileNetworkSection.tsx`：移除独立的 `profile-form-include-cjk` 与无效 `formGeoip` 复选框；在新建与编辑模式的所有语言/代理/时区/重置入口统一将 `include_cjk_fonts` 与有效 `locale` 绑定（`zh-CN` 为 `true`，`en-US` 为 `false`），同时保留未触碰旧记录的初始 `baselineRef` 以维持空差分语义；在已选代理时于时区标签行提供双语「跟随代理时区」（`profile-form-timezone-follow-proxy`）联动控制与手动 IANA 覆写提示；将四大分区统一收敛为 3 列（基本、网络与代理）与 2 列（指纹、高级布尔网格）对称排版。
- `ProfileExtensionsSelector.tsx` & `i18n.tsx`：移除大块黄色警告 `Banner`（`profile-form-extensions-warning`），将指纹暴露与凭据库隔离说明合并进 `formAllowExtensionsHelp` Tooltip 与紧凑单行次级说明 `profile-form-extensions-privacy-note`。
- `ProfileEditDialog.tsx`：在目标环境处于运行态（`running` / `starting`）且存在运行配置变更（`hasRuntimeConfigChange`）或已处于 `config_pending` 时，右侧并排渲染次按钮「保存修改」与唯一主按钮「保存并重启」，严格保证先 `PATCH` 成功后才经 `useApplyConfigRestart` 完成重启并关窗，请求期间双按钮禁用，保存失败阻断重启，重启失败支持无冗余 `PATCH` 重试。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T01:26:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`npm run design:lint`（0 error / 0 warning）、`npm run design:check`、`npm run test:types`、`npx vitest run`（含 `ProfileForm.test.tsx` 22 条、`ProfileForm.t124.test.tsx` 2 条、`ProfileForm.t058.test.tsx` 6 条、`ProfileEditDialog.test.tsx` 10 条、`i18n.test.tsx` 5 条）及 Vite 生产构建通过
- 黑盒：通过 `TestingLibrary` + 真实 React Query 状态机对编辑弹窗「保存修改」与「保存并重启」完整时序（含保存失败阻断、在途防连点、重启失败无冗余 PATCH 重试）及双语文案完成端到端交互验证
- review：`review_code.md` PASS，`review_test.md` PASS（Round 1）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成环境新建/编辑表单的语言与中文字体自动联动、无效 `geoip` 开关清理、代理时区跟随交互重构、扩展隐私提示轻量化与 `DESIGN.md` 对称排版优化，并在 `ProfileEditDialog` 落地运行中环境「保存修改 + 保存并重启」一步式闭环。

### 长期文档闭环

- specs_index: `docs/specs/profile_management.md` 与 `docs/specs/fingerprint_platform.md` front matter `tasks` 均已登记 `t124` 并同步规范说明。
