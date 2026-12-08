# Task review t123（reviewer_focus: 测试）

- task：`t123_managed_extension_icons_and_metadata`
- spec：`docs/tasks/t123_managed_extension_icons_and_metadata/task.md`
- diff_anchor：`9da0f0b96a1eb3ce56115011bfa4861ffd92aaa1`
- target：`git diff 9da0f0b96a1eb3ce56115011bfa4861ffd92aaa1`
- round：1
- reviewed_at：2026-12-05T00:52:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：无（新建后端测试 `tests/unit/test_t123_managed_extension_icons_and_metadata.py` 551 行、新建前端测试 `src/frontend/src/features/extensions/ExtensionIcon.test.tsx` 141 行，均低于阈值，零删改或弱化既有测试）。
- 总体判断：前后端测试遵循先红后绿，覆盖真实 CRX3/CRX2/嵌套 ZIP 合成归档、多语言 `__MSG_*__`、公钥写回、ASGI multipart 上传、详情与 `/icon` 鉴权及安全响应头、穿越/软链/超限负例、存量与迁移回填、子进程隔离导入及前端裂图回退，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。运行 `test_crx3_crx2_nested_zip_i18n_icon_priority_and_key_writeback` 与 `test_asgi_detail_icon_security_headers_multipart_and_attack_guards` 通过，实证 CRX3/CRX2/嵌套 ZIP 本地化名称描述、`128px` 优选、multipart 上传、列表与单项详情 `has_icon` / `icon_url` 精确匹配。
- AC-0002：TICK-VALID，re_verified。运行 `test_crx3_crx2_nested_zip_i18n_icon_priority_and_key_writeback` 通过，实证无 `key` 的 CRX3 与 CRX2 封存后 `manifest.json["key"]` 写回且派生 ID 与 `chromium_extension_id` 一致。
- AC-0003：TICK-VALID，re_verified。运行 `test_asgi_detail_icon_security_headers_multipart_and_attack_guards` 通过，实证未登录 401、SVG 图标响应头四件套完整，且 `../../` 穿越、目录内软链与 `>2 MiB` 超大图标均返回 404 并同步将详情 `has_icon` 置为 `false`。
- AC-0004：TICK-VALID，re_verified。运行 `test_legacy_catalog_backfill_and_migration_metadata_preservation` 通过，实证旧 7 字段 `extensions_catalog.json` 启动自动回填本地化名称/描述/图标，且 `migrate_sealed_legacy_to_next_core` 完整保留旧列并补齐缺省 `icon_relpath`。
- AC-0005：TICK-VALID，re_verified。运行独立子进程屏蔽 `cbrowser.extensions` 的 `test_sandbox_zygote_imports_cleanly_without_cbrowser_extensions_package` 与前端 `ExtensionIcon.test.tsx`（触发 `fireEvent.error` 验证 `<img>` 卸载并回退 `<svg>` 图标）全部通过。

coverage = 5 / 5

reviewed_scope: 2f05bd53ab8eb40d

verdict: PASS
