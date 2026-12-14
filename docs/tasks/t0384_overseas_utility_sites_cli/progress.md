---
tid: "t0384"
slug: "overseas_utility_sites_cli"
title: "固化海外账户与工具站点 CLI（VCC 虚拟卡、FlowerCloud）"
kind: "entry"
created_at: "2026-12-13T17:53:01+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0384_overseas_utility_sites_cli"
worktree: ""
review_level: "full"
review_limit: "10"
verify_limit: "10"
diff_anchor: "88efea4ad2af07116b80f73bc713e262ea6bdf8c"
spec_source_sha: "563591870544eee124c688c8170236caff858688"
depends_on: "t0380"
conflicts_with: "t0381,t0382,t0383,t0385"
spec: "agent_executor"
note: "budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（队列统一偏好）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-13T22:46:43+08:00 | budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（队列统一偏好）
- 落点：`sites/vcc.py`、`sites/flower.py` 注册内置（共 13 站）。
- [deploy] AC-0004 实测（脱敏记录）：条文指定测试环境 `173` 对应选择器 `#96`（profile_id `prf_9e90e24e8786`）。测试前核对原 `proxy_id=prx_03679b42d5ae`、`config_pending=false`；切换至海外代理 `17bac7a2-b4ca-470c-bb3a-a30562c61482` 并 restart 复核 `config_pending=false`——全程未用 `--allow-network-policy-mismatch`。只读运行均结构化回执：vcc `status` 返回 `logged_in:false`（该环境未登录 VCC）、`balance` 返回标准 `risk_blocked/login_wall` 熔断信封（业务码 10111 未登录映射）；flower `status` 返回 `logged_in:false`（登录表单存在）、`overview` 返回结构化概览（登录页文案，订阅链接脱敏）。测试后完整还原原 `proxy_id=prx_03679b42d5ae` 并 restart，复核 `config_pending=false`、running、proxy_id 与测试前一致。未执行任何开卡/充值/续费/重置等写操作，输出无订阅链接或凭据明文，生产代码无 `173` 硬编码。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 6 (2026-12-13T23:40:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0384_code_f0001|important|已修|mask_expiry/cvv wholesale 掩码|sites/vcc.py mask_expiry/mask_cvv|
|t0384_code_f0002|important|已修|登录业务码全映射 logged-out→login_wall|sites/vcc.py \_session_user/\_api|
|t0384_code_f0003|important|已修|\_api 直返 dict/list 内容|sites/vcc.py \_api|
|t0384_code_f0004|important|已修|overview/traffic 前置登录墙检查|sites/flower.py \_require_logged_in|
|t0384_code_f0005|important|已修|订阅 URL 全剥离含路径 token 形态|sites/flower.py strip_urls; sites/runtime.py|
|t0384_code_f0006|minor|已修|orders 列头敏感词+cell 形态脱敏|sites/vcc.py scrub_order_row|
|t0384_code_f0007|minor|已修|套餐标签按序匹配（名称：不残留）|sites/flower.py parse_traffic|
|t0384_code_f0008|minor|已修|Turnstile 通过信号改 token 域值|sites/vcc.py \_login|
|t0384_code_f0009|minor|已修|service_id 纯数字校验|sites/flower.py \_traffic|
|t0384_code_f0010|important|已修|路径订阅全剥离含 /clash/ 与裸路径|sites/flower.py strip_urls|
|t0384_code_f0011|minor|已修|\_api 登录类码统一 login_wall|sites/vcc.py \_api|
|t0384_code_f0012|minor|已修|parse_balance 非 dict 守卫|sites/vcc.py parse_balance|
|t0384_code_f0013|minor|已修|过期时间列头+Dec-29/年月形态掩码|sites/vcc.py scrub_order_row/scrub_order_cell|
|t0384_code_f0014|minor|已修|到期日期/重置日期标签形态|sites/flower.py parse_traffic|
|t0384_code_f0015|minor|已修|大写/协议相对/www/裸主机 URL 全剥|sites/flower.py strip_urls|
|t0384_code_f0016|minor|已修|过期时间列头分支+Dec-29/年月|sites/vcc.py scrub_order_row|
|t0384_code_f0017|minor|已修|裸 www/裸主机订阅形态剥离|sites/flower.py strip_urls|
|t0384_code_f0018|minor|已修|紧凑流量比 TLD 字母要求防误剥|sites/flower.py strip_urls|
|t0384_test_f0001|important|已修|plan 同行路径 token 脱敏判别|tests/unit/test_t0384_overseas_utility_sites.py|
|t0384_test_f0002|important|已修|VCC 登录成功+TOTP 分支+零明文断言|tests/unit/test_t0384_overseas_utility_sites.py|
|t0384_test_f0003|minor|已修|双站 policy/schema/profile 循环断言|tests/unit/test_t0384_overseas_utility_sites.py|
|t0384_test_f0004|minor|已修|reveal 门禁零副作用+handler 掩码断言|tests/unit/test_t0384_overseas_utility_sites.py|
|t0384_test_f0005|minor|已修|五类订单路由全覆盖|tests/unit/test_t0384_overseas_utility_sites.py|
|t0384_test_f0006|minor|已修|Cancelled 行/services 接线/配置域名|tests/unit/test_t0384_overseas_utility_sites.py|
|t0384_test_f0007|minor|已修|10111 隔离/notifications read/cards 翻页/status 重定向|tests/unit/test_t0384_overseas_utility_sites.py|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`tests/unit/test_t0384_overseas_utility_sites.py` 24 项全绿（掩码、揭示门禁零明文、五路由、Turnstile/TOTP、订阅全形态剥离、域名覆盖、登录墙映射），相邻站点套件同步回归全绿。
- 黑盒：[deploy] AC-0004 已按条文在 173（#96）切换海外代理实测（vcc/flower status 与登录墙熔断回执），测试后还原原代理并核验 `config_pending=false`（见实施笔记脱敏记录）；修复后登录映射离线回归覆盖，未在修复后重跑部署（同环境同口径）。
- review：Round 6 双轴 PASS（code/test 均 PASS、review_scope=ok、AC 全 TICK-VALID，AC-0004 trust_prior）；25 条 finding 全部已修，零遗留；review/verify 上限经用户批准为 10。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 固化 vcc（8 动作，资金只读+掩码+揭示双门）与 flower（5 动作，只读+订阅全剥离）两站适配器并注册内置：Turnstile/登录墙熔断、业务登录码映射、订单列头脱敏、域名可覆盖、无任何资金/重置/续费动作；共 13 个内置站点。

### 长期文档闭环

- specs_index: `docs/specs/agent_executor.md` front matter tasks 已登记 t0384，并新增内置海外工具站点适配器（t0384）契约条目；无正式 spike。
