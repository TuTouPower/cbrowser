# Task review t0175（reviewer_focus: 代码）

- task：`t0175_standalone_desktop_app`
- spec：`docs/tasks/t0175_standalone_desktop_app/task.md`
- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：1
- reviewed_at：2026-12-08T15:39:37+08:00

## Findings

### t0175_code_f0001 - `LocalAuthProxyBridge._forward_connect` 响应帧序错乱且异常路径泄漏上游套接字

- 严重度：important
- 锚点：AC-0004（以及「行为缺陷」：HTTPS CONNECT 代理隧道建立时响应帧错序或上游超时导致套接字泄漏）
- 位置：`src/backend/cbrowser/next_core/host_macos_backend.py:369-400`
- 问题：在 `LocalAuthProxyBridge._forward_connect` 中存在两处实现缺陷：1）第 391-393 行检测到上游 `up_buf` 在 `\r\n\r\n` 后附带额外字节时，在第 399 行发送 `HTTP/1.1 200 Connection Established\r\n\r\n` **之前**就先把 `up_buf[up_sep + 4 :]` 写入 `client_w`，直接破坏 HTTP CONNECT 响应头与 TLS 握手边界；2）第 369 行 `_open_upstream()` 成功建立连接后，若后续 `up_w.drain()` 或 `up_r.read()`（第 380 行）超时/断连抛出异常，跳转至第 394 行 `except Exception:` 分支并返回时未关闭 `up_w`，造成上游连接描述符持续泄漏（同时第 379-383 行的 `up_buf` 读取循环缺少最大头长度上限）。
- 建议：在确认 `up_w` 移交给 `_relay_bidirectional` 前用 `try/except` 保证异常分支关闭 `up_w`；将 `up_buf[up_sep + 4 :]` 延后到写入 `HTTP/1.1 200 Connection Established\r\n\r\n` 之后再发送；并为 `up_buf` 增加响应头上限检查与精确的状态码判断（解析响应码是否为 `200` 而非子串 `b" 200 "`）。

### t0175_code_f0002 - 回环 CDP 截图回退在真实窗口体积下被 1 MiB 帧上限截断、阻塞事件循环且受外部代理环境变量劫持

- 严重度：important
- 锚点：AC-0003（以及「行为缺陷」：无屏幕录制权限回退 CDP 截图失败返回 404，且宿主机设 `HTTP_PROXY` 时 CDP 预览/关闭/自动化隧道失效）
- 位置：`src/backend/cbrowser/next_core/host_macos_backend.py:541-560,792-808,836-854`
- 问题：1）`_cdp_capture_screenshot`（第 552 行）和 `open_cdp_tunnel`（第 853 行）调用 `websockets.connect(...)` 时未传入 `max_size`（当前环境 `websockets 17.4` 默认仅 `1048576` B = 1 MiB）。依 `d0057` 实测，macOS CloakBrowser 窗口 PNG 截图约 1.34 MiB（Base64 JSON 约 1.79 MiB），`Page.captureScreenshot` 响应将触发 `PayloadTooBig`，被第 559 行 `except Exception: return None` 静默吞掉导致预览回退恒失败；2）`_cdp_capture_screenshot`（第 547 行）直接在 `async def` 中同步调用 `urllib.request.urlopen(...).read()` 阻塞单核 ASGI 事件循环（与第 798、845 行的 `asyncio.to_thread` 不一致）；3）三处访问 `127.0.0.1:<cdp_port>` 的 `urllib.request.urlopen`（第 547、799、846 行）与 `websockets.connect`（第 552、803、853 行，默认 `proxy=True`）均未禁用代理（对比 `guest_daemon.py:1104-1109` 显式传入 `max_size=32 * 1024 * 1024, proxy=None`），宿主机存在 `HTTP_PROXY`/系统代理且未豁免 `127.0.0.1` 时回环 CDP 全部被错误路由至外部代理。
- 建议：为 `127.0.0.1` CDP HTTP 查询统一使用 `asyncio.to_thread` + `urllib.request.build_opener(urllib.request.ProxyHandler({}))`，并为三处 `websockets.connect` 显式设置 `proxy=None` 及足够的 `max_size=32 * 1024 * 1024`。

### t0175_code_f0003 - `LocalAuthProxyBridge._forward_http` 与 `_pipe_stream` 未处理长连接复用与半关闭流，后续明文 HTTP 请求绕过鉴权注入

- 严重度：important
- 锚点：AC-0004（以及「行为缺陷」：明文 HTTP 代理长连接第 2 个请求缺失 `Proxy-Authorization` 或错发往首个 SOCKS5 目标，客户端 `SHUT_WR` 半关闭中断响应）
- 位置：`src/backend/cbrowser/next_core/host_macos_backend.py:145-182,306-320,425-467`
- 问题：1）`_forward_http`（第 427-461 行）剥离 `Proxy-Connection` 后仅向请求注入 `Connection: close`，却在进入 `_relay_bidirectional` 后原样透传上游响应且未强制向客户端回写 `Connection: close`；当上游 HTTP 代理或目标站点保持连接未立即关闭（如带 `Content-Length` 的 HTTP/1.1 响应），Chromium 会在同一本地代理套接字上发送第 2 个 `http://` 请求，该请求直接走 `_relay_bidirectional` 旁路导致既缺失 `Proxy-Authorization` 头（上游返回 407），在 SOCKS5 模式下还会错误发送至首个请求建立的目标主机套接字；2）`_pipe_stream`（第 156-157 行）在任一方向遇到 EOF 后无条件调用 `writer.close()`。当客户端发送请求后执行写半关闭（`SHUT_WR`），`t_c2u` 触发 `up_w.close()` 关闭整个双向 `asyncio` 传输通道，直接截断 `t_u2c` 尚在接收的上游响应；3）`_handle_client_wrapper`（第 306-320 行）未捕获 `_handle_client` 的 `TimeoutError`/`OSError`（如浏览器预连接超时或断开），产生未回收的后台 Task 异常。
- 建议：在 `_pipe_stream` 正常读到 EOF 时优先使用 `writer.write_eof()`（仅关闭写半部）而在 `_relay_bidirectional` 的 `finally` 统一关闭双端传输；在 `_forward_http` 中向客户端与上游两端明确强制单次短连接（或按 HTTP 响应头界定并注入 `Connection: close`），避免复用同一 `_relay_bidirectional` 隧道；在 `_handle_client_wrapper` 中收敛预期网络超时与断连异常。

### t0175_code_f0004 - `HostMacosSandboxBackend.resolve_and_verify_engine()` 未向 `enforce_pinned_engine_env()` 传递固定版本与摘要，导致版本/哈希覆盖环境变量未失败封闭

- 严重度：minor
- 锚点：AC-0001
- 位置：`src/backend/cbrowser/next_core/host_macos_backend.py:647-655`
- 问题：`resolve_and_verify_engine()` 在第 648 行调用 `enforce_pinned_engine_env(os.environ, allow_binary_override=False)` 时未传入 `expected_build` 与 `expected_binary_sha256`（对照 `engine_artifacts.py:542,613,852` 均传入 `artifact.engine_build` 与 `artifact.binary_sha256`）。由于 `check_forbidden_engine_env`（`engine_artifacts.py:334-355`）仅在两者非空时校验 `CLOAKBROWSER_VERSION`、`CBROWSER_ENGINE_BUILD` 与 `CBROWSER_ENGINE_BINARY_SHA256`，当环境中存在冲突的上述变量时 `HostMacosSandboxBackend` 不会在启动前失败封闭（虽实际磁盘校验仍按固定版本执行）。
- 建议：在调用 `enforce_pinned_engine_env` 前先通过 `get_approved_artifact(tag, self.engine_build)` 解析目标制品，传入 `expected_build=artifact.engine_build` 与 `expected_binary_sha256=artifact.binary_sha256`。

### t0175_code_f0005 - `install_verified_engine_archive` 在校验解包文件前即删除并替换目标缓存目录，破坏原子性

- 严重度：minor
- 锚点：AC-0001（「行为缺陷」：校验失败时破坏既有有效缓存并在 `cache_dir` 遗留未通过校验的 `chromium-<build>` 目录）
- 位置：`src/backend/cbrowser/engine_artifacts.py:579-592,625-632`
- 问题：`install_verified_engine_archive` 在第 579-581 行先执行 `shutil.rmtree(target_dir)` 与 `os.replace(str(staging_dir), str(target_dir))`，直到第 586 行才调用 `verify_extracted_engine_cache`。一旦解包后校验失败（例如 `darwin-x64` 的 `missing_pinned_digest`、`corrupted_engine_file`、`macho_architecture_mismatch` 或 `version_probe_mismatch`），原有可用缓存已被删除，且在 `cache_dir` 留下未验证通过的 `chromium-<build>` 目录；后续 `ensure_verified_engine_cache`（第 625 行）见目录已存在将直接复核失败而不会重新下载修复。
- 建议：在 `staging_dir` 完成 Mach-O/ELF 头、文件摘要与 `--version` 探针校验后再原子替换 `target_dir`，或校验失败时将临时目录移回/清理。

### t0175_code_f0006 - `HostMacosSandboxBackend.stop()` 仅抑制 `OSError`，`caffeinate_proc.wait(timeout=2)` 超时将中断浏览器与代理桥清理

- 严重度：minor
- 锚点：AC-0002 / AC-0004（「行为缺陷」：`caffeinate` 退出超时抛出 `TimeoutExpired` 导致跳过浏览器进程终止与本地代理桥停止）
- 位置：`src/backend/cbrowser/next_core/host_macos_backend.py:766-790`
- 问题：第 767-769 行仅用 `with suppress(OSError):` 包裹 `handle.caffeinate_proc.terminate(); handle.caffeinate_proc.wait(timeout=2)`，但 `Popen.wait` 超时抛出的是 `subprocess.TimeoutExpired`（继承自 `SubprocessError`，非 `OSError`）。若 `caffeinate` 未在 2 秒内退出，异常将直接中断 `stop()`，导致 Chromium 进程组、本地代理桥端口及 `Singleton*` 清理全部跳过。
- 建议：使用 `with suppress(OSError, subprocess.SubprocessError):` 并增加超时 `kill()` 兜底，且用 `try/finally` 确保无论前置清理是否异常都执行 `handle.proxy_bridge.stop()`。

### t0175_code_f0007 - 多个新增与扩写函数的圈复杂度超过 15 阈值，建议拆分职责

- 严重度：minor
- 锚点：代码质量（圈复杂度标准：新建或净增分支后 McCabe CC ≥ 15）
- 位置：`src/backend/cbrowser/next_core/host_macos_backend.py:48,256,406,658`、`src/backend/cbrowser/next_core/cli.py:52`、`src/backend/cbrowser/next_core/sandbox_zygote.py:344,540`
- 问题：本 task 新建或扩写分支的函数中，下列函数圈复杂度达 `>= 15` 阈值：`build_macos_cloakbrowser_launch_argv`（CC=15）、`LocalAuthProxyBridge._socks5_connect`（CC=17）、`LocalAuthProxyBridge._forward_http`（CC=22）、`HostMacosSandboxBackend.spawn`（CC=18）、`cli.main`（CC=22）、`ZygoteSandboxCoordinator._start_profile_unlocked`（CC=21）、`ZygoteSandboxCoordinator.evaluate_idle_sleep`（CC=24），部分原因已伴随上文连接处理与清理分支遗漏。
- 建议：将 `LocalAuthProxyBridge` 拆出独立模块并拆分 HTTP/SOCKS5 请求头重写与握手子函数；拆分 `cli.main` 的 backend 构建辅助函数。

## 结论

- 本轮新发现：7 条（important 3 条：`t0175_code_f0001`~`t0175_code_f0003`；minor 4 条：`t0175_code_f0004`~`t0175_code_f0007`）
- 未进表的提示：
    - **文件过大提示（按降级规则不进 finding 表）**：新建 `src/backend/cbrowser/next_core/host_macos_backend.py`（882 行 ≥ 800）建议将 `LocalAuthProxyBridge` 与 `HostMacosSandboxBackend` 拆分为两个模块；净增文件 `src/backend/cbrowser/engine_artifacts.py`（929 行 ≥ 800）、`src/backend/cbrowser/next_core/control_server.py`（1609 行 ≥ 800）、`src/backend/cbrowser/next_core/asgi_app.py`（1170 行 ≥ 800）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（629 行 ≥ 400）亦超相应阈值，建议在后续拆解时避免继续堆大单文件。
    - **圈复杂度提示（CC 10~14）**：`engine_artifacts.py:_verify_binary_header`（CC=11）、`_safe_extract_tar_gz`（CC=13）、`install_verified_engine_archive`（CC=12）、`main`（CC=13），`host_macos_backend.py:_cdp_capture_screenshot`（CC=11）、`stop`（CC=13），`sandbox_zygote.py:__init__`（CC=12）、`_stop_profile_unlocked`（CC=13）。
    - **设计/一致性提示**：1）`engine_artifacts.py:get_approved_artifact()` 默认分支由 `current_linux_platform_tag()` 改为 `current_platform_tag()`，在 macOS 下不传 `--platform` 执行 `describe --shell` 将返回 `darwin-arm64` 145 而非旧版 `scripts/deploy.sh`（已被 ADR `20261104_release.md` 标为 `Superseded`）预期用于 Linux 容器的 `linux-arm64` 146；2）`darwin-x64` 按 `task.md` 未知契约登记为 `TRUST_SOURCE_X64_ARCHIVE_ONLY`（`binary_sha256=None`），若 Intel Mac 正式运行时调用 `verify_extracted_engine_cache` 将报 `missing_pinned_digest`；3）`asgi_app.py:595-601` 与 `control_server.py:771-775` 重复计算 `remote_display_supported`，可收敛到 `ZygoteSandboxCoordinator` 属性；4）`asgi_app.py:324` 先执行 `reconcile_exited_sandboxes()` 再遍历 `active_sandboxes` 同步下载，若浏览器在下载完成后 1 秒内主动退出会跳过该轮主动 SSE 推送（仍可通过 `GET /artifacts` 按需对账）；5）`_default_macos_capture_window` 每次调用起临时 `/usr/bin/swift` 进程（实测空命中耗时 ~0.31s，且无 Xcode Command Line Tools 的宿主会失败并回退至 CDP）。
- 总体判断：存在 3 条 `important` 阻塞缺陷（`LocalAuthProxyBridge` CONNECT 帧序错乱与连接泄漏、明文 HTTP 长连接绕过鉴权与半关闭截断、回环 CDP 截图受 1 MiB 帧上限与代理环境变量影响且阻塞事件循环），在修复并重审通过前不可合入，判 FAIL。
- 系统性 follow-up：无（`t0349`、`t0350`、`t0351` 已涵盖后续桌面壳打包、数据迁移与真实桌面 GUI E2E；`darwin-x64` 实机摘要固定如在 Intel Mac 交付前启用可在 `t0349` 顺带补齐或单独立项）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对 `src/backend/cbrowser/engine_artifacts.py` 已登记 `darwin-arm64`/`darwin-x64` `145.0.7632.109.2`（含 `darwin-arm64` 6 个核心文件 SHA-256、Mach-O 头/架构检查、Ed25519 签名与防绕过校验），且重跑 `tests/unit/test_t0175_macos_engine_artifacts.py` 3 项通过（`install_verified_engine_archive` 原子顺序与 `resolve_and_verify_engine` 传参瑕疪已记为 minor）。
- AC-0002：TICK-VALID，trust_prior。核对 `src/backend/cbrowser/next_core/host_macos_backend.py`（`build_macos_cloakbrowser_launch_argv`、`spawn`、`stop`）无 Docker 依赖、禁注 `--no-sandbox`、复用 `user_data_dir` 且子进程集成测试通过；真实 `Chromium.app` 图形窗口可见可输入依赖 `s0031`/`d0057` 先验实测（将在 `t0351` 做真实 GUI 端到端验收）。
- AC-0003：TICK-VOID，re_verified。`AppKit` 窗口置前（实测 `_default_macos_activate_window(-1)` 可运行）、下载对账与 `evaluate_idle_sleep` 桌面保活已在代码与单测/集成测试核实，但无屏幕录制权限时回退 `_cdp_capture_screenshot` 存在 `websockets` 默认 1 MiB 帧上限截断正常 PNG（`d0057` 实测 1.34 MiB）、同步 `urlopen` 阻塞事件循环及未设置 `proxy=None` 等阻塞缺陷（`t0175_code_f0002`）。
- AC-0004：TICK-VOID，re_verified。`build_macos_cloakbrowser_launch_argv` 启用了防泄露参数且代理密码不进命令行/日志/状态快照，但 `LocalAuthProxyBridge` 存在 CONNECT 帧序错乱与异常连接泄漏（`t0175_code_f0001`）以及 HTTP 长连接复用绕过鉴权、半关闭截断响应（`t0175_code_f0003`）等协议与资源缺陷。
- AC-0005：TICK-VALID，re_verified。核对 `src/backend/cbrowser/next_core/sandbox_zygote.py`、`control_server.py`、`asgi_app.py` 与 `schemas/openapi/cbrowser_v1.json`，启动 `windows` 平台稳定返回 `422 unsupported_platform` 且不改写 seed/平台，`/api/v1/system/capabilities` 上报 `remote_display_supported=false`、`runnable_platforms=["macos"]`、`ip_protection_level="browser_args_only"`，`/stream/{id}/surface` 以 `4409` 关闭并有测试通过。

coverage = 4 / 5

reviewed_scope: 025f1b1e3c5e9df3
verdict: FAIL

## Round 2 (2026-12-08T16:15:40+08:00)

- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：2
- reviewed_at：2026-12-08T16:15:40+08:00

### Findings

#### t0175_code_f0008 - `install_verified_engine_archive` 未解析 `staging_dir` 路径即调用 `_verify_build_dir`，在 macOS `/tmp` 或 `/var` 符号链接路径下必报 `missing_engine_binary`

- 严重度：important
- 锚点：AC-0001（以及「行为缺陷」：Round 2 修复 `t0175_code_f0005` 改在 `staging_dir` 校验后，传入 `/tmp/...` 或 `tempfile.mkdtemp()` 等经符号链接的 `cache_dir` 时合法已签名引擎归档安装必败）
- 位置：`src/backend/cbrowser/engine_artifacts.py:563-584,690-691,753-754`
- 问题：Round 2 为先验 staging 再原子替换，将 `install_verified_engine_archive` 改为在 `staging_dir = cache_dir / f".staging-..."` 直接调用 `_verify_build_dir(staging_dir, artifact, run_version_probe=run_version_probe)`，但未像 `verify_extracted_engine_cache`（第 815、834 行）那样先执行 `cache_dir.resolve(strict=True)`。`_verify_build_dir` 第 753-754 行（`binary = candidate.resolve(strict=True); binary.relative_to(build_dir)`）及 `_verify_pinned_files` 第 690-691 行（`resolved_file = target_path.resolve(strict=True); resolved_file.relative_to(build_dir)`）会将 macOS `/tmp`、`/var` 解析为 `/private/tmp`、`/private/var`，而未解析的 `staging_dir` 仍保留 `/tmp/...` 或 `/var/...` 前缀，引发 `ValueError` 并被第 755 行捕获抛出 `EngineArtifactError("missing_engine_binary", "Engine binary missing or escaped cache: ...")`（单测仅因 pytest `tmp_path` 已预先解析 `/private/var/folders/...` 而未暴露，在 `/tmp/.../engine-cache` 传入合法 Ed25519 签名归档已实测复现必败）。
- 建议：在 `install_verified_engine_archive` 第 563 行 `cache_dir.mkdir(parents=True, exist_ok=True)` 后取 `resolved_cache = cache_dir.resolve(strict=True)` 并基于 `resolved_cache` 构造 `staging_dir` 与 `target_dir`（同时确保 flatten 重命名后的 `staging_dir` 同样为已解析路径）。

#### t0175_code_f0009 - `LocalAuthProxyBridge._forward_connect` 在发送 `200` 响应后至 `_relay_bidirectional` 前缺少清理保护，断连或取消时泄漏上游连接

- 严重度：important
- 锚点：AC-0004（以及「行为缺陷」：客户端在 CONNECT 建连冲刷期断连或 `stop()` 取消任务时 `up_w` 未关闭导致上游连接与文件描述符泄漏）
- 位置：`src/backend/cbrowser/next_core/local_proxy_bridge.py:438-456`
- 问题：`_open_connect_upstream`（第 426-429 行）自身已在异常时关闭 `up_w`，因此 `_forward_connect` 第 439-447 行 `except Exception:` 内的 `if up_w is not None: up_w.close()` 实际不可达；而 `_open_connect_upstream` 返回已建立的 `(up_r, up_w)` 后，第 449-456 行在写入 `HTTP/1.1 200 Connection Established\r\n\r\n`、`up_trailing`、`body_prefix` 并执行 `await client_w.drain()` / `await up_w.drain()` 期间没有任何 `try/except` 或 `try/finally` 保护。一旦客户端在冲刷期提前断开（`ConnectionResetError`）或 `LocalAuthProxyBridge.stop()` 取消连接任务（`asyncio.CancelledError`），控制流在进入 `_relay_bidirectional` 前直接退出，`_handle_client_wrapper` 仅关闭 `client_w`，已注册在事件循环 selector 上的 `up_w` 传输句柄保持打开直到上游超时，造成文件描述符与连接泄漏。
- 建议：在 `_forward_connect` 第 448 行之后用 `try: ... except BaseException: with suppress(Exception): up_w.close(); raise`（或 `try/finally` 确保在未移交给 `_relay_bidirectional` 或发生异常时关闭 `up_w`）包裹第 449-456 行。

#### t0175_code_f0010 - `LocalAuthProxyBridge._socks5_consume_bind_addr` 读取缺少超时，且 `_send_http_request_body` 在 `Content-Length: 0` 时未阻断残留 `body_prefix`

- 严重度：minor
- 锚点：代码质量（边界条件与超时一致性）
- 位置：`src/backend/cbrowser/next_core/local_proxy_bridge.py:325-334,512-526`
- 问题：1）`_socks5_authenticate` 与 `_socks5_connect` 均对读取操作包裹了 `asyncio.wait_for(..., timeout=self._connect_timeout_sec)`，但 `_socks5_consume_bind_addr`（第 325-334 行）的 `await up_r.readexactly(...)` 未加超时约束，若 SOCKS5 上游在返回 4 字节头后停滞将无限期挂起该协程；2）`_send_http_request_body`（第 516-526 行）在 `req_len is not None and req_len > 0` 分支之后仍无条件执行 `elif body_prefix:`，当请求显式声明 `Content-Length: 0` 但同一读缓冲附带多余字节时，仍会将 `body_prefix` 写入上游。
- 建议：在 `_socks5_consume_bind_addr` 为每处 `readexactly` 施加 `asyncio.wait_for(..., timeout=self._connect_timeout_sec)`；将第 524 行收紧为 `elif req_len is None and body_prefix:`。

#### t0175_code_f0011 - `HostMacosSandboxBackend.spawn` 在 `Popen` 后等待 `DevToolsActivePort` 期间被取消未清理浏览器、`caffeinate` 与代理桥

- 严重度：minor
- 锚点：AC-0002 / AC-0004（异常路径资源清理一致性）
- 位置：`src/backend/cbrowser/next_core/host_macos_backend.py:420-450`
- 问题：`spawn()` 的 `try ... except BaseException:` 在第 434-437 行即告结束，第 439-440 行紧接启动 `caffeinate_proc` 并等待 `_wait_for_devtools_port(proc, spec.user_data_dir)`。若协程在等待 `DevToolsActivePort` 期间被取消（`asyncio.CancelledError`），此时句柄尚未写入 `coordinator.active_handles`，已拉起的 Chromium 进程组、`caffeinate` 子进程与 `LocalAuthProxyBridge` 不会被回收。
- 建议：在 `Popen` 成功后的初始化步骤（第 439-440 行）增加异常/取消兜底清理，停止 `caffeinate_proc`、终止浏览器进程组并 `await bridge.stop()`。

### 结论

- 前轮 finding 复核：
    - `t0175_code_f0001`（important）：**修不彻底**。`local_proxy_bridge.py:404-456` 已修正响应帧序（先写 `200 Connection Established\r\n\r\n` 再转发 `up_trailing`）、补齐响应头上限 `_MAX_HTTP_HEAD_BYTES` 与 `_STATUS_CODE_RE` 状态码解析，并在 `_open_connect_upstream` 异常分支关闭 `up_w`；但 `_forward_connect:449-456` 在 `drain()` 至移交 `_relay_bidirectional` 之间仍缺失 `up_w` 关闭保护（已单列 `t0175_code_f0009`）。
    - `t0175_code_f0002`（important）：**已消除**。`host_macos_backend.py:42,196-228,496-512,541-559` 统一使用 `_fetch_loopback_cdp_json`（`asyncio.to_thread` + `urllib.request.ProxyHandler({})`），且三处 `websockets.connect` 均显式传入 `max_size=_CDP_WS_MAX_BYTES`（32 MiB）与 `proxy=None`。
    - `t0175_code_f0003`（important）：**已消除**。`local_proxy_bridge.py:59-72,130-225,358-374,528-582` 已将 `_pipe_stream` EOF 改为 `writer.write_eof()` 保留 `SHUT_WR` 半关闭、在 `_forward_http` 按单次响应边界注入 `Connection: close` 后关闭两端连接，并在 `_handle_client_wrapper` 收敛 `TimeoutError`/`OSError`/`IncompleteReadError`/`CancelledError`（剩余次要边界记为 `t0175_code_f0010`）。
    - `t0175_code_f0004`（minor）：**已消除**。`host_macos_backend.py:332-339` 先解析 `get_approved_artifact(tag, self.engine_build)` 再将 `expected_build` 与 `expected_binary_sha256` 传入 `enforce_pinned_engine_env`。
    - `t0175_code_f0005`（minor）：**已消除并引入新回归**。`engine_artifacts.py:579-587` 已改为在 `staging_dir` 完成 `_verify_build_dir` 后再删除替换 `target_dir`，但未先解析 `cache_dir` / `staging_dir` 导致 macOS 符号链接路径必败（已单列 important `t0175_code_f0008`）。
    - `t0175_code_f0006`（minor）：**已消除**。`host_macos_backend.py:280-290,484-495` `_stop_caffeinate_proc` 已捕获 `(OSError, subprocess.SubprocessError)` 并增加超时 `kill()` 兜底，`stop()` 已使用 `try/finally` 确保停止 `proxy_bridge`。
    - `t0175_code_f0007`（minor）：**已消除**。已将 `LocalAuthProxyBridge` 拆至 `src/backend/cbrowser/next_core/local_proxy_bridge.py`，原 7 个高复杂度函数的 AST McCabe 圈复杂度均已降至 `< 15`（全部 `<= 13`）。
- 本轮新发现：4 条（important 2 条：`t0175_code_f0008`~`t0175_code_f0009`；minor 2 条：`t0175_code_f0010`~`t0175_code_f0011`）
- 未进表的提示：
    - **文件过大提示（按降级规则不进 finding 表）**：新建 `src/backend/cbrowser/next_core/local_proxy_bridge.py`（582 行 ≥ 400）、`src/backend/cbrowser/next_core/host_macos_backend.py`（588 行 ≥ 400，已从 R1 882 行压降）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（640 行 ≥ 400）；净增 `src/backend/cbrowser/engine_artifacts.py`（959 行 ≥ 800）建议后续将下载安装与清单校验拆分；既有超大文件 `src/backend/cbrowser/next_core/control_server.py`（1605 行）与 `src/backend/cbrowser/next_core/asgi_app.py`（1164 行）本轮分别净增约 44 行与 7 行。
    - **圈复杂度提示（CC 10~14）**：`engine_artifacts.py:_verify_binary_header`（11）、`_safe_extract_tar_gz`（13）、`install_verified_engine_archive`（12）、`verify_extracted_engine_cache`（10）、`main`（13）（基线既有 `check_forbidden_engine_env` CC=22 未增分支）；`local_proxy_bridge.py:_relay_chunked_body`（12）、`_socks5_authenticate`（12）、`_build_http_request_head`（10）、`_forward_http`（12）；`host_macos_backend.py:_cdp_capture_screenshot`（11）、`_default_macos_capture_window`（11）、`_terminate_browser_process`（10）；`sandbox_zygote.py:__init__`（12）、`publish_audio_frame`（10）、`_stop_profile_unlocked`（13）、`evaluate_idle_sleep`（13）、`make_intent_executor`（10）；`cli.py:_build_serve_backend`（10）。
    - **流程/一致性提示**：1）`docs/tasks/t0175_standalone_desktop_app/progress.md` 的 `## Review 处置` 当前写成列表而非 `### Round 1` Markdown 表格，导致 `task.py review-status` 报 `missing_disposition`（须由实施方按处置表格式补齐）；2）`control_server.py:764-790` 已收敛复用 `coordinator.remote_display_supported`；3）`darwin-x64` 按 `task.md` 未知契约维持 `TRUST_SOURCE_X64_ARCHIVE_ONLY`（`binary_sha256=None`），若面向 Intel Mac 正式运行时启用须补齐解包件哈希。
- 总体判断：Round 1 大部分问题已修复，但存在 2 条 `important` 阻断缺陷——Round 2 修复引入的 `install_verified_engine_archive` 未解析 `staging_dir` 导致 macOS `/tmp`/`/var` 符号链接路径安装必败（`t0175_code_f0008`），以及 `LocalAuthProxyBridge._forward_connect` 建连后至进入双向转发前异常/取消时泄漏上游连接（`t0175_code_f0009`），在修复并重审通过前判 FAIL。
- 系统性 follow-up：无（`t0349`、`t0350`、`t0351` 已承接打包、迁移与真机 GUI E2E）。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。核对 `src/backend/cbrowser/engine_artifacts.py` 已登记 `darwin-arm64`/`darwin-x64` `145.0.7632.109.2`（`verify_wrapper_package()` 返回 `0.6.4` 且 `tests/unit/test_t0175_macos_engine_artifacts.py` 3 项通过），但 `install_verified_engine_archive` 未先解析 `staging_dir` 即调用 `_verify_build_dir`，实测在 macOS `/tmp` 符号链接路径下安装合法已签名归档必报 `missing_engine_binary`（`t0175_code_f0008`）。
- AC-0002：TICK-VALID，trust_prior。核对 `src/backend/cbrowser/next_core/host_macos_backend.py`、`sandbox_zygote.py`、`cli.py` 已实现无 Docker 启动、禁注 `--no-sandbox`、复用 `user_data_dir` 与 `SubprocessError` 兜底清理，且 9 项专项测试与 70 项关联回归测试通过；真实 `Chromium.app` 窗口可见可输入与真机 Cookie 持久化依赖 `s0031`/`d0057` 及 `progress.md` 黑盒实测（待 `t0351` 端到端验收）。
- AC-0003：TICK-VALID，trust_prior。核对 `src/backend/cbrowser/next_core/host_macos_backend.py` 已修复回环 CDP 32 MiB 帧上限、`asyncio.to_thread` 与 `ProxyHandler({})`/`proxy=None` 隔离，实测 `_default_macos_activate_window(-1)` 可运行且测试覆盖下载对账、CDP 预览回退与 `evaluate_idle_sleep` 保活；真实前景 `Chromium.app` 窗口激活与 `screencapture` 原生截图依赖 `s0031`/`d0057` 及 `progress.md` 黑盒实测。
- AC-0004：TICK-VOID，re_verified。核对 `src/backend/cbrowser/next_core/local_proxy_bridge.py` 与 `host_macos_backend.py` 已注入防泄露参数、脱敏凭据与日志并修复 HTTP 长连接复用与 `SHUT_WR` 半关闭，但 `_forward_connect` 在发送 `200` 后至 `_relay_bidirectional` 前缺少清理保护，客户端断连或 `stop()` 取消时会泄漏已建成的 `up_w` 上游连接（`t0175_code_f0009`）。
- AC-0005：TICK-VALID，re_verified。核对 `src/backend/cbrowser/next_core/sandbox_zygote.py`、`control_server.py`、`asgi_app.py`、`schemas/openapi/cbrowser_v1.json` 与 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`，启动 `windows` 环境稳定返回 `422 unsupported_platform` 且不改写 seed/平台，`/api/v1/system/capabilities` 上报 `remote_display_supported=false`、`runnable_platforms=["macos"]`、`ip_protection_level="browser_args_only"`，`/stream/{id}/surface` 以 `4409` 关闭，且 `check:api`、`export_state_protocol.py --check` 与单测均通过。

coverage = 3 / 5
建议合并前人工抽查 trust_prior 项

reviewed_scope: abe2c23737f34244
verdict: FAIL

## Round 3 (2026-12-08T16:32:31+08:00)

- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：3
- reviewed_at：2026-12-08T16:32:31+08:00

### Findings

#### t0175_code_f0012 - HTTP 代理转发首个临时响应后结束连接

- 严重度：important
- 锚点：AC-0004，兼容带认证代理访问正常返回临时状态的 HTTP 站点
- 位置：`src/backend/cbrowser/next_core/local_proxy_bridge.py:547-578`
- 问题：桥只读取一次响应头。上游返回 `103 Early Hints` 随后返回 `200 OK` 时，桥将 `103` 改写为 `Connection: close`，按 `1xx` 无消息体退出并关闭连接。独立回环试验中，上游在同一次发送中给出完整的两段响应和 `OK` 正文，客户端仅收到 `103` 响应头后即读到 EOF。
- 建议：按 HTTP 响应边界持续解析临时响应，保留已经读入的下一段响应头与正文，完成最终响应后再结束转发。覆盖分包与合包的回归测试。

#### t0175_code_f0013 - 浏览器主进程崩溃后，停止流程遗漏同组辅助进程

- 严重度：important
- 锚点：AC-0002，停止后浏览器与辅助子进程退出
- 位置：`src/backend/cbrowser/next_core/host_macos_backend.py:427-432,469-497`，`src/backend/cbrowser/next_core/sandbox_zygote.py:268-279,483-494`
- 问题：浏览器由独立进程组启动，停止时却只在主进程存活时发送进程组信号。主进程已经退出时，调和仍调用停止并将环境标记为已停止，但同组辅助进程未被终止。以独立进程组中的测试进程与辅助进程复验，结束组长后调用实际后端停止方法，辅助进程仍处于存活的休眠状态，随后已清除试验进程。
- 建议：把停止完成条件扩展为同组辅助进程结束。即使主进程已退出也做有界的组清理，使用受控的正常退出与强制终止策略。回归测试应先结束组长，再确认辅助进程退出。

### 结论

- 前轮 finding 复核：
    - `t0175_code_f0001`、`t0175_code_f0009` 已消除。CONNECT 按响应头和尾部字节顺序发送，`_forward_connect` 在获取连接后用 `finally` 覆盖全部关闭路径。
    - `t0175_code_f0002` 已消除。回环 CDP 元数据在工作线程读取，WebSocket 使用 32 MiB 大小限制和禁用代理配置。
    - `t0175_code_f0003` 已消除。截取 HTTP 消息体，禁止后续明文请求透传。同一次响应中的多段 HTTP 头处理是本轮新发现。
    - `t0175_code_f0004` 已消除。校验宿主环境覆盖项时传入制品固定版本和摘要。
    - `t0175_code_f0005`、`t0175_code_f0008` 已消除。引擎安装使用解析后的缓存根路径，暂存制品校验失败会保留旧目标。
    - `t0175_code_f0006` 已消除。防休眠辅助进程超时有强制终止兜底，代理桥关闭由 `finally` 保证。
    - `t0175_code_f0007` 已消除。代理桥和运行时分别组织，原报告列出函数的控制分支已拆分。
    - `t0175_code_f0010` 已消除。SOCKS5 绑定地址读取有超时，HTTP 请求只发送协议确定的消息体。
    - `t0175_code_f0011` 已消除。浏览器启动等待被取消时进入停止流程；同组辅助进程在组长先退出的边界需按本轮新发现修复。
- 本轮新发现：2 条 important。独立重跑三份 t0175 专项测试共 15 项通过，两个新回归通过额外的本地探针证实。
- 未进表的提示：`engine_artifacts.py` 969 行，`asgi_app.py` 1164 行，`control_server.py` 1605 行；`host_macos_backend.py`、`local_proxy_bridge.py`、`sandbox_zygote.py` 均超过 400 行。生成的 OpenAPI 派生文件不作源码规模考核。
- 总体判断：无法完整转发正常的 HTTP 临时响应，浏览器组长结束后会遗漏辅助进程清理。两项均阻断。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对 Apple Silicon 和 Intel 的签名制品固定清单，重跑 Mach-O、摘要和经软链接安装的专项测试。
- AC-0002：TICK-VOID，re_verified。专项测试验证普通启停、重启与启动取消，但独立进程组试验确认组长先退出时辅助进程仍存活。
- AC-0003：TICK-VALID，trust_prior。实现检查确认前置激活、下载目录对账、CDP 预览回退和本机窗口保活，真实窗口和原生预览依赖实施侧 Apple Silicon 实测与 `s0031`。
- AC-0004：TICK-VOID，re_verified。认证、双向隧道与断连收尾专项测试通过，独立回环复现带临时响应的常规 HTTP 请求丢失最终响应。
- AC-0005：TICK-VALID，re_verified。重跑平台拒绝和能力声明专项测试，验证错误码与不改动原种子及平台，能力声明与远程流约束一致。

coverage = 4 / 5

reviewed_scope: adecd8bae1c1d5b5
verdict: FAIL

## Round 4 (2026-12-08T16:39:12+08:00)

- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：4
- reviewed_at：2026-12-08T16:39:12+08:00

### Findings

#### t0175_code_f0014 - macOS 回收进程组期间的短暂权限错误导致停止流程中断

- 严重度：important
- 锚点：AC-0002，停止操作应完成浏览器与辅助进程清理，控制面应收敛到停止状态。
- 位置：`src/backend/cbrowser/next_core/host_macos_backend.py:292-310,497-515`，`src/backend/cbrowser/next_core/sandbox_zygote.py:483-496`
- 问题：发送 `SIGTERM` 后立即用 `os.killpg(group, 0)` 检测进程组。macOS 在最后一个辅助进程退出过程中可短暂返回 `PermissionError (EPERM)`。当前只处理 `ProcessLookupError`，异常在真正退出的正常场景传播至协调器，跳过句柄移除和状态更新。用独立进程组启动普通辅助进程、强制结束组长后调用实际 `stop()`，两个独立样本各运行 12 次，均有 8 次因 `EPERM` 失败。带信号记录的样本中，8 次异常全部出现在信号号为 0 的存活探测，实际发送 `SIGTERM` 已成功。立即复查仍可遇到一次 `EPERM`，下一次约 1 ms 轮询均返回 `ESRCH`。
- 建议：区分无此进程组、暂时无法确认状态与持续权限异常，在既有停止时限内继续核验短暂 `EPERM`。确认进程组退出后完成状态更新。持续无法确认时保留明确错误。回归用例覆盖收到终止信号后直接退出的辅助进程，不依赖信号处理器写入标记的调度时序。

### 结论

- 前轮 finding 复核：
    - `t0175_code_f0012` 已消除。HTTP 临时响应按分段缓冲处理，最终响应头和正文均保留。分包和合包测试通过；独立认证代理回环复验收到完整 `103`、`200` 与正文。
    - `t0175_code_f0013` 已消除原缺陷。停止流程在组长退出后仍向进程组发送终止信号，实测辅助进程已退出。退出检测中新出现的短暂 `EPERM` 单列 `t0175_code_f0014`。
- 本轮新发现：1 条 important。独立重跑 18 项专项全部通过。Docker 与 Chrome E2E 日志记录 12 项通过。回归用例之外的默认终止进程探针检出了退出时序问题。
- 未进表的提示：`engine_artifacts.py` 969 行，`asgi_app.py` 1164 行，`control_server.py` 1605 行；`host_macos_backend.py`、`local_proxy_bridge.py`、`sandbox_zygote.py` 均超过 400 行。OpenAPI 派生文件不作源码规模考核。
- 总体判断：多阶段 HTTP 响应兼容性已验证。浏览器退出后仍可能因短暂权限错误导致停止操作失败，阻断交付。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。两种 macOS 架构的制品固定校验和 Mach-O、签名、摘要及错误路径测试通过。
- AC-0002：TICK-VOID，re_verified。普通启停和取消启动测试通过，实机记录可输入和重启持久化。独立实机回收探针证明辅助进程退出时停止仍可能抛错。
- AC-0003：TICK-VALID，trust_prior。独立测试复核下载、预览和保活逻辑，原生窗口激活与 PNG 预览依据已保留的实机日志。
- AC-0004：TICK-VALID，re_verified。专项覆盖代理出站、脱敏和连接清理，另经实际认证代理回环验证临时响应后的最终响应完整。
- AC-0005：TICK-VALID，re_verified。专项复验平台拒绝、原始平台及种子保持不变、能力响应和远程显示拒绝。

coverage = 4 / 5

reviewed_scope: cbfee2b4c6231ca3
verdict: FAIL

## Round 5 (2026-12-08T16:42:42+08:00)

- diff_anchor：`54c01c8846bc1d45421914bffe27d9276835fa85`
- target：`git diff 54c01c8846bc1d45421914bffe27d9276835fa85`
- round：5
- reviewed_at：2026-12-08T16:42:42+08:00

### Findings

无。

### 结论

- 前轮 finding 复核：
    - `t0175_code_f0014` 已消除。退出探测遇到短暂 `EPERM` 时在原有期限内重试，确认进程组退出后完成停止。实际信号发送遇权限异常后再次核对组状态，持续异常保留错误。独立复测主动结束组长后停止同组辅助进程，共 24 次全部确认进程组退出，其中 9 次实测触发 macOS 的短暂 `EPERM`。
    - 全量复验包含临时 HTTP 响应后转发最终响应、组长退出后回收同组进程及模拟短暂权限异常，未重现前轮阻断项。
- 本轮新发现：0 条。独立重跑 19 项专项测试全部通过。
- 未进表的提示：`engine_artifacts.py`、`asgi_app.py`、`control_server.py` 超过 800 行，`host_macos_backend.py`、`local_proxy_bridge.py`、`sandbox_zygote.py` 超过 400 行。生成的 OpenAPI 派生文件不作源码规模考核。
- 总体判断：暂未发现未解决的阻断缺陷。停止行为经过实际进程组和模拟权限异常两路复验。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。专项独立确认双架构固定摘要、Mach-O、签名、经软链接安装及错误分支。
- AC-0002：TICK-VALID，trust_prior。独立复验进程组清理、启动取消和普通启停，真实窗口输入与重启保留 Cookie 和站点存储采用本轮 Apple Silicon 实机证据。
- AC-0003：TICK-VALID，trust_prior。独立复验下载对账、预览和保活逻辑，原生窗口置前与截图采用本轮 Apple Silicon 实机证据。
- AC-0004：TICK-VALID，re_verified。复验 HTTP、HTTPS 和 SOCKS5 出站，确认代理防泄露启动参数、凭据脱敏、连接清理及 HTTP 暂态与最终响应。
- AC-0005：TICK-VALID，re_verified。独立复验 Windows 平台拒绝、原平台和种子保持，以及运行时能力和远程显示拒绝响应。

coverage = 3 / 5
建议合并前人工抽查 trust_prior 项

reviewed_scope: b26df9bc80ccc592
verdict: PASS
