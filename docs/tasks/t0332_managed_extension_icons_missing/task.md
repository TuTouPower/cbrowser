# Task spec

## 背景

- 现象：在「环境编辑 / 创建 → 高级 → 允许扩展」的已选受管扩展与可选扩展资产库列表，以及「设置 → 受管扩展库」卡片列表中，所有受管扩展的图标均消失并退化为默认拼图占位图标（`<Puzzle />`）。对生产 `cbrowser-core` 容器只读实测确认：

    - `Bitwarden Password Manager v2026.11.0`（`4eeedfb8feac455fd4c131c8be99e153a7b4aace3805f753f77834723b14165c`）在已封存目录 `/data/vault/extension/<asset_id>/` 中完整保存着 `manifest.json`（声明 `icons: {"16".."128": "images/icon*.png"}` 与 `action.default_icon`）及 5763 字节的 `images/icon128.png`，本应返回 `has_icon: true`、`icon_url: "/api/v1/extensions/<asset_id>/icon"` 并通过 `/icon` 端点正常显示图标，但实际 `GET /api/v1/extensions` 恒返回 `has_icon: false, icon_url: null`，`GET /api/v1/extensions/{id}/icon` 恒返回 `404 {"error": "not_found", "message": "扩展图标不可用"}`。
    - 另注：生产容器中的 `Google QR 自动降级短信助手 v1.1.0`（`11c7f28321cc467103edfb6598ab4325941f6791613f479dca72a3d5e104628e`）其 `manifest.json` 本身未声明 `icons` / `action` / `browser_action`，故该扩展显示默认拼图占位符属符合预期；但其 `manifest.json` 声明了非空 `description`，同样因序列化硬编码而在设置页卡片中丢失。

- 影响：

    - 所有依赖 `/api/v1/extensions` 渲染受管扩展图标的界面均失效，包括：环境创建/编辑表单 `src/frontend/src/features/profiles/ProfileExtensionsSelector.tsx:160-171`（已选列表）与 `:248-259`（可选资产库）、设置页 `src/frontend/src/features/settings/SettingsPage.tsx:317` 及设置弹窗 `src/frontend/src/features/settings/SettingsDialog.tsx:306` 挂载的 `src/frontend/src/features/extensions/ExtensionLibrarySection.tsx:178-189`。
    - 受同类硬编码/简化实现影响：`ExtensionLibrarySection.tsx:252-256` 永远无法展示扩展 `description`、`ExtensionLibrarySection.tsx:209` 对 CRX2/CRX3 扩展误标为 `ZIP`、新上传使用 `__MSG_*__` 占位符的扩展（如 Bitwarden）名称会原样落库为 `__MSG_extName__`、OpenAPI v1 契约中的 `GET /api/v1/extensions/{asset_id}` 返回 `404 未找到路由`、且 `GET /api/v1/extensions/{asset_id}/icon` 未先校验会话鉴权。

- 根因：纯产品缺陷（单核 `next_core` 重写与切流时对扩展目录与 ASGI 路由做了未完备的占位实现，未复用既有已测的 `cbrowser.extensions.manifest` 解析与图标提取能力；非环境或部署配置问题）。具体机制与已确认同类位点：

    1. `src/backend/cbrowser/next_core/asgi_app.py:191-216`（主位点 1）：`_serialize_extension_v1` 将 `"has_icon": False`、`"icon_url": None`、`"description": None`、`"package_format": "zip"`、`"identity_source": "manifest_key"` 全部硬编码为固定占位值，忽略扩展目录内的真实图标与元数据。
    2. `src/backend/cbrowser/next_core/asgi_app.py:721-722`（主位点 2）：`GET /api/v1/extensions/{asset_id}/icon` 落入 JSON 分支并硬编码返回 `404 "扩展图标不可用"`，既未校验 `cbrowser_session`（未登录请求返回 `404` 而非 `401`），也未在二进制响应段（参照 `/preview` `:586-614` 与 `/artifacts/{aid}` `:617-646`）从 `vault.resolve_mount_path("extension", eid)` 读取图标字节并附带 `Content-Type`（`ALLOWED_ICON_EXTENSIONS`）、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; sandbox`、`Cache-Control` 安全响应头。
    3. `src/backend/cbrowser/next_core/artifacts_and_extensions.py:276-352`（主位点 3 + 同类解析缺陷）：`ManagedExtensionAsset` 缺少 `icon_relpath`（及 `description`、`package_format`、`identity_source`）字段；`ManagedExtensionCatalog.import_package` 未调用已有的 `cbrowser.extensions.manifest`（`parse_extension_archive` / `extract_directory_metadata` / `pick_icon_relpath` / `resolve_i18n_field`），因此不提取图标路径与描述、不解析 `_locales/*/messages.json` 的 `__MSG_*__` 名称/描述占位符、不记录 CRX2/CRX3 格式、不剥离单层包裹目录；同时 `_load()` / 图标查询对已切流落盘的旧格式 `extensions_catalog.json`（如当前生产中的 Bitwarden，缺少 `icon_relpath` 等字段）缺乏从已封存 `vault/extension/<asset_id>/` 回填/解析元数据的兼容能力。注意实现约束：`cbrowser-zygote` 镜像仅打包 `next_core` + `cbrowser/__init__.py`（不含 `cbrowser/extensions/`），而 `next_core/__init__.py` 会急切导入 `artifacts_and_extensions` 与 `asgi_app`，因此在 `next_core` 中复用 `cbrowser.extensions.manifest` 时必须采用函数内懒加载（同 `asgi_app.py:101` 的 `network_config` 处理方式）以免破坏 Zygote 启动。
    4. `src/backend/cbrowser/next_core/migration_pipeline.py:204-216`（同类迁移丢字段）：旧 SQLite `extension_assets` 表本身包含 `icon_relpath`、`description`、`package_format`、`identity_source`，但 `migrate_sealed_legacy_to_next_core` 构造 `ManagedExtensionAsset` 时全部丢弃。
    5. `src/backend/cbrowser/next_core/asgi_app.py:680-736`（同类契约路由缺失）：OpenAPI v1 契约 `schemas/openapi/cbrowser_v1.json:4977` 声明了 `GET /api/v1/extensions/{asset_id}`，但 `asgi_app.py` 仅实现列表 / 上传 / `used-by` / `icon` / `DELETE`，未实现单条查询，调用时落入 `hub.handle_request` 返回 `404 未找到路由`。

    - 单列未确认观察（不纳入已确认修复范围）：前端 `ProfileExtensionsSelector.tsx:161-165`、`:249-253` 与 `ExtensionLibrarySection.tsx:179-183` 的 `<img src={asset.icon_url} />` 无 `onError` 降级回 `<Puzzle />` 的容错处理；若未来图标文件在运行时临时损坏或请求失败会展示破图，可按需评估是否顺带增强。

- 测试缺口：

    - 为何现有测试未发现：① 单核门禁对齐提交 `884f227` 删除了原验证 `has_icon` / `icon_url` / `/icon` `200` 及 `nosniff` / `sandbox` 响应头的 `tests/integration/test_t104_extensions_api.py`；② 替代集成测试 `tests/integration/test_next_core_asgi_lifecycle.py:27-32,283-333` 上传的 `_make_ext_zip` 无图标、无描述、无 `_locales`，且仅断言 `POST 201`、`DELETE 409`、`GET /used-by`，从未断言 `has_icon` / `icon_url` / `/icon` / `GET /{id}`；③ 单测 `tests/unit/test_t104_extensions_manifest.py` 虽然覆盖了 `cbrowser.extensions.manifest` 的 `icon_relpath == "images/icon128.png"` 与 i18n，但生产代码 `next_core/artifacts_and_extensions.py` 根本未调用该模块，形成“被测解析器与生产路径脱节”的假绿；④ `tests/unit/test_next_core_subsystems.py:128-149` 与 `tests/unit/test_cutover_clean_slate.py:253-272` 均未断言扩展图标、描述、格式或旧 catalog 兼容加载；⑤ 前端测试 `ProfileForm.test.tsx:985-986` 与 `SettingsPage.test.tsx:208,229` 直接 mock `client.extensions.list()` 返回值，未接触真实后端序列化与 `/icon` 端点。
    - 应补测（覆盖主点与全部已确认同类位点）：
        1. 单元测试（`tests/unit/test_next_core_subsystems.py` 与 `tests/unit/test_cutover_clean_slate.py`）：覆盖 `ManagedExtensionCatalog.import_package` 导入含 `icons` / `action.default_icon` / `_locales/*/messages.json`（`__MSG_extName__` / `__MSG_extDesc__`）的 `.zip` 与 `.crx3` 时正确提取 `icon_relpath`、本地化 `name`/`description`、`package_format`；覆盖无图标扩展返回 `icon_relpath=None`；覆盖旧格式 `extensions_catalog.json`（缺失新字段）加载时从已封存 `vault/extension/<asset_id>/` 回填 `icon_relpath` / `description`；覆盖 `migrate_sealed_legacy_to_next_core` 保留旧库或封存目录的图标与描述元数据；覆盖仅含 `next_core` 的最小导入路径（Zygote 不引入顶层 `cbrowser.extensions` 依赖）。
        2. ASGI 集成测试（`tests/integration/test_next_core_asgi_lifecycle.py`）：上传含图标与 i18n 的扩展及无图标扩展，断言 `POST /api/v1/extensions`、`GET /api/v1/extensions`、`GET /api/v1/extensions/{asset_id}` 准确返回 `has_icon`、`icon_url`、`description`、`package_format`、`name`；断言已登录 `GET /api/v1/extensions/{asset_id}/icon` 返回 `200`、精确图片字节与 `Content-Type`（PNG/SVG 等）、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; sandbox`、`Cache-Control`；断言未登录请求 `/icon` 返回 `401`、无图标或不存在扩展返回 `404`、恶意路径遍历或符号链接图标被拒绝；断言已迁移的旧 `extensions_catalog.json` 记录重启后同样可正常返回 `has_icon=true` 并拉取 `/icon` `200`。

- 线索：`.scratch/repro_extension_icons.py`（复现输出：CRX3 上传返回 `name="__MSG_extName__", description=null, package_format="zip", has_icon=false, icon_url=null`；模拟生产已迁移 Bitwarden 在 `GET /api/v1/extensions` 返回 `has_icon=false, icon_url=null, description=null`；`GET /api/v1/extensions/{id}/icon` 鉴权与未鉴权均返回 `404 {"error": "not_found", "message": "扩展图标不可用"}`；`GET /api/v1/extensions/{id}` 返回 `404 未找到路由`；同目录调用 `cbrowser.extensions.manifest.extract_directory_metadata` 成功解析出 `icon_relpath='images/icon128.png'` 且文件存在）。

- 迁移来源：原 p198
