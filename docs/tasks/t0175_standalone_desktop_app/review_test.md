# Task review t0175（reviewer_focus: 测试）

- task：`t0175_standalone_desktop_app`
- spec：`docs/tasks/t0175_standalone_desktop_app/task.md`
- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：1
- reviewed_at：2026-12-08T15:36:00+08:00

## Findings

### t0175_test_f0001 - `AC-0004` 集成测试代理出站与状态快照脱敏断言沦为死代码，且未测日志脱敏与 SOCKS5 `CONNECT`

- 严重度：important
- 锚点：违反 `AC-0004`（配置带认证凭据的 HTTP/HTTPS/SOCKS5 代理启动 `macos` 环境时，请求经指定代理出站且启用 `--disable-quic` 与 `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`；代理密码不出现在子进程命令行、日志或状态快照），并命中危险模式「条件跳过弱化断言」
- 位置：`tests/integration/test_t0175_macos_desktop_runtime_integration.py:24,31-37,86-101,143,210-217`、`tests/unit/test_t0175_host_macos_backend.py:265-280`
- 问题：
    1. `tests/integration/test_t0175_macos_desktop_runtime_integration.py:215-217` 使用条件分支 `if state_ckpt.exists(): assert secret_pw not in state_ckpt.read_text(encoding="utf-8")`。`AuthoritativeStateStore` 默认 `checkpoint_every=500`（`src/backend/cbrowser/next_core/state_store.py:214`），本用例仅执行数次状态写入，`state_checkpoint.json` 根本不会生成，`assert` 永远被跳过；且 `export_checkpoint_bytes()` 本就持久化存储 `ProxyRecord.password_secret`，该分支即使执行也是测错了对象。与此同时，AC-0004 要求校验的 Python 运行日志（`caplog`）及 HTTP/SSE 状态快照（`GET /api/v1/proxies`、`GET /api/v1/profiles/{id}`、`GET /api/v1/profiles/{id}/runtime`、`GET /api/v1/system/resources`、`repr(handle.proxy_bridge)`）均未检查 `secret_pw` 是否泄漏。
    2. 同文件第 `24` 行导入了未使用的 `urllib.request`，第 `31-36` 行从 `--proxy-server=` 解析了 `proxy` 变量却从未使用，第 `86-90` 行 `UpstreamProxy` 将收到的 `Proxy-Authorization` 记录到 `upstream_hits` 后全篇从未断言 `upstream_hits`。第 `143` 行仅断言 `assert handle.proxy_bridge is not None`，从未验证经 `SingleCoreControlHub` -> `HostMacosSandboxBackend` 拉起的子进程确实通过本地代理桥完成认证出站，也未在 `seen_argv.jsonl` 中断言 `--disable-quic`、`--force-webrtc-ip-handling-policy=disable_non_proxied_udp` 与 `--proxy-server=http://127.0.0.1:...`。
    3. `tests/unit/test_t0175_host_macos_backend.py:265` 注释声明 `# SOCKS5 upstream bridge: test GET & CONNECT`，但第 `266-280` 行仅发送 HTTP `GET` 请求，遗漏了 `LocalAuthProxyBridge._forward_connect` 的 SOCKS5 `CONNECT` 隧道分支（`src/backend/cbrowser/next_core/host_macos_backend.py:366-367`）。
- 建议：
    1. 移除 `if state_ckpt.exists():` 条件跳过分支；改为通过 `caplog` 捕获日志、`repr(handle.proxy_bridge)` 及调用 `GET /api/v1/proxies`、`GET /api/v1/profiles/{id}`、`GET /api/v1/profiles/{id}/runtime` 强制断言响应文本与日志均不含 `secret_pw`。
    2. 让 `_write_fake_browser_executable` 在配置 `--proxy-server` 时实际经该回环代理向经 `UpstreamProxy` 中转的本地目标发送请求并校验响应，断言 `upstream_hits` 命中期望的 `Basic` 凭据（且验证 `seen_argv.jsonl` 含 `--disable-quic` 与 `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`）。
    3. 在 `tests/unit/test_t0175_host_macos_backend.py:265-280` 补齐 SOCKS5 代理桥的 `CONNECT` 隧道收发用例。

### t0175_test_f0002 - `AC-0003` 保活测试 `mock.patch.object(backend, "spawn")` 并返回 `MagicMock` 假句柄，漏测人工停止/进程退出边界与二进制 PNG 预览端点

- 严重度：important
- 锚点：违反 `AC-0003`（进程存活且未处于人工停止时桌面模式下 `evaluate_idle_sleep` 不误杀活跃原生窗口，以及实时 PNG 预览抓取），并命中危险模式「mock 误用：mock 自己的类/模块并替代真实句柄对象」
- 位置：`tests/unit/test_t0175_host_macos_backend.py:343,409-420`、`tests/integration/test_t0175_macos_desktop_runtime_integration.py:170-178`
- 问题：
    1. `tests/unit/test_t0175_host_macos_backend.py:343` 将 `HostMacosSandboxBackend` 的 `binary_override` 设为不接收浏览器参数的 `/bin/sleep`，随后第 `414` 行使用 `mock.patch.object(backend, "spawn", return_value=mock.MagicMock(process=fake_proc, manually_stopped=False))` 直接 mock 掉了被测后端自己的 `spawn` 方法，并用无属性约束的 `MagicMock` 伪造句柄传入 `evaluate_idle_sleep` 链路。不仅绕过了真实 `HostMacosSandboxHandle` 与真实子进程创建，也未测试 AC-0003 明确限定的条件反面——当 `manually_stopped=True` 或子进程已自然退出（`process.poll() is not None`）时 `is_interactive_window_alive` 返回 `False` 并由 `evaluate_idle_sleep` / `reconcile_exited_sandboxes` 收敛状态。
    2. `tests/integration/test_t0175_macos_desktop_runtime_integration.py:170-178` 仅调用 `hub.handle_request("GET", .../preview)` 检查 JSON 元数据，未走 ASGI HTTP 二进制图像端点（`src/backend/cbrowser/next_core/asgi_app.py:854-884` 返回 `image/png` 原始字节及不可用时 `404`），也未覆盖原生抓图不可用时经 `DevToolsActivePort` 回退 CDP `Page.captureScreenshot`（`host_macos_backend.py:541-560,827-828`）。
- 建议：
    1. 在 `tests/unit/test_t0175_host_macos_backend.py` 改用可执行桩脚本真实走通 `HostMacosSandboxBackend.spawn()` 产出的 `HostMacosSandboxHandle`（去掉 `mock.patch.object(backend, "spawn", ...)`），验证进程存活且未停止时 `evaluate_idle_sleep` 返回 `[]`，并补充子进程退出或 `manually_stopped=True` 后 `is_interactive_window_alive` 为 `False` 及 `reconcile_exited_sandboxes()` 将状态收敛为 `stopped` 的断言。
    2. 在集成测试中通过 ASGI `app(...)` 请求 `GET /api/v1/profiles/{id}/preview` 断言返回状态 `200`、`content-type: image/png` 与原始 PNG 字节（及停止后 `404 preview_not_available`）。

### t0175_test_f0003 - `AC-0002` 集成测试禁用 `prevent_idle_sleep` 跳过辅助子进程退出校验、未写 `DevToolsActivePort` 跳过 CDP 优雅停止，且全套测试均以 `binary_override` 绕过引擎校验接线

- 严重度：important
- 锚点：违反 `AC-0002`（无需 Docker 拉起独立原生进程、停止后浏览器与辅助子进程退出，以及与 `engine_artifacts` 校验链对接）
- 位置：`tests/integration/test_t0175_macos_desktop_runtime_integration.py:21-60,76-83,179-208`、`tests/unit/test_t0175_host_macos_backend.py:343`
- 问题：
    1. `tests/integration/test_t0175_macos_desktop_runtime_integration.py:80` 显式传入 `prevent_idle_sleep=False`，直接跳过了 `HostMacosSandboxBackend.spawn` 拉起 `/usr/bin/caffeinate -i -w <pid>` 辅助子进程及 `stop()` 中终止回收该子进程的生产代码（`src/backend/cbrowser/next_core/host_macos_backend.py:719-726,766-769`）；`FakeChromium` 也未派生任何子进程以验证进程组 `os.killpg` 清理，且第 `181-192` 行在 `POST /stop` 后仅断言 `observed_state == "stopped"` 与代理桥端口关闭，从未断言浏览器主进程及辅助子进程确实已退出（如 `process.poll() is not None` / `os.kill(pid, 0)` 抛 `ProcessLookupError`、`caffeinate_proc.poll() is not None`）。
    2. `_write_fake_browser_executable` 第 `22` 行文档注释声称模拟 `DevToolsActivePort`，但脚本正文中并未写入 `DevToolsActivePort`，导致 `HostMacosSandboxBackend._try_cdp_close`（`host_macos_backend.py:771-775,792-807`）与 `open_cdp_tunnel` 完全未经测试。
    3. `tests/unit/test_t0175_host_macos_backend.py:343` 与 `tests/integration/test_t0175_macos_desktop_runtime_integration.py:79` 均传入了 `binary_override=...`，使 `HostMacosSandboxBackend.resolve_and_verify_engine()`（`host_macos_backend.py:647-656` 调用 `enforce_pinned_engine_env` 与 `verify_extracted_engine_cache`）在全套测试中零覆盖。
    4. 按 `task.md`「可测试性声明」，`AC-0002` 中真实 CloakBrowser `145.0.7632.109.2` 图形窗口可见可输入与同 `user_data_dir` Cookie/存储持久化须在真实 macOS 桌面会话验证，当前 `docs/tasks/t0175_standalone_desktop_app/progress.md` 仍为模板占位「待执行时填写」，缺少基于 `HostMacosSandboxBackend` 的真机桌面会话实测记录以支撑 `- [x]` 打勾。
- 建议：
    1. 在集成测试中覆盖 `prevent_idle_sleep=True`（或验证 `caffeinate_proc` 随 `stop()` 退出）及浏览器派生子进程组与主进程 `poll() is not None` 退出校验，并至少补一条不传 `binary_override`、通过 `engine_cache_dir` 经 `HostMacosSandboxBackend.resolve_and_verify_engine()` 触发 `verify_extracted_engine_cache` 与绕过环境变量拒绝的用例（同步让桩脚本写出可用的 `DevToolsActivePort` 或独立覆盖 `_try_cdp_close`）。
    2. 在真实 macOS 桌面会话以 `HostMacosSandboxBackend` 拉起真实 CloakBrowser `145.0.7632.109.2` 验证窗口可见可输入、Cookie 跨重启持久化、前置激活与真实截图，并在 `progress.md` 留存可复核证据后再勾选 `AC-0002` 与 `AC-0003`。

### t0175_test_f0004 - `AC-0001` 缺缺失文件、直接未批准版本参数、`darwin-x64` 平台校验及 `--version` 探针覆盖

- 严重度：minor
- 锚点：`AC-0001`（缺失文件、未批准版本、`darwin-x64` 制品校验与多绕过变量）边界覆盖加固
- 位置：`tests/unit/test_t0175_macos_engine_artifacts.py:84-345`
- 问题：
    1. `test_verify_macos_cache_macho_tamper_markers_and_bypass_guards` 验证了篡改文件内容、ELF 伪装与错误 Mach-O cputype，但未覆盖「缺失文件」（如删除 `Chromium` 主程序、`icudtl.dat` 或空缓存目录失败封闭）及直接向 `get_approved_artifact` / `verify_extracted_engine_cache` 传入未批准 `engine_build`（如 `"148.0.0.0"`）的失败封闭分支。
    2. `test_macos_approved_artifacts_and_wrapper_pinning` 对 `darwin-x64` 仅断言了 `archive_sha256` 与 `engine_build`，未校验 `current_macos_platform_tag("x86_64")`、`binary_format == "macho"`、`macho_cputype == 0x01000007` 以及生产清单下 `darwin-x64` 压缩包签名检验与 `missing_pinned_digest` 行为；且全文件全部调用均传入自定义 `registry` 与 `run_version_probe=False`，未测 `run_version_probe=True`、`CLOAKBROWSER_SKIP_CHECKSUM` / `CLOAKBROWSER_DOWNLOAD_URL` / `CLOAKBROWSER_BINARY_PATH` 及 tar 路径穿越/软链逃逸拒绝分支。
- 建议：在 `tests/unit/test_t0175_macos_engine_artifacts.py` 补充缺失文件（`missing_engine_binary` / `corrupted_engine_file`）、`get_approved_artifact("darwin-arm64", "148.0.0.0")`、`darwin-x64` Mach-O 元数据与签名归档验证、其余绕过环境变量（包括经 `ensure_verified_engine_cache` 拦截）及 `run_version_probe=True` / tar 越界用例。

### t0175_test_f0005 - `AC-0005` 单元测试存在冗余 `store` 实例泄漏且缺关闭码与 CLI 接线断言

- 严重度：minor
- 锚点：`AC-0005`（测试卫生与能力/关闭边界断言完善）
- 位置：`tests/unit/test_t0175_host_macos_backend.py:337-352,379-407`
- 问题：
    1. `test_desktop_mode_rejects_windows_profile_reports_capabilities_and_keeps_active_window_awake` 第 `337-339` 行构造了未使用的 `store`、`snaps` 与 `vault`，第 `352` 行直接用 `store = hub.store` 覆盖了变量引用，导致初始 `AuthoritativeStateStore(tmp_path / "state")` 未调用 `.close()`（`finally` 中反而对 `hub.store` 连续关闭两次）。
    2. 第 `380` 行与第 `407` 行分别未断言 `err["details"]["supported_platforms"] == ["macos"]`、`win_prof.runtime.observed_state == "stopped"` 及 `/stream/{id}/surface` 拒绝关闭码 `code == 4409`。
- 建议：删除第 `337-339` 行无用夹具并在 `finally` 中仅关闭一次 `app.hub.store`；顺带补充 `observed_state == "stopped"` 与 `ws_events[0]["code"] == 4409` 断言。

## 结论

- 改测方向复核：无（本 task 3 个测试文件均为新增文件，未修改或删除既有测试）。
- 本轮新发现：5 条（0 critical，3 important，2 minor）
- 未进表的提示：
    1. `src/backend/cbrowser/next_core/cli.py:69,130-141` 新增的 `--macos-backend` / `CBROWSER_MACOS_BACKEND` / `--engine-cache-dir` 参数接线与 `--docker-backend` 互斥拒绝分支尚无单测覆盖。
    2. `ZygoteSandboxCoordinator.reconcile_exited_sandboxes()`（外部关闭原生窗口后在 `asgi_app._supervisor_loop` 自动回收状态）与 `HostMacosSandboxBackend` 通过控制面 HTTP `GET /api/v1/profiles/{id}/artifacts` 暴露下载对账产物尚未在集成测试中端到端断言。
    3. 本轮独立在工作区运行定向测试 `tests/unit/test_t0175_macos_engine_artifacts.py`、`tests/unit/test_t0175_host_macos_backend.py`、`tests/integration/test_t0175_macos_desktop_runtime_integration.py`（7 passed）及关联套件 `test_next_core.py`、`test_next_core_subsystems.py`、`test_next_core_asgi_lifecycle.py`、`test_repo_hygiene.py`（25 passed）与 `test_t044_gate_contract.py`、`test_t045_e2e_host_port_allocation.py`（5 passed）、`check:api`、`export_state_protocol.py --check` 均通过，未见对既有单测回归。
- 总体判断：虽然 7 条新增测试在当前状态下可绿灯跑通，但 `AC-0004` 命中条件跳过弱化断言且集成代理出站/日志/状态快照脱敏缺位、`AC-0003` 保活测试命中 `mock` 自己类的危险模式且漏测退出边界、`AC-0002` 跳过辅助 `caffeinate` 子进程与引擎校验接线且缺真机桌面会话记录，存在 3 条 `important` 阻断项，本轮判定 FAIL。
- 系统性 follow-up：无（完整桌面壳打包、数据迁移与 OMS 真机 GUI E2E 已分别由 `t0349`、`t0350`、`t0351` 承接，本报告 finding 均属 `t0175` 自身测试范围）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0175_macos_engine_artifacts.py`（3 passed）并逐行核对断言，确认覆盖 `darwin-arm64` / `darwin-x64` 批准清单登记、`verify_wrapper_package`、Mach-O 头/cputype 校验、文件篡改、`latest_version*` 标记、同级未批准目录、`CLOAKBROWSER_AUTO_UPDATE` 拦截及 Ed25519 签名校验链（缺失文件等边缘用例记入 `minor` finding `t0175_test_f0004`）。
- AC-0002：TICK-VOID，trust_prior。真实 macOS 图形窗口可见可输入与真机 CloakBrowser Cookie 持久化按「可测试性声明」无法在无图形会话 pytest 复验且 `progress.md` 尚无实测证据；同时核查自动化测试发现集成用例禁用 `prevent_idle_sleep=False`、未写 `DevToolsActivePort`、未检查主进程/辅助子进程实际退出且以 `binary_override` 绕过引擎校验接线（见 `t0175_test_f0003`）。
- AC-0003：TICK-VOID，trust_prior。真实 macOS 窗口前置激活与原生屏幕截图按「可测试性声明」无法在无图形会话 pytest 复验且 `progress.md` 尚无实测证据；同时核查自动化单测发现 `evaluate_idle_sleep` 保活测试使用 `mock.patch.object(backend, "spawn", return_value=mock.MagicMock(...))` 命中 mock 危险模式并漏测人工停止/进程退出边界与 ASGI 二进制 `/preview` 端点（见 `t0175_test_f0002`）。
- AC-0004：TICK-VOID，re_verified。独立重跑 `tests/unit/test_t0175_host_macos_backend.py` 与 `tests/integration/test_t0175_macos_desktop_runtime_integration.py` 并核查代码，发现集成测试中 `if state_ckpt.exists():` 命中条件跳过弱化断言（`checkpoint_every=500` 致文件从不生成）、`upstream_hits` 与 `FakeChromium` 代理变量沦为死代码、完全未验日志与 API 状态快照脱敏及集成参数中的防泄露参数，且单元测试遗漏 SOCKS5 `CONNECT` 分支（见 `t0175_test_f0001`）。
- AC-0005：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0175_host_macos_backend.py::test_desktop_mode_rejects_windows_profile_reports_capabilities_and_keeps_active_window_awake` 并核对断言，确认通过 `create_asgi_app` + `SingleCoreControlHub` 真实验证了 `GET /api/v1/system/capabilities` 上报 `remote_display_supported=false`、`runnable_platforms=["macos"]`、`ip_protection_level="browser_args_only"`，启动 `windows` 环境返回 `422 unsupported_platform` 且不修改 `fingerprint_platform` 与 `fingerprint_seed`，以及 `/stream/*/surface` WebSocket 拒绝关闭。

coverage = 3 / 5
建议合并前人工抽查 trust_prior 项

reviewed_scope: 025f1b1e3c5e9df3

verdict: FAIL

## Round 2 (2026-12-08T16:03:00+08:00)

- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：2
- reviewed_at：2026-12-08T16:03:00+08:00

### Findings

#### t0175_test_f0006 - `AC-0002` `caffeinate` 辅助子进程退出校验仍被 `handle.caffeinate_proc is not None` 条件跳过

- 严重度：important
- 锚点：违反 `AC-0002`（停止后浏览器与辅助子进程退出），并命中危险模式「条件跳过弱化断言」（且属 R1 `t0175_test_f0003` 修而不彻底导致的换形式弱化）
- 位置：`tests/integration/test_t0175_macos_desktop_runtime_integration.py:239,387-388`、`src/backend/cbrowser/next_core/host_macos_backend.py:379-390`
- 问题：针对 R1 `t0175_test_f0003`，集成测试第 `239` 行已改设 `prevent_idle_sleep=True`，但第 `387-388` 行将退出校验写为 `if platform.system() == "Darwin" and handle.caffeinate_proc is not None: assert handle.caffeinate_proc.poll() is not None`。被测函数 `_start_caffeinate` 内部存在 `with suppress(OSError): ... return None` 静默返回分支；一旦 `HostMacosSandboxBackend.spawn()` 漏传参数、未启动或未回写 `caffeinate_proc`，`handle.caffeinate_proc` 为 `None` 时第 `387` 行条件不成立，断言直接跳过而全套测试仍绿灯通过，且其余测试文件（`tests/unit/test_t0175_host_macos_backend.py:658-663` 仅直接向 `_stop_caffeinate_proc` 传入 `MagicMock`）也无任何 `assert handle.caffeinate_proc is not None` 约束。
- 建议：将第 `387-388` 行改为按系统能力条件校验 `if platform.system() == "Darwin" and Path("/usr/bin/caffeinate").is_file():`，在停止前显式 `assert handle.caffeinate_proc is not None`（及存活状态 `handle.caffeinate_proc.poll() is None`），停止后再断言 `handle.caffeinate_proc.poll() is not None`。

### 结论

- 前轮 finding 复核：
    - `t0175_test_f0001`（important）：**已消除**。`tests/integration/test_t0175_macos_desktop_runtime_integration.py:207-211,313,422-445` 已移除 `if state_ckpt.exists():` 死分支，改为无条件断言 `caplog.text`、`repr(handle.proxy_bridge)`、`seen_argv.jsonl`（同时校验 `secret_pw` 与 `"proxy_usr"` 脱敏及 `--disable-quic`、`--force-webrtc-ip-handling-policy=disable_non_proxied_udp`、`--proxy-bypass-list=<-loopback>`、`--proxy-server=http://127.0.0.1:`）与 4 个状态快照接口响应脱敏；`FakeChromium` 已解析 `--proxy-server=` 并实际经 `LocalAuthProxyBridge` -> `UpstreamProxy` -> `OriginEcho` 完成出站请求，主测试校验 `proxy_fetch_1.txt` / `proxy_fetch_2.txt` 与 `upstream_hits`；`tests/unit/test_t0175_host_macos_backend.py:280-295` 已补齐 SOCKS5 `CONNECT` 隧道收发测试。
    - `t0175_test_f0002`（important）：**已消除**。`tests/unit/test_t0175_host_macos_backend.py:448-558` 已移除 `mock.patch.object(backend, "spawn", ...)` 与 `MagicMock` 假句柄，改用可执行桩 `_write_sleep_stub` 经 `coord.start_profile` 创建真实 `HostMacosSandboxHandle`，验证 `viewer_count == 0` 时 `evaluate_idle_sleep(500.0) == []`，并补齐 `manually_stopped=True` 触发 `sleeping` 与外部终止后 `reconcile_exited_sandboxes()` 收敛 `stopped`；`tests/integration/test_t0175_macos_desktop_runtime_integration.py:241,366-374,394-401` 与 `tests/unit/test_t0175_host_macos_backend.py:611-656` 已覆盖原生捕获回退 CDP `Page.captureScreenshot`、ASGI 二进制 `image/png` `/preview`（与停机 `404`）及 >1 MiB 无代理截图；`docs/tasks/t0175_standalone_desktop_app/progress.md:57` 已补充真机激活与 `656090` B 原生 PNG 实测记录。
    - `t0175_test_f0003`（important）：**换形式弱化（仍遗留条件跳过风险，转入本轮 `t0175_test_f0006`）**。`DevToolsActivePort` / `open_cdp_tunnel` / `Browser.close` 退出、helper 子进程退出校验、无 `binary_override` 的 `resolve_and_verify_engine()`（`tests/unit/test_t0175_host_macos_backend.py:571-609`）及 `progress.md:57` 真机 CloakBrowser 145 黑盒实测均已补齐；但 `tests/integration/test_t0175_macos_desktop_runtime_integration.py:387-388` 对 `handle.caffeinate_proc` 使用 `and handle.caffeinate_proc is not None` 条件跳过断言，未形成无条件闭环。
    - `t0175_test_f0004`（minor）：**已消除**。`tests/unit/test_t0175_macos_engine_artifacts.py:86,100-107,148-178,234-298,490-556` 已补齐空缓存/`Chromium` 缺失（`missing_engine_binary`）、`icudtl.dat` 缺失（`corrupted_engine_file`）、`get_approved_artifact("darwin-arm64", "148.0.0.0")`、`darwin-x64` Mach-O 元数据与 `missing_pinned_digest` 及 Ed25519 归档校验、4 个绕过环境变量、`run_version_probe=True` 正常与不匹配分支、tar 越界与逃逸软链校验。
    - `t0175_test_f0005`（minor）：**已消除**。`tests/unit/test_t0175_host_macos_backend.py:453-558` 已清理冗余夹具并保持单次 `app.hub.store.close()`，第 `498`、`499`、`527` 行已补齐 `supported_platforms == ["macos"]`、`observed_state == "stopped"` 与 `ws_events[0]["code"] == 4409` 断言，第 `665-686` 行补充了 `_build_serve_backend` CLI 接线与冲突互斥断言。
- 改测方向复核：无（本 task 仅新增 3 个测试文件且本轮围绕 R1 finding 加固新增用例，未修改或削弱既有测试）。
- 本轮新发现：1 条（0 critical，1 important，0 minor）
- 未进表的提示：
    1. `tests/integration/test_t0175_macos_desktop_runtime_integration.py:196-200` 中 `FakeChromium` 在 `Browser.close` 后自行终止 `child_proc`，建议可选补一条 `Browser.close` 失败/超时后由 `HostMacosSandboxBackend._terminate_browser_process` 走 `os.killpg` 连同子进程组一并回收的用例；第 `59` 行桩脚本内保留了未使用的 `urllib.request` 导入，`tests/unit/test_t0175_macos_engine_artifacts.py:440-443` 存在未使用的局部 `bad_rel_buf`，可顺手清理。
    2. 本轮独立在工作区运行专项套件 `tests/unit/test_t0175_macos_engine_artifacts.py`、`tests/unit/test_t0175_host_macos_backend.py`、`tests/integration/test_t0175_macos_desktop_runtime_integration.py`（9 passed），关联回归 `test_next_core.py`、`test_next_core_subsystems.py`、`test_next_core_asgi_lifecycle.py`、`test_repo_hygiene.py`、`test_t044_gate_contract.py`（27 passed）、`test_t028_image_identity.py`、`test_a30_build_wiring_suite.py`、`test_t051_shared_redaction.py`、`test_t126_http_deploy_and_cookie_security.py`（35 passed）、`test_t045_e2e_host_port_allocation.py`、`test_t0346_launch_flag_regressions.py`（8 passed），以及 `scripts/export_state_protocol.py --check` 与 `npm run check:api --prefix src/frontend`，全部通过。
- 总体判断：Round 1 的 5 条 finding 已有 4 条彻底消除、第 5 条中主要缺口也已补齐，但 `AC-0002` 的 `caffeinate` 辅助子进程退出校验在 `tests/integration/test_t0175_macos_desktop_runtime_integration.py:387-388` 命中「条件跳过弱化断言」（`and handle.caffeinate_proc is not None`），存在 1 条 `important` 阻断项，本轮判定 FAIL。
- 系统性 follow-up：无（完整桌面壳打包、数据迁移与 OMS 真机 GUI E2E 已分别由 `t0349`、`t0350`、`t0351` 承接）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0175_macos_engine_artifacts.py`（3 passed）与 `tests/unit/test_t0175_host_macos_backend.py::test_resolve_engine_cdp_screenshot_fallback_caffeinate_timeout_and_cli` 并核对断言，确认覆盖 `darwin-arm64` / `darwin-x64` 清单与 Mach-O 校验、未批准版本、缺失/篡改文件、`latest_version*` 标记、4 类绕过环境变量、`run_version_probe=True`、`darwin-x64` Ed25519 归档安装、tar 越界拒绝及无 `binary_override` 的 `resolve_and_verify_engine()` 接线。
- AC-0002：TICK-VOID，trust_prior。真实 CloakBrowser 145 图形窗口可见可输入与 Cookie/`localStorage` 持久化受无图形会话限制依赖 `docs/tasks/t0175_standalone_desktop_app/progress.md` 黑盒实测；自动化层虽已验证无 `--no-sandbox` 启动、同 `user_data_dir` 重启持久化、`DevToolsActivePort` / `Browser.close` 与 helper 退出，但 `tests/integration/test_t0175_macos_desktop_runtime_integration.py:387-388` 将 `caffeinate_proc` 退出断言置于 `and handle.caffeinate_proc is not None` 条件内，命中「条件跳过弱化断言」（见 `t0175_test_f0006`）。
- AC-0003：TICK-VALID，trust_prior。真实 macOS 原生窗口前置激活与原生窗口截图受无图形会话限制依赖 `docs/tasks/t0175_standalone_desktop_app/progress.md` 黑盒实测（`200 {"activated": true}` 与 `656090` B 原生 PNG）；自动化层独立重跑 `tests/unit/test_t0175_host_macos_backend.py` 与 `tests/integration/test_t0175_macos_desktop_runtime_integration.py` 并核查代码，确认已去掉 `mock.patch.object(backend, "spawn")` 改为真实桩句柄，验证 `evaluate_idle_sleep` 保活与 `manually_stopped=True` / 外部退出收敛、`/activate`、`/artifacts` 对账、ASGI 二进制 `image/png` `/preview`（与停机 `404`）及 CDP 回退。
- AC-0004：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0175_host_macos_backend.py`（5 passed）与 `tests/integration/test_t0175_macos_desktop_runtime_integration.py`（1 passed）并核对断言，确认覆盖 HTTP/HTTPS/SOCKS5 代理桥的 `GET` 与 `CONNECT`（含 half-close、keep-alive 隔离与 `NO_PROXY` 免疫）、启动参数防泄露标志（`--disable-quic`、`--force-webrtc-ip-handling-policy=disable_non_proxied_udp`）、真实子进程经回环代理桥出站命中 `upstream_hits`，以及无条件校验命令行、`caplog`、`repr(proxy_bridge)` 与 4 类状态快照均不含代理密码，停机后代理桥端口关闭。
- AC-0005：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0175_host_macos_backend.py::test_desktop_mode_rejects_windows_profile_reports_capabilities_and_keeps_active_window_awake` 并核对断言，确认 `GET /api/v1/system/capabilities` 上报 `remote_display_supported=false`、`runnable_platforms=["macos"]`、`ip_protection_level="browser_args_only"`，启动 `windows` 环境返回 `422 unsupported_platform`（含 `supported_platforms=["macos"]`）且 `observed_state == "stopped"`、未改动平台与 seed，`/stream/{id}/surface` 以 `code == 4409` 关闭。

coverage = 3 / 5
建议合并前人工抽查 trust_prior 项

reviewed_scope: abe2c23737f34244

verdict: FAIL

## Round 3 (2026-12-08T16:33:52+08:00)

- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：3
- reviewed_at：2026-12-08T16:33:52+08:00

### Findings

无。

### 结论

- 前轮 finding 复核：
    - `t0175_test_f0001` 已消除。集成测试捕获实际出站回包和上游认证命中，逐次检查浏览器实参，并对日志和四个状态接口无条件断言脱敏。SOCKS5 隧道已做收发断言。
    - `t0175_test_f0002` 已消除。生产后端拉起真实桩进程，覆盖零远程观众的活跃窗口保活、人工停止、进程异常退出对账和二进制 PNG HTTP 预览。
    - `t0175_test_f0003` 已消除。独立覆盖引擎校验接线、DevTools 可连、停止后主进程及桩辅助进程退出。macOS 集成测试按平台断言辅助进程已创建且已退出。
    - `t0175_test_f0004` 已消除。两架构具备真实签名流程和固定摘要覆盖，保留缺失、篡改、版本探针、禁止更新标记和环境变量拒绝断言，签名归档新增通过缓存符号链接安装验证。
    - `t0175_test_f0005` 已消除。运行时能力、Windows 拒绝且身份保持、WebSocket 关闭码、CLI 互斥与后台句柄行为均有断言。
    - `t0175_test_f0006` 已消除。`tests/integration/test_t0175_macos_desktop_runtime_integration.py:387-394` 仅以 Darwin 为条件，`caffeinate_proc is not None` 及退出码断言都必须执行。独立真机探测额外确认 `caffeinate` 在浏览器运行时存活，停止后两进程均有退出码。
- 改测方向复核：基线原有测试未改动。三个交付测试文件均为新增，近轮变更对齐固定摘要、签名缓存安装和异常资源回收契约，未用更宽预期替代硬断言。
- 本轮新发现：0 条。独立运行三份专项测试共 15 项全过。未发现独占、屏蔽错误、删反断言或让关键逻辑通过桩替代的情况。对断连、等待端口期间取消等异常测试，注入点仅控制连接结果和事件时序，被测回收逻辑照常执行。实际协议及进程效果另有回环连接和真实子进程测试复核。
- 未进表的提示：可增加进程先退出时的辅助进程回收回归，以及代理处理 HTTP 中间响应的回归，对应代码评审中的失败路径。独立 KimiCU 复验未能按测试窗口 PID 唯一绑定，未执行点击或输入，本轮原生窗口证据采用既有实机结果。
- 总体判断：前两轮测试阻断项均已消除，当前专项测试与实机证据支撑测试轴验收。实现侧发现由独立代码评审裁定。
- 系统性 follow-up：完整桌面壳与用户场景 GUI E2E 由 t0349、t0351 承接。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑 `tests/unit/test_t0175_macos_engine_artifacts.py` 四个用例，核对 Ed25519、两架构 Mach-O、签名归档经缓存符号链接安装、版本及绕过拒绝、缺失与篡改拒绝。
- AC-0002：TICK-VALID，trust_prior。查看原生 Apple Silicon 与 Intel/Rosetta 黑盒记录核对真实运行和重启后 Cookie、localStorage 保留，独立集成复跑与真机探测实证无沙箱禁用参数、DevTools 交互和停止后主进程及辅助进程回收，原生可操作性沿用当前实机和 s0031 证据。
- AC-0003：TICK-VALID，trust_prior。核对 Apple Silicon 黑盒激活和 PNG 记录，独立运行测试验证本地下载对账、前置接口、二进制预览与停机 404，以及真实桩进程存活且零远程观众时不会休眠。
- AC-0004：TICK-VALID，re_verified。独立重跑回环代理和宿主集成测试，验证 HTTP/HTTPS/SOCKS5 转发、带认证出站、代理防泄露开关、日志实参与状态接口脱敏及停止回收。
- AC-0005：TICK-VALID，re_verified。独立重跑平台拒绝与能力测试，Windows 目标返回 422 且保持 seed 和平台，公开能力字段准确，远程表面 WebSocket 以 4409 关闭。

coverage = 3 / 5
建议合并前人工抽查 trust_prior 项

reviewed_scope: adecd8bae1c1d5b5

verdict: PASS

## Round 4 (2026-12-08T16:38:32+08:00)

- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：4
- reviewed_at：2026-12-08T16:38:32+08:00

### Findings

无。

### 结论

- 前轮 finding 复核：`t0175_test_f0001` 至 `t0175_test_f0006` 的有效断言均保留。独立重跑三份专项测试 18 项全部通过，确认真实代理出站及脱敏、预览及保活、进程回收、引擎签名校验、平台拒绝及能力 API。macOS 集成测试仍要求 `caffeinate` 进程存在且停止后退出。
- 第三轮代码阻断对应回归：`tests/unit/test_t0175_host_macos_backend.py:511-550` 启动真实 TCP 上游，分别发送合并的 103/200 响应，及客户端收到 103 后才发出的 200 响应。两种路径均断言中间头字节完整和最终状态及正文存在。`tests/unit/test_t0175_host_macos_backend.py:571-604` 启动真实独立进程组，同组 helper 先安装退出信号处理器并确认就绪，组长退出后再调用实际后端停止流程，等待 helper 的退出处理标记。
- 改测方向复核：基线原有测试未变，本轮新增的三项参数化或进程用例直接覆盖此前失败路径。响应分支仅控制上游分包，客户端两条路径均须完成所有断言。退出用例使用操作系统进程和信号，无替换回收行为。
- 本轮新发现：0 条。核对实机记录确认真实浏览器 renderer 收到文本输入，DOM 值和 input 事件均匹配。Docker 与真实 Chrome E2E 门禁记录为 12 项通过。
- 未进表的提示：实机输入使用 Chrome DevTools 输入事件，操作系统键盘事件及完整壳交互由 t0351 GUI 验收覆盖。
- 总体判断：测试轴覆盖全部验收项，两个新增回归均触达生产转发和进程生命周期。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑两架构制品专项，验证签名、缓存目录符号链接安装、版本和 Mach-O 检查，以及缺失、篡改及绕过拒绝。
- AC-0002：TICK-VALID，trust_prior。核对真实 Chromium renderer 收到输入事件及重启保留 Cookie/存储的证据，独立复跑真实子进程启停、`caffeinate` 与组长先退出后的辅助进程回收测试。
- AC-0003：TICK-VALID，trust_prior。核对实机窗口激活和 PNG 预览记录，独立重跑下载对账、二进制预览、停止边界及无观众时本机保活测试。
- AC-0004：TICK-VALID，re_verified。独立复跑 HTTP/HTTPS/SOCKS5 认证转发、脱敏与停止回收，真实 TCP 连接验证 103 与 200 合并或分离时均保留最终响应。
- AC-0005：TICK-VALID，re_verified。独立复跑平台、能力与远程流约束测试，验证 422 拒绝 Windows 启动且原 seed、平台保持，能力字段正确。

coverage = 3 / 5
建议合并前人工抽查 trust_prior 项

reviewed_scope: cbfee2b4c6231ca3

verdict: PASS

## Round 5 (2026-12-08T16:42:49+08:00)

- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：5
- reviewed_at：2026-12-08T16:42:49+08:00

### Findings

无。

### 结论

- 前轮 finding 复核：`t0175_test_f0001` 至 `t0175_test_f0006` 的修复保持。独立重跑三份专项套件，19 项全部通过。
- 第四轮代码阻断对应回归：`tests/unit/test_t0175_host_macos_backend.py:571-619` 给真实进程组增加可重复触发的系统调用异常。组长已退出，后端向同组辅助进程发送真实终止信号；仅目标组首次信号 0 探测注入 `PermissionError`。普通与异常分支均断言收到退出信号的 helper 标记，另断言故障注入确实发生。独立重跑采用默认 SIGTERM 行为的 Darwin 实进程探针 32 次，每次先核实组长退出后组仍存在，再验证生产停止流程完成且进程组返回无此组。
- 改测方向复核：新增参数化分支保留原正常路径断言，只在操作系统探测边界模拟错误。浏览器组启动、信号发送、后续探测及会话停止均执行真实路径。HTTP 103 分包与合包回归仍完整执行。
- 本轮新发现：0 条。已查验最终 Apple Silicon 黑盒记录，真实浏览器 renderer 收到输入事件，原生窗口激活、PNG 预览、认证代理访问及重启持久化均有断言或可观察结果。
- 未进表的提示：最终交付指纹对应的 Docker 与 Chrome 全量端到端门禁在本轮复审时仍在运行。
- 总体判断：测试轴通过。确定性异常用例与重复真实系统探针共同覆盖 macOS 辅助进程退出期间的短暂权限错误。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑两架构制品签名、Mach-O、六文件摘要以及缓存安装、缺失、篡改、禁止更新及不受信版本测试。
- AC-0002：TICK-VALID，trust_prior。核对最终实机输入和重启持久化记录。独立复跑真实辅助进程启停、间歇 EPERM 及 32 次组长先退出的默认终止信号探针，确认停止后进程组消失。
- AC-0003：TICK-VALID，trust_prior。读取最终实机窗口激活与 PNG 记录，独立复跑目录对账、二进制预览、停机结果和无远程观众时本机保活测试。
- AC-0004：TICK-VALID，re_verified。独立重跑 HTTP/HTTPS/SOCKS5 认证出站、日志和状态脱敏、连接停止、真实 TCP 分包与合包的中间响应回归。
- AC-0005：TICK-VALID，re_verified。独立重跑 Windows 启动拒绝和身份保持、能力 API 字段与远程显示关闭码断言。

coverage = 3 / 5
建议合并前人工抽查 trust_prior 项

reviewed_scope: b26df9bc80ccc592

verdict: PASS
