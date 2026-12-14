---
did: "d0062"
slug: "browser_window_occlusion_rendering"
created_at: "2026-12-14T19:40:00+08:00"
---
# d0062 浏览器窗口 iconify 后 visibility=hidden 且软件渲染 CPU 降至近零，恢复映射后 rAF 与首次交互正常

- 来源：s0035 spike，2026-12-14，真实 zygote 容器（Xvfb 1920×1080 + Openbox + CloakBrowser 146）。
- 结论：对浏览器窗口执行 XIconifyWindow 后 visibilityState=hidden、rAF 停增、50ms interval 节流至 1Hz 继续推进、全部 chrome 进程 CPU 由 163.8% 降至 0.15%（20 秒窗）；遮蔽期 CDP 截图仍为当前帧；恢复映射（\_NET_ACTIVE_WINDOW + MapWindow）后 visibility 回 visible、rAF 恢复、首次 CDP 点击生效。长时间 hidden 后 Chromium intensive timer throttling 可进一步降至 1 分钟间隔。
- 证据：`docs/spikes/s0035_background_rendering_occlusion/code/spike_driver_incontainer.py` 实测（映射 rAF 661/timer 401/CPU 163.81% → iconify rAF 0/timer 20/CPU 0.15% → 恢复 rAF 271(10s)/clicks 0→1）；窗口定位以 `_NET_WM_PID` 匹配浏览器主进程。
- 影响：t0391 后台降耗以窗口遮蔽为机制，guest 须在 input/CDP 会话打开/预览/观看需求到达时先同步恢复；门控（无查看器、无自动化、无可听音频、无传输、状态不明不降耗）在 core 侧。
- 现状：有效
