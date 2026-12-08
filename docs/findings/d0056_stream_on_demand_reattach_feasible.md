---
did: "d0056"
slug: "stream_on_demand_reattach_feasible"
created_at: "2026-11-28T13:07:33+08:00"
created_at_source: "git-backfill"
---

# d0056 按需 Stream 停止重建可复用浏览器通道且重连首帧在阈值内

- 来源：s030 spike（真实 production compose 栈，Profile 0084）
- 结论：stream 是无状态可替换媒体层；停止/重建后复用同一 browser 的 X11/Pulse/IPC 通道，实例身份稳定，重连首帧 2.93s（删除到 framesDecoded>0），低于 ≤5s 阈值——t113 按需媒体层方案可行。
- 证据：删除 stream 后 6s 自愈重建；新 stream `IpcMode=container:<原 browser CID>`、5 项挂载全 `:ro`、`CBROWSER_RUNTIME_INSTANCE_ID=inst_b28fbb90f4f7` 不变；browser 侧 Xvfb/Pulse PID 与 X99 socket inode 不变；agent 12s 重新注册；隔离复核 `no_docker_sock`、无跨 Profile 通道暴露。测量脚本见 `docs/spikes/s0030_stream_on_demand_reattach/code/`。
- 影响：t113 的「空闲销毁 stream + 首连拉起」可复用现成 `_replace_stream_only` 重建执行体；无需常驻 stream 兜底。首连拉起（首次 viewer 请求触发）与重连同构，实施时仍须以 E2E 覆盖首次拉起。
- 现状：有效
