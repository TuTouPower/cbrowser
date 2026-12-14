---
tid: "t0131"
slug: "static_cache_identity_model_and_atomic_restart"
title: "单核静态缓存契约、环境身份配置模型纯净化与原子保存重启启动闭环"
kind: "entry"
created_at: "2026-12-05T23:30:51+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0131_static_cache_identity_model_and_atomic_restart"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "023a836dc457f1d0192e795636c8e80064d51e50"
spec_source_sha: "023a836dc457f1d0192e795636c8e80064d51e50"
depends_on: ""
conflicts_with: ""
spec: "browser_isolation,fingerprint_platform,profile_management,proxy_management,release_deployment"
note: "来源：2026-12-05 用户走查反馈与六大开发铁律根因重构：单核静态缓存契约、铲除 geoip/include_cjk_fonts 死字段与语言耦合、代理权威推导时区与去冗余表单交互、后端原子重启及编辑弹窗常驻保存重启/启动双按钮"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- TDD 先红后绿：新建集成测试 `tests/integration/test_t131_static_cache_identity_and_restart.py`、单元并发与写入边界测试 `tests/unit/test_t131_lifecycle_lock_and_validation.py`、前端契约测试 `src/frontend/src/features/profiles/t131_identity_and_timezone_form.test.tsx` 与 `src/frontend/src/features/profiles/t131_atomic_restart_dialog.test.tsx`、真实浏览器与容器 E2E 测试 `tests/e2e/test_t131_real_browser_ui_e2e.py`，并按 `AGENTS.md` 测试铁律整体删除验证旧四元耦合及客户端多步轮询的失效旧测试并附归因说明。
- 静态前端规范化托管与 HTTP 缓存协商（`next_core/asgi_app.py`）：提取 `_serve_static_http` 同时处理 `GET` 与 `HEAD`（未命中静态路径直接返回 `404` 而不落入 API 鉴权分支），对带哈希 `/assets/*` 返回 `Cache-Control: public, max-age=31536000, immutable`，对 `/`、`index.html`、SPA 路由回退及其他根静态资产返回 `Cache-Control: no-cache, must-revalidate` 与基于字节 SHA-256 的强 `ETag`（命中 `If-None-Match` 直接返回 `304 Not Modified`）。
- 领域模型纯净化、写入边界封闭与无损状态迁移（`state_store.py`、`domain/models.py`、`domain/profile_locale.py`、`identity_guard.py`、`control_server.py`、`docker_backend.py`、`cbrowser_v1.json`、`export_profile_field_classification.py`）：彻底移除 `geoip`、`include_cjk_fonts`、`identity_guard` 及 `POST /api/v1/profiles/{id}/align-identity`，沙箱 `FONTCONFIG_FILE` 唯一按 `prof.locale == "zh-CN"` 内部派生中文字体规则；`AuthoritativeStateStore` 在加载旧 `state_checkpoint.json` 与 `state_wal.jsonl` 历史帧时按字段白名单无损剥离退役键并在写出时省略；`POST /api/v1/profiles` 与 `PATCH /api/v1/profiles/{id}` 对已退役及未定义字段严格返回 `422 validation_error`。
- 代理权威推导时区、语言完全解耦与去冗余网络表单（`control_server.py`、`ProfileNetworkSection.tsx`、`TimezoneCombobox.tsx`、`profile_locale.ts`、`i18n.tsx`）：代理接口统一输出后端权威计算的 `inferred_timezone: string | null`，删除前端重复地区时区映射与跨字段语言映射，`locale` 与代理/时区全路径正交独立；勾选「跟随代理时区」直接在 `TimezoneCombobox` 回显 `inferred_timezone`（未测速代理保持空值与自动占位）且提交 `timezone: null`，彻底移除底部对齐横条与预计生效副文本。
- 单核原子重启原语与常驻对称双按钮（`sandbox_zygote.py`、`control_server.py`、`useProfilesQuery.ts`、`ProfileEditDialog.tsx`、`ProfileForm.tsx`）：新增 `POST /api/v1/profiles/{id}/restart`（会话 + CSRF + Origin 保护），协调器以 `_profile_lock(profile_id)` 串行化 `start_profile`、`stop_profile` 与 `apply_config_and_restart` 原子完成停旧启新（未运行/休眠态直接拉起）；编辑弹窗右下角常驻「保存修改」与唯一 `bg-accent` 主按钮（「保存并重启」或「保存并启动」），取代客户端多步轮询。
- 旁支预存问题登记：对验证期间发现的范围外预存 E2E 时序/夹具漂移与历史遗留内部契约文件分别登记待办 `p207`、`p208`、`p209`，未混入旁支修改。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-06T02:28:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0131_code_f0001|important|已修|抽出无锁辅助方法并以 `_profile_lock(profile_id)` 统一串行化 `start_profile`、`stop_profile` 与 `apply_config_and_restart`，补充在途启停并发重启单测|src/backend/cbrowser/next_core/sandbox_zygote.py:256|
|t0131_code_f0002|important|已修|在 `POST /api/v1/profiles` 与 `_normalize_profile_patch` 校验 `_ALLOWED_PROFILE_WRITE_FIELDS`，对已退役或未知字段返回 `422 validation_error` 并补单测|src/backend/cbrowser/next_core/control_server.py:772|
|t0131_code_f0003|minor|已修|提取 `_serve_static_http` 独立异步辅助函数，未命中静态文件时直接返回 `404`（`HEAD` 空响应体）避免落入 API 鉴权分支|src/backend/cbrowser/next_core/asgi_app.py:139|
|t0131_code_f0004|minor|已修|`TimezoneCombobox` 按 `Escape` 后以方向键重开弹层时同步重置 `query` 为 `value ?? ""`，并对齐 `task.md` 未测速代理占位表述|src/frontend/src/features/profiles/TimezoneCombobox.tsx:117|
|t0131_code_f0005|minor|已修|`_serialize_proxy` 直接复用 `store.resolve_proxy_inferred_timezone`，清理零引用常量及已退役的 `IdentityGuardBanner` 组件|src/backend/cbrowser/next_core/control_server.py:242|
|t0131_test_f0001|critical|已修|将 `test_t131_real_browser_ui_e2e.py` 改为 `pytest.mark.serial` + `require_e2e_env` + 守护进程动态端口 `127.0.0.1::8080` + 门禁回收标签，恢复 `t044`/`t045` 单测全绿|tests/e2e/test_t131_real_browser_ui_e2e.py:48|
|t0131_test_f0002|important|已修|补齐新建/编辑模式下切换 `locale` 保持自动 `null` 或手动时区、勾选/取消跟随保持 `locale` 不变，以及 `GET /api/v1/proxies/collection` 的 `inferred_timezone` 断言|src/frontend/src/features/profiles/t0131_identity_and_timezone_form.test.tsx:388|
|t0131_test_f0003|important|已修|补齐 `ProfileEditDialog` 零改动直点主按钮跳过 `PATCH`、`sleeping` 状态前端按钮与后端唤醒重启，以及 `/restart` 跨源 `Origin` `403` 拦截断言|src/frontend/src/features/profiles/t0131_atomic_restart_dialog.test.tsx:379|
|t0131_test_f0004|minor|已修|补充历史检查点迁移后 `groups`、`proxies`、`automation_tokens`、关联外键及 `write_checkpoint()` 落盘 JSON 无退役字段断言|tests/integration/test_t131_static_cache_identity_and_restart.py:341|
|t0131_test_f0005|minor|已修|补齐从显式时区重勾跟随并提交后载荷为 `timezone: null` 的断言，并修正 4 处退役测试注释中的新测试文件名|src/frontend/src/features/profiles/t0131_identity_and_timezone_form.test.tsx:238|

### Round 2 (2026-12-06T02:49:00+08:00)

Round 2 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：全量门禁 `scripts/run_gates.sh` 退出码 `0`——`protocol_drift_check`（`export_state_protocol.py --check` + `npm run check:api`）、`requirements_check`、`contract`（`393 passed, 1 skipped`）、后端 `unit`（`598 passed, 34 subtests passed`）与 `integration`（`10 passed`）、前端 `design:lint`（`0 error / 0 warning`）、`design:check`、`test:types`、`vitest`（`101 files, 804 passed`）及离线生产构建 `npm run build` + `verify_frontend_dist.py --check-freshness` 全部通过
- 黑盒：构建隔离镜像 `cbrowser-core:t131-gate` 配合 `cbrowser-zygote:2.0.0` 及真实无头 Chromium 运行 `tests/e2e/test_t131_real_browser_ui_e2e.py` 与容器隔离/字体/表面流 E2E（`5 passed`），端到端验证静态资源 `immutable` / `no-cache` + `ETag` + `304` + `HEAD`、代理下拉延迟状态后缀、跟随代理时区直显 `Asia/Tokyo` 且保持 `zh-CN` 语言零篡改、零对齐说明横条、编辑弹窗「保存并启动 -> 保存并重启」原子闭环及工作台零剪贴板弹窗
- review：`review_code.md` PASS（Round 2，`reviewed_scope: 4118f67614466e32`）与 `review_test.md` PASS（Round 2，`reviewed_scope: 4118f67614466e32`），6 条 AC 全部 `TICK-VALID`
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成单核静态托管 HTTP 缓存协商契约、Profile 身份模型纯净化与历史检查点/WAL 无损归一化迁移、代理权威 `inferred_timezone` 输出与语言完全解耦、极简「跟随代理时区」表单交互，以及服务端按环境互斥串行化的原子 `POST /api/v1/profiles/{id}/restart` 与编辑弹窗常驻「保存修改 + 保存并重启/启动」双按钮闭环；范围外预存事项已登记为 `p207`、`p208`、`p209`。

### 长期文档闭环

- specs_index: `docs/specs/profile_management.md`、`docs/specs/fingerprint_platform.md`、`docs/specs/release_deployment.md`、`docs/specs/proxy_management.md`、`docs/specs/browser_isolation.md` front matter `tasks` 均已登记 `t131` 并更新规范正文，同时同步更新 `docs/blueprint/domain.md`、`docs/blueprint/browser_runtime.md` 与 `docs/blueprint/architecture.md`。
