---
did: "d0065"
slug: "flow_background_wait_rendering"
created_at: "2026-12-14T23:39:11+08:00"
---
# d0065 Flow 等待期窗口遮蔽下 fetch/定时器/CDP 轮询与下载均可推进且渲染 CPU 降约 99.5%，但 rAF 门控更新与交互须恢复可见状态

- 来源：s0036 spike
- 结论：在 `cbrowser-zygote:2.0.0`（CloakBrowser 146）实测中，窗口 iconify 进入后台遮蔽且保持每 1–2s CDP 轮询（`Runtime.evaluate` / `DOM.getDocument` / `Accessibility.getFullAXTree`）时，Chrome 总 CPU 由 157.93% 降至 0.8%–0.9%（降幅约 99.5%）、软件渲染/合成线程由 142.35% 降至 0.0%；`fetch` 轮询、`setInterval(1000)` 持续 80s+ 仍以 1Hz 推进，`fetch` 驱动的新 `<flow-image-tile>` DOM 更新与 `/exchange/downloads` 落盘均在 1–2s 轮询窗口及 0.102s 内完成；但依赖 `requestAnimationFrame`（`rAF`）提交的 DOM 更新在 hidden 期完全停滞，必须恢复窗口映射（`map_state=2`）后才提交并使首次点击与截图生效。
- 证据：`docs/spikes/s0036_flow_background_wait_contract/report.md` 及 `.scratch/s0036_spike/result.json`（Phase 1–4 实测数据）。
- 影响：`t0396` 仅对 Flow 显式进入的等待阶段放开 CDP 轮询期间的后台遮蔽；进入前及点击/菜单/截图等视觉交互前必须先退出等待并恢复窗口可见，且等待超时判定前须恢复可见做末次复查以避免漏检依赖 `rAF` 的延迟提交。
- 现状：有效
