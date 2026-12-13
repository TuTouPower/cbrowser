# Task spec

## 背景

需要对照图像与视频生成后端需求规范（源自同级仓库 `self_media` 的 `docs/specs/flow_generation_backend_requirements.md`），以 Google Flow（`https://flow.google.com/`）作为实际执行站点，新增 `cbrowser-agent site flow` 站点适配器与全量 CLI 命令，支持模型枚举与真实模型回显、多账号状态核验、完整项目管理、文生图/图生图/图生视频（含费用上限预检与原生音轨要求）/1080p 视频放大/余额查询、防重复扣费的资产找回与内容管理，以及按 Google Flow 实际支持度落地的次要能力，并严格在指定测试环境 `Us thd` 上完成端到端验收。

## 契约区

### 范围

- 新增 `flow`（别名 `google_flow`）站点适配器（`overseas_proxy`），全部动作强制显式 `--profile` 并默认输出标准 JSON。
- **先导 Spike 核实**：实施编码前在测试环境 `Us thd` 中对 `https://flow.google.com/` 开展正式只读与轻量契约探测（遵循 `spikes.py` 规范并将验证事实沉淀至 `docs/findings/`），核实 Google Flow 当前真实页面路由、内部 API/DOM 结构、真实可用图像/视频模型清单与参数上限、积分计费显示、项目 CRUD、参考图上传、生成状态轮询、1080p 放大、下载与次要能力支持度。
- **模型与账号**：
    - `models`：列出当前可用图像模型与视频模型，每项至少包含模型名、类型（image/video）、支持画幅、最大参考图数、支持视频时长范围、是否即将下线及次要能力支持标记。
    - `status` / `account`：核验目标 `--profile` 在 Google Flow 的登录态与账号可用性（过期/受限时返回清晰诊断，供调用方显式切换 `--profile`）。
    - `balance`：返回当前账号剩余积分或额度数值。
- **项目管理**：
    - `projects-list`（ID、名称、创建时间）、`projects-create`（给定名称返回项目 ID）、`projects-rename`、`projects-delete`（删除前查询并返回项目内资产计数；除非显式传入 `--confirm` 或平台提供可恢复回收站机制否则拒绝执行）、`projects-set-default` / `projects-get-default`（读写非 Profile 站点本地配置，绝不依赖“未指定项目就自动新建空项目”的副作用）、`projects-items`（列出指定项目内已生成的图片与视频，含 ID、提示词、使用模型、状态 `succeeded`/`failed`/`generating`、创建时间）。
- **核心生成能力**（强制原样使用调用方提示词，绝不改写、加料或翻译；强制单 Profile 串行防并发）：
    - `image`（文生图 & 带 1~12 张本地参考图的图生图）：支持 `--prompt`、`--model`、`--aspect`（`9:16`/`16:9`）、`--project`（未传则读显式设置的默认项目，无默认项目则报错不自动建新项目）、`--ref-image`（可重复 1~12 次，经 `/exchange` 推入沙箱上传）、`--out <local_path>`；下载 jpg/png 到 `--out`，回执返回唯一资产 ID、**实际生效模型名**、文件路径与三态扣费字段 `charge_status`。
    - `video`（首帧驱动图生视频）：支持 `--prompt`、`--model`、`--project`、`--start-frame <path>`、可选 `--end-frame <path>`（首尾帧同时提供时强校验时长上限 ≤ 10 秒）、`--aspect`（`9:16`/`16:9`）、`--resolution`（如 `720p`）、`--duration`（3~15 秒）、`--max-cost <num>`（**费用上限预检：在提交生成前核对预估消耗，超过上限直接拒绝，绝不先扣费**）、`--out <local_path>`；保存 H.264 mp4 且校验**包含原生 AAC 或 ffmpeg 可读音轨**，回执返回唯一资产 ID、**实际生效模型名**与 `charge_status`。
    - `upscale`（视频放大到 1080p）：输入视频 ID、目标项目与 `--out`，输出短边 ≥ 1080 的 mp4 并返回实际分辨率与 `charge_status`。
- **结果找回与内容管理（防重复提交、防重复扣费）**：
    - `download`：按资产 ID（及项目）把云端已生成图片/视频下载到本地 `--out`，不触发任何新生成或二次扣费。
    - `assets-list` / `assets-find`：按项目列出或按提示词/ID 匹配已生成资产（ID、提示词、模型、状态、创建时间），供下载失败后找回。
    - `assets-delete`：按资产 ID 删除或移入回收站（需 `--confirm`）。
- **次要能力**（依据 Spike 核实结果按 Google Flow 真实能力落地；平台原生不支持项必须在 `models`/能力元数据及错误回执中明确返回 `unsupported_capability` 而非伪装成功）：
    - `video-extend`（基于已有视频 ID + 新提示词续写 3~10 秒）；
    - `video-refs`（无首帧、1~5 张本地参考图生视频）；
    - `characters-create` / `characters-list` / `characters-delete`（项目级可复用角色库）。
- **错误分类与扣费回执契约**：
    - 全部失败必须映射到至少四类明确机器码：`risk_rejected`（平台风控拒绝，立刻停手不重试）、`safety_rejected`（内容安全策略拒绝）、`transient_error`（临时性错误）、`submitted_outcome_unknown`（请求已提交但结果未知，明确指引调用 `assets-find`/`download` 找回而严禁自动重试）。
    - 每次生成/放大/扣费调用回执（含成功与失败）必须显式携带 `charge_status`：`charged`、`not_charged` 或 `unknown`。

### 非范围

- 不在 CLI 内部自动改写、润色、扩写或翻译用户提示词。
- 不对视频生成或 `submitted_outcome_unknown` 执行自动重试（防止重复扣费）。
- 不在生产代码或默认配置中硬编码测试环境名 `Us thd`、具体测试项目名或账号信息。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`cbrowser-agent site list` 注册包含 `flow`（网络策略 `overseas_proxy`）；`models` 输出全部可用图像与视频模型及必需限制字段（名称、支持画幅、最大参考图数、视频时长范围、下线标识）；`status` 与 `balance` 分别返回账号登录可用性与数值型剩余积分/额度；所有动作均强制显式 `--profile`。
- [x] AC-0002：项目管理命令完整覆盖列项目、新建、重命名、删除、读写默认项目与查看项目内容；未指定 `--project` 且未配置默认项目时直接报错而非静默新建空项目；删除项目前报告内容数量并在未显式确认时拒绝删除。
- [x] AC-0003：`image`（文生图与 1~12 张参考图生图）、`video`（首帧 + 可选尾帧、画幅、分辨率、3~15 秒时长、首尾帧同传时强制 ≤ 10 秒）与 `upscale` 严格原样透传提示词、强制显式指定模型并在结果中返回真实生效模型名与三态 `charge_status`（`charged` / `not_charged` / `unknown`）；`video` 在预估费用超出 `--max-cost` 时于提交前直接拒绝且 `charge_status` 为 `not_charged`。
- [x] AC-0004：错误模型稳定区分 `risk_rejected`、`safety_rejected`、`transient_error` 与 `submitted_outcome_unknown` 四类原因；提供按 ID 下载（`download`）、按项目与提示词检索（`assets-list` / `assets-find`）及删除资产（`assets-delete`），在提交后下载失败场景下可通过找回流程补下本地文件而不触发重复提交或重复扣费；次要能力（`video-extend`、`video-refs`、`characters-*`）按平台实际支持情况工作或明确返回 `unsupported_capability`。
- [x] [deploy] AC-0005：在指定测试环境 `Us thd` 上按顺序完成 7 步实机端到端验收（每步仅生成 1 次，生产代码零硬编码 `Us thd`）：1）列出可用模型并查余额；2）列项目、新建测试项目、重命名后再删除（并清理测试项目）；3）文生图 1 张竖屏存入测试项目，本地文件可打开且返回真实模型名正确；4）带 2 张参考图图生图 1 张，本地输出有效；5）图生视频 1 段约 4 秒竖屏，验证费用上限拒绝逻辑生效且产出带原生可读音轨的 H.264 mp4；6）放大至 1080p 成功且短边 ≥ 1080；7）故意触发一次下载失败后通过 `assets-find` + `download` 找回同一资产且核对前后余额无重复扣费。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0005：依赖真实 Google Flow 云端生成服务、账号积分与本机沙箱测试环境 `Us thd`，无法纳入离线确定性单元测试；替代验证方式为实施期在 `Us thd` 环境按顺序逐项执行 7 步实机验收（每步仅生成 1 次，并验证下载中断找回与前后余额差），记录脱敏证据与 ffprobe/图像尺寸核验结果；其余 AC-0001 至 AC-0004 全部通过自动化单元测试覆盖。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 来源：无

### 有意不测

- 持续高并发批量压测或多次重复生成：单账号需严格串行并节约积分，实机验收每类生成严格限制为 1 次，边界条件与故障注入（超额拒单、四类错误分类、下载失败找回、并发锁冲突）通过单元测试全覆盖。

### 测试策略

- 实施前先执行正式 Spike 摸清 `https://flow.google.com/` 真实接口/DOM/模型/计费/下载机制，将结论记入 `docs/findings/` 并更新未知契约清单。
- 编写充分单元测试覆盖参数校验（提示词原样透传、参考图 1~12 边界、首尾帧 ≤ 10 秒限制、`--max-cost` 提交前拒单、无默认项目拒绝自动建项）、四类错误映射、三态 `charge_status`、下载中断找回状态机、音视频元数据校验辅助与单 Profile 串行锁。
- 在 `Us thd` 环境完成 7 步实机端到端验收，并运行 `scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 路由与数据形态已由 s0033 spike 核实（见 docs/findings/d0059）：首页 `/`（项目卡 `flow-project-card`，Open project 锚点 `/project/<uuid>`）、项目页 composer 为 FLOW-PROMPT-BOX + ProseMirror 提示词框、模型名以选择区文本显示（当前「🍌 Nano Banana 3」）、生成按钮 FLOW-GENERATE-ICON-BUTTON、侧边栏含 Images/Videos/Characters/Scenes/Uploads/Trash；数据走 batchexecute RPC（不透明、不直调）。模型完整清单与限制字段（画幅/参考图上限/时长/下线标记）在实施期通过模型选择菜单实测枚举。
- 积分余额在首页/项目页正文未见显式数字（spike 结论），`balance` 实现期在设置/头像菜单内核对；提交前费用预估、项目 CRUD 与下载细节以 AC-0005 部署七步逐项实测为准（每步一次、不重试）。
- 放大/音轨/次要能力（续写、纯参考图视频、角色库）：角色库入口已在侧边栏确认存在；放大与音轨以 AC-0005 第 5/6 步实测 ffprobe 结果为准，不支持即按 `unsupported_capability` 回执。

### 风险与回退

- 风险：Google Flow 界面或后台接口变动可能影响模型名称枚举、预估积分读取或下载直链提取；视频生成消耗真实积分。
- 回退：通过前置 Spike 锁定真实契约并在提交前强校验 `--max-cost`、单账号串行与断链找回防重复扣费；代码隔离在独立 `flow` 适配器模块，可单提交回退。

### 依赖与约束

- 依赖 `t0380` 提供的站点框架、`/exchange` 传输封装、单 Profile 串行锁、非 Profile 本地配置与统一错误/风控信封。
- 实机验证仅使用 `Us thd` 环境，严禁把 `Us thd` 写入生产代码或默认配置。

### Finalization 时更新的 blueprint

- `docs/specs/agent_executor.md`：登记本 task 并补充 Google Flow 站点能力与错误/计费契约概要。
