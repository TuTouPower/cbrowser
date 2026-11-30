---
tid: "t117"
slug: "runtime_convergence_and_idle_lifecycle_root_fix"
title: "运行时收敛与空闲生命周期根因修复：按需 Stream、消费者释放、预览投递与意图栅栏"
status: "backlog"
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
note: "来源：2026-11-30 最近 10 天 commit 合并审阅（t094–t116）的 P1 生命周期问题；按开发铁律合并为单一根因修复面"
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
|1. 手动启动优先缺成功分支|成立|AC-006 改为三分支：同权威代次且满足空闲阈值允许 idle_sleep；缺失/陈旧代次 HTTP 200 no-op 且不改状态；新 manual start/stop 胜过旧休眠决策；补在途消费者、旧 wake、重启后计时起点与 wake 代次。保留公开 202 契约。|task.md AC-006、测试策略|
|2. 零消费者/未知/迟到消息未区分|成立|AC-001 要求 Gateway 零 Viewer 证明（无 active socket/握手/前后台观看者），以实例/事件围栏接受；503/timeout/投递失败/Gateway 重启不算零；迟到释放/轮询不得清新闻；增加双 Viewer、最后释放失败、旧事件晚到、Gateway 重启断言。|task.md AC-001、AC-007、测试策略|
|3. 预算扣减与拓扑修复结算未定义|成立|AC-002 明确启动尝试扣额度、拓扑修复和空闲回收不单独扣额度、并发入口共享额度、退避后无需重启续跑；保留 Gateway 瞬断宽限与协议拒绝；要求首次带需求/always-on/停机清理归属在实现笔记中明确并测试。|task.md AC-002、依赖与约束|
|4. 无需求修网与首帧量纲未验收|成立|AC-003 增加无 Viewer 时下一次扫描（≤30s）修复媒体拓扑且不拉起 Stream、不重启 Browser；AC-004 明确三组时延：按需首帧中位数 ≤5.0s、唤醒全链路中位数 ≤15.0s、故障注入端到端单次 ≤20.0s；要求证明故障真实发生、固定端点、Stream 单次创建、Browser PID 不变、framesDecoded。|task.md AC-003、AC-004、测试策略、有意不测|
|5. 策略与订阅混为一体|成立|拆为持久策略与有限期订阅：AC-005 规定 DB+实例绑定 policy 文件为权威，API 重启/落盘失败/投递过期/旧 epoch 分别收敛；订阅兴趣不跨 API 重启假定有效，Supervisor 按绝对租约到期清除，最后观察者释放/过期归零，合法新请求重建；补关闭清帧、旧事件不复活、多观察者释放聚合。|task.md 范围、AC-005、Finalization|
|跨 1. 串行约束文字互相抵触|成立|删除“core.py/profile_service.py 之外”的错误表述；明确两 task 不同 worktree 串行，t118 已登记 `conflicts_with=t117`，该边是对称冲突提示而非硬依赖；t117 无硬依赖。|task.md 依赖与约束|
|跨 2. 门禁/场景/文档闭环落点|成立|`[deploy]` 移到 AC-004 前；AC-008 只保留行为回归，具体门禁命令放入测试策略；AC-004 真实栈证据单独归属；已知 t095 并行 flake 由 t118 AC-006 修复，t117 命中时单跑复核并留证，不吞掉其它失败；Finalization 增加 `webrtc_remote_display.md` 并明确以现行 Docker 媒体网形状/后续生效约定为准。|task.md AC-004、AC-008、测试策略、Finalization|

未发现不成立项。上述修订不改变 task 的 backlog 状态，不构成实现或验收。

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
