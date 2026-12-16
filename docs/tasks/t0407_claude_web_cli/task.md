# Task spec

## 背景

- 来源：用户提出（对齐 `t0402` `gemini` 站点适配器的能力与 CLI 体验）
- 内容：新增面向 Claude 网页（`https://claude.ai/`）的内置站点适配器（`claude`，别名 `claude_ai` / `anthropic_claude`，`network_policy="overseas_proxy"`），将 Claude 网页常用操作沉淀为 `cbrowser-agent site claude` 结构化子命令与站点使用手册，与 `gemini` 适配器基本对齐。
    - **对齐与范围**：
        - **状态与模型/思考强度**：`status`（登录态、套餐级别、当前模型、思考强度 Effort、活跃对话 URL/`chat_id` 与状态）、`models`（枚举全部模型及可用/锁定状态，以及 `Effort` 思考强度档位 `Low`/`Medium`/`High`/`Extra`/`Max`）。对 Free 等套餐下需升级解锁的付费模型（如 `Opus` / `Fable`），识别锁定状态并返回可诊断错误（如 `mode_locked`）即可。
        - **会话管理与多标签并发**：支持 `concurrent_sessions` 多标签并发控制（`tabs`、`close-tab`、`--target`、`--new-tab`）；`new-chat`（支持切换 `--model` / `--effort` 或兼容 `--mode`，并支持 `--incognito` 无痕对话对应 Gemini `--temp`）、`chats`（枚举历史/置顶会话，支持 `--query` / `--limit`）、`select-chat`（按 `chat_id`、URL 或唯一标题定位聚焦并复用已开标签，未命中报 `target_not_found`、重名报 `ambiguous_chat`）、`rename-chat`（重命名会话，需 `--confirm`）、`pin-chat`（置顶/取消置顶会话，需 `--confirm`）、`delete-chat`（删除会话并核验移除，需 `--confirm`）。
        - **消息发送、停止与读取**：`chat-status`（四态诊断 `idle` / `generating` / `completed` / `error`）、`send`（支持纯文本或附带文件/图片、切换模型与 Effort、`--no-wait` 非阻塞提交及超时报 `submitted_outcome_unknown` 不重试，需 `--confirm`）、`stop`（停止正在生成的回复，需 `--confirm`）、`reply`（获取最新或指定轮次 / 全轮次对话回复、附件摘要与思考过程内容，返回结构按最佳实践自定）。
        - **发图片与传文件**：对齐 Gemini 的 `send-image` 并补齐通用文件上传 `send-file`（支持图片及文档、代码、压缩包等任意文件），均经 `cbrowser-agent` 现有 `/exchange` 文件桥（`artifacts push` → 容器内 `/exchange/uploads/...` → `set_input_files`）注入页面统一文件输入控件 `input[data-testid="file-upload"]`，确认附件上传/预览就绪后再发送，具体 CLI 参数形态在立项设计时统一梳理。
        - **会话 `Files`（生成文件 / Artifacts）查看与下载**：支持 `Files` 面板与 `Your artifacts` 能力——列出当前/指定会话中的关联与生成文件/Artifacts（如 `files` / `artifacts`），并支持将产出文件或 Artifact 拉取保存至宿主机本地（经 `/exchange/downloads` 取回，参数设计与错误校验参考 `t0402`）。
    - **明确不做（非范围）**：
        - 不实现 AI 生图能力（Claude 网页无文生图工具）。
        - 不实现 `Project` 管理或会话绑定项目功能。
        - 不修改或暴露 `Web search` / `Memory` 开关参数（维持网站默认配置即可）。
    - **实测环境与 `US-zkc` 只读初探基线（2026-12-17）**：
        - 后续进入立项实施阶段时，使用指定测试环境 `US-zkc`（`#84`，Free 套餐，已登录 `claude.ai`）完成端到端写操作实测（允许用无痕或新建测试会话执行发消息/传图传文件/停止/重命名/置顶/文件下载/删会话，测完清理测试会话，不改动既有历史对话）；付费模型仅验证锁定报错诊断。
        - 只读初探已核实的页面结构（供立项前 spike 进一步补全发送/上传/停止/下载细节）：
            - 路由：`/new`、`/new?incognito=true`、`/chat/<uuid>`、`/chats`。
            - 关键选择器：`[data-testid="model-selector-dropdown"]`（可用模型为 `role="menuitemradio"`，锁定模型为带 `Upgrade` 文案的 `role="menuitem"`；`Effort` 为其子菜单，含 `Low`/`Medium`/`High`/`Extra`/`Max`）、`input[data-testid="file-upload"]`（`multiple=true` 统一接收图片与文件）、`[data-testid="chat-input"]`、`[data-testid="chat-input-send"]`、`[data-testid="chat-title-menu"]`（含 `pin-session-trigger` / `rename-session-trigger` / `delete-session-trigger`）、`[data-testid="wiggle-controls-actions-toggle"]`（`Files` 面板开关）、`[data-testid="transcript-row"]` / `[data-testid="user-message"]` / `[data-testid="assistant-message"]`（含 `data-is-streaming` 属性）/ `[data-testid="TurnStatus"]` / `[data-testid="message-actions"]` / `[data-testid="failed-send-status-region"]`。
            - 同源只读辅助接口：`/api/organizations`、`/api/organizations/{org_id}/chat_conversations`、`/api/organizations/{org_id}/chat_conversations/{chat_id}?tree=True&rendering_mode=messages`、`/api/organizations/{org_id}/usage`、`/api/account`。
        - 文档与代码约束：生产源码、单元测试与 Skill 文档内严禁硬编码测试环境名称、个人账号或个人对话标题。

## 契约区

### 范围

- 新增内置 Claude 网页站点适配器 `src/backend/cbrowser/agent_executor/sites/claude.py`（及拆分的 DOM/探针/下载子模块，`name="claude"`，别名 `"claude_ai"`、`"anthropic_claude"`，`network_policy="overseas_proxy"`，`extra={"concurrent_sessions": True}`），并在 `src/backend/cbrowser/agent_executor/sites/builtins.py` 注册。
- 提供结构化子命令与参数契约（统一走 `cbrowser-agent site claude <action> --profile <selector>`，标准 JSON 信封输出，保持 `C901 <= 10` 复杂度预算）：
    - `status`（`read`）：检查登录态、账号套餐等级、当前模型（`active_model`）、当前思考强度（`active_effort`）、活跃对话 URL / `chat_id`、输入框就绪态与运行状态。
    - `models`（`read`）：枚举模型选择器及「More models」子菜单中的全部模型（`name`、`description`、`selected`、`available`、`locked`、`tier_hint`）以及 `Effort` 子菜单全部思考强度档位（`Low` / `Medium` / `High` / `Extra` / `Max`）与当前激活档位。
    - `tabs`（`read`）与 `close-tab`（`read`）：支持多标签并发会话观测（`is_claude`、`chat_id`、`state`、`active_model`、`active_effort`）及安全关闭 agent 新建标签页（保护用户原有标签与最后一个剩余标签）。
    - `new-chat`（`read`）：打开干净新对话（`/new`）或无痕对话（`--incognito` / `--temp` 对应 `/new?incognito=true`），支持 `--model` / `--effort` / `--mode` 与 `--new-tab`，等待编辑器就绪。
    - `chats`（`read`）：列出历史与置顶对话（`chat_id`、`title`、`url`、`pinned`、`active`、`model`、`updated_at`），支持 `--query`、`--limit` 与 `--include-all`。
    - `select-chat`（`read`）：按 `chat_id`、`/chat/<uuid>` URL 或唯一标题打开/聚焦目标对话（优先复用已开标签且不中断正在生成的标签），未命中报 `target_not_found`，标题多命中报 `ambiguous_chat`。
    - `rename-chat`（`write`，需 `--confirm`）：将当前或 `--chat` 指定对话重命名为 `--title` 并核验生效。
    - `pin-chat`（`write`，需 `--confirm`）：置顶或取消置顶（`--unpin`）当前或 `--chat` 指定对话并核验状态变更。
    - `delete-chat`（`write`，需 `--confirm`）：删除当前或 `--chat` 指定对话并核验下线移除。
    - `chat-status`（`read`）：准确判定对话四态 `idle` / `generating` / `completed` / `error` 并输出诊断信号（`has_stop_button`、`is_streaming`、`has_turn_status`、`has_message_actions`、`error_code`、`error_message`、`user_turns`、`assistant_turns`）。
    - `send`（`write`，需 `--confirm`）：原样透传 `--prompt`（可选附带 `--image`/`--images`、`--file`/`--files`），支持 `--chat`、`--model`、`--effort`、`--mode`、`--new-chat`、`--incognito`/`--temp`、`--new-tab`、`--target`、`--no-wait` 与 `--wait-timeout`；非阻塞模式确认已提交后即刻返回 `generating`，等待超时报 `submitted_outcome_unknown` 且绝不自动重试。
    - `stop`（`write`，需 `--confirm`）：触发当前或指定会话的停止生成按钮，等待流收敛并返回停止后状态。
    - `reply`（`read`）：读取当前或 `--chat` 指定对话的回复（支持 `--turn`/`--turn-index`、`--all`/`--all-turns` 与 `--wait`），清晰分离用户原文（`user_prompt`）、最终答复正文（`reply`）、思考过程/工具进度摘要（`thinking` / `turn_statuses`）、附件与产出文件元数据及错误详情。
    - `send-image`（`write`，需 `--confirm`）与 `send-file`（`write`，需 `--confirm`）：经 `/exchange`（`artifacts push` → `/exchange/uploads/...` → `set_input_files`）向 `input[data-testid="file-upload"]` 注入 1 张或多张图片/任意类型文件，核验预览或附件缩略图就绪且上传未报错后结合可选 `--prompt` 提交（支持 `--no-wait`）。
    - `files`（`read`）与 `download-file`（`read`）：列出当前或 `--chat` 指定会话的 `Files` 面板与 Artifacts 文件列表（含文件名、类型、来源/方向、索引或标识），并将指定会话文件或生成 Artifact 经浏览器下载与 `/exchange/downloads` 拉取保存至宿主机 `--out`（校验非空及目标格式完整性）。
- 同步更新 `assets/skills/cbrowser-agent/SKILL.md`、`assets/skills/cbrowser-agent/sites/claude.md`、`src/backend/cbrowser/agent_executor/skill_guide.py`、`docs/specs/agent_executor.md`、`docs/blueprint/automation.md`、`tests/unit/test_t0386_skill_site_contract.py`（适配器总数增至 16 并新增测试环境名去硬编码正则）、`scripts/check_gate_count.py` 与 `docs/blueprint/testing.md`。
- 新增单元测试 `tests/unit/test_t0407_claude_site_cli.py` 与 JS 探针直测 `tests/unit/test_t0407_claude_probes_js.py`。

### 非范围

- 不修改或扩展 `cbrowser` 服务端容器控制面、WebSocket 隧道协议或 `/exchange` 服务端接口。
- 不实现 AI 文生图功能（Claude 网页无原生生图能力）。
- 不实现 `Project` 创建/切换/绑定能力。
- 不修改或暴露 `Web search` / `Memory` 开关参数（保持网站默认行为）。
- 不在生产源码、Skill 文档或单测中硬编码测试环境名、个人账号或 `prf_...` ID。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`cbrowser-agent site list` 注册包含 `claude`（别名 `claude_ai`、`anthropic_claude`，`network_policy="overseas_proxy"`），`cbrowser-agent site schema claude` 完整输出 `status`、`models`、`tabs`、`close-tab`、`new-chat`、`chats`、`select-chat`、`rename-chat`、`pin-chat`、`delete-chat`、`chat-status`、`send`、`stop`、`reply`、`send-image`、`send-file`、`files`、`download-file` 的参数 schema；所有动作强制显式 `--profile` 并输出标准 JSON 信封。
- [x] AC-0002：账号、模型与会话管理行为准确：`status` 返回登录态、套餐级别、当前模型、当前 Effort 与会话信息；`models` 区分可用模型、带升级锁定的付费模型（选定锁定模型稳定报错 `mode_locked`）及 `Effort` 档位；`new-chat` 支持 `--model`/`--effort`/`--mode` 与 `--incognito`（或 `--temp`）；`chats` 支持 `--query`/`--limit` 枚举会话与置顶状态；`select-chat` 精确/唯一标题切换并优先复用已开标签（未命中报 `target_not_found`，多命中报 `ambiguous_chat`）；`rename-chat`、`pin-chat`（含 `--unpin`）与 `delete-chat` 均强制 `--confirm` 且完成页面/状态复核。
- [x] AC-0003：消息交互、并发标签与状态机行为准确：`tabs` 与 `close-tab` 追踪多标签会话状态并保护用户原标签与末标签；`chat-status` 稳定区分 `idle`、`generating`、`completed` 与 `error`；`send`（强制 `--confirm`）原样透传 `--prompt`、支持 `--no-wait` 即时返回确认状态、超时报 `submitted_outcome_unknown` 且绝不自动重试；`stop`（强制 `--confirm`）中止进行中的流式响应；`reply` 分离返回 `user_prompt`、`reply` 最终答复、`thinking` / `turn_statuses` 思考摘要、附件列表及错误信息。
- [x] AC-0004：文件上传与会话 `Files` 能力闭环：`send-image`、`send-file` 及带附件 `send`（均强制 `--confirm`）经 `/exchange` 推入沙箱并设置至上传控件，校验附件缩略图/就绪态且无上传报错后再提交（失败或空文件报可诊断错误）；`files` 列出当前或指定会话关联及产出的文件/Artifacts 清单；`download-file` 将目标文件或 Artifact 经 `/exchange/downloads` 拉取落盘至 `--out` 并校验文件有效性与非空字节。
- [x] AC-0005：同步更新 `SKILL.md`、`sites/claude.md`、`skill_guide.py`、`docs/specs/agent_executor.md`、`docs/blueprint/automation.md`、`docs/blueprint/testing.md`、`scripts/check_gate_count.py` 与 `tests/unit/test_t0386_skill_site_contract.py`（零个人环境硬编码残留），新增单元与 JS 探针测试全部通过，Claude 适配器模块满足 Ruff `C901 <= 10` 门禁。
- [x] [deploy] AC-0006：在指定海外代理测试环境 `US-zkc`（`#84`）使用无痕或新建临时测试会话完成真实网页端到端实测并将客观脱敏证据与下载产物留档 `.scratch/e2e_t0407/`（不动既有历史会话且测完 `delete-chat` 清理）：覆盖 `status`、`models`（含验证锁定模型 `mode_locked` 诊断）、`new-chat`（含 `--incognito` 与 `--model`/`--effort`）、`chats`、`select-chat`、`send --no-wait` → `chat-status`（`generating`）→ `reply --wait`、`send` + `stop`、`send-image`、`send-file`、`rename-chat`、`pin-chat`、`files` + `download-file`、`tabs`/`close-tab` 与 `delete-chat` 复检删除。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0006：依赖真实 Claude 云端网页服务、已登录账号与测试环境 `US-zkc`（`#84`），无法纳入离线确定性单元测试；替代验证方式为在 `US-zkc` 逐项运行真实 `cbrowser-agent site claude` 命令完成端到端黑盒实测并将脱敏回执与下载产物留档 `.scratch/e2e_t0407/`；其余 AC-0001 至 AC-0005 全部通过 `pytest` 单元测试（含 Node 执行真实 JS 探针）与静态门禁覆盖。

## 上下文区

- 来源：用户提出；`s0038` spike、`d0067` finding；`t0402`（`gemini` 站点适配器实现与契约参考）

### 有意不测

- 真实付费账号切换 `Opus` / `Fable`：测试环境 `US-zkc` 为 Free 套餐，仅在真实页面验证选择付费模型时识别 `Upgrade` 锁定并返回 `mode_locked`；付费模型切换生效路径在单元测试中通过 fake DOM 夹具覆盖。
- 真实触发账号风控墙或消息配额耗尽：不主动向账号发送违规或刷额度请求，429/风控/配额错误分类与熔断路径通过单元测试与真实采集错误选择器夹具覆盖。

### 测试策略

- **单元测试（`tests/unit/test_t0407_claude_site_cli.py` + `tests/unit/test_t0407_claude_probes_js.py`）**：以 fake session/control harness 与 Node stub DOM 覆盖 18 个子命令参数校验、`--confirm` 与 `network_policy` 门禁、模型/Effort 选择与 `mode_locked`、会话列表/筛选/冲突定位、流式四态分类与 `stop`、`send` `--no-wait` 与 `submitted_outcome_unknown`、图片/任意文件上传就绪门控、`reply` 正文/思考分离、`files`/`download-file` 拉取校验、多标签并发状态与契约文档一致性。
- **实机端到端黑盒（`US-zkc` / `#84`）**：真实执行全套 `cbrowser-agent site claude` 命令，脱敏 JSON 回执与下载产物留档 `.scratch/e2e_t0407/`。
- **静态与门禁回归**：Ruff `C901` 复杂度检查、`md_format.py`、`test_t0386_skill_site_contract.py`、`test_repo_hygiene.py`、`scripts/check_gate_count.py` 更新与完整回归。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- Claude 网页真实发送消息、流式传输中/结束/中止/失败的 DOM 与同源事件信号：`s0038` / `d0067` 已验证——发送后跳转 `/chat/<uuid>`，生成中 `[data-testid="assistant-message"]` 置 `data-is-streaming="true"` 且出现 `button[data-testid="chat-input-stop"]`（工具运行末期 Stop 钮可短暂消失，须结合 `data-is-streaming="true"` 或缺失 `[data-testid="message-actions"]` 共同判别 `generating`）；完成后 `data-is-streaming="false"` 且挂载 `[data-testid="message-actions"]`；点击 `chat-input-stop` 可中止且 `stop_reason="user_canceled"`、末行提示 `"You stopped Claude’s response"`；报错信号位于 `[data-testid="failed-send-status-region"]` 与 `[data-testid="hub-turn-failure-announcer"]`。
- Claude 网页模型与 `Effort` 切换生效校验、以及点击 `Upgrade` 锁定模型时的弹窗/拦截表现：`s0038` / `d0067` 已验证——切模型与 `Effort` 后 `button[data-testid="model-selector-dropdown"]` 的 `aria-label` 即时同步为 `Model: <Model> <Effort>`；可用项为 `role="menuitemradio"`，付费锁定项（如 `Opus`/`Fable`）为带 `Upgrade` 文案的 `role="menuitem"`，选定前即可直接拦截并报 `mode_locked`。
- Claude 网页上传图片与非图片文件后的附件预览/上传进度/就绪 DOM 锚点：`s0038` / `d0067` 已验证——注入 `input[data-testid="file-upload"]`（`multiple=true`）后呈现 `[data-testid="file-thumbnail"]` 与 `button[aria-label^="Remove "]`（图片另带 `img[src^="blob:"]` 且 `complete && naturalWidth > 0`），提交后均被准确读取识别。
- Claude 网页 `rename-chat`、`pin-chat`、`delete-chat` 的交互控件与同步验证：`s0038` / `d0067` 已验证——`chat-title-menu` 分别触发 `pin-session-trigger`（`Pin`/`Unpin`，同步 `is_starred` 与 `sidebar-pinned`）、`rename-session-trigger`（页头 `input[data-testid="name-chat"]`，须 JS `focus()+select()` + `Backspace` 清空后 `input_text` + `Enter` 提交，避免 `press_key` 不支持 `"Control+a"`）与 `delete-session-trigger`（`[role="alertdialog"]` 内 `Delete` 确认后跳转 `/new`）。
- Claude 网页 `Files` 面板与生成 Artifact 的渲染与下载流：`s0038` / `d0067` 已验证——`button[data-testid="wiggle-controls-actions-toggle"]` 展开 `[role="region"][aria-label="Files"][data-chat-files-list]`，可联合同源 `GET /api/organizations/{org_id}/conversations/{chat_id}/wiggle/list-files`（注意段名为 `conversations`）与 `/artifacts/{chat_id}/versions` 枚举文件；侧边面板 `More options` → `Download as ...`（及内联卡片）触发 `wiggle/download-file` 经 `<a download>` 写入 `/exchange/downloads` 供 `pull_artifact` 取回，并可辅以同源 `wiggle/download-file` 兜底。

### 风险与回退

- 风险：Claude 网页前端改版可能调整 `data-testid` 或 Base UI 菜单结构；非图片文件与 Artifact 类型多样，下载按钮在普通文本回复与文档/代码 Artifact 卡片间可能存在多种呈现形式。
- 回退：全部实现隔离在 `claude*.py` 站点适配器模块、对应手册与单测中，可单提交回退且不影响既有 15 个站点；优先组合使用稳定 `data-testid`、ARIA 角色与同源只读 API 提升抗改版能力。

### 依赖与约束

- 复用现有 `cbrowser-agent site` 框架（`t0380`）、`concurrent_sessions` 并发标签锁机制（`t0402`）与 `/exchange` 文件桥。
- 严格遵循 `tests/unit/test_t0386_skill_site_contract.py`、`tests/unit/test_repo_hygiene.py`、`tests/unit/test_t051_generation_hygiene.py` 与 Ruff `C901 <= 10` 规范。

### Finalization 时更新的 blueprint

- `docs/specs/agent_executor.md`：补充 `t0407` `claude` 内置站点适配器与动作/状态契约条目。
- `docs/blueprint/automation.md`：同步内置站点数量（15 → 16）与 `claude` 站点说明。
- `docs/blueprint/testing.md` & `scripts/check_gate_count.py`：同步 `unit` 最小用例数基线。
