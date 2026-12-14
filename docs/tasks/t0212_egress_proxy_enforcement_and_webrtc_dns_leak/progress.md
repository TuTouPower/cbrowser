---
tid: "t0212"
slug: "egress_proxy_enforcement_and_webrtc_dns_leak"
title: "出口代理强制化与 WebRTC/DNS 泄漏闭环"
kind: "entry"
created_at: "2026-11-13T19:21:59+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: ""
note: "用户裁决收缩：没有配代理的环境用本机真实 IP 是预期行为，不是风险，该立论删除。配了代理但代理挂掉不得暴露真实 IP：已完成——NetworkPolicySpec 加 proxy_enforced，Supervisor 在有代理时把浏览器容器出口改为只放代理端点（尾部 DROP），代理不可达即全部断掉、直接报错，不回退真实 IP"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：f04293f；resolution=resolved；reason=用户裁决收缩：没有配代理的环境用本机真实 IP 是预期行为，不是风险，该立论删除。配了代理但代理挂掉不得暴露真实 IP：已完成——NetworkPolicySpec 加 proxy_enforced，Supervisor 在有代理时把浏览器容器出口改为只放代理端点（尾部 DROP），代理不可达即全部断掉、直接报错，不回退真实 IP；无代理环境保持本机出口。不需要 watchdog、srflx/QUIC/DNS 单独拦截那套花活。单测覆盖代理态 DROP 与无代理态保持本机出口。按裁决不做标签页/多人/跨环境剪贴板等无关范围
- 迁移来源：原 p078

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：用户裁决收缩：没有配代理的环境用本机真实 IP 是预期行为，不是风险，该立论删除。配了代理但代理挂掉不得暴露真实 IP：已完成——NetworkPolicySpec 加 proxy_enforced，Supervisor 在有代理时把浏览器容器出口改为只放代理端点（尾部 DROP），代理不可达即全部断掉、直接报错，不回退真实 IP（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p078` 已闭环（resolved）：用户裁决收缩：没有配代理的环境用本机真实 IP 是预期行为，不是风险，该立论删除。配了代理但代理挂掉不得暴露真实 IP：已完成——NetworkPolicySpec 加 proxy_enforced，Supervisor 在有代理时把浏览器容器出口改为只放代理端点（尾部 DROP），代理不可达即全部断掉、直接报错，不回退真实 IP

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p078 迁移
