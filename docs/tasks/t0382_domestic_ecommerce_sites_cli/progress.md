---
tid: "t0382"
slug: "domestic_ecommerce_sites_cli"
title: "固化国内电商平台站点 CLI（闲鱼、淘宝天猫、京东）"
kind: "entry"
created_at: "2026-12-13T17:52:59+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0382_domestic_ecommerce_sites_cli"
worktree: ""
review_level: "full"
review_limit: "10"
verify_limit: "10"
diff_anchor: "4ca548133fa3eb6b0ca918b46420a0ae092dfa6c"
spec_source_sha: "563591870544eee124c688c8170236caff858688"
depends_on: "t0380"
conflicts_with: "t0381,t0383,t0384,t0385"
spec: "agent_executor"
note: "budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（队列统一偏好）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-13T20:27:16+08:00 | budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（队列统一偏好）
- 落点：`sites/xianyu.py`、`sites/taobao.py`、`sites/jd.py` 注册内置；runtime 增补按 URL 接管页与等待新窗口辅助。
- [deploy] AC-0005 实测（脱敏记录）：测试环境（选择器 `#96`，显式 `--allow-network-policy-mismatch`，未改其配置）只读运行均 `ok:true`——xianyu `status` 登录、`search` 走 MTOP 返回真实商品（标题/价格/城市非空；实测修正解析层级为 `item.main.clickParam.args` 与 `item.main.exContent`）、`detail` 返回结构化详情文本；taobao `status` 登录、`search` 经首页预热页内跳转返回真实商品列表（标题/价格/销量/店铺非空，`data-spm-act-id` 兜底在解析层）、`detail` 返回标题/店铺/价格/SKU；jd `status` 登录、`search` 返回真实 SKU 列表、`detail` 返回结构化结果（实时价接口无有效值时 DOM 回退）。未执行加购/发送/发布等写操作，生产代码无 `173` 硬编码。实测另发现纯数字 CLI 参数被转 int 致 string schema 拒绝，已在 validate_params 层修复（数值转回字符串）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 7 (2026-12-13T21:20:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0382_code_f0001|critical|已修|cs-send 按 pid/item 唯一锚定领养，歧义拒发|sites/jd.py \_cs_send; sites/taobao.py \_cs_send|
|t0382_code_f0002|important|已修|cs-open 领养新窗后核验 passport/host 才报 opened|sites/jd.py \_cs_open; sites/taobao.py \_cs_open|
|t0382_code_f0003|important|已修|cart-add 点击前短语计数基线+增长复检|sites/taobao.py \_cart_add|
|t0382_code_f0004|important|已修|search/detail 等待与提取后双复检风控|sites/taobao.py \_assert_no_risk|
|t0382_code_f0005|important|已修|rates URL 经 urlencode 构造、JS 字面量 json.dumps|sites/taobao.py \_rates|
|t0382_code_f0006|important|已修|status 需登录正证据（cookie/DOM）且等渲染|sites/xianyu.py \_status|
|t0382_code_f0007|important|已修|im-send 无 peer/item 锚点拒发、回执带 peer|sites/xianyu.py \_im_send|
|t0382_code_f0008|minor|已修|发送按钮唯一精确校验、textbox 唯一性|sites/runtime.py locate_unique_textbox|
|t0382_code_f0009|minor|已修|补 detail shop/location、jd 参数值/图文兜底、im-read 商品卡、cs-read 帧回退|三站适配器|
|t0382_code_f0010|minor|已修|cs-read 无面板拒读不领养任意页|sites/taobao.py \_cs_read|
|t0382_code_f0011|minor|已修|jd 实时价失败走 DOM 价格回退|sites/jd.py \_detail|
|t0382_code_f0012|minor|已修|删除闲鱼 im-send 死变量|sites/xianyu.py|
|t0382_code_f0013|important|已修|面板路径核验当前页 item 锚定否则重锚开窗|sites/taobao.py \_cs_send|
|t0382_code_f0014|important|已修|\_m_h5_tk 移出登录标记|sites/xianyu.py \_status|
|t0382_code_f0015|minor|已修|cs-open 新窗须 wangwang host（见 f0018/f0021）|sites/taobao.py \_cs_open|
|t0382_code_f0016|minor|已修|iframe 回退仅收消息 role 白名单|sites/taobao.py \_cs_read|
|t0382_code_f0017|important|已修|重锚 in_page_panel 复验锚定后原地发送|sites/taobao.py \_cs_send|
|t0382_code_f0018|minor|已修|host 校验先于领养|sites/taobao.py \_cs_open|
|t0382_code_f0019|minor|已修|iframe 排除扩充控件 role 与 chrome 名（见 f0020）|sites/taobao.py \_cs_read|
|t0382_code_f0020|minor|遗留|未见过的 static chrome 仍穿透，只读噪声已转 follow-up|t0387|
|t0382_code_f0021|important|已修|数值参数转字符串 coercion|sites/registry.py validate_params|
|t0382_code_f0022|important|已修|wangwang 精确 host+键作用域锚定|sites/taobao.py \_wangwang_matches|
|t0382_code_f0023|minor|已修|键作用域等值（note=222 不锚定）|sites/taobao.py \_wangwang_matches|
|t0382_code_f0024|minor|已修|JD passport/jdcs 改 hostname 精确判|sites/jd.py \_host_of|
|t0382_test_f0001|important|已修|三站字面动作集等值断言|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0002|important|已修|闲鱼 detail MTOP/DOM 双路 handler 用例|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0003|important|已修|im-send 不上屏负例|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0004|important|已修|publish 草稿/门禁/正向三路|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0005|important|已修|taobao detail 预热序断言|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0006|important|已修|三写动作 CLI 门禁零副作用|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0007|important|已修|jd 重试上限 \[[],[],[row]\] 钉死|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0008|important|已修|jd cs-open 新窗/passport 用例|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0009|important|已修|deploy 证据补三站 detail|progress.md 实施笔记|
|t0382_test_f0010|minor|已修|risk 三选择器逐个断言|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0011|minor|已修|rates 转义/toast 基线/DOM 回退等补测|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0012|minor|已修|risk 选择器广度（见 f0019）|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0013|minor|已修|im-list/im-read/open-chat handler 用例|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0014|minor|已修|im-send 异文本尾行负例|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0015|minor|已修|risk 选择器逐个熔断断言|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0016|minor|已修|jd/taobao status 与 handler 覆盖补齐（见 f0020 续）|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0017|minor|已修|iframe 三判据独立区分|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0018|minor|已修|button-role 消息名节点钉住 role 判据|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0019|minor|已修|risk 选择器广度断言|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0020|minor|已修|jd 四 handler 与 taobao status 入测（见 f0025）|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0021|minor|已修|面板复检序列与 adopt-not-called 断言|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0022|minor|已修|search 层风险不重试计数|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0023|minor|已修|jd/taobao status 正负与失败分支补测（见 f0025）|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0024|minor|已修|warmup 层风险不重试计数|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0025|minor|已修|jd gate 失败/字段/status conjunct 补测（余项见 f0028）|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0026|minor|已修|wangwang seller/tmall 分支断言（path 段见 f0029）|tests/unit/test_t0382_domestic_ecommerce_sites.py|
|t0382_test_f0027|minor|遗留|spm JS 仅 node stub 探针跑过，Python harness 未执行，转 follow-up|t0387|
|t0382_test_f0028|minor|遗留|单 conjunct 变异残留（status/cart 分支）转 follow-up 防镀金|t0387|
|t0382_test_f0029|minor|遗留|wangwang path-segment 锚分支无测转 follow-up|t0387|
|t0382_test_f0030|minor|遗留|spm JS harness 缺口转 follow-up（与 f0027 同源）|t0387|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`tests/unit/test_t0382_domestic_ecommerce_sites.py` 42 项全绿（MTOP 双路、淘宝预热序、京东重试/实时价/passport、cs 锚定与门禁零副作用、toast 基线、长页计数），全量 unit 套件同步回归全绿。
- 黑盒：[deploy] AC-0005 已在测试环境（选择器 `#96`，显式 `--allow-network-policy-mismatch`，未改其配置）实测三站 status/search/detail 只读命令均 ok（详见实施笔记脱敏记录）；未执行加购/发送/发布等写操作。
- review：Round 7 双轴 PASS（code/test 均 PASS、review_scope=ok、AC 全 TICK-VALID，AC-0005 trust_prior）；54 条 finding 中 50 条已修、4 条 minor 遗留（code f0020、test f0027/f0028/f0029/f0030 归并）转新草稿 t0387；review/verify 上限经用户批准为 10。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 固化 xianyu（8 动作）、taobao（8 动作）、jd（8 动作）三站适配器并注册内置：闲鱼 MTOP 优先 + DOM 回退与 IM 复检、淘宝首页预热页内跳转与 JSONP 评价及客服锚定、京东冷启动单次重试/实时价过滤/High-rate 图与咚咚 passport 熔断齐备；runtime 增补按 URL 唯一领养与唯一 textbox 定位，validate_params 修复纯数字 ID 字符串 coercion。

### 长期文档闭环

- specs_index: `docs/specs/agent_executor.md` front matter tasks 已登记 t0382，并新增内置电商站点适配器（t0382）契约条目；无正式 spike。
