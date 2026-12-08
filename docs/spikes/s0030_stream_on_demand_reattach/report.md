---
slug: "stream_on_demand_reattach"
status: "completed"
sid: "s0030"
created_at: "2026-11-28T13:07:33+08:00"
created_at_source: "git-backfill"
---

# Spike s0030：按需 Stream 停止重建后复用浏览器通道与首帧时延

- 关联：t0113（UNVERIFIED-BLOCKING 契约）
- 日期：2026-11-28
- 状态：completed
- 方法：在已部署真实栈（production compose，6 套空闲 Profile）上对 Profile `0084`（`e2d42b01-1ad2-407e-a603-f906c4e573dc`）做幂等 spike：保持 browser 容器不动，删除其 stream 容器，观察 Supervisor 自愈重建，并用官方 Chrome viewer 测量重连首帧。

## 结论

- 决定：是，按需 Stream 可行：stream 是无状态可替换媒体层；停止并重建后复用同一 browser 的 X11/Pulse/IPC 通道，实例身份稳定，重连首帧在约定阈值内。t0113 的按需媒体层方案不须改为常驻兜底。

## 证据

### 通道复用（复现 1）

- 基线：browser CID `f5e910f5…`，Xvfb PID 16、PulseAudio PID 13、`/tmp/.X11-unix/X99` inode `66436782`。
- 删除 stream 后 6s，Supervisor 自愈重建新 stream CID `2b8319fa…`。
- 重建后：`IpcMode=container:f5e910f5…`（仍指向同一 browser），5 项挂载全部为 `:ro`（X99 / Xauthority / pulse / secret / selkies_credentials），`CBROWSER_RUNTIME_INSTANCE_ID=inst_b28fbb90f4f7`（与基线一致）。
- browser 侧 Xvfb/Pulse PID 与 X99 inode 均未变化 → 图形/音频通道由 browser 持有，stream 只读挂载，删 stream 不影响。
- bridge 身份连续（hostname 沿用 browser），agent 12s 内重新注册（`StreamAgent registered with Gateway`）。
- transport 经 `registration_recovery_grace` 后到达 `ready`。

### 首帧时延（两块独立计时）

- 全新 viewer 导航（含 headless Chrome 页面加载）到首帧：4.45s / 6.65s（两个样本）。
- **重连场景（保持 viewer 打开 → 删除 stream → 自愈重建 → 同一 viewer 重连）**：stream 重建 2.64s，重连首帧 **2.93s**（删除到 framesDecoded>0）。低于 t0019 的 ≤5s 基线。

### 隔离复核

- 新 stream 可读 X99/Xauthority/Pulse（预期），`no_docker_sock`（边界检查未放宽）。
- 5 项凭据 `:ro` 挂载未变，IpcMode 仍绑定原 browser CID，无跨 Profile 通道暴露。

## 口径与限制

- 主证据来自已部署 production 栈的实时自愈路径（与 t0113 新增的「空闲销毁 + 首连拉起」共用同一重建执行体 `_replace_stream_only`），首帧计时样本量小（1 个重连样本 + 2 个导航样本）；判定为「可行但有样本量限制」，不冒充严格 P95 性能承诺。
- 精确验证点：实例身份不变、IPC/挂载不变、重连首帧 ≤5s。首连拉起（尚无 stream 时的首次 viewer 请求）与重连路径同构，但 t0113 实施时仍须以 E2E 覆盖首次拉起场景。
- 测量脚本：`code/measure_first_frame.py`、`code/measure_reconnect.py`。

## 后续

- 回填 t0113 `task.md` 的 UNVERIFIED-BLOCKING 为已核实结论（含首帧时延与隔离复核判定）。
- 结论沉淀至 `d0056`：[`d0056_stream_on_demand_reattach_feasible.md`](../../findings/d0056_stream_on_demand_reattach_feasible.md)。
- 后续 task：t0113（t0113 实施时保留 spike 证据：`IpcMode` 绑定、挂载 ro、instance 稳定、首帧阈值断言，并已补齐首连拉起 E2E）。
