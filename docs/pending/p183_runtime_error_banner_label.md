---
pid: "p183"
slug: "runtime_error_banner_label"
status: "closed"
resolution: "transferred"
reason: "2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending"
fix_ref: "t118"
---
# p183 全局运行时错误横幅仍使用“运行时协调错误”文案

- 来源：2026-11-30 最近 10 天 commit 合并审阅（t112/t115）
- 内容：`src/frontend/src/app/AppLayout.tsx:299` 的全局横幅仍调用 i18n 键 `runtimeCoordinatorError`（中文「运行时协调错误：{error}」）。t112 已删除协调器命令 RPC 与时序失败上报，t115 的错误来源变成运行时的权威失败事件/业务收敛超时；继续称“协调错误”会让用户误判故障层级。建议更名/改文案为运行启动失败或运行时错误，并同步 en/zh 与相关组件测试；确认若有外部文案契约需保留旧键另议。
- 处理：t118；resolution=transferred；reason=2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending
