---
slug: "flow_background_wait_contract"
created_at: "2026-12-14T23:27:58+08:00"
status: "completed"
sid: "s0036"
---

# Spike report: Flow 等待阶段后台渲染对结果发现、长等待与恢复交互影响验证

## 问题

t0396 拟在 Flow 自动化进入生成结果等待、放大/下载就绪等待轮询期间允许浏览器窗口进入后台遮蔽（`background_rendering`）以削减软件渲染 CPU，同时保持 CDP 会话不断开并持续轮询页面与文件状态。需要实测验证：在持续 CDP `Runtime.evaluate` / `DOM.getDocument` / `Accessibility.getFullAXTree` 轮询下 CPU 降幅是否稳定、异步 `fetch`/定时器和长等待（>65s）是否仍能推进新资产 DOM 发现、依赖 `requestAnimationFrame`（`rAF`）的更新表现、下载文件写入是否不受阻，以及恢复可见后首次交互与截图是否准确生效。

## 成功判据

- 窗口 iconify 且持续 1–2s 周期 CDP 轮询下，Chrome 总 CPU 与软件渲染线程 CPU 相比可见基线稳定下降 80% 以上。
- 遮蔽期间（含连续隐藏超 65s 的长等待）异步 `fetch` 与 1s 定时器仍推进 `<flow-image-tile>` DOM 更新且可被 CDP 轮询在单个轮询间隔内发现，浏览器下载文件完整落盘 `/exchange/downloads`。
- 明确测出依赖 `rAF` 的 UI 更新与交互在遮蔽期是否受阻，以及恢复映射（`XMapWindow` + 激活聚焦）后是否立即恢复 `visibilityState=visible`、`rAF` 提交及首次点击命中。

## 尝试

- `code/run_s0036.py` + `code/incontainer_probe.py`：以 `DockerSandboxBackend`（启用 read-only `cbrowser-e2e-engine-cache` 引擎缓存）在独立隔离 `cbrowser-zygote:2.0.0` 容器中启动 CloakBrowser 146 与本地 Flow 模拟服务（全屏动画 Canvas + `setInterval(1000)` `fetch('/api/status')` 轮询 + `<flow-image-tile>` 插入 + `rAF` 门控分支 + HTTP 文件下载与按钮交互）。停掉抓屏后分 4 阶段实测：(1) 可见态 20s CDP 轮询基线；(2) 遮蔽态 20s CDP 轮询与早段 `fetch` 新资产发现；(3) 连续遮蔽超 80s 长等待 `fetch` 资产对比 `rAF` 资产与 `/exchange/downloads` 下载落盘；(4) 恢复可见（`IsViewable` 后设焦点）与 `rAF` 补提交、首次点击计数与截图对比。

## 证据

- 结果文件：`.scratch/s0036_spike/result.json`（独立容器 `cbrowser-zygote:2.0.0`）：
    - **Phase 1（可见映射 + 每 2s CDP 轮询，20.091s）**：Chrome 总 CPU `157.93%`，软件渲染/合成线程（`llvmpipe`/`VizCompositor`/`CrRendererMain`）`142.35%`，`raf_delta=530`，`interval_delta=20`，`visibilityState="visible"`。
    - **Phase 2（iconify 遮蔽 + 持续每 2s CDP 轮询，20.09s）**：`map_state=0`、`visibilityState="hidden"`，Chrome 总 CPU 降至 `0.8%`（降幅 `99.49%`），渲染线程降至 `0.0%`（降幅 `100%`），`raf_delta=0`，`interval_delta=20`（保持 1Hz），新资产 `asset_early_fetch` 在 `2.015s`（下一轮询周期内）被 CDP 发现。
    - **Phase 3（连续遮蔽超 80s 长等待，60.253s 采样窗）**：Chrome 总 CPU `0.9%`（较基线降幅 `99.43%`），渲染线程 `0.0%`，`interval_delta=60`（1Hz 定时器在 80s+ 内未被强降至分钟级），`asset_long_fetch` 于 `1.015s` 被发现；同步注入的 `rAF` 门控更新 `asset_raf_only` 在遮蔽期完全未提交（`raf_only_committed_while_hidden=false`）；遮蔽期触发下载的 `flow_wait_test.bin` 在 `0.102s` 内完整写入 `/exchange/downloads`（`occluded_download_landed=true`）。
    - **Phase 4（恢复映射与首次交互）**：恢复前 `hidden_screenshot_bytes=24348`；执行 `XMapWindow` + `_NET_ACTIVE_WINDOW` + 待 `map_state=2` 后设焦点，`visibilityState` 立即回到 `"visible"`，`asset_raf_only` 随 `rAF` 恢复立即提交（`raf_committed_after_restore=true`），随后 `DOM.getContentQuads` + `Input.dispatchMouseEvent` 首次点击准确命中（`first_click_count=1`），`restored_screenshot_bytes=22116`。

## 结论

窗口遮蔽配合仅针对等待态的 CDP 轮询契约是安全高效的降耗边界：**实测置信度高**，在真实 `cbrowser-zygote:2.0.0` 下可将软件渲染等待开销压低约 99.5% 且保持 `fetch`/1Hz 定时器、`DOM`/`AX` 轮询和下载写入推进。但明确存在边界限制：任何依赖 `requestAnimationFrame`（`rAF`）的 DOM 提交或菜单/画布视觉动画都会在 `hidden` 态停滞，且 guest 当前 `cdp_open`/`cdp_send` 无条件恢复窗口会导致遮蔽立刻失效。因此实施方案必须在 `guest_daemon` 区分非视觉轮询等待模式与视觉交互恢复、`agent_executor` 在 `_wait_new_tile` / `_download_via_viewer` 仅等待期释放“请求后台降耗”意图（交互与超时兜底前主动退出等待并恢复可见），并由 `cbrowser-core` 多重消费者/活动门控仲裁真实窗口状态。

## 是否采纳

- 决定：是
- 理由：隔离真实容器实测证明遮蔽等待可稳定降低 Chrome 总 CPU 与软件渲染线程 CPU 99% 以上，同时完整揭示 `rAF` 门控与 CDP 交互前必恢复的契约边界。
- 后续 task：t0396
- 无需后续理由：不适用

## 关联 findings

- d0065
