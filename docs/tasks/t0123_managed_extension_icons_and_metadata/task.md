# Task spec

## 背景

单核重构阶段将托管扩展目录迁移至 `next_core/artifacts_and_extensions.py` 与 `next_core/asgi_app.py` 时，遗漏了原扩展系统的核心元数据提取与二进制图标响应链路（见 `p198`）：

1. `_ext_to_api` 将 `has_icon: False`、`icon_url: None`、`description: None` 与 `package_format: "zip"` 全部硬编码，导致扩展管理页与环境编辑扩展选择器的所有托管扩展永远退化为通用拼图占位图标，即使上传的是 `.crx` 包或包含高清图标与描述的扩展。
2. `ManagedExtensionCatalog.import_package` 未复用 `cbrowser.extensions.manifest` 中完整的 CRX2/CRX3/ZIP 解析、单层嵌套根目录剥离、`_locales/*/messages.json` 的 `__MSG_*__` 本地化解析、CRX 公钥写回 `manifest.json["key"]` 与 `pick_icon_relpath`（优先 128px -> 96/64/48/32px，过滤超限或非法后缀图标）。
3. `next_core/asgi_app.py` 未实现 `GET /api/v1/extensions/{asset_id}` 单项查询与 `GET /api/v1/extensions/{asset_id}/icon` 受鉴权二进制图标端点（包含 SVG 防 XSS 安全响应头、缓存控制及路径穿越/符号链接拦截）。
4. 已落盘的旧版 `extensions_catalog.json` 记录缺少 `description`、`package_format`、`identity_source`、`icon_relpath` 等字段，且 `migration_pipeline.migrate_sealed_legacy_to_next_core` 在迁移封存扩展时丢弃了旧库中的上述字段。
5. 容器内 `cbrowser-zygote` 最小化镜像不包含 `cbrowser/extensions` 子包，`next_core` 对 `cbrowser.extensions.manifest` 的复用必须保持惰性导入，确保不破坏 `cbrowser.next_core.sandbox_zygote` 的最小导入边界。

## 契约区

### 范围

- 复用 `cbrowser.extensions.manifest`（在函数内惰性导入，保持 `cbrowser-zygote` 顶层导入零额外依赖）升级 `ManagedExtensionCatalog.import_package(package_bytes, filename=...)`，完整提取并持久化 `name`（含 `__MSG_*__` 本地化解析）、`description`（含本地化解析）、`package_format`（`crx3` / `crx2` / `zip`）、`identity_source`、`manifest_key_sha256`、`archive_sha256`、`icon_relpath`、`file_count`、`total_bytes` 及规范化 `manifest.json["key"]` 写回。
- 在 `ManagedExtensionCatalog._load()` 中对缺少 `icon_relpath` / `description` / `package_format` 等扩展元数据的既有 `extensions_catalog.json` 条目，自动结合 `SealedAssetVault` 中已封存的扩展目录（`extract_directory_metadata` 与目录文件统计）无损回填并持久化，确保已上传扩展升级后无需重新上传即可显示真实图标、本地化名称与描述。
- 修复 `migration_pipeline.migrate_sealed_legacy_to_next_core`，完整保留旧 SQLite `extension_assets` 表中的 `description`、`package_format`、`identity_source`、`manifest_key_sha256`、`archive_sha256`、`icon_relpath`、`file_count`、`total_bytes`（若旧记录缺省则从封存扩展目录回填）。
- 升级 `next_core/asgi_app.py` 的 `_ext_to_api`，真实返回 `description`、`package_format`、`identity_source`、`manifest_key_sha256`、`archive_sha256`、`file_count`、`total_bytes`、目录完整性状态，以及当且仅当封存目录内存在合法图标文件时返回 `has_icon: True` 与 `icon_url: "/api/v1/extensions/{asset_id}/icon"`（无图标或图标缺失时返回 `has_icon: False, icon_url: None`）。
- 在 `next_core/asgi_app.py` 新增受管理员会话鉴权保护的 `GET /api/v1/extensions/{asset_id}` 与 `GET /api/v1/extensions/{asset_id}/icon`：
    - 未登录请求统一返回 `401 unauthorized`；不存在的 `asset_id` 或无图标/越界/符号链接/超限图标返回 `404 not_found`；
    - `/icon` 响应携带精确 MIME `Content-Type`（`image/png`、`image/jpeg`、`image/webp`、`image/svg+xml`）、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; sandbox`、`Cache-Control: private, max-age=86400, immutable`；
    - `POST /api/v1/extensions` 在 multipart 解析时将上传文件名透传给 `import_package`。
- 核对并按需补齐 `ExtensionsPage.tsx` 与 `ProfileExtensionsSelector.tsx` 在图标加载失败（`onError`）时平滑回退到默认占位图标，确保 UI 永不出现破损图片裂图。

### 非范围

- 不实现 Chrome Web Store 在线抓取或自动更新托管扩展。
- 不放开未鉴权匿名访问扩展图标（保持与控制台管理 API 一致的会话 Cookie 鉴权）。
- 不支持 `.ico` / `.gif` 等不在 `ALLOWED_ICON_EXTENSIONS` 白名单内的非标图标格式。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：上传包含图标（支持 `icons` 或 `action/browser_action/page_action.default_icon` 声明，按 128 -> 96/64/48/32 -> 其余尺寸优先级选取）与 `_locales/*/messages.json`（`__MSG_*__` 占位符）的 `.crx`（CRX2/CRX3）或 `.zip`（含顶层单目录嵌套）扩展包后，`POST /api/v1/extensions`、`GET /api/v1/extensions` 与 `GET /api/v1/extensions/{asset_id}` 均返回解析后的本地化 `name`、`description`、真实 `package_format`（`crx3` / `crx2` / `zip`）、`identity_source`、`file_count`、`total_bytes`，以及 `has_icon: true` 与 `icon_url: "/api/v1/extensions/{asset_id}/icon"`；无图标扩展返回 `has_icon: false` 与 `icon_url: null`。
- [x] AC-0002：针对不含 `manifest.json["key"]` 的 CRX2/CRX3 扩展包，导入封存后的扩展目录内 `manifest.json` 自动写入与 CRX 头部公钥一致的 `key`，使 Chromium 挂载该扩展目录时获得与 `chromium_id` 完全一致的确定性 32 位 `[a-p]` 扩展 ID。
- [x] AC-0003：`GET /api/v1/extensions/{asset_id}/icon` 强制校验管理员会话鉴权（未登录返回 `401`）；鉴权通过且图标合法时返回 `200`、原始图标字节、对应 `Content-Type`（含 `.png`/`.jpg`/`.webp`/`.svg`）以及 `X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; sandbox`、`Cache-Control: private, max-age=86400, immutable`；当 `asset_id` 不存在、扩展无图标、或图标路径尝试穿越封存目录/指向符号链接/超出 `2 MiB` 上限时拒绝读取并返回 `404`。
- [x] AC-0004：当 `ManagedExtensionCatalog` 加载仅含旧版精简字段的既有 `extensions_catalog.json` 时，自动从 `SealedAssetVault` 封存扩展目录回填 `icon_relpath`、本地化 `name`/`description`、`file_count`、`total_bytes` 并更新目录索引；`migrate_sealed_legacy_to_next_core` 迁移封存扩展时完整保留旧库元数据字段并在缺省时从封存目录回填。
- [x] AC-0005：`cbrowser.next_core.sandbox_zygote` 及其启动路径在 `cbrowser.extensions` 子包不可用的受限环境中仍可正常导入和运行（惰性导入隔离验证），且前端 `ExtensionsPage` 与 `ProfileExtensionsSelector` 真实渲染 `asset.icon_url` 并在图片加载异常时平滑回退到默认占位图标。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/storage_and_artifacts.md
- 来源：`p198`（2026-12-04 核实：`next_core/asgi_app.py:_ext_to_api` 硬编码 `has_icon: False` / `icon_url: None` / `package_format: "zip"`，未注册 `/icon` 路由，且 `cbrowser.extensions.manifest` 完整保留在仓库中可直接惰性复用）

### 有意不测

- 真实 Chrome Web Store 商业大体积扩展（>50MB）的端到端手工导入：已由内存合成 CRX2/CRX3/ZIP 多规格归档（含 `_locales`、SVG/PNG 图标、符号链接与路径穿越负例）完整覆盖。

### 测试策略

- 后端单元与 API 集成测试：覆盖 CRX3、CRX2、ZIP（含单层子目录包装与无 `manifest.key` 的 ZIP 拒绝或确定性处理：注意核实既有测试对无 `key` 测试用 ZIP 扩展的兼容性约定！若既有单测上传不含 `key` 的最小测试 ZIP 包，需核实是否保留无 `key` ZIP 的 `sha256(zip_bytes)` 派生回退兼顾 `identity_source="archive_sha256"`，或在保持 `manifest.key` / CRX 头优先的同时兼容无 `key` 本地开发 ZIP 包）、`__MSG_*__` 多语言回退、图标尺寸优选、`GET /api/v1/extensions/{id}`、`GET /api/v1/extensions/{id}/icon` 鉴权与安全头、路径穿越/符号链接防护、旧 `extensions_catalog.json` 启动回填、`migrate_sealed_legacy_to_next_core` 元数据保留，以及屏蔽 `cbrowser.extensions` 模块时的 `sandbox_zygote` 隔离导入测试。
- 前端组件单测：在 `ExtensionsPage.test.tsx` 与 `ProfileForm.test.tsx` 验证有图标扩展渲染 `<img src="/api/v1/extensions/.../icon">`、`onError` 自动回退占位图标、无图标扩展直接显示占位图标。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 既有测试中本地开发 `.zip` 扩展是否可能不含 `manifest.json["key"]`：已在创建前规划核查点——实施时检索全部 `extensions` 相关测试，若存在无 `key` 的未签名开发 `.zip` 用例，则在无 `manifest.key` 的 `.zip` 上自动派生确定性 RSA/SPKI 或哈希身份并写回/记录 `identity_source`，既保证 Chromium 扩展 ID 稳定又不破坏本地未签名开发包上传体验。

### 风险与回退

- 风险：旧版 `extensions_catalog.json` 中已存储条目的字段结构升级时若缺少默认值会导致反序列化报错；`cbrowser-zygote` 容器镜像不含 `cbrowser/extensions` 目录，顶层 `import` 会导致容器启动崩溃。
- 回退：`ManagedExtensionAsset` 新增字段全部提供向后兼容默认值并在 `_load()` 容错回填；所有 `cbrowser.extensions.manifest` 引用置于宿主机控制面方法内部惰性导入并配套模块屏蔽单测验证。

### 依赖与约束

- 严格保持零外部第三方依赖（纯 Python 标准库解析 CRX2/CRX3/ZIP/i18n）。

### Finalization 时更新的 blueprint

- `docs/specs/storage_and_artifacts.md`：补充单核架构下托管扩展元数据回填与 `/api/v1/extensions/{asset_id}/icon` 安全二进制响应契约（并在 frontmatter `tasks` 登记 `t123`）。
