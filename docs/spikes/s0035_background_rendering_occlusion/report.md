---
slug: "background_rendering_occlusion"
created_at: "2026-12-14T19:35:00+08:00"
status: "completed"
sid: "s0035"
---

# Spike report: 窗口遮蔽对后台软件渲染 CPU 与页面语义的影响验证

## 问题

t0391 要在无人观看且无活跃任务时降低常驻浏览器的后台软件渲染开销。候选机制为把浏览器窗口从 X11 映射状态遮蔽（iconify）：Chromium 是否据此停止 rAF 驱动的无效绘制、CPU 降幅多少、页面计时器/截图/首次交互恢复语义是否保持。

## 成功判据

- 遮蔽期间 Chrome 进程总 CPU 显著下降（相对映射基线）且 rAF 计数停滞；
- 遮蔽期间 setInterval 计时器仍推进（允许浏览器后台节流）、页面不重载（运行时令牌不变）；
- 遮蔽期 CDP 截图可得当前画面；恢复映射后 visibility 回 visible、rAF 恢复、首次点击生效。

## 尝试

- `code/spike_driver_incontainer.py`：真实 zygote 容器（1920×1080 Xvfb + Openbox + CloakBrowser 146）内经 guest 控制通道与页面 CDP WS，动画页（canvas 全屏红绿交替 + rAF/50ms timer/click 计数）分别在映射与 iconify（`code/win_ctl.py` 按 `_NET_WM_PID` 找到浏览器窗口后 `XIconifyWindow`，恢复用 `_NET_ACTIVE_WINDOW` + MapWindow）下各测 20 秒，CPU 以 `code/chrome_sampler.py` 聚合全部 chrome 进程 ticks。日志：`.scratch/e2e_t0391/spike_driver.log`，结果 `spike_result.json`（结论见下）。

## 结论

- 映射基线（仅停抓屏）：Chrome CPU 163.81%（多核 llvmpipe），rAF 661 帧/20 秒，visibility=visible。
- Iconify 后：visibility=hidden（visLog 记录 hidden），rAF 增量 0，timer 由 401/20 秒降至 20/20 秒（1Hz 后台节流，仍推进、不冻结），Chrome CPU 0.15%（降幅 >99%）。遮蔽期 `Page.captureScreenshot` 仍返回当前动画帧（中心红），JS 繁忙计算可执行。
- 恢复映射后：visibility 回 visible，rAF 恢复（271 帧/10 秒），CDP 首次点击使 `__clicks` 0→1，截图中心为恢复后动画绿色，CPU 回到映射水平（137.63%）。

即窗口遮蔽是可证明独立收益的机制；代价是标准浏览器后台语义：页面 hidden、rAF/动画停绘、interval 节流至 1 秒（长时间 hidden 后 Chromium intensive throttling 可进一步至 1 分钟）。恢复必须先于首次交互（guest 侧同步恢复）。

## 是否采纳

- 决定：是
- 理由：CPU 收益数量级达标且恢复语义实测闭环；节流语义为浏览器原生后台行为，与「无活跃任务才降耗、状态不明不降耗」门控配合。
- 后续 task：t0391
- 无需后续理由：不适用

## 关联 findings

- d0062
