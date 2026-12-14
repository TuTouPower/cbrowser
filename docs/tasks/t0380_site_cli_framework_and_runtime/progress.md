---
tid: "t0380"
slug: "site_cli_framework_and_runtime"
title: "站点适配器框架、公共执行底座与 cbrowser-agent site CLI 入口"
kind: "entry"
created_at: "2026-12-13T17:52:57+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0380_site_cli_framework_and_runtime"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "563591870544eee124c688c8170236caff858688"
spec_source_sha: "563591870544eee124c688c8170236caff858688"
depends_on: ""
conflicts_with: ""
spec: "agent_executor"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 框架落点：`src/backend/cbrowser/agent_executor/sites/`（registry 类型化注册与外部目录覆写发现、runtime 公共底座、cli 分发），既有 `run` 模式与顶层遗留参数不变；内置具体站点为空注册表，由 t0381-t0385 填充。
- 设计要点：网络策略预检与真实 profile_id 解析在锁/会话之前统一执行（直连标志与覆盖开关均不绕过解析）；同源 fetch 生成 IIFE 并以词法扫描跳过 JSON 字符串字面量做大整数防截断；错误出口统一以种子+ctx 已注册秘密脱敏；CLI 默认接线 EnvCredentialProvider。
- 验证：`tests/unit/test_t0380_site_framework.py`（含 Node 真实执行生成 JS 的三路证据）与既有 `test_agent_executor_cli.py` 全绿；黑盒以工作树代码经 `python -m cbrowser.agent_executor.cli site list/info` 实测标准信封与退出码。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 4 (2026-12-13T19:00:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0380_code_f0001|important|已修|同源 fetch 改 IIFE 真实求值并补 Node 执行证据|sites/runtime.py build_same_origin_fetch_js|
|t0380_code_f0002|important|已修|直连标志不再绕过网络策略预检，仅显式覆盖开关放行|sites/cli.py \_run_site_command|
|t0380_code_f0003|important|已修|create_adapter/register 回调异常全包裹为 adapter_load_failed|sites/registry.py \_collect_from_module|
|t0380_code_f0004|important|已修|错误路径统一以种子+ctx 秘密脱敏|sites/cli.py \_error_exit|
|t0380_code_f0005|important|已修|锁键统一用解析后真实 profile_id|sites/cli.py \_run_site_command|
|t0380_code_f0006|minor|已修|CLI 默认接线 EnvCredentialProvider|sites/cli.py SiteContext|
|t0380_code_f0007|minor|已修|warmup 落点统一 assert_no_risk|sites/runtime.py warmup_then_navigate|
|t0380_code_f0008|minor|已修|Python/JS 双侧词法跳过字符串字面量|sites/runtime.py stringify_big_int_ids|
|t0380_code_f0009|minor|已修|序列化失败转 internal_error 信封|sites/cli.py|
|t0380_code_f0010|minor|已修|顶层兜底+锁 OSError+missing_token+循环安全脱敏|sites/cli.py; sites/runtime.py|
|t0380_code_f0011|minor|已修|token 文件 OSError 转 missing_token|sites/cli.py \_build_session|
|t0380_test_f0001|important|已修|原始空串/HTML 解析+Node 三路+大整数端到端断言|tests/unit/test_t0380_site_framework.py|
|t0380_test_f0002|important|已修|预热顺序与 dwell 耗时断言|tests/unit/test_t0380_site_framework.py|
|t0380_test_f0003|minor|已修|带 profile 键配置夹具仍断言拒绝且工厂零调用|tests/unit/test_t0380_site_framework.py|
|t0380_test_f0004|minor|已修|Turnstile 等信号+CLI 风控信封不重试断言|tests/unit/test_t0380_site_framework.py|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`tests/unit/test_t0380_site_framework.py` 与既有 `test_agent_executor_cli.py` 全绿（Round 4 复跑 41 passed），覆盖注册发现/临时覆写、显式 profile、网络预检、页面辅助、风控熔断、确认门禁、串行锁、0600 配置与脱敏；全量 unit 套件同步回归见实施笔记验证行。
- 黑盒：以工作树代码运行 `python -m cbrowser.agent_executor.cli site list`（ok 信封、退出 0）与 `site info nope`（site_not_found、退出 1）实测；真实站点页面行为由 t0381-t0385 的 [deploy] AC 承担，本 task 无具体站点。
- review：Round 4 双轴 PASS（code/test 均 PASS、review_scope=ok、AC 8/8 TICK-VALID），15 条 finding 全部已修，零遗留。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 新增 `cbrowser-agent site` 子命令族与类型化适配器框架及公共执行底座（网络预检、风控熔断、确认门禁、串行锁、页面等待/预热、IIDE 同源 fetch 防截断、0600 站点配置、凭据提供者与脱敏），外部适配器目录覆写可用；spec 与 blueprint 已同步登记本 task 与框架契约。

### 长期文档闭环

- specs_index: `docs/specs/agent_executor.md` front matter tasks 已登记 t0380，并新增第 5 节站点框架契约；`docs/blueprint/automation.md` 已补充 site 子命令族说明。
