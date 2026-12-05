# 002 全面切换为 Selkies 2.1.0 WebRTC 架构并移除 VNC/RFB（2026-10-26）

> **治理状态（2026-12-05 核定）**：`Superseded`（VNC/RFB 退役结论保留；Selkies WebRTC 方案先后经 [ADR 022](20261105_selkies_2_2_1.md) 升级并最终由 [ADR 053](20261205_single_core_cbsf_http_architecture.md) 原生 `CBSF/CBAU` 表面流替代）

- 背景：原系统采用 noVNC + KasmVNC 链路，后端需维护复杂的 RFB 消息解析、过滤与剪贴板转换逻辑，延迟高且维护负担重。
- 选项：
    1. 优化现存 noVNC/RFB 实现并继续维护兼容层。
    2. 固定官方 Selkies 2.1.0 发布版本，采用纯 WebRTC + ICE/TURN 传输。
- 结论：采用选项 2。移除全部旧 RFB/VNC 兼容层代码，画面低延迟编码与媒体传输由成熟 WebRTC 框架托管。
- 替代：无
