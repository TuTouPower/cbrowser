# Task spec

## 背景

- 现象：淘宝 cs-read 子 iframe 回退以硬编码控件名表过滤，未见过的 static/generic chrome 文本（如「在线客服咨询」「消息设置与通知」）仍穿透为消息；另有三处测试覆盖窄口（jd status 的 user/passport conjunct 与 cart 无-sku 分支、taobao status 的 tracknick/正文 conjunct、wangwang path-segment 锚分支无测、taobao 搜索 spm 三层祖先 JS 无 Python harness 执行证据，仅 node stub DOM 探针跑过）。
- 影响：仅 cs-read 只读回退路径的输出噪声（t0382 code f0020，minor，不阻断 PASS）；测试窄口为 t0382 test f0028/f0029/f0030（minor，行为经探针确认正确，缺交付回归锁）。
- 根因：快照节点无消息容器归属信号，静态 chrome 与真消息同为 static/generic role，只能靠名称表区分；spm 祖先回溯逻辑写在页面 JS 内，Python FakeSession 不执行 JS。
- 测试缺口：补容器作用域读取（按消息容器选择器在子帧内提取）替代名称表；固化 node stub DOM 单测执行 spm JS 六场景；补 jd/taobao status conjunct 与 wangwang path-segment 的参数化断言。
- 线索：t0382 review_test/review_code Round 5-7 的变异探针记录（`.scratch/` 副本已清理）。

## 契约区

### 范围

- 新增控制器级「子帧求值」能力：按 `Page.getFrameTree` 枚举页面子帧，逐帧以独立 world 执行给定 JS 并汇总各帧返回值；单帧失败按帧跳过，不影响其它帧与主帧。
- `taobao` `cs-read` 改为主帧容器读取优先、主帧为空时在子帧内复用同一消息容器选择器 JS 提取文本；删除 `_message_roles` / `_control_names` 名称表与快照回退路径。
- 补齐 t0382 遗留的变异逃逸测试：`jd` `status` 的 user / passport conjunct、`jd` `cart-list` 无 `Id` 条目跳过、`taobao` `status` 的 tracknick / 正文 conjunct、wangwang path-segment 锚分支、`taobao` 搜索 spm 三层祖先 JS 真实执行、消息容器 JS 真实执行。
- 同步门禁用例数基线（`scripts/check_gate_count.py` 与 `docs/blueprint/testing.md`）。

### 非范围

- 不改 `cs-open` / `cs-send` 的开窗、锚定、确认门禁与上屏复检逻辑。
- 不改 `xianyu`、`jd` 的客服读取实现与 `taobao` 搜索/详情/评价/加购解析分支。
- 不做真实淘宝账号客服会话窗的实机 DOM 验收（需登录账号与在席客服，列入「有意不测」）。
- 不新增站点、动作、CLI 参数或对外接口。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：客服会话仅在子 iframe 内渲染（主帧无消息容器）时，`cs-read` 返回各子帧消息容器内文本并按 DOM 顺序排列；容器外的静态 chrome 文本（含「在线客服咨询」「消息设置与通知」及任意新增文案）不进入 `messages`，结果不依赖任何硬编码控件名表。
- [x] AC-0002：主帧存在消息容器时，`cs-read` 只返回主帧容器文本，子帧读取结果不混入；主帧为空且子帧无消息容器时返回空列表，不抛异常。
- [x] AC-0003：`jd` `status` 在存在 `pin=` cookie 或页面存在用户信息元素任一成立时返回 `logged_in=true`，且 `has_pin_cookie` / `user` 如实反映单一判据；落在 `passport.jd.com` 时以风控熔断（`RiskBlockedError`，`signal=login_wall`）终止，不返回已登录结果。
- [x] AC-0004：`jd` `cart-list` 遇到缺 `Id` 的条目时跳过该条目，返回值中不含 sku 为空的行，其余正常条目字段保持原值。
- [x] AC-0005：`taobao` `status` 仅在存在 `tracknick=` cookie 且页面正文不含「亲，请登录」时返回 `logged_in=true`；仅缺 `tracknick` cookie 或仅正文含登录提示时均返回 `logged_in=false`。
- [x] AC-0006：wangwang 窗口锚定支持 path-segment 等值匹配：`https://wangwang.taobao.com/222/chat` 锚定 item `222`，不锚定 `1222`；非 wangwang host 的同类路径一律不锚定。
- [x] AC-0007：`taobao` 搜索卡片无 href `id` 时，spm 三层祖先回溯 JS 在 stub DOM 中被真实执行并取到 `item_id`：三层内命中取该值，超过三层不取，href `id` 优先于 spm，spm 值非 10 位以上纯数字时不取。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试（`pytest` 单测：AC-0001 由控制器层 fake CDP 验证子帧枚举与逐帧求值、并以 node stub DOM 执行容器 JS；AC-0002 由 handler 级 fake session 覆盖主帧优先与空结果；AC-0003 / 0004 / 0005 / 0006 由 handler 与纯函数级断言覆盖；AC-0007 由 node stub DOM 执行 spm JS；node 不可用时 node 组用例 skip）。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 来源：t0382 code f0020、test f0028 / f0029 / f0030（review_code / review_test Round 5-7）

### 有意不测

- 真实淘宝账号客服会话窗的实机 DOM：需登录账号、在席客服与真实会话记录，离线不可得；以 stub DOM 执行同一 JS 字面量替代，容器选择器集合沿用主帧既有 `[class*="message"] / [class*="msg-item"] / [class*="bubble"]`。
- 真实 jd/taobao 账户 cookie 组合：涉及真实账号凭据，不纳入自动化，改用 handler 级夹具注入 cookie 与正文。

### 测试策略

- **控制器与运行时（pytest 单测）**：以 fake CDP 覆盖 `Page.getFrameTree` 子帧枚举、`Page.createIsolatedWorld` 上下文获取与 `Runtime.evaluate` 带 `contextId` 求值；覆盖单帧异常按帧跳过、无子帧返回空列表。
- **站点适配器（pytest 单测）**：`cs-read` 主帧优先、子帧容器读取、无消息返回空列表三类分支；`jd` `status` 四象限与 passport 覆盖、`cart-list` 缺 `Id` 跳过；`taobao` `status` 双判据；wangwang path-segment 锚定参数化断言。
- **JS 真实执行（node stub DOM）**：`_CS_MESSAGES_JS` 在含消息容器与容器外 chrome 文本的 stub DOM 上只返回容器文本；`_SEARCH_DOM_JS` 覆盖 href-id 优先、三层内 spm 命中、超三层不取、非数字 spm 不取、无匹配返回空 `item_id` 五类分支。
- **门禁基线**：用例数变动同步 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` 的 `unit` 下限。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。容器选择器沿用主帧既有集合，不新增未经证实的站点契约；真实实机类名差异列入「有意不测」与风险。

### 风险与回退

- 风险：
    1. 真实客服子帧若以无语义 class 的容器渲染，容器选择器集合可能读空，`cs-read` 由「噪声输出」变为「空列表」；该退化方向为静默而非误报，符合只读路径安全取向。
    2. `Page.createIsolatedWorld` 需帧仍存活且 CDP 版本支持；帧被销毁时该帧求值失败，按帧跳过不影响其余帧与主帧。
    3. 新增用例使 `unit` 收集数下限失效，未同步 `check_gate_count.py` 会导致门禁误判漏跑。
- 回退：单提交回退本次变更，恢复快照回退与名称表路径。

### 依赖与约束

- `depends_on`：t0382（继承内置电商站点适配器与测试基线）。
- node 用于 JS 真实执行用例，缺失时 skip；门禁环境由 `.mise.toml` 固定 Node 提供。
- 遵循 `docs/blueprint/conventions.md` 第 4 节：生产代码零裸 `print`，测试不以断言弱化替代覆盖。
- 契约变更同步 `docs/specs/agent_executor.md`。

### Finalization 时更新的 blueprint

- `docs/specs/agent_executor.md`：更新内置电商站点适配器 `taobao` 段的 `cs-read` 描述（子帧容器作用域读取、去除名称表），并在 front matter `tasks` 清单登记 `t0387`。
- `docs/blueprint/architecture.md`：无（子帧求值属宿主 `agent_executor` 控制器内部能力，架构表未单列该模块）。
