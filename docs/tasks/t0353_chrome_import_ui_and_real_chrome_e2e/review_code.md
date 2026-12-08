# Task review t0353（reviewer_focus: 代码）

- task：`t0353_chrome_import_ui_and_real_chrome_e2e`
- spec：`docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/task.md`
- diff_anchor：`cf224a48c314546d1453acb11cdca5b6ae7dc1b1`
- target：`git diff cf224a48c314546d1453acb11cdca5b6ae7dc1b1`
- round：1
- reviewed_at：2026-12-09T06:08:20+08:00

reviewed_scope: 5681eb521d3c4aed

## Findings

### t0353_code_f0001 - 「改绑」勾选切回「新建环境」后仍生效，命令携带界面已隐藏的 `--binding-policy rebind`

- 严重度：important
- 锚点：行为缺陷（未显式确认的改绑删除另一环境的来源绑定），同时绕过契约区「冲突改绑引导 / 改绑按契约生效」的显式确认语义
- 位置：`src/frontend/src/features/profiles/ChromeImportDialog.tsx:159-163`（切换目标模式只重置 command/copied，不重置 `rebind`）、`:107`（`rebind` 原样传入命令构造）、`src/frontend/src/features/profiles/chrome_import_command.ts:53`（`if (options.rebind)` 不看 `targetMode`）
- 问题：复现路径：打开导入对话框 → 选「写入已有环境」并勾选「替换已有绑定（rebind）」→ 把「导入目标」切回「新建环境」（勾选框消失，`rebind` 状态仍为 true）→ 生成命令，得到 `--target new` 与 `--binding-policy rebind` 同时存在的命令。后端 `_validate_new_binding` 允许 `new` + `rebind`，作业完成后 `_bind_source`（`src/backend/cbrowser/next_core/chrome_import.py:666-669`）删除同一 Chrome 源在其它环境上的 `ImportSource` 绑定；界面上没有任何改绑提示，用户以为只是新建环境。现有 `ChromeImportDialog.test.tsx` 只覆盖 existing 模式一次性勾选，未覆盖模式切换。
- 建议：切到 `new` 时 `setRebind(false)`，或在构造命令时用 `rebind: targetMode === "existing" && rebind`；补一条「existing 勾选 rebind 后切 new，生成命令不含 `--binding-policy`」测试。

### t0353_code_f0002 - OpenAPI 声明与后端实现不一致（`scope` 幻影字段、绑定 `type_counts.reasons` 永不存在）

- 严重度：minor
- 锚点：契约·类型（公开契约声明了实现不提供/不消费的字段）
- 位置：`schemas/openapi/cbrowser_v1.json:12430`（`ImportTokenCreateRequest.scope`）对 `src/backend/cbrowser/next_core/control_server.py:1138-1167`（只读取 `ttl_seconds`，响应硬编码 `scope: "import"`）；`schemas/openapi/cbrowser_v1.json:12468`（`ImportJobTypeOutcome.reasons` 列为 required）对 `src/backend/cbrowser/next_core/chrome_import.py:670-673`（绑定只写 imported/skipped/failed）与 `src/frontend/src/features/profiles/ProfileImportBindingSection.tsx:295-298`（`reasonSummary` 读 `outcome.reasons`）
- 问题：`ImportTokenCreateRequest` 暴露 `scope` 请求字段，但后端从不消费，任何取值都被静默忽略；`ImportBindingResponse.type_counts` 的值声明为 `ImportJobTypeOutcome`（`reasons` required），实际 `_bind_source` 写入的绑定计数没有 `reasons`，因此 `ProfileImportBindingSection` 的失败原因渲染路径在真实数据上永远不会出现（`?? {}` 兜住了空值，无崩溃），而测试 fixture 自带 `reasons`，掩盖了这一差异。
- 建议：二选一并前后端同时改：绑定持久化 `reasons` 并保持 schema required；或 schema 把 `reasons` 标非必填并删除无效的 `reasonSummary` 展示。`scope` 字段要么删除，要么在后端按值校验/生效。

### t0353_code_f0003 - 未使用的导入作业查询与 API 方法（死代码 / 范围外预留）

- 严重度：minor
- 锚点：死代码（导出无调用方），偏离本 task 的 UI 范围
- 位置：`src/frontend/src/features/profiles/useProfilesQuery.ts:78`（`importJobKeys`）、`:1591`（`useImportJobsQuery`）；`src/frontend/src/shared/api/client.ts:838`（`getJob`）、`:843`（`cancelJob`）、`:849`（`listBindings`）
- 问题：`src/frontend/src` 内除定义处外无任何引用，`listJobs` 也只被未被调用的 `useImportJobsQuery` 使用；作业列表/进度 UI 不在本 task 交付范围，这些接口与查询只增维护面。同时 `import_bindings_changed` 事件不会失效作业缓存，若后续接上作业 UI 会立刻出现状态不同步。
- 建议：删除未使用的查询、key 与 API 方法；若确需作业进度展示，将其纳入同一交付并接上 SSE 失效。

### t0353_code_f0004 - blueprint 的 SSE 事件枚举未登记 `import_bindings_changed`

- 严重度：minor
- 锚点：文档与实现不一致
- 位置：`docs/blueprint/architecture.md:26`、`docs/blueprint/frontend.md:18`
- 问题：本 task 在 `src/frontend/src/shared/api/sse.ts` 与 `control_server._on_view_delta` 新增 `import_bindings_changed` 事件，但两处 blueprint 的事件枚举仍只列 `runtime_state` / `profile_preview` / `groups_changed` / `proxies_changed` / `probe_job_progress` / `artifacts_changed`；`frontend.md` 本次虽在同一文件追加了 t0353 小节，却没有更新该枚举，后续按 blueprint 实现的客户端会漏订阅。
- 建议：两处枚举补入 `import_bindings_changed`。

## 结论

- 前轮 finding 复核：Round 1，无前轮 finding。
- 本轮新发现：4 条（1 important + 3 minor）。
- 未进表的提示：
    - 文件过大（仅提示，按规则不计 finding；生成物排除）：`src/frontend/src/features/profiles/useProfilesQuery.ts` 1635 行（本 task +83）、`src/frontend/src/i18n.tsx` 1550 行（+121）、`src/backend/cbrowser/next_core/control_server.py` 2011 行（+13）、`src/frontend/src/shared/api/client.ts` 875 行（+57）、`src/frontend/src/shared/api/sse.ts` 709 行（+52）；`schemas/openapi/cbrowser_v1.json` 与 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts` 为契约/生成产物，排除。
    - 圈复杂度：新增与改动函数均无 ≥15 的新增分支；`ChromeImportDialogBody` 以并列展示分支为主，未达阈值。
    - `schemas/openapi/cbrowser_v1.json` 对既有 `TransportObservationData` 等段落重排键序，语义未变但产生约 200 行 diff 噪声。
    - 契约区「范围」写「环境详情/列表展示已绑定导入来源」，实现只落在详情页（AC-0002 仅要求详情）与列表工具栏入口，列表行无来源标记；若列表展示是硬需求需另补 AC。
    - 生成命令的 `--import-url` 固定 `http://`；`--tls-dir` 部署下导入监听同为 TLS，命令会连不上。`capabilities.import_port` 未加载时命令省略 `--import-url`，桌面动态端口场景会回落到 CLI 默认 56662。两者均可通过重新生成命令规避，未达 finding 阈值。
- 总体判断：导入主链路、契约同步与设计门禁基本落地，但 f0001 的隐藏改绑是未经显式确认的破坏性操作，修复前本 task 不可信 → FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑 `ChromeImportDialog.test.tsx`（5 cases 全绿）并核对源码：签发 `cimp_` 令牌、引号 heredoc 写 `0600` 令牌文件、`--import-token-file`/`--import-url` 生成、`canWriteClipboard` 非安全上下文隐藏复制按钮但保留命令文本、未确认直连出口时禁止生成；出口/指纹风险 banner 常驻，绑定与作业响应均不含 Cookie/密码/钥匙串明文。
- AC-0002：TICK-VALID，re_verified。重跑 `ProfileImportBindingSection.test.tsx`（4 cases 全绿）：`ConfigTab.tsx:71` 挂载 section，来源字段（浏览器/`profile_identifier`/Chrome 版本/源平台/最后导入时间）与按类型 imported/skipped/failed 计数渲染，跨平台与出口 warning 出现，确认后调用 `DELETE /api/v1/profiles/{id}/import-binding` 并回落到未绑定态；后端 `delete_import_binding` 仅移除绑定记录，`UNBIND profile_retained=True` 佐证环境与数据保留。
- AC-0003：TICK-VALID，re_verified。本地重跑 `design:lint`（0 error/0 warning）、`design:check`、`check:api`、`test:types`、`tsc -b` 全部退出 0；`en`/`zh` 由 `satisfies Record<TranslationKey, string>` 强制键集合一致；`check:api` 逐字节比对生成类型零漂移。
- AC-0004：TICK-VALID，trust_prior。依赖 `docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/evidence/verification.txt` 与 `.scratch/t0353_e2e/run_e2e.py` 的真机断言（真实 Chrome 158.0.8127.108 profile → Docker 单核 + Chromium 146）：新建/写入已有环境、重复导入、`binding_conflict` 拒绝、改绑、解绑、Cookie 请求头与 Domain/Path/过期语义、`localStorage`/`IndexedDB`、书签/历史/密码（v10 加密）、另一环境不可见、源 Chrome 零修改、状态库/日志/临时目录/Artifact/宿主机明文扫描为零；reviewer 无法在当前环境重跑真实 Chrome 链路，且该证据驱动的是 API/CLI 链路，未覆盖 Web 界面生成的命令。

coverage = 3 / 4

verdict: FAIL

## Round 2 (2026-12-09T06:20:18+08:00)

reviewed_scope: a421123a594d7173

### Findings（本轮）

#### t0353_code_f0005 - `chromeImport` 客户端注释仍声称包含 jobs，与已删除的作业方法不符

- 严重度：minor
- 锚点：文档与实现不一致（diff 相关 JSDoc 过期）
- 位置：`src/frontend/src/shared/api/client.ts:821`
- 问题：注释 `/** t0353: Chrome data import orchestration (tokens, jobs, source bindings). */` 仍把 jobs 列为该对象职责，但本轮已按 f0003 删除 `listJobs`/`getJob`/`cancelJob`，前端不再消费任何导入作业接口；按注释查找 jobs 方法会落空。
- 建议：把注释改为 `(tokens, source bindings)`，或恢复作业方法时再同步。

### 结论

- 前轮 finding 复核：
    - t0353_code_f0001：已消除。`ChromeImportDialog.tsx:159-164` 切回 new 时 `setRebind(false)`，`chrome_import_command.ts:53` 只在 `targetMode === "existing"` 时输出 `--binding-policy rebind`；新增用例「drops the rebind flag when switching back to a new environment」先勾选再切回 new，断言 `--target new` 且不含 `--binding-policy`，独立重跑通过。双层防护，隐藏改绑路径不再可达。
    - t0353_code_f0002：已消除。`ImportTokenCreateRequest` 已删除 `scope`（仅 `ttl_seconds`，`required: []`）；`ImportJobTypeOutcome.reasons` 改为可选；`ProfileImportBindingSection` 删除 `reasonSummary` 与相关 import，测试 fixture 同步去掉 `reasons`；重跑 `check:api` 零漂移。
    - t0353_code_f0003：已消除。`useImportJobsQuery`/`importJobKeys`、`listJobs`/`getJob`/`cancelJob`/`listBindings` 与 `ImportJob*` 类型导出一并删除，全仓 `grep` 无业务引用；`tsc -b`（`noUnusedLocals`）通过。
    - t0353_code_f0004：已消除。`docs/blueprint/architecture.md:26` 与 `docs/blueprint/frontend.md:18` 的事件枚举均补入 `import_bindings_changed`。
- 本轮新发现：1 条（minor）。
- 未进表的提示：
    - 文件过大（仅提示）：`src/frontend/src/features/profiles/useProfilesQuery.ts` 1610 行、`src/frontend/src/i18n.tsx` 1550 行、`src/backend/cbrowser/next_core/control_server.py` 2011 行、`src/frontend/src/shared/api/client.ts` 854 行、`src/frontend/src/shared/api/sse.ts` 709 行；契约/生成产物不计。本轮删除死代码后 `useProfilesQuery.ts`/`client.ts` 净增明显回落。
    - 圈复杂度：无新增 ≥15 分支函数；`ChromeImportDialogBody` 仅增加一个模式切换重置分支。
    - 指纹说明：派审 prompt 的 `8947d074c3ee133a` 生成于 06:15:04；06:19:40 实施方为 test reviewer 的 f0006/f0007 仅改了 `src/frontend/src/features/profiles/ChromeImportDialog.test.tsx` 与 `ConfigTab.test.tsx`（两个新用例移回 describe、ConfigTab 桩补 `chromeImport.getBinding` 并断言 `profileId`）。本轮以当前 worktree 复算指纹 `a421123a594d7173` 并重跑相关与全量用例后绑定，交付实现代码自 06:10 起未再变动。
    - 生成命令 URL 固定 `http://`、`capabilities.import_port` 未加载时省略 `--import-url` 的边界（Round 1 提示）未变化，不影响本轮判定。
- 总体判断：4 条前轮 finding 均按 diff 消除，未发现修复引入的 blocking 问题；仅余 1 条注释性 minor → PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑 `ChromeImportDialog.test.tsx`（7 cases）与全量 Vitest（110 files / 853 passed）：令牌签发、heredoc/令牌文件、安全上下文复制门控、出口/指纹风险文案、直连确认门控均通过；f0001 修复后 existing→new 切换不再输出隐藏改绑参数。
- AC-0002：TICK-VALID，re_verified。`ConfigTab.tsx:71` 挂载 section；重跑 `ProfileImportBindingSection.test.tsx`（4 cases）覆盖来源字段、计数、跨平台/出口/冲突提示、最后导入时间与解绑→未绑定；`chrome_import.py:670-673` 只写 imported/skipped/failed，与收缩后的 schema/UI 一致；`delete_import_binding` 仅删绑定，证据 `UNBIND profile_retained=True`。
- AC-0003：TICK-VALID，re_verified。重跑 `design:lint`（0 error/0 warning）、`design:check`、`check:api`、`test:types`、`tsc -b` 全部退出 0；`en`/`zh` 键集合由 `satisfies Record<TranslationKey, string>` 保证。
- AC-0004：TICK-VALID，trust_prior。依赖 `docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/evidence/verification.txt` 与 `.scratch/t0353_e2e/run_e2e.py` 的真机断言；本轮修复只触及前端与契约，未改导入执行链，reviewer 未能本地重跑真实 Chrome ↔ Docker 链路。

coverage = 3 / 4

verdict: PASS

## Round 3 (2026-12-09T06:30:55+08:00)

reviewed_scope: d5a6aed1c2a766f8

### Findings（本轮）

无。Round 2 的 f0005 已修，本轮未发现新增问题。

### 结论

- 前轮 finding 复核：
    - t0353_code_f0005：已消除。`src/frontend/src/shared/api/client.ts:821` 注释改为 `t0353: Chrome data import token issuance and source-binding management.`，不再声称 jobs；`chromeImport` 实际只含 `issueToken`/`getBinding`/`deleteBinding`，与注释一致。
    - t0353_code_f0001 ~ f0004（Round 1）：均保持已修。复核 `ChromeImportDialog.tsx:162`（切回 new 时 `setRebind(false)`）、`chrome_import_command.ts:53`（仅 `targetMode === "existing" && options.rebind` 才输出 `--binding-policy rebind`）；`schemas/openapi/cbrowser_v1.json` 的 `ImportTokenCreateRequest` 无 `scope`、`ImportJobTypeOutcome.reasons` 非必填；全仓已无 `useImportJobsQuery`/`importJobKeys`/`listJobs`/`getJob`/`cancelJob`/`listBindings` 引用；`docs/blueprint/architecture.md:26` 与 `docs/blueprint/frontend.md:18` 均含 `import_bindings_changed`。
- 本轮新发现：0 条。
- 未进表的提示：
    - 相对 Round 2 绑定内容，交付侧只剩 `src/frontend/src/shared/api/client.ts` 一处注释变更（按 mtime 全量核验，实现逻辑未动），并已重跑全套门禁。
    - 文件过大（仅提示）：`src/frontend/src/features/profiles/useProfilesQuery.ts` 1610 行、`src/frontend/src/i18n.tsx` 1550 行、`src/backend/cbrowser/next_core/control_server.py` 2011 行、`src/frontend/src/shared/api/client.ts` 854 行、`src/frontend/src/shared/api/sse.ts` 709 行；契约/生成产物不计。
    - 圈复杂度：本轮无业务逻辑变动；此前新增分支均 \<15，未达阈值。
    - Round 1 提示的 `--import-url` 固定 `http://`、`capabilities.import_port` 未加载时回落到 CLI 默认端口的边界仍在，可由重新生成命令规避，未达 finding 阈值。
- 总体判断：全部前轮 finding 已消除，无未解决 critical/important，AC 打勾均有实现与复验支撑 → PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。实现与 Round 2 一致并复核：`ChromeImportDialog.tsx` 签发一次性令牌并生成 heredoc 令牌文件命令、`canWriteClipboard` 安全上下文门控复制、出口/指纹风险 banner 常驻、existing→new 不再输出隐藏改绑参数；重跑全量 Vitest 110 files / 853 passed。
- AC-0002：TICK-VALID，re_verified。`ConfigTab.tsx:71` 挂载 section；`ProfileImportBindingSection` 展示来源/各类型计数/风险提示并提供解绑；`client.test.ts` 覆盖绑定 GET 404→null 与 DELETE；后端 `delete_import_binding` 仅删绑定，证据 `UNBIND profile_retained=True`。
- AC-0003：TICK-VALID，re_verified。本轮重跑 `design:lint`（0 error/0 warning）、`design:check`、`check:api`、`test:types`、`tsc -b` 全部退出 0；`en`/`zh` 键集合由 `satisfies Record<TranslationKey, string>` 保证。
- AC-0004：TICK-VALID，trust_prior。依赖 `docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/evidence/verification.txt` 与 `.scratch/t0353_e2e/run_e2e.py` 的真机断言；本轮无实现变更，reviewer 未能本地重跑真实 Chrome ↔ Docker 链路。

coverage = 3 / 4

verdict: PASS
