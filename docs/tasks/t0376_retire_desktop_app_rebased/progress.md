---
tid: "t0376"
slug: "retire_desktop_app_rebased"
title: "彻底退役并移除 macOS 独立桌面应用与跨栈迁移链路"
kind: "entry"
created_at: "2026-12-12T22:20:50+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0376_retire_desktop_app_rebased"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "7ca6e2df59d6eb67e9dce8db581ea664b3367f12"
spec_source_sha: "7ca6e2df59d6eb67e9dce8db581ea664b3367f12"
depends_on: ""
conflicts_with: ""
spec: "chrome_data_import,gate_verification,profile_management,release_deployment,standalone_desktop_app"
note: "续接 t0369（基于 t0374/t0375 修复后的 main 基线执行）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-12T22:21:19+08:00 | promoted: draft -> todo (review_level=full)
- 已完成 `t0376`（承接 `t0369`）全部桌面应用退役实现与文档重定基线：
    - 移除 `src/desktop/`、桌面构建/安装/跨栈迁移脚本（`scripts/build_desktop_app.py`、`scripts/desktop_app.py`、`scripts/migrate_docker_to_desktop.py`）、`next_core` 桌面模块（`host_macos_backend.py`、`desktop_runtime.py`、`local_proxy_bridge.py`、`docker_desktop_*.py`、`migrated_profile_repair.py`）、`docs/guides/desktop_app.md` 及 11 个纯桌面测试（以容器模式 `tests/unit/test_preview_capture.py` 替代原 `test_t0357_desktop_preview_engine.py`）。
    - 清理 `cli.py`、`sandbox_zygote.py`、`asgi_app.py`、`chrome_import.py`、`control_server.py`、`state_store.py` 桌面分支、`/api/v1/profiles/{profile_id}/activate`、`/api/v1/system/capabilities`、`allow_lan_access` 与 `unrunnable_on_host`/`unrunnable_reason`，保持 `AuthoritativeStateStore` 兼容忽略并剥离存量检查点与 WAL 中的历史 `allow_lan_access`。
    - 收敛 `schemas/openapi/cbrowser_v1.json` 与 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`，移除前端 `src/features/desktop/`、`LanAccessSettingsSection*` 及桌面能力适配，保留容器工作台、来源绑定展示/解绑、`56662` Chrome 导入后端与宿主导出 CLI，新增 `tests/unit/test_t0376_desktop_retirement.py` 与 `src/frontend/src/features/profiles/t0376_desktop_retirement.test.tsx`。
    - 将 `docs/specs/standalone_desktop_app.md` 置为 `status: retired`，更新关联 specs/blueprint/decisions，并将 `scripts/check_gate_count.py`、`tests/unit/test_t028_run_gates_evidence.py` 桩计数与 `docs/blueprint/testing.md` 重定为实测基线（`contract=417`、`unit=700`、`integration=22`、`e2e=7`、`frontend_test=850`）。
    - 在黑盒探活 `tests/e2e/test_p192_real_browser_ui_e2e.py` 时定位到主干遗留缺陷（`35a7eea6` 引入的 `RollingNumber` 在真实浏览器渲染 Shadow DOM 导致 `innerText` 为空），已新建旁支草稿单 `t0377` 跟踪，未混入本单交付。
- Round 1 review 修复与验证：补充 ADR `20261101_chrome_no_sandbox.md:9` 退役加注（`t0376_code_f0003`）；将登录口令零回显、剪贴板 `DEBUG` 零日志与 `redactLogText` 全模式断言迁入共享脱敏单测（`t0376_test_f0001`）；升级 `test_asgi_app_does_not_expose_desktop_mode_and_allows_surface_stream` 覆盖真实 `GET /api/v1/health` 与 `windows`/`macos` 双平台 `/stream/{id}/surface` 握手（`t0376_test_f0002`）；补全 `ProfileCreateDialog` `macos` 提交交互、能力接口未请求、`/session` 链接及列表 `windows`/`macos` 可启动断言（`t0376_test_f0003`）；为重型多步前端测试显式配置 `15000ms` 超时并重跑 `scripts/run_gates.sh` 获得 `all_passed: true`（`t0376_test_f0004`）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-12T23:17:48+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0376_code_f0001|minor|遗留|按范围仅移除列表与详情页触发入口，孤儿导入弹窗与专属词条交后续前端清理单裁决|t0371|
|t0376_code_f0002|minor|遗留|被触及旧文件本单均净缩减未堆大，领域拆分交后续重构单|t0372|
|t0376_code_f0003|minor|已修|已在 `20261101_chrome_no_sandbox.md` 第 9 行补充 `HostMacosSandboxBackend` 已于 `t0376` 退役说明|docs/blueprint/decisions/20261101_chrome_no_sandbox.md:9|
|t0376_test_f0001|important|已修|将登录口令零回显、剪贴板零日志及前端日志脱敏断言迁移回共享脱敏测试|tests/unit/test_t051_shared_redaction.py, src/frontend/src/shared/logging.test.ts|
|t0376_test_f0002|important|已修|升级 ASGI 用例实测口令启动 `GET /api/v1/health` 与 `windows`/`macos` 双平台表面流 WebSocket 握手|tests/unit/test_t0376_desktop_retirement.py|
|t0376_test_f0003|important|已修|补强新建弹窗 `macos` 平台选择提交、能力接口未调用、`/session` 链接及列表双平台可启动断言|src/frontend/src/features/profiles/t0376_desktop_retirement.test.tsx, src/frontend/src/features/profiles/EnvironmentListPage.test.tsx|
|t0376_test_f0004|important|已修|为重型多步组件测试显式加注 `15000ms` 超时并重跑全量门禁产出 `all_passed: true` 证据|src/frontend/src/features/profiles/t130_scroll_pagination_and_filters.test.tsx, src/frontend/src/features/profiles/EnvironmentListPage.test.tsx, .scratch/t0376_gate_evidence_r5/manifest.json|

### Round 2 (2026-12-13T00:04:09+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0376_test_f0005|minor|遗留|既有 `t131:386-450` 与 `EnvironmentListPage:1281-1296` 仅在宿主机极端高并发时偶发超时（全量门禁 `r5` 与串行复测全过），不修改已过审代码，留后续前端整理单顺手加固|t0371|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh` 证据模式（`CBROWSER_GATE_WORKERS=1`，`.scratch/t0376_gate_evidence_r5/manifest.json`，`all_passed: true`）：`protocol_drift_check`、`requirements_check`、`contract`（416 passed, 1 skipped / 417 cases >= 417）、`unit`（707 passed, 34 subtests passed + 1 serial passed / 708 cases >= 700）、`integration`（22 passed / 22 cases >= 22）、`design_lint`（0 error / 0 warning）、`design_check`、`frontend_test`（109/109 文件，854/854 用例 >= 850）与 `frontend_build`（`verify_frontend_dist.py`）全部 exit 0；`tests/e2e` 可收集 12 条（>= 7）。
- 黑盒：真实 Chromium + 真实 `uvicorn` ASGI + 构建产物 `src/frontend/dist` + 子进程 CLI 实测通过：`--desktop`/`--macos-backend` 返回退出码 2 拒绝；预置 `allow_lan_access` 的旧检查点/WAL 加载无报错并剥离；`/api/v1/system/capabilities` 与 `/api/v1/profiles/{id}/activate` 返回 404；前端工作台启用 `windows`/`macos` 双平台、无桌面导入入口与局域网设置区且零页面错误；真实浏览器 `tests/e2e/test_t131_real_browser_ui_e2e.py`（Chromium 非容器用例 1/1）、`test_t132_real_browser_ime_e2e.py` 与 `test_t133_country_flag_font_e2e.py`（2/2）全通过（`test_p192` 步骤 1-5 通过、步骤 6 触发主干既有 `RollingNumber` Shadow DOM 缺陷已建旁支 `t0377`；容器重建 E2E 留待 `t0370`/`t0373` 清退旧镜像变量与重建后运行）
- review：review_level=full；Round 1：code PASS（0 critical / 0 important / 3 minor）、test FAIL（4 important：`t0376_test_f0001..f0004`）；Round 2：code PASS（0 new finding，5/5 TICK-VALID）与 test PASS（1 minor：`t0376_test_f0005` 遗留 `t0371`，5/5 TICK-VALID），`review-status` `overall=PASS`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 彻底移除 macOS 独立桌面应用壳、本地后端适配、认证代理桥与 Docker 到桌面跨栈迁移管线（删除/净缩减约 1.2 万行代码与 11 个纯桌面测试，替换为容器预览采集测试与桌面退役回归测试），保持状态存储对历史 `allow_lan_access` 字段的前向容错剥离及容器 Chrome 导入链路完整可用，并按实测水位重定门禁计数基线。
- 发现主干遗留的 `RollingNumber` Shadow DOM `innerText` 为空缺陷，已旁支登记 `t0377`。

### 长期文档闭环

- 已在 `docs/specs/standalone_desktop_app.md`（标 `status: retired`）、`docs/specs/chrome_data_import.md`、`docs/specs/release_deployment.md`、`docs/specs/gate_verification.md` 与 `docs/specs/profile_management.md` 的 front matter `tasks` 中登记 `t0376`，并同步更新 `docs/blueprint/{architecture,frontend,domain,testing}.md` 与关联 ADR。
