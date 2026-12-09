# Task spec

## 背景

- 现象：单核切换后，生产启动与字体配置丢失两组既有行为。
    - `build_cloakbrowser_launch_argv`（`src/backend/cbrowser/next_core/linux_sandbox_driver.py`）缺少 `--fingerprint-noise=false`、`--close-window-with-last-tab=never`、`--renderer-process-limit=<N>`。旧 `runtime_agent/runner.py` 在 t086、t114、t113 AC-0008 中分别写入。
    - `render_profile_fontconfig_xml` 不再为 Windows 字体集输出 Segoe UI Variable 的 Text/Display/Small 光学命名实例扫描规则。旧 `runtime_agent/fontconfig.py` 的 `_segoe_variable_scan_rules()` 在 t087 中写入。
- 影响：Canvas/WebGL/音频恢复引擎默认噪声注入（t0086 AC-0002 的固定棋盘像素与离线音频常量不再成立）；关闭唯一标签页时浏览器退出并断开工作台（t0114 AC-0001/0002）；每 Profile 渲染进程数量不再受上限约束（t0113 AC-0008）；Windows Profile 网页无法按 `Segoe UI Variable Text` / `Display` 匹配真实光学实例（t0087 AC-0001）。
- 根因：单核重写以新 argv 构造器与新 fontconfig 渲染器替换旧 Runner，未迁移上述显式参数与扫描规则。生产路径分别只有 `docker_backend.py:491`（argv）与 `docker_backend.py:462`（fontconfig）两处，无第二套路径可绕过。已扫同类位点：`guest_daemon.py` 的 `prepare-profile` 同样只传 CJK，已一并补齐平台参数；`--fingerprint-screen-width/height` 未恢复，其语义由 Xvfb 屏幕尺寸与窗口几何承载，需真实引擎验证后另议。
- 测试缺口：`tests/unit/test_p195_surface_fullscreen_and_input.py` 只断言不传 `--window-size/--window-position`；`tests/unit/test_t129_direct_dns_and_effective_timezone.py` 只断言时区与代理；`tests/unit/test_next_core_subsystems.py` 只断言白名单与 CJK。均未覆盖本次恢复的参数与平台规则。
- 线索：旧 argv 见 `git show 1508ba8d^:src/backend/cbrowser/runtime_agent/runner.py` 的 `start()`；旧字体规则见 `git show 3ee0abc3:src/backend/cbrowser/runtime_agent/fontconfig.py` 的 `_segoe_variable_scan_rules()`。诊断记录在 `.scratch/audit/`。
