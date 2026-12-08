# Task review t124（reviewer_focus: 代码）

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
- 未进表的提示：触及存量文件 `src/frontend/src/features/profiles/ProfileForm.tsx` 由 888 行净缩减至 691 行（网络与时区语言对齐逻辑拆分为独立组件 `ProfileNetworkSection.tsx`，318 行），`ProfileEditDialog.tsx` 156 行，`ProfileExtensionsSelector.tsx` 284 行；`src/frontend/src/i18n.tsx`（1371 行）为双语键值字典数据表，仅新增 4 个翻译键并更新 `formAllowExtensionsHelp` 文案，按字典数据规则排除。
- 总体判断：实现完整覆盖 `AC-0001`..`AC-0005`，在新建与编辑模式统一将 `include_cjk_fonts` 自动绑定至 `locale` 同时保留未触碰旧记录的空差分基线；移除无效 `formGeoip` 并提供双语「跟随代理时区」与手动 IANA 覆写联动；扩展选择器去除黄色大横幅并完全通过 `design:lint` 与 `design:check`；`ProfileEditDialog` 严格遵循单视图单一主按钮约束并确保「先 `PATCH` 成功后才 `applyConfigRestart`」及失败无冗余 `PATCH` 重试，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `ProfileForm.tsx:76-86,294-302` 与 `ProfileNetworkSection.tsx:135-146,184-198,215-225,244-256,285-302`，独立的 `profile-form-include-cjk` 已移除，所有语言初始化、手动切语言、选代理、选时区与恢复默认对齐路径均按 `defaultIncludeCjkForLocale` 自动同步 `include_cjk_fonts`，且 `toFormValues(initial)` 保留存量基线以维持未改动空差分。
- AC-0002：TICK-VALID，re_verified。核验 `ProfileForm.tsx` 与 `ProfileNetworkSection.tsx:160-231`、`i18n.tsx:393,1031`，「网络与代理」区块不再渲染 `formGeoip`，选定代理时显示双语 `profile-form-timezone-follow-proxy`，支持自动跟随（含未探测代理回退 `null`）、手动覆写偏离摘要及一键恢复跟随。
- AC-0003：TICK-VALID，re_verified。核验 `ProfileExtensionsSelector.tsx:86-91`、`ProfileForm.tsx:180-200,594-618` 与 `i18n.tsx:416-420,1054-1058`，原黄色 `Banner(testId="profile-form-extensions-warning")` 已移除，隐私与凭据隔离提示合入 `formAllowExtensionsHelp` Tooltip 与紧凑单行说明 `profile-form-extensions-privacy-note`，`npm run design:lint` 与 `npm run design:check` 零告警。
- AC-0004：TICK-VALID，re_verified。核验 `ProfileForm.tsx:354-360,648-686` 与 `ProfileEditDialog.tsx:99-149`，仅当 `mode === "edit"`、环境处于 `running`/`starting` 且 `hasRuntimeConfigChange` 为真或 `config_pending` 为真时并排渲染次按钮 `profile-form-submit` 与唯一主按钮 `profile-form-submit-restart`；停止态或仅改元数据/即时字段时仅渲染单一主按钮。
- AC-0005：TICK-VALID，re_verified。核验 `ProfileEditDialog.tsx:56-97`，「保存修改」仅调用 `updateMutation.mutateAsync`；「保存并重启」有变更时先执行 `PATCH`、仅成功后经 `useApplyConfigRestart` 重启并关窗，在途期间双按钮通过 `isPending` 同步禁用，保存失败阻断重启并展示 `env-edit-error`，重启失败记录 `savedOverride`/`pendingOverride` 支持无冗余 `PATCH` 重试。

coverage = 5 / 5

reviewed_scope: 2ad5854981d7c69f

verdict: PASS
