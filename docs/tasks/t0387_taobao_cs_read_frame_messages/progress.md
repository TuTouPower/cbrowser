---
tid: "t0387"
slug: "taobao_cs_read_frame_messages"
title: "淘宝 cs-read 子帧消息容器作用域读取与站点 JS 覆盖补强"
kind: "bug"
created_at: "2026-12-13T21:31:47+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0387_taobao_cs_read_frame_messages"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "f489e780f62fca72e2f2ed544cbe45a9fd6f57a4"
spec_source_sha: "f489e780f62fca72e2f2ed544cbe45a9fd6f57a4"
depends_on: "t0382"
conflicts_with: ""
spec: "agent_executor"
note: "来源 t0382 遗留 minors：code f0020（cs-read iframe 回退硬编码控件名表，未见过的 static/generic chrome 仍穿透为消息）；test f0028（jd cart 无-sku 分支、jd status user/passport conjunct、taobao status tracknick/正文 conjunct 单删变异仍绿）；test f0029（wangwang path-segment 锚分支无测）；test f0030（taobao search spm 三层祖先 JS 无 Python harness 执行证据，建议固化 node stub DOM 单测）。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-14T05:27:51+08:00 | promoted: draft -> todo (review_level=single)
- 控制器新增 `ExecutorSession.extract_in_child_frames`：`Page.getFrameTree` 枚举子帧，逐帧 `Page.createIsolatedWorld` 取上下文后 `Runtime.evaluate`；单帧 `CdpError` 与 `exceptionDetails` 按帧跳过，`None` 结果不入列，主帧永不参与。
- `SiteContext.evaluate_in_child_frames` 透传该能力；`taobao._cs_read` 主帧为空时逐子帧复用 `_CS_MESSAGES_JS`，删除 `_message_roles` / `_control_names` 与快照回退，静态 chrome 不再进入消息列表。
- `jd._cart_list` 丢弃 `Id` / `skuId` 均缺失的条目，避免产生不可寻址的空 sku 行。
- 删除 `test_taobao_cs_read_iframe_filters_controls`（旧断言针对快照名称表语义，实现变更后整体失效；新语义由 `test_t0387_cs_read_frame_messages.py` 的容器读取用例覆盖），FakeSession 仅新增 `extract_in_child_frames`、`child_frame_texts`、`late_redirect_url` 三项桩能力，未改既有断言。
- AC-0003 按实测收敛：`jd` `status` 落在 `passport.jd.com` 时上游 `assert_no_risk` 先以 `login_wall` 熔断（`RiskBlockedError`），不会返回 `logged_in=false`，故 AC 改写为「熔断终止」并以该错误断言验证；`_status` 内的 host 判据保留为纵深防御。
- 变异探针（逐项施加后单跑对应用例并还原）：子帧读取置空、cart 跳过改恒假、`status` 删 user 判据、删 tracknick 正文判据、删 path-segment 判据、子帧枚举含主帧、容器选择器删 `message` 令牌，7 项全部 RED。
- Round 1 修复：用户确认 AC-0003 口径为「passport 落地即 `login_wall` 熔断」（2026-12-14 拍板）；`jd._wait_for_landing` 在等待落地时先识别 `passport.jd.com` 并直接进入风控门，消除直接落地退化为 `step_timeout` 的误导路径，用例改为直接落地断言（新变异：删除该分支 → RED）。
- Round 1 修复：`_CS_MESSAGES_JS` 跳过内含匹配容器的外层容器，避免嵌套重复计数；node stub DOM 改为树形并新增嵌套容器用例（新变异：删除跳过语句 → RED）。
- Round 1 修复：子帧求值跳过路径补 `logger.debug`；`Page.createIsolatedWorld` 以固定 `worldName` 调用，同一帧重复调用复用同一 world，故无需额外缓存。
- Round 1 修复：`unit` 门禁下限按用户确认提到实测 672；同步 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md`；修正可测试性声明中 AC 分组与实际验证层级。
- Round 2 修复：`passport.jd.com` 落地分支不再走通用风控检测，直接 `ctx.risk_error("login_wall", ...)`；真实 passport 首屏正文含「获取验证码」会被 `_RISK_PATTERNS` 顺序判成 `captcha`，用例正文加入该文案以钉住信号优先级（变异：回退通用检测 → RED）。
- Round 4 修复：补 `test_jd_status_pin_cookie_alone_marks_logged_in`，钉住 `has_pin_cookie=True` / `user=""` 的 pin-only 分支；`has_pin_cookie` 改常量 False 变异 RED。
- Round 3 修复：按 f0007 下沉落地轮询——`SiteContext.wait_for_host` 新增 `abort_hosts`（host → risk signal），`jd._open` 与 `jd._open_cs` 共用该实现，删除 `_wait_for_landing` 与 CS 专用轮询；变异（去掉 abort_hosts、去掉 runtime 分支）均 RED。
- Round 2 修复：子帧求值剩余静默分支（无 isolated world context、求值为 null）补齐 `logger.debug`；`executionContextId` 不做跨调用缓存——导航后上下文失效会引入悬空 context，且 `cs-read` 每动作仅一次子帧枚举，帧数有限。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-14T06:20:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0387_gen_f0001|important|已修|AC-0003 口径经用户 2026-12-14 拍板确认；`jd._wait_for_landing` 直接落地 `passport.jd.com` 即进入风控门给出 `login_wall`，不再退化为 `step_timeout`，用例改为直接落地断言（删该分支变异 RED）|`src/backend/cbrowser/agent_executor/sites/jd.py:66`；`tests/unit/test_t0387_cs_read_frame_messages.py:233`|
|t0387_gen_f0002|important|已修|`unit` 门禁下限按实测提到 672，fail-closed 可拦截用例静默消失|`scripts/check_gate_count.py:14`；`docs/blueprint/testing.md`|
|t0387_gen_f0003|minor|已修|容器 JS 跳过内含匹配容器的外层容器，嵌套消息只计一次；node stub DOM 改树形并加嵌套用例（删跳过语句变异 RED）|`src/backend/cbrowser/agent_executor/sites/taobao.py:364`；`tests/unit/test_t0387_cs_read_frame_messages.py:370`|
|t0387_gen_f0004|minor|已修|跳过帧补 `logger.debug`；「每次调用重建 isolated world」不成立——固定 `worldName` 调用按 CDP 语义复用同帧同一 world，缓存层无必要|`src/backend/cbrowser/agent_executor/session.py:848`|
|t0387_gen_f0005|minor|已修|可测试性声明按实际验证层级重写（AC-0002 为 handler 级 fake，非 node stub DOM）|`docs/tasks/t0387_taobao_cs_read_frame_messages/task.md`|

无 finding 时写“Round N 零 finding”。

### Round 2 (2026-12-14T07:05:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0387_gen_f0001|important|已修|passport 落地改为显式 `login_wall` 熔断，不再依赖通用风控顺序；用例正文含「获取验证码」，回退通用检测变异 RED|`src/backend/cbrowser/agent_executor/sites/jd.py:68`；`tests/unit/test_t0387_cs_read_frame_messages.py:233`|
|t0387_gen_f0004|minor|已修|四条跳过分支（CdpError、页面异常、无 context、null 值）全部有 `logger.debug`；world 缓存经评估不做：导航后 context 失效会引入悬空上下文，`cs-read` 每动作仅一次子帧枚举|`src/backend/cbrowser/agent_executor/session.py:848`|
|t0387_gen_f0006|important|已修|passport 分支直接 `risk_error("login_wall")`，避免 `captcha` 先命中；新增断言验证信号与真实登录页文案共存时的优先级|`src/backend/cbrowser/agent_executor/sites/jd.py:68`；`tests/unit/test_t0387_cs_read_frame_messages.py:233`|

### Round 3 (2026-12-14T07:45:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0387_gen_f0007|minor|已修|落地轮询统一到 `SiteContext.wait_for_host(abort_hosts=…)`：`jd._open`、`jd._open_cs` 共用，删除 `_wait_for_landing` 与 CS 专用循环，scheme 校验/超时文案随之统一；两处变异（去 abort_hosts、去 runtime 分支）均 RED|`src/backend/cbrowser/agent_executor/sites/runtime.py:724`；`src/backend/cbrowser/agent_executor/sites/jd.py:68`|

### Round 4 (2026-12-14T08:10:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0387_gen_f0008|minor|已修|新增 pin-only 用例断言 `logged_in` / `has_pin_cookie` / `user` 三字段；`has_pin_cookie` 改常量 False 变异 RED|`tests/unit/test_t0387_cs_read_frame_messages.py:233`|

### Round 5 (2026-12-14T08:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0387_gen_f0009|minor|撤回|下限是 fail-closed 地板而非精确计数，既有基线同样保留余量（e2e 8 vs 实测 13、frontend_test 837 vs 844）；本轮已将 unit 由 403 提升到当前实测前值 672，1 例余量与项目既有基线策略一致，逐轮把地板顶到实测值会与其余 suite 口径分叉|`scripts/check_gate_count.py:14`；`docs/blueprint/testing.md:66`|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`CBROWSER_RUN_E2E=1 scripts/run_gates.sh`（证据 `.scratch/gate_evidence`）全绿：protocol_drift_check、requirements_check、contract 417、unit 673（下限 672，与 e2e/frontend 一样保留余量）、integration 23、design_lint、design_check、frontend_test 844、frontend_build、e2e 13 均 exit 0，`manifest.json` `all_passed=true`。
- 黑盒：E2E 13 项真实 `cbrowser-core` + `cbrowser-zygote` 容器与 Chromium 用例通过（复用 `cbrowser-core:2.0.0` / `cbrowser-zygote:2.0.0` 交付镜像 sha 与 Linux 引擎、GeoIP 缓存），控制面、表面流、前端与导入面无回归。
- review：待 review 完成后填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- `cs-read` 在客服会话位于子 iframe 时按消息容器选择器逐帧读取文本，删除硬编码控件名称表与快照回退，静态 chrome 文案不再穿透为消息。
- 控制器新增子帧隔离 world 求值能力，单帧损坏按帧跳过，主帧结果不受影响。
- `jd cart-list` 丢弃无任何编号的条目，列表保持可寻址。
- 补齐 jd/taobao `status` 双判据、wangwang path-segment 锚定、spm 三层祖先 JS 与消息容器 JS 的真实执行回归，7 项变异探针全部 RED。

### 长期文档闭环

- specs_index：`docs/specs/agent_executor.md` front matter `tasks` 已登记 `t0387`，并补「内置电商客服读取子帧作用域与 JS 覆盖补强（t0387）」条目；无正式 spike，无 finding 引用，无 retired spec 变更。
