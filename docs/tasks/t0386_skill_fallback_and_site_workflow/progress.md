---
tid: "t0386"
slug: "skill_fallback_and_site_workflow"
title: "升级 cbrowser-agent Skill 站点索引、临时目录容错闭环与经验沉淀工作流"
kind: "entry"
created_at: "2026-12-13T17:53:03+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0386_skill_fallback_and_site_workflow"
worktree: ""
review_level: "single"
review_limit: "10"
verify_limit: "10"
diff_anchor: "dc3ec6cabc06db6583e26b6e9e553abca8121d08"
spec_source_sha: "563591870544eee124c688c8170236caff858688"
depends_on: "t0381,t0382,t0383,t0384,t0385"
conflicts_with: ""
spec: "agent_executor"
note: "budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（队列统一偏好）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-14T01:19:33+08:00 | budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（队列统一偏好）
- 2026-12-14T01:25:08+08:00 | 实施：SKILL.md 新增 §3.4 固化站点命令契约（list/info/schema、显式 `--profile`、JSON 信封、确认/网络策略门禁、14 站索引）、§5.4「临时目录先执行再汇报」兜底闭环、§5.5「站点经验沉淀工作流」五步；内置 skill_guide 同步 §4/§5/§6。新增 `sites/flow.md`（模型/项目/生成/费用预检/放大找回/错误分类全量），其余 13 个子文档统一加「优先路径」固化命令提示；`sites/reddit.md` 固定环境名与实测环境名两处硬编码改显式 `--profile` 参数化约定。spec 与 blueprint/automation 同步 t0386 条目。
- 2026-12-14T01:25:08+08:00 | 验证：新增契约测试 `test_t0386_skill_site_contract.py` 7 例（14 站子文档与索引对齐、CLI list/schema 一致、双手册站点契约与兜底规则、子文档优先路径、无个人环境硬编码）全过；既有 SKILL 契约测试 2 例无回归；`scripts/run_gates.sh` 全量门禁通过（exit 0，含 contract/unit/integration/frontend 全套）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-14T01:37:23+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0386_gen_f0001|minor|已修|契约断言收紧：站点名反引号 token 匹配、flow schema 全集相等断言、全量文档 173 禁令|tests/unit/test_t0386_skill_site_contract.py|
|t0386_gen_f0002|minor|已修|models ActionDef 补 params_schema(project/project_id) 与文档/handler 对齐|src/backend/cbrowser/agent_executor/sites/flow.py|

### Round 2 (2026-12-14T01:37:23+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0386_gen_f0003|minor|已修|词界匹配残余（正文 manual flow 可命中 flow）改反引号 token 匹配；修复后全量门禁复跑通过再恢复打勾|tests/unit/test_t0386_skill_site_contract.py|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：契约测试 7 例通过；全量 `scripts/run_gates.sh` 通过（exit 0，修复后树复跑，含 contract/unit/integration/frontend）
- 黑盒：无真实部署面（纯文档/手册/契约测试同步），以门禁与契约测试为黑盒证据
- review：Round 1 PASS（2 minor 已修）；Round 2 PASS（新 minor 1 条已修）；待 Round 3 确认指纹与打勾一致性
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- SKILL.md 与内置手册同步 14 站 `site` 契约索引，新增临时目录兜底闭环与经验沉淀工作流章节
- 新增 `sites/flow.md`，13 个存量子文档加固化命令优先路径，reddit 个人环境硬编码清零改参数化约定
- 契约测试守护注册表 × SKILL.md × sites/ × site list/schema 一致性与无硬编码；spec 与 blueprint 同步闭环

### 长期文档闭环

- specs_index：`docs/specs/agent_executor.md` front matter `tasks` 已登记 t0386 并新增 t0386 条目；`docs/blueprint/automation.md` §3 已同步 14 站与兜底/沉淀机制
- 无 spike（本 task 无未知外部契约）
