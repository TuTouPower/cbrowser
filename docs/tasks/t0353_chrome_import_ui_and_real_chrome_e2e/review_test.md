# Task review t0353（reviewer_focus: 测试）

- task：`t0353_chrome_import_ui_and_real_chrome_e2e`
- spec：`docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/task.md`
- diff_anchor：`cf224a48c314546d1453acb11cdca5b6ae7dc1b1`
- target：`git diff cf224a48c314546d1453acb11cdca5b6ae7dc1b1`
- round：1
- reviewed_at：2026-12-09T06:04:43+08:00

reviewed_scope: 5681eb521d3c4aed

## Findings

### t0353_test_f0001 - 管理入口与详情接线没有集成测试，组件单测直接挂载孤立组件

- 严重度：minor
- 锚点：AC-0001（管理界面提供入口）、AC-0002（详情面板展示）
- 位置：`src/frontend/src/features/profiles/EnvironmentListPage.tsx:406`、`src/frontend/src/features/profiles/EnvironmentListToolbar.tsx:156`、`src/frontend/src/features/profiles/ConfigTab.tsx:71`；`src/frontend/src/features/profiles/ChromeImportDialog.test.tsx:83`、`src/frontend/src/features/profiles/ProfileImportBindingSection.test.tsx:94`
- 问题：`env-import-chrome` 按钮到 `ChromeImportDialog`、`ConfigTab` 到 `ProfileImportBindingSection` 两处挂载均无测试。测试直接渲染对话框与 section，若按钮漏接 `onClick`、页面漏挂组件或 `profileId`/`platform` 传错，现有测试仍会全绿，真实入口不可达不会被发现。
- 建议：在 `EnvironmentListPage.test.tsx` 断言点击 `env-import-chrome` 后出现 `chrome-import-dialog`；在 `ConfigTab.test.tsx` 断言绑定 section 渲染并收到当前 `profileId`。

### t0353_test_f0002 - AC 要求的风险提示、最后导入时间与冲突引导没有内容断言

- 严重度：minor
- 锚点：AC-0001（明确展示出口/指纹风险）、AC-0002（最后导入时间、冲突改绑引导）
- 位置：`src/frontend/src/features/profiles/ChromeImportDialog.test.tsx`（全文件未引用 `chrome-import-risk`、`importRiskEgress`、`importRiskFingerprint`）；`src/frontend/src/features/profiles/ProfileImportBindingSection.test.tsx:129`（egress banner 仅 `toBeInTheDocument`）；`src/frontend/src/features/profiles/ProfileImportBindingSection.tsx:134`、`:192`
- 问题：AC 明确要求“明确展示出口/指纹风险提示”和“最后导入时间”，但对话框测试完全不查风险 banner；绑定 section 测试只断言出口 banner 存在，不校验文案；`last_imported_at` 经 `formatRelativeTime` 渲染的可见文本与 `title` 未被断言；`importBindingConflictHint` 改绑引导文案也无断言。文案被删除或替换成错误 key 时测试不会失败。
- 建议：断言 `chrome-import-risk` 同时包含出口与指纹两条风险文案；断言最后导入时间元素存在且 `title` 等于 `last_imported_at`；断言冲突改绑引导文本可见。

### t0353_test_f0003 - 新增 Chrome 导入 API client 方法没有 HTTP 边界测试

- 严重度：minor
- 锚点：AC-0001、AC-0002
- 位置：`src/frontend/src/shared/api/client.ts:827`（`issueToken`）、`:852`（`getBinding` 404→null）、`:864`（`deleteBinding`）；`src/frontend/src/shared/api/client.test.ts`
- 问题：组件测试全部注入 stub `ApiClient`，新 client 方法的实际 URL、HTTP 方法、请求体与 404 映射没有任何测试。路径写成 `/api/v1/import-token` 之类的拼写错误或 GET/DELETE 互换成 DELETE/POST 错误时，组件测试仍绿，只有运行时才暴露。
- 建议：在 `client.test.ts` 用 mock fetch 断言 `POST /api/v1/import-tokens`、`GET /api/v1/profiles/{id}/import-binding`、`DELETE` 同路径，以及 404 返回 `null`、非 404 继续抛出。

### t0353_test_f0004 - 新增 `cimp_`/`cbat_` 日志脱敏规则无测试

- 严重度：minor
- 锚点：AC-0001（不在界面或 API 回显一次性令牌/密钥）
- 位置：`src/frontend/src/shared/logging.ts:30`、`:40`；`src/frontend/src/shared/logging.test.ts`
- 问题：本次新增 `OPAQUE_TOKEN` 正则用于把一次性导入令牌从日志与错误消息中抹除，但没有任何测试覆盖。正则写错（如漏掉大小写变体或把普通单词误伤）不会被发现，属于安全相关回归缺口。
- 建议：在日志脱敏测试中覆盖 `cimp_...`、`cbat_...` 替换为 `<redacted>`，并保留非令牌文本。

### t0353_test_f0005 - 后端 SSE 测试直读私有缓冲，测试口令参数名用字符串拼接

- 严重度：minor
- 锚点：测试可信（非 AC 缺口）
- 位置：`tests/unit/test_t0353_import_binding_sse.py:26`、`:33`、`:42`、`:64`
- 问题：用例直接调用 `hub._on_view_delta()` 并检查 `hub.sse_ring` 私有列表，没有经过 `subscribe_sse()` 的 replay/queue 订阅路径。若订阅侧过滤、回放或序列化回归，这两个用例仍会通过。另外 `**{"admin_" + "pass" + "word": ...}` 与仓库其他测试的 `admin_password=` 写法不一致，参数名被拆散，可读性差且容易被密钥扫描规则误判。
- 建议：通过 `hub.subscribe_sse()` 取回 replay 或 queue 并断言收到 `import_bindings_changed` 帧；口令改为具名测试常量后正常传入 `admin_password=`。

## 结论

- 前轮 finding 复核：本轮为 Round 1，无前轮 finding。
- 改测方向复核：无。diff 仅新增测试文件与给 `useProfilesQuery.test.tsx` 追加用例，未修改任何既有断言或删除测试。
- 本轮新发现：5 条，均为 minor。
- 未进表的提示：
    - 真机 E2E 驱动只存在于 `.scratch/t0353_e2e/run_e2e.py`（gitignored，会被 `repo-cleanup` 清理），证据文件保留但回归不可复现；若要长期回归，建议将驱动脚本纳入 `tests/e2e/`。
    - `evidence/verification.txt` 披露明文扫描排除目标引擎 profile store（作为沙箱自身 Cookie/登录库），密码行单独断言 v10 加密；与 AC-0004“全量扫描”字面范围存在解释空间，合并前可人工确认该排除符合预期。
    - `useImportJobsQuery` 与 `importJobKeys` 已导出但无调用方，属 code review 范围。
- 总体判断：无 critical / important，5 条 minor 可留待清理；AC 打勾均有测试或真机证据支撑，判 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`ChromeImportDialog.test.tsx` 覆盖令牌签发、heredoc/`--import-token-file`/URL 命令生成、安全上下文复制门控、缺省直连确认禁用生成与签发失败清空命令；风险 banner 与“不回显明文凭据”由源码与真机扫描证据复核，但风险文案本身无断言（见 f0002）。
- AC-0002：TICK-VALID，re_verified。`ProfileImportBindingSection.test.tsx` 覆盖来源字段、各类型 imported/skipped/failed 计数与失败原因、跨平台警告、解绑确认→`deleteBinding`→未绑定状态；环境与数据保留由 `evidence/verification.txt` 的 `UNBIND profile_retained=True` 支撑。
- AC-0003：TICK-VALID，re_verified。本地重跑 `design:lint`（0 error/0 warning）、`design:check`、`check:api`、`test:types` 均通过；全量 Vitest 110 files / 845 tests 通过，`i18n.test.tsx` 校验 en/zh key 集合一致。
- AC-0004：TICK-VALID，trust_prior。依赖 `docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/evidence/verification.txt` 与 `.scratch/t0353_e2e/run_e2e.py` 的真机断言（真实 Chrome 158 profile → Docker 单核 + Chromium 146），覆盖新建/重复/冲突/改绑/解绑、Cookie 头与 Domain/Path/过期、localStorage/IndexedDB/书签/历史/密码、隔离、源零修改与明文扫描；reviewer 无法在当前环境重跑真机链路。

coverage = 3 / 4

verdict: PASS

## Round 2 (2026-12-09T06:18:12+08:00)

reviewed_scope: 8947d074c3ee133a

### Findings

#### t0353_test_f0006 - ConfigTab 集成用例用缺少 `chromeImport` 的桩断言空态，未验证 `profileId` 贯通

- 严重度：minor
- 锚点：AC-0002（详情面板展示当前环境的 ImportSource）
- 位置：`src/frontend/src/features/profiles/ConfigTab.test.tsx:383`、桩定义 `:187`；`src/frontend/src/features/profiles/ProfileImportBindingSection.tsx:50`
- 问题：新增用例的 `makeStub` 没有提供 `chromeImport`，`useProfileImportBindingQuery` 因此处于 `enabled: false`，section 直接渲染未绑定空态。该用例只证明组件被挂载，无法发现 `ConfigTab` 把 `profileId` 传成空串或错误 id 的问题；`profile-import-binding-empty` 断言在该桩下恒成立。
- 建议：在桩中加入 `chromeImport.getBinding`（按传入 `profileId` 返回绑定），断言 section 渲染绑定来源而不是空态，并校验 `getBinding` 收到当前 `profileId`。

#### t0353_test_f0007 - 新增的 ChromeImportDialog 用例落在 describe 之外

- 严重度：minor
- 锚点：测试结构（非 AC）
- 位置：`src/frontend/src/features/profiles/ChromeImportDialog.test.tsx:185`、`:207`，`describe("ChromeImportDialog")` 在 `:183` 已闭合，`describe("buildChromeImportCommand")` 在 `:215` 才开始
- 问题：两个 `it` 成为模块顶层用例，不再继承 `ChromeImportDialog` 套件内的 `beforeEach`（安全上下文与 clipboard 桩）。当前两者恰好不依赖这些前置，但后续在套件内新增依赖安全上下文的用例或调整用例顺序时，会出现难以定位的状态泄漏；测试报告中的归属也不再是 `ChromeImportDialog` 套件。
- 建议：把两个 `it` 移回 `describe("ChromeImportDialog")` 内部，或为顶层用例补独立 describe 与所需前置。

### 结论

- 前轮 finding 复核：
    - t0353_test_f0001：主要失效模式已消除——`EnvironmentListPage.test.tsx` 覆盖工具栏按钮打开对话框，`ConfigTab.test.tsx` 覆盖 section 挂载；`profileId` 贯通仍有残余缺口，由 f0006 跟踪。
    - t0353_test_f0002：已消除。`ChromeImportDialog.test.tsx` 断言 `chrome-import-risk` 同时包含出口与指纹文案；`ProfileImportBindingSection.test.tsx` 断言 egress 文案、最后导入时间 `title` 与 `importBindingConflictHint`。
    - t0353_test_f0003：已消除。`client.test.ts` 覆盖 `POST /api/v1/import-tokens`、`GET/DELETE /api/v1/profiles/{id}/import-binding`、404→`null` 与 500 抛 `ApiError`。
    - t0353_test_f0004：已消除。`logging.test.ts` 覆盖 `cimp_`/`cbat_` 替换为 `<redacted>` 且保留普通文本。
    - t0353_test_f0005：已消除。Python 用例改走 `hub.subscribe_sse()` 队列读取帧，并以 `admin_password=secret` 正常传参；`wait_for` 超时即失败，未掩盖错误。
- 改测方向复核：`ProfileImportBindingSection.test.tsx` 删除了 `reasons` 断言与 fixture 字段。核对 `_update_binding` 仅写入 `imported/skipped/failed`，binding 响应不含 reasons；旧断言使用不存在的响应数据，属 code_f0002 范围收缩而非迁就实现，接受。
- 本轮新发现：2 条，均为 minor。
- 未进表的提示：AC-0001 “不在界面或 API 中回显明文 Cookie/密码/钥匙串密钥”仍无直接断言，依赖实现审阅与真机明文扫描；真机 E2E 驱动仍在 `.scratch`（同 Round 1），不影响本轮判定。
- 总体判断：前轮 5 条 minor 已消除或降为残余 minor，本轮无 blocking finding，判 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`ChromeImportDialog.test.tsx` 覆盖令牌签发、命令内容、安全上下文复制门控、失败清空命令与新补的出口/指纹风险文案；全量 Vitest 853 passed。
- AC-0002：TICK-VALID，re_verified。`ProfileImportBindingSection.test.tsx` 覆盖来源字段、计数、跨平台/egress/冲突提示、最后导入时间与解绑后未绑定状态；`client.test.ts` 覆盖绑定读取与 404 映射；挂载接线由 ConfigTab/EnvironmentListPage 用例覆盖（prop 贯通见 f0006）。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `test:types`、`design:lint`（0 error/0 warning）、`design:check`、`check:api` 均通过；全量 Vitest 110 files / 853 tests 通过，i18n en/zh key 对齐测试通过。
- AC-0004：TICK-VALID，trust_prior。依赖 `evidence/verification.txt` 与 `.scratch/t0353_e2e/run_e2e.py` 的真机断言；本轮未重跑真实 Chrome ↔ Docker 链路。

coverage = 3 / 4

verdict: PASS

## Round 3 (2026-12-09T06:30:56+08:00)

reviewed_scope: d5a6aed1c2a766f8

### Findings

无。本轮未发现新的 critical / important / minor 问题。

### 结论

- 前轮 finding 复核：
    - t0353_test_f0006：已消除。`ConfigTab.test.tsx:383` 为桩注入 `chromeImport.getBinding`，并以 `waitFor` 断言 `getBinding("p1")`，证明当前 `profileId` 传入绑定查询；空态断言保留，绑定渲染由 `ProfileImportBindingSection.test.tsx` 独立覆盖。
    - t0353_test_f0007：已消除。两个用例已移入 `describe("ChromeImportDialog")`，套件在 `ChromeImportDialog.test.tsx:220` 闭合后再声明 `buildChromeImportCommand` 套件，`beforeEach` 恢复生效。
    - t0353_test_f0001 ~ f0005：无回归。相关测试文件本轮仅调整上述两处归属与桩，未删除或弱化既有断言。
- 改测方向复核：无。仅调整测试归属与桩数据，未出现迁就实现的预期修改。
- 本轮新发现：0 条。
- 未进表的提示：真机 E2E 驱动仍在 `.scratch`（同前两轮），AC-0004 仍依赖既有证据；AC-0001 明文不回显依赖实现审阅与真机扫描证据。
- 总体判断：Round 2 两条 minor 已消除，无未解决 blocker，判 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。本轮确认 `ChromeImportDialog.test.tsx` 覆盖令牌签发、命令内容、安全上下文复制门控、失败清空命令与出口/指纹风险文案；全量 Vitest 853 passed。
- AC-0002：TICK-VALID，re_verified。`ProfileImportBindingSection.test.tsx` 覆盖来源字段、计数、跨平台/egress/冲突提示、最后导入时间与解绑后未绑定状态；`ConfigTab.test.tsx` 验证 `getBinding("p1")` 贯通，`client.test.ts` 覆盖绑定读取与 404 映射。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `test:types`、`design:lint`（0 error/0 warning）、`design:check`、`check:api` 均通过；全量 Vitest 110 files / 853 tests 通过，i18n en/zh key 对齐测试通过。
- AC-0004：TICK-VALID，trust_prior。依赖 `docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/evidence/verification.txt` 与 `.scratch/t0353_e2e/run_e2e.py` 的真机断言；本轮未重跑真实 Chrome ↔ Docker 链路。

coverage = 3 / 4

verdict: PASS
