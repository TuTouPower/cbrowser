# 005 不在 Python API 中逐帧转发媒体数据（2026-10-26）

> **治理状态（2026-12-05 核定）**：`Superseded`（已被 [ADR 053](20261205_single_core_cbsf_http_architecture.md) 替代：现行单核架构采用零 Base64 二进制 `CBSF/CBAU` 脏矩形表面流取代早期逐帧 RFB 与多容器 WebRTC）

- 背景：旧架构通过 FastAPI WebSocket 逐帧处理 RFB 图像与剪贴板二进制，高并发时 CPU 负载极高。
- 选项：
    1. 继续由 Python 后端代理媒体流。
    2. WebRTC 媒体流直接在客户端与运行时容器/TURN 之间直连，API 仅负责信令交换与短期鉴权。
- 结论：采用选项 2。API 脱离媒体流转发路径，保障高并发下的性能与稳定性。
- 替代：无
