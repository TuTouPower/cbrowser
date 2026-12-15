# Task spec

## 背景

需要基于 `cbrowser-agent site` 框架新增 Google Gemini 网页（`https://gemini.google.com/`）站点适配器（`gemini`，别名 `google_gemini`），将 Gemini 网页操作沉淀为结构化子命令 CLI，覆盖新建对话、列出并选择已有对话、发送消息、获取回复、查看对话状态（生成中/已完成/出错）、上传图片随消息发送以及让 Gemini 生成图片并下载保存本地，并在指定海外代理环境 `US-fae`（`#88`）完成真实网页端到端实测与长期文档同步。

## 契约区

### 范围

- 新增内置站点适配器 `src/backend/cbrowser/agent_executor/sites/gemini.py`（`name="gemini"`，别名 `"google_gemini"`，`network_policy="overseas_proxy"`），并在 `sites/builtins.py` 注册。
- 提供清晰、结构化的子命令与参数契约（统一走 `cbrowser-agent site gemini <action> --profile <selector>`，默认输出 `{"ok": true, "data": ...}` / `{"ok": false, "error": {"code", "message", "details"?}}` JSON 信封）：
    - `status`（`read`）：核验登录态、账号、套餐标识、当前模式与当前会话 URL / `chat_id`。
    - `models`（`read`）：枚举模式选择器中的所有模型/模式条目（名称、描述、当前选中、锁定/可用状态）。
    - `new-chat`（`read`）：打开干净新对话页面（`/app`），支持可选 `--mode` 与 `--temp`（临时对话），等待编辑器水合就绪。
    - `chats`（`read`）：列出左侧边栏已有对话（`chat_id`、`title`、`href`、`url`、`pinned`、`active`），支持 `--limit` 触发侧边栏 `infinite-scroller` 滚动加载及 `--query` 关键字过滤。
    - `select-chat`（`read`）：按 `--chat`（精确 `chat_id`、`/app/<id>` URL 或对话标题）定位并打开目标对话；标题未命中报 `target_not_found`，重名/多命中报 `ambiguous_chat` 拒绝猜测。
    - `chat-status`（`read`）：查看当前激活或 `--chat` 指定对话的状态，稳定返回 `state`（`generating` / `completed` / `error` / `idle`）及诊断信号（`has_stop_button`、`has_busy_markdown`、`has_response_actions`、`has_generated_image`、`error_message`、`user_turns`、`model_turns`）。
    - `send`（`write`，需 `--confirm`）：原样透传 `--prompt` 发送文本消息，支持可选 `--chat`、`--mode` 与 `--no-wait`（`wait=false` 时提交后即刻返回 `state="generating"` 供外部轮询 `chat-status`，默认等待完成并返回最新回复；等待超时报 `submitted_outcome_unknown` 且绝不自动重试）。
    - `reply`（`read`）：读取当前或 `--chat` 指定对话的回复（支持 `--turn` 索引、`--all` 全轮次列表及可选 `--wait` 等候生成完成），清洗引用角标与无障碍前缀并返回纯正用户提问、模型回复、生成/附带图像列表及错误摘要。
    - `send-image`（`write`，需 `--confirm`）：接收本地图片 `--image` / `--images` 经 `/exchange` 推入沙箱并设入唯一 `input[type="file"][accept*="image/*"]`，核验 `input-area-v2` 预览加载完毕且上传进度条清零后再输入可选 `--prompt` 提交（支持 `--no-wait`）。
    - `create-image`（`write`，需 `--confirm`）：激活工具菜单中的生图工具（`image_create` 图标，语言无关），支持可选 `--ref-image` / `--mode` / `--chat` 与必填 `--prompt`、`--out`；生成完成后等待 `generated-image img` 实像素加载完成再点击原图下载钮经 `/exchange/downloads` 拉取落盘并校验图像魔数（HTML 错误页或安全拒答报可诊断错误，超时报 `submitted_outcome_unknown` 绝不自动重试）。
    - `download-image`（`read`）：从已有/当前对话取回已生成图像保存至 `--out`，不触发新生成。
    - `delete-chat`（`write`，需 `--confirm`）：删除指定或当前对话并校验删除完成，便于测试与清理。
- 全链路使用语言无关 DOM 锚点（`mat-icon` `data-mat-icon-name` / `fonticon`、`data-test-id`、自定义组件标签与 `aria-label` 双语兜底），对风控/限流/未登录壁垒按站点框架熔断，错误码可诊断。
- 同步更新 `assets/skills/cbrowser-agent/SKILL.md`、`assets/skills/cbrowser-agent/sites/gemini.md`、`src/backend/cbrowser/agent_executor/skill_guide.py`、`docs/specs/agent_executor.md`、`docs/blueprint/automation.md`、`tests/unit/test_t0386_skill_site_contract.py`（注册表数与契约对齐）、`scripts/check_gate_count.py` 与 `docs/blueprint/testing.md`。
- 新增覆盖参数校验、确认门禁、网络策略、状态机判定（generating/completed/error/idle）、上传预览门控、生成图下载找回、魔数校验、错误分类与去硬编码的单元测试 `tests/unit/test_t0402_gemini_site_cli.py`。

### 非范围

- 不修改或扩展 `cbrowser` 服务端容器控制面或 CDP 隧道协议（复用现有 `ExecutorSession` 与 `/exchange`）。
- 不在生产代码、Skill 文档或默认配置中硬编码测试环境名、个人账号或 `prf_...` ID。
- 不实现视频生成（`movie`）或音乐生成（`music`）等本次未要求的 Gemini 工具。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`cbrowser-agent site list` 注册包含 `gemini`（别名 `google_gemini`，`network_policy="overseas_proxy"`），`cbrowser-agent site schema gemini` 完整列出 `status`、`models`、`new-chat`、`chats`、`select-chat`、`chat-status`、`send`、`reply`、`send-image`、`create-image`、`download-image`、`delete-chat` 及其参数 schema；所有动作均强制显式 `--profile` 并输出标准 JSON 信封。
- [x] AC-0002：对话管理与消息状态机动作行为准确：`chats` 支持 `--limit` 滚动抓取与 `--query` 过滤并返回 `chat_id`/`title`/`pinned`/`active`；`select-chat` 对精确 ID、唯一标题匹配打开对应对话，未命中报 `target_not_found`、多命中报 `ambiguous_chat`；`chat-status` 准确区分 `generating`（含 `stop` 钮或 `aria-busy="true"` 或未完成生成图）、`completed`（忽略常驻隐藏 `chat-loading-animation`）、`error`（失败提示/配额/报错容器）与 `idle`；`reply` 剥离无障碍前缀与引用芯片返回纯正文本与图像元数据。
- [x] AC-0003：`send`、`send-image`、`create-image` 与 `delete-chat` 强制 `--confirm`（缺失返回 `confirmation_required`）；`send` 原样透传 `--prompt` 且支持 `--no-wait` 即时返回 `generating` 状态，超时报 `submitted_outcome_unknown` 不重试；`send-image` 推入沙箱并校验预览渲染完毕再提交，缺少文件或上传失败报可诊断错误；`create-image` 语言无关激活 `image_create` 工具、等待生成图实像素加载后经 `/exchange/downloads` 拉取落盘并校验图像魔数，支持 `download-image` 无重生成补下。
- [x] AC-0004：同步更新 `SKILL.md`、`sites/gemini.md`、`skill_guide.py`、`docs/specs/agent_executor.md`、`docs/blueprint/automation.md` 与 `tests/unit/test_t0386_skill_site_contract.py`（零个人环境硬编码残留），并通过 `tests/unit/test_t0402_gemini_site_cli.py` 与全量门禁 `scripts/run_gates.sh`。
- [x] [deploy] AC-0005：全程使用指定环境 `US-fae`（`#88`，`c9a0f33a-941a-44a6-9c62-5bbc807c275e`）逐项完成真实网页端到端实测并留档客观证据至 `.scratch/e2e_t0402/`：1）`status` 与 `models` 确认已登录且枚举模式；2）`new-chat` 打开干净新对话；3）`chats` 列出并 `select-chat` 切换指定已有对话并 `reply` 读回历史；4）`send --no-wait` 后用 `chat-status` 实测捕获 `generating` 状态，待完成后复核 `completed` 状态并用 `reply` 获取真实回复；5）`send-image` 上传本地 PNG 随消息发送并验证 Gemini 准确识别图像内容；6）`create-image` 生成真实图片并下载保存本地（校验有效图像字节与尺寸），并用 `download-image` 验证补下找回能力；7）清理测试产生的临时对话并确认错误诊断路径行为。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0005：依赖真实 Google Gemini 云端网页服务、已登录 Google 账号与本机测试环境 `US-fae`（`#88`），无法纳入离线确定性单元测试；替代验证方式为在 `US-fae` 逐项运行真实 `cbrowser-agent site gemini` 命令完成全部能力黑盒实测并将脱敏回执与下载产物留档 `.scratch/e2e_t0402/`；其余 AC-0001 至 AC-0004 全部通过 `pytest` 单元测试与门禁检查覆盖。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 来源：s0037 spike、d0066 finding

### 有意不测

- 云端内容安全拒答（NSFW/违规生成）或真实账号配额耗尽：不主动向生产账号发送违规提示词或刷爆额度，相关 `error` / `safety_rejected` / 配额横幅分支在单元测试中通过真实采集的 Gemini 错误 DOM 选择器夹具覆盖。

### 测试策略

- **单元测试（`tests/unit/test_t0402_gemini_site_cli.py`）**：以 fake session/control harness 覆盖全部动作参数校验、`--confirm` 与 `network_policy` 门禁、`new-chat`/`chats`/`select-chat`（含重名冲突与未命中）、`chat-status` 四态判别（包含隐藏 `chat-loading-animation` 假阳性防线）、`send` `--no-wait` 与超时 `submitted_outcome_unknown`、`send-image` 预览与进度条等待门禁、`create-image`/`download-image` 图像加载等待与魔数校验、错误信号映射及契约文档一致性。
- **实机端到端黑盒（`US-fae` / `#88`）**：真实执行 `status`、`models`、`new-chat`、`chats`、`select-chat`、`send --no-wait`、`chat-status`、`reply`、`send-image`、`create-image`、`download-image`、`delete-chat`，全链路 JSON 回执与生成图片产物留档 `.scratch/e2e_t0402/`。
- **门禁回归**：同步 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` `unit` 用例数下限，运行 `scripts/run_gates.sh` 确认全绿。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无（Gemini 网页路由、侧边栏滚动、模式菜单、生成/停止/错误选择器、唯一 `input[type=file]` 上传及 `download-generated-image-button` 取回机制均已由 `s0037` / `d0066` 在 `US-fae` 实机验证闭环）。

### 风险与回退

- 风险：Gemini 网页端前端改版可能调整部分 Angular 组件或 `data-test-id`；`create-image` 生成图像依赖网络代理稳定性，单次生成需数十秒。
- 回退：全部逻辑隔离在独立 `sites/gemini.py` 与对应文档/单测中，可单提交回退且不破坏既有 14 个站点适配器；优先使用语言无关 `mat-icon` 名称与多路兜底选择器降低改版脆弱性。

### 依赖与约束

- 复用现有 `cbrowser-agent site` 框架（`t0380`）与 `ExecutorSession` / `/exchange` 文件桥。
- 严格遵守 `tests/unit/test_t0386_skill_site_contract.py`、`tests/unit/test_repo_hygiene.py` 与 `tests/unit/test_t051_generation_hygiene.py` 规范：生产代码与 Skill 文档中零硬编码测试环境名、零开发者家目录路径、零代际自指。

### Finalization 时更新的 blueprint

- `docs/specs/agent_executor.md`：补充 `t0402` `gemini` 内置站点适配器与动作/状态契约条目。
- `docs/blueprint/automation.md`：同步内置站点数量与 `gemini` 站点说明。
- `docs/blueprint/testing.md` & `scripts/check_gate_count.py`：同步 `unit` 最小用例数基线。
