# 项目交接记录（最新）

本文件只维护当前有效上下文，历史由 Git 保存。

## 2026-12-04T21:55:00+08:00 单核架构收口、双镜像验收与生产部署切换完成

- 当前焦点：cbrowser 单核双镜像架构（`cbrowser-core` + `cbrowser-zygote`）全套收口、门禁对齐、隔离真机 CloakBrowser 146 四项验收及本机生产容器平滑切换全部完成；`p192`、`p193`、`p194`、`p195` 已全部闭环，当前 `todo` 待办清零，10 条 `parked` 条目（`p031 / p038 / p039 / p040 / p041 / p043 / p045 / p053 / p143 / p175`）保持原位。
- branch：`main`。
- head_commit：`890ac2aaacf99f2b5982a042403f0664e8e24234`（本交接文档记录该已完成全量门禁、双镜像真机验收与生产部署的主干提交，随后以独立 `docs(handoff)` 提交推送至 `origin/main`）。
- 已完成：
    - `p192` 真浏览器 UI E2E 闭环（`346b945`、`0ca89fe`）：修复 `SingleCoreApiClient` `globalThis.fetch` 绑定与 `DiagnosticsOverlay` 连接后再展开时 `framesDecoded=0` 的水合缺陷（`src/frontend/src/features/browser-session/diagnostics_source.ts`、`session_pane.tsx` 及单测回归），补齐并跑通真实 Chromium UI 登录 / Canvas 输入 / 诊断 / 音频静音 / 文件下载页 E2E（`tests/e2e/test_p192_real_browser_ui_e2e.py`），并闭环 `p192`。
    - 旧多守护进程测试清理与单核门禁对齐（`884f227`）：移除 `1508ba8` 单核切换后失效的 334 份旧测试（`tests/unit/` 留 72 份、`tests/integration/` 留 1 份并补足下载自动同步与 Profile 解析契约测试、`tests/e2e/` 留 4 份），消除 `DEFAULT_HTTPS_PORT` 硬编码与裸 `pytest.skip`，为 `test_clean_slate_container_e2e.py` 补齐 `serial` 与 `e2e_images` 标记；同步对齐 `scripts/run_gates.sh`、`scripts/generate_requirements.sh`、`scripts/check_gate_count.py` 与门禁契约测试至单核架构。
    - 双镜像真机验收根因修复（`1c18bd8`）：
        - `asgi_app.py` / `control_server.py` 改为按需懒加载 `DEFAULT_HTTPS_PORT`，并从 `config/docker/single_core/Dockerfile.zygote` 移除多余的 `network_config.py` 拷贝，修复 Zygote 最小镜像启动时 `ModuleNotFoundError: cbrowser.shared`。
        - `guest_daemon.py` 将 `ime_preedit` 与 `text_commit` 优先经 CDP `Input.imeSetComposition` / `Input.insertText` 注入（修正 Chromium 146 Ozone/X11 XKB 将 `XChangeKeyboardMapping` 临时 keycode 映射为 `\x00` 导致中文 IME 与粘贴乱码的问题），并增强 `_dispatch_cdp_input` 响应 `id` 匹配；`NativeSurfaceCanvas.tsx` 增加隐藏可聚焦 IME `<textarea>`、`Process` 键过滤与 `handlePointerDown` `preventDefault()` 以保证真实浏览器 OS 中文输入法激活。
        - `linux_sandbox_driver.py` 移除 `--window-position` / `--window-size`（仅保留 `--start-maximized` + `Preferences` `window_placement`），消除 Chromium 146 将 `window.open(..., 'popup,width=420,height=320')` 强行撑满为 `1438x898` 且主窗口少 1px（`1439x899`）的问题。
        - `guest_daemon.py`（`890ac2a`）启动 Chromium 前清理旧容器残留的 `SingletonLock` / `SingletonCookie` / `SingletonSocket` 断链、将目录属主修正改为 `os.lchown`（避免断链触发 `FileNotFoundError` 中断权限修正）并延长浏览器优雅退出等待至 `8s`，修复跨容器重启复用 `/data/profile` 时 Chromium 立即退出 `<defunct>` 的问题。
    - 全量门禁与容器 E2E 验证：
        - `bash scripts/run_gates.sh` 9/9 套件全绿退出 `0`：`protocol_drift_check`、`requirements_check`（`api`/`browser`/`gate` 3/3）、`contract`（393 passed / 1 skipped，394 cases >= 389）、`unit`（610 passed = 609 并行 + 1 串行 >= 600）、`integration`（3 passed >= 3）、`design_lint`（0 error / 0 warning，126 source + 7 public clean）、`design_check`（up to date）、`frontend_test`（100 files / 814 passed >= 800）、`frontend_build`（`verify:selkies --check-freshness` 通过）。
        - 官方 `tests/e2e`（`CBROWSER_RUN_E2E=1 CBROWSER_E2E_REQUIRED=1`，传入不可变 `sha256` 镜像 ID）：11/11 passed（7.89 s）。
        - 隔离双镜像真机 CloakBrowser 146 四项端到端验收全过：① `1440x900` 全屏无黑边（`Xvfb=1440x900`、`outer=1440x900`、`canvas=1440x900`、右下角像素 `[15, 118, 110, 255]`）且 `p175` 弹窗保持 `420x354`；② 点击、滚轮（`scrollTop=400`）、`Ctrl+A`/`Backspace`、ASCII 与中文 IME（`ok中文测试`）；③ `PulseAudio cbrowser_sink` → `CBAU` 实时音频流（诊断 `音频正常`，`已解码帧数=34`，`丢包数=0`）与双标签页独立静音；④ 真实 Chromium 下载 `live_container_receipt.pdf` 落盘 `/exchange/downloads` 并自动同步至 `/profiles/{id}/files` UI，全程零 `pageerror`。
- 部署上下文：
    - 本机生产栈已完成平滑切换，全部运行于最新已验证镜像（官方 `tests/e2e` 11/11 passed）：`cbrowser-core` 运行 `cbrowser-core:clean-slate`（`sha256:61e44a8c8a43566537060a040885da7661a4cc8c804853264337e3265f3f4695`），保留原 4 组 `CBROWSER_ALLOWED_ORIGIN` 与 `CBROWSER_ARTIFACTS_VOLUME=cbrowser-cs-artifacts`，挂载既有 `cbrowser-cs-*` 命名卷与 `cbrowser-data` 只读引擎缓存；`/api/v1/health` 返回 `status=ok, active_sandboxes=2, managed_bridges=1`。
    - 受保护 Profile `#94`（`cbrowser-cs-0094-294209`）与 `#95`（`cbrowser-cs-0095-350c10`）均经 API 优雅停启并切换至 `cbrowser-zygote:clean-slate`（`sha256:6eac80f77d8683ea5a4c3b840a529771c472bb723212227a9014a9908ca20aba`），CloakBrowser 146 进程、CDP `9222`、PulseAudio `cbrowser_sink` 与 `/exchange/downloads` 均已就绪；旧镜像仍保留回退保护标签 `cbrowser-core:pre-p192-backup`（`4c11d53ed087`）与 `cbrowser-zygote:pre-p192-backup`（`88922e548644`）。
- 未完成：无阻塞项。
- 陷阱：
    - `cbrowser-zygote:clean-slate` 仅包含 `src/backend/cbrowser/next_core` 与 `__init__.py`（不含 `cbrowser.shared`），`next_core` 模块顶层不得新增对 `cbrowser.network_config` 或 `cbrowser.shared` 的急切导入。
    - Chromium 146 传入 `--window-size` / `--window-position` 会强制覆盖 `window.open` 弹窗尺寸并使主窗口少 1px，切勿在 `build_cloakbrowser_launch_argv` 中重新引入该参数。
    - `CBROWSER_E2E_REQUIRED=1` 模式校验 `CBROWSER_CORE_IMAGE` / `CBROWSER_ZYGOTE_IMAGE` 必须为不可变 `sha256:...` 镜像 ID（可用 `docker image inspect <tag> --format '{{.Id}}'` 获取）。
- 下一步：后续新需求继续按 `docs/blueprint/` 与单核门禁规范推进；重建生产 `cbrowser-core` 时注意透传完整的 `CBROWSER_ALLOWED_ORIGIN`（包含 `localhost`、局域网 IP 与 `.local` 域名）。
