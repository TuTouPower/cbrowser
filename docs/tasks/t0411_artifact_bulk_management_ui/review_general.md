# Task review t0411（reviewer_focus: 通用）

- task：`t0411_artifact_bulk_management_ui`
- spec：`docs/tasks/t0411_artifact_bulk_management_ui/task.md`
- diff_anchor：`6ba096f76a5decea4a90c2fa4702222af504af58`
- target：`git diff 6ba096f76a5decea4a90c2fa4702222af504af58`
- round：1
- reviewed_at：2026-12-21T09:30:08+08:00

reviewed_scope: 339f955ac1619093

## Findings

### t0411_gen_f0001 - 全局文件页总数收缩后页码越界显示假空态

- 严重度：minor
- 锚点：行为缺陷；删除或移动末页全部文件后列表显示空态，但仍有文件存在
- 位置：`src/frontend/src/features/artifacts/GlobalFilesPage.tsx:92`、`src/frontend/src/features/artifacts/GlobalFilesPage.tsx:270-281`
- 问题：`page` 仅在筛选或页容量变化时重置，`totalPages` 随 `total` 收缩后未校正。例如 page_size=20、共 45 项，停在第 3 页全选删除 5 项后 total=40、totalPages=2，但查询仍以 page=3 请求，返回空 items 并渲染 `globalFilesEmpty` 空态；分页栏按 `safePage=2` 显示，上一页按钮跳到 1，与真实页状态脱节。现有 `EnvironmentListPage`、`ProxyListPage` 存在同形模式，属既有共性问题。
- 建议：在 `totalPages` 小于当前 `page` 时通过 effect 将 `page` 钳制到 `totalPages`（或查询参数与展示统一取 `Math.min(page, totalPages)`），并补一条末页删除后回到有效页的断言。

### t0411_gen_f0002 - 目标环境列表加载失败被误报为「没有可用的其他环境」

- 严重度：minor
- 锚点：行为缺陷；`profiles.list` 请求失败时复制/移动弹窗展示误导性空态
- 位置：`src/frontend/src/features/artifacts/ArtifactBatchControls.tsx:322-339`
- 问题：`ArtifactTransferDialog` 只区分 `profilesQuery.isLoading` 与其余情况，未读取 `profilesQuery.error`。当环境列表接口失败时 `profiles=[]`、`isLoading=false`，弹窗显示 `artifactTransferNoTargets`（「没有可用的其他环境」），隐藏真实失败原因且无重试入口。
- 建议：优先判断 `profilesQuery.error`，展示可读错误与重试按钮（复用 `Banner` + `retryAction`），仅在成功且选项为空时显示 `artifactTransferNoTargets`。

### t0411_gen_f0003 - 全局列表同名文件的复选框可访问名称重复

- 严重度：minor
- 锚点：可访问性优化；跨环境同名文件行的 checkbox 名称相同
- 位置：`src/frontend/src/features/artifacts/GlobalFilesPage.tsx:235-242`、`src/frontend/src/i18n.tsx:183`（en）/ `src/frontend/src/i18n.tsx:898`（zh）
- 问题：全局行复选框使用 `t("selectFile", { name: item.name })`，仅含文件名。不同环境存在同名文件（如 E2E 中两个 `notes.txt`）时，多个 checkbox 的可访问名称均为「Select notes.txt」，读屏与键盘定位无法区分所属环境。当前名称存在，满足 AC-0005 最低要求，但唯一性不足。
- 建议：全局页改用包含环境编号与名称的标签（如新增 `selectFileInEnvironment` 文案：`Select {name} in #{number} {environment}`），或通过 `aria-describedby` 关联行内环境标识。

### t0411_gen_f0004 - 导航文档仍描述三入口，未同步「文件」入口

- 严重度：minor
- 锚点：文档一致性；新增第四个主导航入口后文档过期
- 位置：`README.md:15`、`README_cn.md:15`、`docs/specs/ui_design_system.md:28`
- 问题：实现已把主导航扩展为「环境管理 / 代理管理 / 文件 / 工作台」四入口（`AppLayout.tsx:163-184`，`router.test.tsx:249-264` 断言 4 项），`docs/blueprint/frontend.md:12` 已更新，但上述三处仍写「环境管理 / 代理管理 / 工作台」三入口。属 spec/README 过时，不计 FAIL。
- 建议：将 `docs/specs/ui_design_system.md:28` 与中英文 README 导航描述同步为四入口并补充 `/files` 说明。

### t0411_gen_f0005 - 中文文件名自动重命名结果未在 E2E 中直接覆盖

- 严重度：minor
- 锚点：测试覆盖可更广；AC-0005「中文文件名在重命名结果中正确显示」仅有间接证据
- 位置：`tests/e2e/test_t0411_artifact_bulk_management_e2e.py:142-159`、`tests/e2e/test_t0411_artifact_bulk_management_e2e.py:196-210`
- 问题：E2E 覆盖了中文文件名进入 ZIP 归档、中文文件移动后目标环境可见，以及 ASCII 文件名（`notes.txt` → `notes_1.txt`、`global-b.txt` → `global-b_1.txt`）的冲突重命名结果展示；未构造中文同名冲突以直接断言中文 `target_name` 的重命名展示。实现侧 `resultStatusLabel`（`ArtifactBatchControls.tsx:125-132`）对任意 Unicode 名称通用，风险低，故仅记 minor。
- 建议：在单环境或全局复制步骤前为目标环境预置同名中文文件，断言结果区出现 `…_1.md` 且列表保留两份中文文件。

## 结论

- 本轮新发现：5 条（均为 minor，无 critical / important）
- 未进表的提示：无。`ProfileFilesTab.tsx`（336 行）、`GlobalFilesPage.tsx`（301 行）、`ArtifactBatchControls.tsx`（358 行）规模适中；jsdom 组件测试与真实 ASGI + Chrome E2E 分工清晰，`.scratch/e2e_t0411/e2e.log` 显示 1 passed，`capture_result.json` 记录真实浏览器版本、中文已选文案与复选框可访问名称，证据可信。
- 总体判断：实现完整覆盖五条 AC，契约/类型复用生成类型且未触碰后端与 OpenAPI，安全面（同源、CSRF、幂等键、React 转义）无缺陷，仅余 5 条非阻断 minor，判 PASS。
- 系统性 follow-up：建议标题「集合分页在总数收缩后自动钳制页码」，slug `collection_page_clamp_after_total_shrink`，阻断性：否（同时覆盖 `EnvironmentListPage`、`ProxyListPage`、`GlobalFilesPage`）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`ProfileFilesTab.tsx:78-85` 负责切换环境清空与刷新剔除，`ProfileFilesTab.batch.test.tsx:129-179` 覆盖列表/卡片勾选、全选/取消全选、视图切换保留、失效剔除与切环境清空，`ProfileFilesTab.test.tsx` 保留上传、下载链接与确认删除断言。
- AC-0002：TICK-VALID，re_verified。`useArtifactBatch.ts:120-199` 实现成功移除、失败保留与错误捕获，`ProfileFilesTab.batch.test.tsx:181-379` 覆盖含数量确认、提交期禁用重复提交、部分失败逐项反馈、单次 ZIP 下载、目标环境排除当前环境与接口失败可读错误。
- AC-0003：TICK-VALID，re_verified。`router.tsx:55-63` 嵌套于 `RequireAuth`，`auth_guard.test.tsx` 新增未登录 `/files` 跳转并带 `next` 断言，`AppLayout.tsx:174-180` 导航与高亮由 `router.test.tsx:207-212` 验证；`GlobalFilesPage.tsx:127-281` 提供元数据、搜索、双筛选、服务端分页及加载/空/错误重试态；`i18n.tsx` 中英成对新增并由 `i18n.test.tsx` 键一致门禁覆盖。
- AC-0004：TICK-VALID，re_verified。`GlobalFilesPage.tsx:94-125` 实现跨页选择、清空与四项批量动作，`GlobalFilesPage.test.tsx:225-383` 验证跨分页/筛选保留选择、copy 跳过 `same_profile` 文案、逐项结果与选择清理，`useProfilesQuery.ts:1150-1152` 在 `artifacts_changed` 时失效 collection 前缀保持全局与单环境同步。
- AC-0005：TICK-VALID，re_verified。`tests/e2e/test_t0411_artifact_bulk_management_e2e.py:110-231` 以真实 ASGI 服务与 Chrome 完成两页批量下载/复制/移动/删除、中文文件名 ZIP 内容校验、重命名展示、两处列表一致与 `pageerror` 断言；`e2e.log` 记录 PASSED，`capture_result.json` 记录 Chrome 159.0.8154.112、中文已选计数与复选框可访问名称及空格切换；中文重命名子场景见 f0005。

coverage = 5 / 5

verdict: PASS
