# Task spec

## 背景

会话页（工作台）由顶部面板按钮展开的详情侧边栏目前只展示环境、网络、指纹与运行时的只读信息，没有文件管理入口。环境管理页的 Profile 详情已通过 `ProfileFilesTab` 提供同一套文件交互（列表/卡片切换、上传、下载、删除、空态与错误提示）。用户要求侧边栏也提供文件管理，并与环境管理中的文件交互保持一致 —— 同一套逻辑，只是多一个展示位置。

## 契约区

### 范围

- 在 `SessionDetailsPanel` 展开态新增「文件管理」区块，直接复用 `ProfileFilesTab`，以当前会话 `profile.id` 为参数。
- 补齐该区块所需的中英文案（优先复用既有 `profileFiles` 等 i18n key）。
- 新增组件测试：断言侧边栏展开时渲染文件管理区块且绑定当前会话 Profile；收起时不渲染；既有 `ProfileFilesTab` 测试保持通过。

### 非范围

- 不改 Artifact API、上传/下载/删除语义、配额、存储布局与文件交换契约。
- 不改环境管理 `ProfileDetailPage` 的文件标签行为。
- 不新增依赖，不改 `DESIGN.md` 与设计 token。
- 不做真实 Docker/Chrome 黑盒：本任务只新增组件展示位置，不触及文件交换链路。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：会话页详情侧边栏展开后，侧边栏中出现文件管理区块；该区块与环境管理 Profile 详情「文件」标签使用同一文件管理组件，具备相同的列表/卡片布局切换、上传、下载、删除以及空态、错误与成功提示呈现。
- [x] AC-0002：侧边栏文件管理作用于当前会话所属 Profile：上传的文件进入该 Profile 的 Artifact 列表，下载链接指向该 Profile 的 Artifact，删除只移除该 Profile 的文件；切换到另一个 Profile 的会话后，侧边栏文件列表随之改变，不串用上一个 Profile 的数据。
- [x] AC-0003：详情侧边栏收起时不渲染文件管理区块；再次展开后区块重新出现，并呈现当前 Profile 的最新文件列表。
- [x] AC-0004：中英文界面下侧边栏文件管理的区块标题与交互文案均取自既有 i18n 文案，界面无硬编码中文或英文残留；前端组件测试断言侧边栏渲染文件管理且传入当前会话的 profileId。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001：全部可自动测试（Vitest 渲染 `SessionDetailsPanel`，断言文件管理区块及其布局/上传/下载/删除控件存在）。
- AC-0002：全部可自动测试（断言文件管理以当前 `profile.id` 调用 artifact 查询与上传/删除；`ProfileFilesTab` 既有 actionkeys 测试覆盖参数绑定）。
- AC-0003：全部可自动测试（切换 `open` 属性断言区块存在与否）。
- AC-0004：全部可自动测试（i18n key 在中英文词典存在，渲染断言无硬编码文案）。

## 上下文区

- 关联 spec：docs/specs/storage_and_artifacts.md
- 来源：用户直接需求（2026-11-30）：在工作台侧边栏展开的详情侧边栏新增「文件管理」，与环境管理里的文件交互一致，仅展示位置不同。

### 有意不测

- 真实 Docker/Chrome 端到端上传下载：本任务只改变组件展示位置，不触及文件交换链路；由 t008、t021、t093 与全量门禁覆盖。
- 多 Profile 会话同时打开时文件区块并发刷新：文件管理组件无跨会话共享状态，不在本任务范围。

### 测试策略

- Vitest 组件测试覆盖 `SessionDetailsPanel` 展开/收起与文件管理渲染、profileId 传递；复用 `ProfileFilesTab.test.tsx` 与 `useArtifacts.actionkeys.test.tsx` 的既有断言。
- 前端门禁：`npm test --prefix src/frontend`（含 `test:types`）、`npm run build --prefix src/frontend`；设计门禁 `design:lint` / `design:check` 与全量门禁 `scripts/run_gates.sh` 由 `testing.md` 的 `test_cmd` 覆盖。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无

### 风险与回退

- 风险：`ProfileFilesTab` 在窄详情侧边栏中的卡片/列表控件排版或溢出异常，属样式风险。
- 回退：撤销 `SessionDetailsPanel` 与对应测试改动，i18n 文案不变。

### 依赖与约束

- 无前置依赖；复用现有 `ProfileFilesTab`、`useArtifacts` 与 i18n 文案；遵守 `DESIGN.md` 设计 token，不写死颜色与尺寸。

### Finalization 时更新的 blueprint

- 无（不改变长期架构或接口契约，仅新增前端展示位置）
