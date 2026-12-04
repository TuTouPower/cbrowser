---
pid: "p193"
slug: "single_core_remote_audio_stream"
status: "todo"
---
# p193 单核架构远程浏览器音频流回传缺失

- 来源：用户提出（单核架构重构后功能对账）
- 内容：单核 Zygote 沙箱当前通过原生 `CBSF` 脏矩形通道传输画面与键鼠/IME 输入，不含远程浏览器音频流回传，前端会话工具栏静音/声音控制暂无底层音频轨道；需在后续为单核沙箱补齐音频采集（PulseAudio/PipeWire null-sink）与低延迟音频流通道。当前优先恢复原版前端界面并完成方案 A，因此延后处理。
- 处理：未开
