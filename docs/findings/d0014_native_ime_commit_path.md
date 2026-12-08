---
did: "d0014"
slug: "native_ime_commit_path"
created_at: "2026-10-27T19:30:05+08:00"
created_at_source: "git-backfill"
---

# d0014 原生 composition 提交可经官方消息和 XTest 到达真实浏览器

- 来源：s009_native_ime_input / t001
- 结论：外部Chrome CDP原生composition/textInput经input channel co,end到真实CloakBrowser DOM，容器clipboard哨兵不变；不需要粘贴或写远端DOM模拟。
- 证据：独立五源真实重跑19.517秒exit0；主控标点/取消/Emoji严格结果包装再跑exit0，源和原始日志见s009/report.md。空白页也出现末尾compositionend.isTrusted=false且未观察到JS dispatchEvent；不采纳未经源码证实的Blink具体内部机制解释。
- 影响：t004/t007/t008可保留官方输入路径；等待实际连接并用ASCII正例/消息/远端DOM互证。少量CDPfixture不等于OS候选窗、1000次IME/clipboard、受控/富文本或双页长期验收。
- 补充：t004 的真实 Browser Runtime 接入暴露活跃 XKB 缓存与无名称 spare 重载问题，修复与更大范围实测见 d017；原 s009 少量提交通过不能推定任意长文本映射均正确。
- 现状：有效
