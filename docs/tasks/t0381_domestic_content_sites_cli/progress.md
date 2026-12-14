---
tid: "t0381"
slug: "domestic_content_sites_cli"
title: "固化国内内容平台站点 CLI（抖音、哔哩哔哩、知乎）"
kind: "entry"
created_at: "2026-12-13T17:52:58+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0381_domestic_content_sites_cli"
worktree: ""
review_level: "full"
review_limit: "10"
verify_limit: "10"
diff_anchor: "9da351b1f64b352d061455f18628bae58a03d9e7"
spec_source_sha: "563591870544eee124c688c8170236caff858688"
depends_on: "t0380"
conflicts_with: "t0382,t0383,t0384,t0385"
spec: "agent_executor"
note: "budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（R5 末轮残余 f0022/f0023 已修，需追加复审轮次收尾）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 落点：`sites/douyin.py`、`sites/bilibili.py`、`sites/zhihu.py` 注册进内置注册表；runtime 增补 snapshot/ref 交互与 `/exchange` 推送辅助供三站共用。
- [deploy] AC-0005 实测（脱敏记录）：在测试环境（选择器 `#96`）以工作树代码逐站运行只读命令，均返回 `ok:true` 结构化 JSON——douyin `status`（消费端/创作者中心均登录）与 `search`（首页列表非空，作品 ID 为完整字符串）；bilibili `status`（登录且 WBI 密钥可取得）与 `search`（结果非空）；zhihu `status`（登录）与 `hot`（热榜非空，19 位问题 ID 保留为字符串）。该环境绑定宿主机系统代理，故实测显式传入 `--allow-network-policy-mismatch`；生产代码无任何环境名硬编码（grep 核对）。未执行任何写操作、未改动该环境配置。
- 抖音搜索实测中发现骨架 `<li>` 先于视频锚点渲染：等待条件收紧为「scroll-list 内存在视频锚点」后列表稳定非空。
- 2026-12-13T19:47:27+08:00 | budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（R5 末轮残余 f0022/f0023 已修，需追加复审轮次收尾）

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 8 (2026-12-13T20:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0381_code_f0001|critical|已修|dm-send peer 未命中拒止且零输入|sites/douyin.py \_dm_send|
|t0381_code_f0002|important|已修|知乎入口未命中与编辑器未出现均拒止|sites/zhihu.py \_click_entry_and_find_editor|
|t0381_code_f0003|important|已修|互动/发布回执改后置复检|sites/douyin.py; sites/zhihu.py|
|t0381_code_f0004|important|已修|find_ref 精确优先+交互限制+exclude_text|sites/runtime.py find_ref_in|
|t0381_code_f0005|important|已修|status 登录判据改 passport_csrf_token+login_time|sites/douyin.py \_status|
|t0381_code_f0006|important|已修|publish 门禁前置于推送/输入副作用之前|sites/douyin.py \_upload; sites/zhihu.py \_write_article|
|t0381_code_f0007|minor|已修|清洗仅签名、None 跳过、缺 cid 抛 invalid_params|sites/bilibili.py encode_query/sign_wbi/\_api|
|t0381_code_f0008|minor|已修|creator-works 恒回 scheduled_items 并注明映射|sites/douyin.py \_creator_works|
|t0381_code_f0009|minor|已修|child_count 简化为 rcount|sites/bilibili.py \_comments|
|t0381_code_f0010|important|已修|快照 attrs 白名单扩至 type/placeholder/contenteditable/testid/aria-pressed|agent_executor/refs.py \_display_attrs|
|t0381_code_f0011|important|已修|编辑器 diff 定位+关闭/落点复检（轮询）|sites/zhihu.py|
|t0381_code_f0012|important|已修|like/reply 残余误判收口（见 f0015/f0016 后续轮）|sites/douyin.py|
|t0381_code_f0013|important|已修|精确遍交互限制+peer 精确名定位|sites/runtime.py; sites/douyin.py|
|t0381_code_f0014|important|已修|编辑器改 backend_node_id 稳定身份 diff|agent_executor/session.py 快照输出; sites/zhihu.py|
|t0381_code_f0015|important|已修|like 锚定被点节点身份、token 化 pressed 判定|sites/douyin.py \_like|
|t0381_code_f0016|important|已修|copy 提交验证改增量+清空双条件（见 f0020）|sites/runtime.py verify_text_submitted|
|t0381_code_f0017|important|已修|cid 容器区间锚定回复按钮（见 f0021）|sites/douyin.py \_reply_comment|
|t0381_code_f0018|important|已修|关闭复检改有界轮询|sites/zhihu.py \_verify_editor_closed|
|t0381_code_f0019|important|已修|like 同快照锚定+pressed 轮询、身份未命中不回退|sites/douyin.py \_like|
|t0381_code_f0020|important|已修|pre_body 增量+锚定清空+轮询|sites/runtime.py verify_text_submitted|
|t0381_code_f0021|important|已修|cid 子树内按钮+线程编辑器身份差分|sites/douyin.py \_reply_comment|
|t0381_code_f0022|important|已修|验证改全量正文计数（非 2000 窗）|sites/runtime.py full_body_text|
|t0381_code_f0023|minor|已修|选择器未命中视为已卸载清空|sites/runtime.py editor_node_cleared|
|t0381_test_f0001|important|已修|WBI 固定向量常量锁表|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0002|important|已修|[deploy] 脱敏实测记录入 progress|progress.md 实施笔记|
|t0381_test_f0003|important|已修|三站 schema CLI 全等断言|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0004|minor|已修|精确动作集+view handler+字幕 w_rid 复算|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0005|minor|已修|抖音风控/ai-summary/Comment v5 handler 用例|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0006|minor|已修|schema 子集改全等断言|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0007|minor|已修|verify_check/空体分支用例|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0008|minor|已修|verify_check signal 断言|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0009|minor|已修|编辑器缺席负例含预存评论框|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0010|minor|已修|pin 配图正/负分支与 comment 正/负用例|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0011|minor|已修|like 静态首序/dm-read 负向/reply 正向锁定|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0012|minor|已修|positional 落点精确 ref 断言|tests/unit/test_t0381_domestic_content_sites.py|
|t0381_test_f0013|important|已修|fake 切片忠实截断body[:2000]|tests/unit/test_t0381_domestic_content_sites.py FakeSession|
|t0381_test_f0014|minor|已修|fake JSON 解码选择器并应用三元字面量|tests/unit/test_t0381_domestic_content_sites.py FakeSession|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`tests/unit/test_t0381_domestic_content_sites.py` 53 项全绿（含 WBI 固定向量、真实 build_snapshot attrs 契约、positional-refs 编辑器差分、延迟关闭/渲染、服务端拒收、cid 容器锚定、长页窗外计数、selector-miss 卸载），全量 unit 套件同步回归全绿；既有 executor 测试无回归。
- 黑盒：[deploy] AC-0005 已在测试环境（选择器 `#96`，显式 `--allow-network-policy-mismatch`，未改其配置）实测 douyin status/search、bilibili status/search、zhihu status/hot 只读命令均返回 ok 结构化 JSON（详见实施笔记脱敏记录）；未执行任何真实写操作。
- review：Round 8 双轴 PASS（code/test 均 PASS、review_scope=ok、AC 全 TICK-VALID，AC-0005 trust_prior），37 条 finding 全部已修，零遗留；review/verify 上限经用户批准由 5 改 10。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 固化 douyin（18 动作）、bilibili（13 只读动作，WBI 签名）、zhihu（13 动作）三站适配器并注册内置：同源签名复用、首页预热、SSR/API 提取、64 位 ID 保真、风控熔断、确认门禁、默认草稿与后置复检齐备；runtime 增补 snapshot 交互/稳定身份/提交验证，refs 快照 attrs 白名单与 session 稳定身份输出同步扩展供后续站点复用。

### 长期文档闭环

- specs_index: `docs/specs/agent_executor.md` front matter tasks 已登记 t0381，并新增内置站点适配器（t0381）契约条目；无正式 spike。
