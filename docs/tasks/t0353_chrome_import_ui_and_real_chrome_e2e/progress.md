---
tid: "t0353"
slug: "chrome_import_ui_and_real_chrome_e2e"
title: "Chrome 导入管理界面入口、绑定解绑交互与真机端到端验收"
kind: "entry"
created_at: "2026-12-08T13:55:40+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0353_chrome_import_ui_and_real_chrome_e2e"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "cf224a48c314546d1453acb11cdca5b6ae7dc1b1"
spec_source_sha: "6a68ae5c4a8de726a7de934af82c4130136d7f62"
depends_on: "t0352"
conflicts_with: "t0349"
spec: "chrome_data_import"
note: "从 t0177 拆出：前端导入命令/来源/解绑 UI 与真实 macOS Chrome 端到端验收"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 前端导入管理面：
    - `ChromeImportDialog`：签发一次性 `cimp_` 令牌并生成宿主终端命令（引号 heredoc 写 `0600` 令牌文件，令牌不进 argv），覆盖新建/已有环境、历史/密码/改绑选项；`canWriteClipboard` 门控复制，非安全上下文保留可选文本与显式提示；出口与指纹风险、密码二次确认风险常驻 warning。
    - `ProfileImportBindingSection`：详情页展示浏览器、profile 标识、Chrome 版本、源平台、最后导入时间与按类型 imported/skipped/failed 计数，跨平台与出口风险提示、解绑确认（仅删绑定保留环境数据）与重新导入入口；未绑定状态可见。
    - 环境列表工具栏新增「从 Chrome 导入」入口；`useProfilesQuery` 新增绑定/作业查询与签发/解绑 mutation，`import_bindings_changed` SSE 失效绑定详情、绑定列表与 profile 列表；日志脱敏扩展 `cimp_`/`cbat_` 令牌前缀。
- 契约同步：`schemas/openapi/cbrowser_v1.json` 的 `ImportBindingResponse.type_counts` 修正为 `ImportJobTypeOutcome` 映射（真实响应本就是 imported/skipped/failed），重新生成前端类型；`control_server` 新增 `import_bindings_changed` SSE 帧与既有 import port capability 暴露。
- 部署修复：只读根文件系统下 `/data/imports` 无挂载导致导入上传 500；`compose.core.yaml` 新增 `<prefix>-imports` 卷并在 `Dockerfile.core` 预创建 `/data/imports`，同步 `DOCKER_DEPLOYMENT.md`。
- 真机 E2E：真实 macOS Chrome `158.0.8127.108` 测试 profile（真实 Chrome 生成，导出用非交互 mock keychain provider）经宿主导出器投递至 Docker 单核栈真实 Chromium 146 引擎，完成新建/写入已有环境、回环站点 Cookie 请求头与 Domain/Path/过期语义、`localStorage`/`IndexedDB`、书签/历史/密码、隔离环境不可见、源零修改、重复/冲突/改绑/解绑与明文扫描；证据见 [`evidence/verification.txt`](evidence/verification.txt)。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-09T06:12:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0353_code_f0001|important|已修|切回新建环境时重置 rebind，命令构造只在 existing 模式输出 `--binding-policy rebind`，并补模式切换回归测试|`src/frontend/src/features/profiles/ChromeImportDialog.tsx`、`chrome_import_command.ts`、`ChromeImportDialog.test.tsx`|
|t0353_code_f0002|minor|已修|删除未消费的 `ImportTokenCreateRequest.scope`；`ImportJobTypeOutcome.reasons` 改为可选并移除无真实数据来源的失败原因展示|`schemas/openapi/cbrowser_v1.json`、`src/frontend/src/features/profiles/ProfileImportBindingSection.tsx`|
|t0353_code_f0003|minor|已修|删除未使用的作业查询、缓存 key 与 `listJobs`/`getJob`/`cancelJob`/`listBindings`|`useProfilesQuery.ts`、`src/frontend/src/shared/api/client.ts`、`types.ts`|
|t0353_code_f0004|minor|已修|blueprint 的 SSE 事件枚举补入 `import_bindings_changed`|`docs/blueprint/architecture.md`、`docs/blueprint/frontend.md`|
|t0353_test_f0001|minor|已修|补工具栏入口与 ConfigTab 挂载集成测试|`EnvironmentListPage.test.tsx`、`ConfigTab.test.tsx`|
|t0353_test_f0002|minor|已修|补风险文案、最后导入时间 `title` 与改绑引导断言|`ChromeImportDialog.test.tsx`、`ProfileImportBindingSection.test.tsx`|
|t0353_test_f0003|minor|已修|补 import token/binding HTTP 方法、URL、404→null 与非 404 抛出测试|`src/frontend/src/shared/api/client.test.ts`|
|t0353_test_f0004|minor|已修|补 `cimp_`/`cbat_` 令牌脱敏测试|`src/frontend/src/shared/logging.test.ts`|
|t0353_test_f0005|minor|已修|SSE 测试改走 `subscribe_sse()` 订阅队列并正常传入 `admin_password`|`tests/unit/test_t0353_import_binding_sse.py`|

### Round 2 (2026-12-09T06:21:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0353_code_f0005|minor|已修|`chromeImport` 注释改为只描述 token 签发与绑定管理，删除已移除的作业措辞|`src/frontend/src/shared/api/client.ts`|
|t0353_test_f0006|minor|已修|ConfigTab 桩补 `chromeImport.getBinding`，断言 `getBinding("p1")` 验证 profileId 贯通|`ConfigTab.test.tsx`|
|t0353_test_f0007|minor|已修|两个新增用例移入 `ChromeImportDialog` 套件内，继承 `beforeEach`|`ChromeImportDialog.test.tsx`|

### Round 3 (2026-12-09T06:29:00+08:00)

Round 3 零 finding（`review_code.md` 与 `review_test.md` 均 `verdict: PASS`，`reviewed_scope: d5a6aed1c2a766f8`）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：`bash scripts/run_gates.sh` 全绿（`contract` 408 passed / 1 skipped；`unit` 750 passed + 34 subtests；serial 1 passed；`integration` 30 passed；`frontend_test` 110 files / 853 passed；`design:lint` 0 error / 0 warning；`design:check`、`check:api`、`frontend:build`、`verify:dist` 通过）
- 黑盒：见 [`evidence/verification.txt`](evidence/verification.txt)（真实 Chrome 158 profile → Docker 单核 + Chromium 146：新建/重复/冲突/改绑/解绑、Cookie 请求头与 Domain/Path/过期语义、localStorage/IndexedDB/书签/历史/密码、隔离、源零修改、明文扫描均通过）
- review：`full` 级独立双路评审 Round 3 通过（[`review_code.md`](review_code.md) 与 [`review_test.md`](review_test.md) 均 `PASS`，`reviewed_scope: d5a6aed1c2a766f8`，AC 复验 coverage 3/4，AC-0004 为真机证据 trust_prior）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 交付 Chrome 导入命令/来源/解绑 UI、SSE 与契约同步、`/data/imports` 部署卷修复，并以真实 Chrome 158 + Docker 单核栈完成真机端到端验收；遗留只写引用，不复制正文

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
