# Task review t123（reviewer_focus: 代码）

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
- 未进表的提示：触及存量文件 `src/backend/cbrowser/next_core/asgi_app.py`（908 行，新增扩展详情、鉴权二进制图标端点与 multipart 解析）、`src/backend/cbrowser/next_core/artifacts_and_extensions.py`（603 行，惰性复用 `cbrowser.extensions.manifest` 补齐扩展元数据、回填与安全图标读取）、`src/backend/cbrowser/next_core/migration_pipeline.py`（453 行，保留并回填迁移扩展字段）；新建前端组件 `src/frontend/src/features/extensions/ExtensionIcon.tsx`（36 行），按降级规则仅提示存量文件规模。
- 总体判断：实现严格采用函数内惰性导入复用既有纯标准库扩展解析器，保证 `cbrowser-zygote` 零额外顶层依赖，逐级防御图标路径穿越/符号链接/超限与 SVG XSS，且兼容存量目录与迁移回填，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:429-528` 与 `src/backend/cbrowser/next_core/asgi_app.py:224-261,694-760`，完整支持 CRX3/CRX2/ZIP（含单层嵌套剥离）、`_locales` 本地化解析、尺寸优先级选图、multipart 文件名透传及 `GET /api/v1/extensions/{asset_id}` 详情返回，有合法图标时返回 `has_icon: true` 与对应 `icon_url`，无图标返回 `false` / `null`。
- AC-0002：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:478-492`，当 CRX2/CRX3 包不含 `manifest.json["key"]` 时自动写回与头部公钥一致的规范化 Base64 `key`，确保 Chromium 挂载目录获得一致的 32 位 `[a-p]` 扩展 ID。
- AC-0003：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:530-585` 与 `src/backend/cbrowser/next_core/asgi_app.py:678-704`，`/icon` 先验管理员会话（未登录 401），逐段拦截符号链接、路径穿越、非法后缀及 `>2 MiB` 文件返回 404，合法响应固定附带精确 MIME、`nosniff`、`default-src 'none'; sandbox` 与 `private, max-age=86400, immutable`。
- AC-0004：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/artifacts_and_extensions.py:331-423` 与 `src/backend/cbrowser/next_core/migration_pipeline.py:194-233`，加载旧精简 `extensions_catalog.json` 及迁移封存扩展时均自动结合 `SealedAssetVault` 回填并落盘完整元数据。
- AC-0005：TICK-VALID，re_verified。核验 `_lazy_ext_manifest()` 仅在宿主控制面方法内调用、`sandbox_zygote` 零 `cbrowser.extensions` 导入，且 `ExtensionIcon.tsx` 在 `ExtensionLibrarySection.tsx` 与 `ProfileExtensionsSelector.tsx` 中统一处理 `onError` 平滑回退 `Puzzle` 占位图标。

coverage = 5 / 5

reviewed_scope: 2f05bd53ab8eb40d

verdict: PASS
