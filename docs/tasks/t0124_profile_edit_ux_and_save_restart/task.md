# Task spec

## 背景

新建与编辑浏览器环境（`ProfileForm.tsx` / `ProfileEditDialog.tsx` / `ProfileExtensionsSelector.tsx`）在近期功能演进后暴露出四类影响高频操作效率与一致性的交互与视觉问题（见 `p197` 与 `p199`）：

1. **中文字体与界面语言割裂（`p197`）**：用户已将环境语言设为简体中文（`zh-CN`），却仍需理解并关注独立的「包含中文字体（`include_cjk_fonts`）」复选框，且编辑模式下切换语言不会自动对齐 `include_cjk_fonts`，徒增认知负担。
2. **无效 `geoip` 开关与时区自动/手动交互含糊（`p197`）**：表单在「代理」与「时区」之间裸露了 `BoolRow(formGeoip)`，但后端 `linux_sandbox_driver.py` 实际从未读取 `prof.geoip`，真正决定时区的是 `prof.timezone`（非空 IANA 时区优先，为空时按所选代理出口国家代码自动推导，无代理时回退 `UTC`）；用户把「根据代理自动设置时区」误判为真实运行时开关或不知何时需要手填时区。
3. **表单间距拥挤与扩展提示横幅过重（`p197`）**：各区块标题、双列字段、对齐提示条与复选框行间距不统一；勾选「允许安装扩展」后弹出的整块黄色 `Banner(tone="warning")` 篇幅冗长，挤压了实际扩展选择器空间。
4. **运行中环境修改配置后缺少一步式「保存并重启」（`p199`）**：当前修改运行中环境的代理、指纹、时区、语言、扩展等需重启生效的字段后，点击保存仅落盘并标记 `config_pending`，用户还需关闭弹窗再回到列表或工作台二次点击「重启以应用新配置」。

## 契约区

### 范围

- **语言与中文字体自动联动（消除手动开关）**：
    - 移除 `ProfileForm` 中独立的「包含中文字体（`profile-form-include-cjk`）」复选框；
    - 在新建与编辑模式下，统一将 `include_cjk_fonts` 与有效 `locale` 自动绑定（`locale === "zh-CN"` 时 `include_cjk_fonts = true`，`locale === "en-US"` 时 `include_cjk_fonts = false`），包括手动切换语言、选择代理自动对齐以及点击「恢复跟随代理」时均保持一致；后端 API 字段契约保持不变以保证完全兼容。
- **清理无效 `geoip` 控件并重构「跟随代理自动设置时区」交互**：
    - 移除前端表单中无实际运行时作用的 `formGeoip` 复选框（后端 OpenAPI 模型保留可选 `geoip` 默认值以维持向后兼容，不在前端暴露误导控件）；
    - 在「网络」区块提供语义清晰的双态时区交互：当环境选择了代理时，提供「跟随代理自动设置时区」（`profile-form-timezone-follow-proxy`）开关或直观联动控制——开启跟随（或选择新代理默认跟随且自动填入代理推导时区 / 清空为自动推导）时清晰展示将跟随代理推导的时区，关闭跟随或未配置代理时允许通过 `TimezoneCombobox` 自由搜索指定任意 IANA 时区（清空时区仍代表后端按代理/UTC 自动推导）。注意与代理国家代码推导时区（`expectedAlignment`）无缝协同，杜绝前后端语义脱节。
- **扩展风险提示轻量化与表单视觉排版升级（遵循 `DESIGN.md`）**：
    - 移除 `ProfileExtensionsSelector` 展开时大面积占位的黄色 `Banner`（`profile-form-extensions-warning`），将隐私与隔离缓存说明整合进「允许安装扩展」字段旁的 `FieldHelp` 悬浮提示（Tooltip）及扩展选择器顶部的紧凑单行次级说明文字中；
    - 统一优化 `ProfileForm` 四大区块（基础、网络、浏览器指纹、高级）的区块标题层级、分隔间距、双列网格对齐与复选框行距，严格使用 `DESIGN.md` 语义 token，通过 `npm run design:lint` 与 `npm run design:check`。
- **编辑弹窗「保存修改」+「保存并重启」双动作闭环（`p199`）**：
    - 在 `ProfileEditDialog`（及配套 `ProfileForm` 提交栏扩展能力）中识别目标环境运行态与运行时配置变更：当目标环境当前处于运行态（`observed_state === "running"` 或 `"starting"`）且本次编辑包含需重启生效的字段（`hasRuntimeConfigChange(values, baseline)` 为真，或环境本身已处于 `config_pending === true`）时，弹窗底部右侧并排展示两个按钮：左侧次按钮 `variant="secondary"`「保存修改」（`Save` / `data-testid="profile-form-submit"`）与右侧主按钮 `variant="primary"`「保存并重启」（`Save & Restart` / `data-testid="profile-form-submit-restart"`），严格遵守 `DESIGN.md` 单视图最多一个 `button-primary` 约束；
    - 当环境未运行（如 `stopped` / `failed`）或本次仅修改热更新元数据（`name`、`group_id`、`notes`、`capture_preview`、`disable_idle_sleep`）且无既有 `config_pending` 时，仅渲染单个主按钮「保存」（`data-testid="profile-form-submit"`）；
    - 点击「保存并重启」时：若存在表单字段变更则先调用 `PATCH /api/v1/profiles/{id}` 保存，**仅当保存成功**（或无新增 diff 但已有 `config_pending`）后立即调用 `applyConfigRestart(id)` 触发重启并关闭弹窗（附带清晰反馈）；若保存请求失败，保持弹窗打开并展示 `env-edit-error`，严禁触发重启；提交/重启进行中两个按钮同时禁用并防止重复点击。

### 非范围

- 不修改后端 `linux_sandbox_driver.py` 的字体挂载或时区注入底层机制。
- 不删除后端 OpenAPI Schema 中的可选 `geoip` / `include_cjk_fonts` 字段（保持 REST 契约对既有自动化脚本兼容）。
- 不把新建环境弹窗（`ProfileCreateDialog`）或详情页静态 `ConfigTab` 强行改为双按钮（新建环境尚无运行实例；重点聚焦 `ProfileEditDialog`，同时保持 `ProfileForm` 接口干净可扩展）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`ProfileForm` 不再渲染独立的「包含中文字体」复选框；无论在新建还是编辑模式下，语言选择 `zh-CN`（或选择中文区代理自动对齐为 `zh-CN`）时提交载荷自动携带 `include_cjk_fonts: true`，切换为 `en-US`（或恢复跟随非中文区代理）时自动同步为 `include_cjk_fonts: false`。
- [x] AC-0002：`ProfileForm` 不再渲染无效的 `geoip` 复选框；网络区块提供清晰的代理时区跟随与手动 IANA 时区覆写交互（支持中英双语文案、代理切换自动对齐、手动覆写偏离提示与一键恢复跟随代理），提交的 `timezone` 字段与后端时区决策逻辑完全一致。
- [x] AC-0003：勾选「允许安装扩展」展开扩展选择器时不再渲染整块黄色警告 `Banner`；扩展隐私与缓存提示可通过「允许安装扩展」旁的帮助图标 Tooltip 查看，选择器保留简洁的自由安装提示与有序多选/上传能力；全表单样式通过 `npm run design:lint` 与 `npm run design:check`（零违规）。
- [x] AC-0004：`ProfileEditDialog` 在目标环境未运行或仅修改非重启字段（如 `name`、`group_id`、`notes`、`disable_idle_sleep` 且 `config_pending` 为假）时仅渲染单个主按钮「保存 / Save」；当目标环境处于运行中且修改了需重启生效字段（如 `proxy_id`、`timezone`、`locale`、`fingerprint_seed`、`fingerprint_platform`、`color_scheme`、`allow_extensions`、`extension_ids`、`mute_audio`、`clipboard_sync`、`restore_session`、`set_google_default`）或已处于 `config_pending` 时，底部右侧渲染次按钮「保存修改 / Save」与唯一主按钮「保存并重启 / Save & Restart」。
- [x] AC-0005：在 `ProfileEditDialog` 点击「保存修改」仅保存配置（不触发重启）；点击「保存并重启」严格按「先 `PATCH` 保存配置 -> 成功后调用 `applyConfigRestart` 重启」顺序执行，请求期间双按钮禁用防连点；若保存失败则保留弹窗并显示错误横幅，绝不触发重启。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/profile_management.md
- 来源：`p197`、`p199`（2026-12-04 核实：`ProfileForm.tsx` 存在未消费的 `formGeoip` 开关、冗余的手动 `include_cjk_fonts` 开关与冗长扩展警告横幅；`ProfileEditDialog.tsx` 仅支持单一保存动作，已具备 `hasRuntimeConfigChange` 与 `useApplyConfigRestart` 可直接组合复用）

### 有意不测

- 真实 Linux 容器重启后的浏览器进程 PID 变化：由后端既有生命周期单测/集成测试覆盖，本任务聚焦前端差分保存与 `applyConfigRestart` 调用时序及 UI 状态。

### 测试策略

- 在 `ProfileForm.test.tsx`、`ProfileForm.t058.test.tsx` 与 `ProfileEditDialog.test.tsx` 采用 TDD 先红后绿更新与新增测试：
    - 对因产品契约变更而淘汰旧控件断言（原手动 `profile-form-include-cjk` 独立勾选与 `profile-form-extensions-warning` 黄色横幅断言）的旧用例，严格按 `AGENTS.md` 在测试注释中写明契约替代依据并替换为新契约强断言；
    - 新增 `ProfileEditDialog` 运行态 vs 停止态、热更新字段 vs 重启字段、已有 `config_pending` 态、「保存修改」vs「保存并重启」成功链路、保存失败阻断重启、重启失败错误提示及双语标签测试；
    - 执行 `npm run design:lint`、`npm run design:check`、`npm test` 与 `npm run build`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：旧版编辑态存量环境可能存在 `locale === "zh-CN"` 但历史 `include_cjk_fonts === false` 的不一致记录；若打开编辑弹窗未修改任何字段直接保存，需注意 diff 计算行为。
- 回退：`toFormValues` 对初始值按保存值还原 `baselineRef`，当用户主动设置或切换为 `zh-CN` 时自动同步 `include_cjk_fonts: true`（新建模式初始化即按 `locale === "zh-CN"` 对齐），保证未改动其他字段的静默打开行为可预测且切换语言必同步。

### 依赖与约束

- 严格遵守 `DESIGN.md`（禁止硬编码颜色/像素尺寸，每视图最多一个 `button-primary`，中文模式不泄露英文枚举值）。

### Finalization 时更新的 blueprint

- `docs/specs/profile_management.md`：更新环境表单中文字体随 `zh-CN` 自动启用、代理时区跟随交互与运行中「保存修改 / 保存并重启」双动作规范（并在 frontmatter `tasks` 登记 `t124`）。
- `docs/specs/fingerprint_platform.md`：同步说明前端环境表单按语言自动联动 `include_cjk_fonts` 且移除无效 `geoip` 开关（并在 frontmatter `tasks` 登记 `t124`）。
