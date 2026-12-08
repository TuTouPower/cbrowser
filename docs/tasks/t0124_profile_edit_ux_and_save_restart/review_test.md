# Task review t124（reviewer_focus: 测试）

- task：`t124_profile_edit_ux_and_save_restart`
- spec：`docs/tasks/t124_profile_edit_ux_and_save_restart/task.md`
- diff_anchor：`907e9ac604d3510a9b3ab208cdee87f62f41fb2a`
- target：`git diff 907e9ac604d3510a9b3ab208cdee87f62f41fb2a`
- round：1
- reviewed_at：2026-12-05T01:26:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：存量测试 `ProfileForm.test.tsx`（1190 行）对因产品契约变更而淘汰的 `profile-form-include-cjk` 与 `profile-form-extensions-warning` 断言均在注释中写明 `t124 AC-0001` / `AC-0003` 依据并替换为对齐摘要、提交载荷与 Tooltip 强断言；新建 `ProfileForm.t124.test.tsx`（295 行）与扩充 `ProfileEditDialog.test.tsx`（546 行）均低于阈值。
- 总体判断：测试严格遵循 TDD 先红后绿，使用真实 React Query 状态机与 API stub 验证表单联动、双语文案、单主按钮设计门禁、差分保存与重启时序（含保存失败阻断与重启失败无冗余 PATCH 重试），满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。运行 `ProfileForm.test.tsx`（`automatically binds include_cjk_fonts to locale...`、`aligns timezone, language, and CJK inclusion...`、`t090 AC-0001/AC-0002`）与 `ProfileForm.t124.test.tsx`（`syncs include_cjk_fonts in edit mode diffs...`）全部通过。
- AC-0002：TICK-VALID，re_verified。运行 `ProfileForm.t124.test.tsx`（`removes the unused geoip checkbox and supports proxy-timezone follow vs manual IANA override in en and zh`）与 `ProfileForm.t058.test.tsx` 通过，覆盖已知国家代理、未探测代理（`timezone: null`）、手动覆写、重新勾选跟随与中英双语标签。
- AC-0003：TICK-VALID，re_verified。运行 `ProfileForm.test.tsx`（`t104 AC-0003` 扩展选择器用例）、`ProfileForm.t124.test.tsx`、`i18n.test.tsx`、`npm run design:lint` 与 `npm run design:check` 全部通过。
- AC-0004：TICK-VALID，re_verified。运行 `ProfileEditDialog.test.tsx`（停止态改运行字段单按钮、运行态改热更新字段单按钮、运行态改运行字段双按钮且仅 1 个 `bg-accent` 主按钮、打开即 `config_pending=true` 直接双按钮）全部通过。
- AC-0005：TICK-VALID，re_verified。运行 `ProfileEditDialog.test.tsx`（「保存修改」仅 PATCH 不重启、「保存并重启」挂起 PATCH 期间双按钮禁用防连点并严格按 `["patch", "stop", "start:running"]` 顺序收敛、PATCH 失败零 `stop`/`setDesiredState` 调用、重启失败一次后重试跳过冗余 PATCH）全部通过。

coverage = 5 / 5

reviewed_scope: 2ad5854981d7c69f

verdict: PASS
