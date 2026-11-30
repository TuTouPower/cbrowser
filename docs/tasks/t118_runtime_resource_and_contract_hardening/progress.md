---
tid: "t118"
slug: "runtime_resource_and_contract_hardening"
title: "运行时长生命周期资源与契约收口：缓存、探测配额、观测终止、操作日志与门禁稳定性"
status: "backlog"
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: "t117"
note: "来源：2026-11-30 最近 10 天 commit 合并审阅的 P2/P3 资源、测试与部署契约问题；避免按单点补丁拆碎"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

无

## 规格审阅修订（2026-11-30）

审阅文件：`/tmp/codex_review_t117_t118.txt`。本次只修订规格，未修改代码、未执行 task/门禁/复现脚本。

|审阅项|结论|处置|落点|
|---|---|---|---|
|1. 部署测试漏实际唤醒等待|成立|AC-007 列出五项变量及单位/默认值/消费服务：`STREAM_ON_DEMAND=1`、`IDLE_SLEEP=1`、`IDLE_SLEEP_THRESHOLD=900s`、`STREAM_IDLE_GRACE_SEC=30s`、`WAKE_TIMEOUT_SEC=45s`；唤醒超时统一为一个值，由 API 自动化等待与 Supervisor 需求保留共同消费；测试不设值、显式开关、非默认值及实际消费；正式 release 固定、回退取目标 release 值，并在 `.env.example` 记录。|task.md AC-007、测试策略、Finalization|
|2. 探测归属/队列容量/终态规则未定义|成立|AC-003 明确自动与作业共享并发上限、在途/排队上界、过载结果和受理承诺；AC-004 明确 pending 在完成/失败/超时/重启/排队拒绝后的终态，历史仅追加，旧端点/旧凭据晚到结果不覆盖新观测，collection/单条解除 pending 且可重测。非范围允许内部存储/迁移承载探测身份，但不改用户可见语义。|task.md 范围、非范围、AC-003、AC-004|
|3. 操作日志缺保留上界与过期重放契约|成立|AC-005 要求配置 Profile/全局上界，保留期内同 operation 同结果，保留期外旧请求不得触碰新实例，只能得到与权威观测一致的过期/no-op 结果；区分内部 idle_sleep/reconcile stop 与用户可重放操作，覆盖超上界、同 ID 异请求、停机恢复、跨重启。|task.md AC-005、Finalization|
|4. Reader 在途查询时替换库|成立|AC-001 明确旧 Reader 在查询进行中不得提前关闭，旧查询结束后再关闭淘汰；新查询用新库；新库打开失败行为明确；缓存按配置路径有界，首次并发只构造一个有效 Reader。|task.md AC-001、测试策略|
|5. CDP 清理可用提前淘汰换有界|成立|AC-002 补同一活请求二次挑战、错误凭据重复挑战、跨 session 隔离、detach/destroy、迟到事件不复活的断言；清理需保护活跃请求；对固定 Chromium CDP 终态事件序列登记 `UNVERIFIED-SPIKE`，实施时以目标引擎验证锁定。|task.md AC-002、未知契约清单、测试策略|
|6. t095/横幅验收口径可再收紧|部分成立|t095 部分成立：改 AC-006 为受控阻塞/释放证明同时推进与超限排队，保留串行实现会失败的可证伪性，替换旧时序断言按测试退役规则留理由。横幅部分成立：改 AC-008 为按错误来源映射断言运行时失败/收敛超时呈现、新意图消失、传输异常不误入，不以禁用旧词为唯一断言。另核对该项引用的 p180 两份原始日志 `.scratch/review_10d/gates_unit.txt`、`t095_single.txt` 当前不存在，属于 pending 登记证据路径缺失；本次修订写域仅限两个 task 目录，不修改 pending，t118 实施时须重新留存证据，不能引用失效路径。|task.md AC-006、AC-008、测试策略；本 progress 留痕|
|跨 1. 串行约束与门禁归属|成立|t118 front matter 已登记 `conflicts_with=t117`，不新增硬依赖；两 task 不同 worktree 串行，t117 生命周期语义先稳定，t118 再做资源/契约收口；t117 的已知 t095 flake 由本 task AC-006 修复，t117 只按单跑复核记录，不把 flake 当作其行为回归。|task.md 依赖与约束、progress 留痕|
|跨 2. 门禁/场景/文档闭环落点|成立|AC-009 保留行为/回归，具体门禁命令放入测试策略并注明真实栈证据单独记录；Finalization 增加 `ui_design_system.md` 与 `blueprint/supervisor.md`，分别核对横幅文案与 stop operation 重放口径；真实栈整套 E2E 仍按 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 执行。|task.md AC-009、测试策略、Finalization|

未发现完全不成立项；第 6 项因原始证据路径缺失标记为部分成立并留痕。上述修订不改变 task 的 backlog 状态，不构成实现或验收。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t000_code_f001|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / pNNN / tid|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：待执行时填写
- 黑盒：待执行时填写
- review：待执行时填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
