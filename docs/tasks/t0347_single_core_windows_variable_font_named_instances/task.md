# Task spec

## 背景

- 现象：单核切换后 `render_profile_fontconfig_xml`（`src/backend/cbrowser/next_core/linux_sandbox_driver.py`）只为字体目录加白名单与 CJK 裁剪，不再为 Windows 字体集输出 Segoe UI Variable 的 Text/Display/Small 光学命名实例扫描规则。旧 `runtime_agent/fontconfig.py` 的 `_segoe_variable_scan_rules()` 在 t087 中写入，切换时丢失。
- 影响：Windows Profile 的真实字体集虽含 `SegUIVar.ttf`，网页按 `Segoe UI Variable Text` / `Segoe UI Variable Display` 查询时匹配不到对应光学实例（t0087 AC-0001），字体度量与可检测性回到通用族；macOS 与 CJK 裁剪不受影响。
- 根因：新渲染器用 ElementTree 生成固定骨架，未按 `fingerprint_platform == "windows"` 追加扫描规则；生产调用点 `docker_backend.py:462` 只传 `include_cjk_fonts`，未传平台。`data/fonts/windows/*/SegUIVar.ttf` 仍在，资产侧无须改动。已扫同类位点：`guest_daemon.py:1354` 的 `prepare-profile` 分支同样只传 CJK，但该子命令当前无生产调用方，一并补齐平台参数以保持单一渲染器契约。
- 测试缺口：`tests/unit/test_next_core_subsystems.py:236` 只断言白名单与 CJK 规则，未断言 Windows 扫描规则存在、macOS 不出现；应补两平台对照单测。
- 线索：旧规则见 `git show 3ee0abc3:src/backend/cbrowser/runtime_agent/fontconfig.py` 的 `_segoe_variable_scan_rules()`；真实引擎验证材料见 t0087 progress（Text/Display/Small 度量 725/718/752）。诊断脚本 `.scratch/audit/`。
