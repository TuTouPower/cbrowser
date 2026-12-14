---
tid: "t0123"
slug: "managed_extension_icons_and_metadata"
title: "修复托管扩展图标、i18n 元数据提取与安全图标端点"
kind: "entry"
created_at: "2026-12-04T22:49:59+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0123_managed_extension_icons_and_metadata"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "9da0f0b96a1eb3ce56115011bfa4861ffd92aaa1"
spec_source_sha: "9da0f0b96a1eb3ce56115011bfa4861ffd92aaa1"
depends_on: ""
conflicts_with: ""
spec: "storage_and_artifacts"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 惰性复用与完整元数据提取：`next_core/artifacts_and_extensions.py` 在方法内部惰性导入 `cbrowser.extensions.manifest`（确保 `cbrowser-zygote` 无 `cbrowser/extensions` 时仍可干净启动），支持 CRX3/CRX2/ZIP（含单层根目录剥离与本地开发无 `key` ZIP 哈希派生）、`_locales/*/messages.json` 的 `__MSG_*__` 多语言回退、CRX 头部公钥写回封存 `manifest.json["key"]` 及 `pick_icon_relpath` 图标尺寸优选。
- 存量自动回填与迁移无损保留：`ManagedExtensionCatalog._load()` 针对旧版 7 字段 `extensions_catalog.json` 自动扫描 `SealedAssetVault` 封存扩展目录回填本地化名称、描述、图标路径与文件统计并落盘；`migration_pipeline.migrate_sealed_legacy_to_next_core` 完整保留旧库 `extension_assets` 列并在缺省时从封存目录回填。
- 鉴权详情/安全二进制图标端点与前端兜底：`next_core/asgi_app.py` 支持 `multipart/form-data` 文件名透传、真实序列化 `has_icon`/`icon_url`、新增鉴权 `GET /api/v1/extensions/{asset_id}` 与 `GET /api/v1/extensions/{asset_id}/icon`（逐段符号链接/越界/`2 MiB` 拦截 + `nosniff` + `CSP sandbox` + `private, max-age=86400, immutable`）；前端抽取 `ExtensionIcon.tsx` 复用于扩展管理页与环境扩展选择器，加载异常平滑回退至 `Puzzle` 图标。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T00:50:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/unit/test_t123_managed_extension_icons_and_metadata.py tests/unit/test_next_core.py tests/unit/test_next_core_subsystems.py tests/integration/test_t120_asgi_persistent_sessions.py` 全部通过；前端 `npm run test:types`、`npm run design:lint`、`npm run design:check` 与 `ExtensionIcon.test.tsx` / `SettingsPage.test.tsx` / `ProfileForm.test.tsx` 全部通过
- 黑盒：通过 ASGI 全链路测试验证 multipart 上传 CRX3 SVG 图标、鉴权详情与 `/icon` 安全响应头、路径穿越/符号链接/超限拦截、旧 `extensions_catalog.json` 回填、旧库封存迁移及子进程屏蔽 `cbrowser.extensions` 下的 `sandbox_zygote` 隔离导入
- review：full 级 `review_code.md` 与 `review_test.md` Round 1 双 PASS，零 finding
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 补齐单核架构托管扩展的 CRX2/CRX3/ZIP 本地化元数据与图标解析、CRX 公钥写回、存量目录与迁移自动回填、鉴权安全图标二进制端点及前端图标裂图兜底。

### 长期文档闭环

- specs_index: `docs/specs/storage_and_artifacts.md` 已登记 `t123` 并记录单核托管扩展元数据回填与安全图标响应契约。
