# Task spec

## 背景

在 14 个站点（13 个存量站点 + Google Flow）全部固化为 `cbrowser-agent site` 确定性 CLI 后，需要同步升级 `assets/skills/cbrowser-agent/SKILL.md`、内置自检手册 `skill_guide.py` 及 `sites/` 子文档，使 Agent 默认优先使用固化站点命令、移除文档中的个人环境硬编码（如 `sites/reddit.md` 中的 `173`），并明确落盘两大长期演进机制：1）脚本或 Skill 出现问题时先在系统临时目录编写并执行新版临时脚本/Skill 完成当前任务，执行完毕后再向用户汇报缺陷与修复方案；2）将有价值的网站实战经验沉淀为固化站点适配器的标准化工作流。

## 契约区

### 范围

- 同步更新 `assets/skills/cbrowser-agent/SKILL.md` 与内置 `cbrowser-agent skill` 手册（`skill_guide.py`）：
    - 全面索引 `cbrowser-agent site list/info/schema/<site> <action> --profile <selector>`（涵盖全部 14 个站点，含新增 `flow`）。
    - 明确优先使用固化站点命令，仅在未覆盖站点或脚本异常时按兜底流程处理。
    - **故障隔离与事后汇报闭环**：明确写清当 Agent 发现任何固化脚本/CLI 有问题，或发现 Skill 指引存在错误/遗漏时，严禁直接原地改仓库生产脚本或半途放弃——必须先在系统临时目录（如 `mktemp -d` 下的 `/tmp/...`，可配合 `--adapter-dir` 覆写或独立临时脚本）编写并运行新版临时脚本/临时 Skill 完成当前任务，待任务执行完毕后统一向用户汇报原脚本与原 Skill 的具体问题、已验证修复方案及临时产物路径。
    - **站点经验沉淀工作流**：写明将有价值的网站实战经验沉淀为固化站点适配器的分步工作流（探路验证 -> 复用价值与去硬编码审查 -> CLI/JSON/错误/安全护栏契约设计 -> 编写适配器模块与单测/实机验证 -> 同步 Skill 与清理临时目录脚本）。
- 新增 `assets/skills/cbrowser-agent/sites/flow.md` 沉淀 Google Flow 实战与 CLI 使用说明，并清理 `assets/skills/cbrowser-agent/sites/reddit.md` 等既有子文档中残留的个人环境硬编码（如 `173`）与过时手工拼脚本指引。
- 新增仓库契约测试：自动校验已注册的全部 14 个站点在 `SKILL.md`、`sites/` 与 `cbrowser-agent site schema` 间保持一致，校验 `SKILL.md` 与内置 `cbrowser-agent skill` 包含「临时目录先执行再汇报」规则与「站点经验沉淀工作流」章节，且 `sites/` 文档与适配器代码中无个人环境硬编码残留。
- 同步更新 `docs/specs/agent_executor.md` 与 `docs/blueprint/automation.md` 完成文档闭环。

### 非范围

- 不修改各站点适配器的核心业务实现逻辑（仅做文档、内置手册同步与契约一致性校验）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：`assets/skills/cbrowser-agent/SKILL.md` 与 `cbrowser-agent skill` 内置输出均完整覆盖 `cbrowser-agent site` 调用契约（显式 `--profile`、默认 JSON、全 14 站索引含 `flow`），且 `assets/skills/cbrowser-agent/sites/` 包含全部 14 个站点的对应子文档（含新增 `flow.md`）。
- [ ] AC-0002：`SKILL.md` 与 `cbrowser-agent skill` 明确包含「脚本或 Skill 故障时先在系统临时目录创建/运行临时新版脚本与 Skill 完成任务，执行结束后再向用户汇报问题与修复方案」的强制操作规则，以及「如何将有价值的网站经验沉淀为固化站点脚本」的完整分步工作流。
- [ ] AC-0003：`assets/skills/cbrowser-agent/sites/reddit.md` 及其他站点子文档中不再存在个人环境名（如 `173`）等硬编码环境指令，所有站点指引统一改为参数化 `--profile` 约定。
- [ ] AC-0004：新增自动化契约测试验证已注册的全部站点适配器与 `SKILL.md` / `sites/` / `cbrowser-agent site list` 一致、必备规则章节存在且无个人环境硬编码，全量门禁 `scripts/run_gates.sh` 通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 来源：无

### 有意不测

- 人工阅读主观流畅度评估：由独立 review 复核文档清晰度，自动化契约测试守护结构完整、14 站对齐与禁用硬编码规则。

### 测试策略

- 编写契约测试比对 `cbrowser-agent site list` / `schema` 输出、`assets/skills/cbrowser-agent/SKILL.md`、`assets/skills/cbrowser-agent/sites/*.md` 与 `cbrowser-agent skill` 输出。
- 运行 `python3 .repo_template/scripts/md_format.py --check` 与 `scripts/run_gates.sh` 确认文档格式与全量门禁全绿。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：`SKILL.md` 或 `skill_guide.py` 若与实际子命令参数漂移，会导致 Agent 调用报错。
- 回退：通过自动化契约测试锁定文档索引与注册表一致性；本 task 仅涉及文档与契约测试，可单提交回退。

### 依赖与约束

- 依赖 `t0381`、`t0382`、`t0383`、`t0384`、`t0385` 全部完成，以便文档与契约测试基于最终落盘的全部 14 个站点精确对齐。
- 严格遵守仓库 Markdown 格式规范（`md_kx` / `md_format.py --check`）与无家目录绝对路径约束。

### Finalization 时更新的 blueprint

- `docs/blueprint/automation.md`：同步更新固化站点命令体系与 `SKILL.md` 演进闭环说明。
- `docs/specs/agent_executor.md`：登记本 task 并确认全部站点契约收敛完成。
