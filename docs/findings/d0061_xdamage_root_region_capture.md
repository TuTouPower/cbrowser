---
did: "d0061"
slug: "xdamage_root_region_capture"
created_at: "2026-12-14T19:12:17+08:00"
---
# d0061 XDamage 根 damage 以根坐标上报子窗口绘制且时序可按先 Subtract 后读屏实现区域采集

- 来源：s0034 spike，2026-12-14，真实 zygote 容器 Xvfb :99（1920×1080，libxdamage 1.1.6）。
- 结论：单个根窗口 RawRectangles damage 对象即可收到托管子窗口绘制的根坐标矩形事件；Subtract 后静止零事件；先 Subtract 再读屏期间的新绘制事后仍上报；子矩形 XGetImage(root,...) 读回像素正确（bytes_per_line=宽×4，alpha 填充字节 0）。
- 证据：`docs/spikes/s0034_xdamage_region_capture/code/damage_probe2.py` 实测日志（client 填充 (10,10,50,40) → root 事件 [11,11,50,40]、读中再脏 [31,31,20,20]、静止收集为空、蓝色填充读回 BGRA [255,0,0,0]）；扩展版本 [1,1] 与 unmap/remap 事件见第一轮 `damage_probe.py` 日志（`spike_probe.log`）。常量/结构以容器内 Xdamage.h、damagewire.h、Xlib.h 为准；既有 `_XImageStruct` 字段布局与 Xlib.h 一致无误。
- 影响：t0390 区域采集只需根 damage 一对象 + 分块对齐读回；扩展缺失必须回退整屏差量（保持原 25fps 节拍），回退开关保留在 reader 层。
- 现状：有效
