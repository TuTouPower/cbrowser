# Task review t0372（reviewer_focus: 测试）

- task：`t0372_refactor_core_hub_and_unify_agent_cli`
- spec：`docs/tasks/t0372_refactor_core_hub_and_unify_agent_cli/task.md`
- diff_anchor：`461fb741c3b59af448212f9e976076c5a638dbb8`
- target：`git diff 461fb741c3b59af448212f9e976076c5a638dbb8`
- round：1
- reviewed_at：2026-12-13T02:02:42+08:00

reviewed_scope: 60f9effad621ec65

## Findings

### t0372_test_f0001 - `chrome-import` 单测用桩掩盖 `--target new` 陈旧会话缓存致 `403` 失败且跳过等待轮询与 `partial` 终态

- 严重度：important
- 锚点：AC-0003（`cbrowser-agent chrome-import export` 目标解析、预检、等待 `complete`/`partial`/`failed` 终态与凭据约束）及行为缺陷：`--target new` 在存在过期本地会话缓存时即使提供有效 `--password-file` 仍报 `403 import_auth_required` 失败
- 位置：`tests/unit/test_t0372_core_decouple_and_unified_cli.py:196-362`（关联实现 `src/backend/cbrowser/agent_executor/chrome_import_ops.py:267-338`、`src/backend/cbrowser/agent_executor/control_client.py:319-322`、`src/backend/cbrowser/chrome_exporter.py:787-791`）
- 问题：`test_unified_chrome_import_resolves_env_prechecks_state_and_polls_job` 直接调用 `execute_chrome_import_command`（未经过 `cli.amain`），同时以不校验 Cookie/CSRF/Origin 的 `httpx.MockTransport(handler)` 和 `run_export_fn=fake_run_export` 替换控制面与导出提交逻辑，仅覆盖了空白 `sess_cache` 下的 `--target existing`，未覆盖 `--target new` 及 `session_headers()` -> `submit_import_bundle(..., session_headers=...)` -> ASGI `/api/v1/import-jobs` 真实链路。独立针对实时 `create_asgi_app`（双端口 `uvicorn`）复现 `cbrowser-agent chrome-import export --target new --direct-egress-confirmed --no-cookies --password-file ...`：当缓存文件 `~/.cache/cbrowser/admin_session.json` 存有失效会话令牌（如服务重启或注销后），`chrome_import_ops.py:267-278` 调用 `ControlPlaneClient.session_headers()`（`control_client.py:319-322`），其内部 `_ensure_session(force_refresh=False)` 未校验服务端有效性即直接返回陈旧会话；`chrome_exporter.py:787-791` 将其直接发往 `POST /api/v1/import-jobs` 且无重登重试，导致返回 HTTP `403`（`{"error": "import_auth_required"}`）、退出码 `1`。此外，该测试第 211/230-232 行虽写了 `status = "running" if poll_count == 1 else "complete"`，第 266 行却提前将 `poll_count = 1`，致使 `wait_for_import_job` 的 `"running"` 轮询等待循环从未真正执行；AC-0003 显式要求的 `partial` 终态（退出码 `0`）、`--no-wait` 与轮询超时分支也均缺测试。
- 建议：在 `tests/unit/test_t0372_core_decouple_and_unified_cli.py` 补测经 `cli.amain(["chrome-import", "export", ...])` 驱动真实 `run_export` 与本地 `create_asgi_app` 的测试（覆盖 `--target existing` 与 `--target new` 在过期缓存会话下的自动刷新成功提交，同步修复 `session_headers()`/`--target new` 刷新逻辑）；并通过桩短间隔/monkeypatch 让轮询真实经历 `"running" -> "complete"` 多轮等待，补齐 `"partial"`（`rc == 0`）、`--no-wait` 与超时分支断言。

### t0372_test_f0002 - `scripts/import_chrome_to_container.py` 重构后的 `export` 薄转发分支未被任何测试触达

- 严重度：important
- 锚点：AC-0003（历史一键容器导入脚本薄转发入口保持调用兼容）与重构后生产逻辑可达性
- 位置：`tests/unit/test_t0364_import_chrome_script.py:152-211`、`scripts/import_chrome_to_container.py:142-232`
- 问题：`t0372` 将 `scripts/import_chrome_to_container.py` 重构为薄转发包装，在 `main()`（`215-229`）中仅当 `_login`/`resolve_existing_target`/`wait_for_job` 未被替换时才走 `execute_chrome_import_command`（`221-229`），否则分流至私有的 `_handle_patched_export`（`142-209`）。然而 `test_t0364_import_chrome_script.py` 的两项 `export` 用例（`test_export_flow_resolves_and_waits` 与 `test_export_validation_fails_before_login_or_export`）均 monkeypatch 了 `script._login`，导致它们全部进入兼容回退分支 `_handle_patched_export`，而 `test_t0372_core_decouple_and_unified_cli.py` 也未测试 `scripts/import_chrome_to_container.py`。因此，重构后脚本 `export` 主生产路径（`221-229` 转发到 `execute_chrome_import_command`）在全仓测试中零执行、零覆盖。
- 建议：在 `tests/unit/test_t0372_core_decouple_and_unified_cli.py`（或 `test_t0364_import_chrome_script.py` 新增用例）中在不替换 `_login`/`resolve_existing_target`/`wait_for_job` 的前提下调用 `scripts/import_chrome_to_container.py` `main(["export", ...])`，覆盖参数预检失败与转发 `execute_chrome_import_command` 成功/失败路径，同时保留现有 hook 兼容测试。

### t0372_test_f0003 - `test_no_bare_sessions_dict_in_next_core_sources` 未随模块拆分扩展至新路由与 ASGI 子模块

- 严重度：minor
- 锚点：`tests/integration/test_t120_asgi_persistent_sessions.py:119-128`
- 位置：`tests/integration/test_t120_asgi_persistent_sessions.py:119-128`
- 问题：`asgi_app.py` 与 `control_server.py` 拆分出 `asgi_http_io.py`、`asgi_media_routes.py`、`asgi_ws_streams.py`、`import_routes.py`、`profile_routes.py`、`proxy_and_system_routes.py` 后，`test_no_bare_sessions_dict_in_next_core_sources` 仍只扫描 `control_server.py` 与 `asgi_app.py` 两文件（人工全局检索确认新模块当前无 `_sessions` 属性，但该守卫无法防新文件回退）。
- 建议：将该测试的扫描列表扩展到 `src/backend/cbrowser/next_core/` 下全部路由与 ASGI 模块（或整目录 `*.py`）。

### t0372_test_f0004 - 拆分辅助函数与 CLI 入口缺少细粒度边界用例（`ws_cdp_call`、守护进程 CLI 启动路径与 `amain` 解析调度）

- 严重度：minor
- 锚点：`tests/unit/test_t0372_core_decouple_and_unified_cli.py:43-81`、`104-140`、`181-193`
- 位置：`tests/unit/test_t0372_core_decouple_and_unified_cli.py:43-81`、`104-140`、`181-193`
- 问题：1）`test_shared_cdp_rpc_and_transport_facade`（`104-140`）未覆盖同为本次抽取的 `cdp_rpc.ws_cdp_call`（`src/backend/cbrowser/next_core/cdp_rpc.py:122-140`，`guest_daemon._cdp_call` 依赖）以及 `bridge_cdp_call` 的 `CdpTimeoutError` 超时分支；2）`test_guest_daemon_imports_isolated_without_core_or_shared`（`43-81`）仅在隔离目录执行了 `import`，未在该隔离环境中执行守护进程 CLI 启动/子命令入口（如 `guest_daemon.main(["prepare-profile", ...])`）；3）`test_cli_rejects_os_linux_and_accepts_windows_macos`（`181-193`）仅直接调用 `build_subcommand_parser().parse_args(...)`，未通过 `cli.amain` 验证顶层分发。
- 建议：补充 `ws_cdp_call` 成功/乱序事件忽略/超时与 `bridge_cdp_call` 超时单测；在隔离目录测试中补充一次 `guest_daemon` CLI 入口调用与 `amain(["profiles", "create", "--name", "P1", "--os", "linux"])` 断言。

## 结论

- 改测方向复核：本轮对既有测试的唯一修改为 `tests/unit/test_p193_remote_audio_stream.py:33`，按 spec 将 `AUDIO_MAGIC`、`decode_audio_packet`、`encode_audio_packet` 的导入来源从 `cbrowser.next_core.control_server` 切换为 `cbrowser.next_core.surface_stream`，断言与测试语义均保持原样，无「迁就实现」的改测。
- 本轮新发现：4 条（important 2 条，minor 2 条）
- 未进表的提示：1）`test_skill_guide_and_case_sensitive_markdown_links`（`tests/unit/test_t0372_core_decouple_and_unified_cli.py:373-382`）未扫描 `docs/handoff.md` 及 `![...]` 图片链接（本次独立全仓扫描确认两者均无断链或大小写失配）；2）`tests/e2e/` 容器级 E2E 归 `t0373` 重建镜像后验收，本轮未运行；3）除已复现的 `session_headers()` 陈旧缓存问题外，还观察到 `chrome_import_ops.py:83-84` 因 `--control-url` 默认非 `None` 导致 `cbrowser-agent chrome-import` 不会自动继承 `CBROWSER_BASE_URL` 环境变量（需显式传 `--base-url`），建议一并核对是否对齐 `SKILL.md` §1。
- 总体判断：存在 2 条 `important` 级测试缺口与由单测用桩掩盖的 `--target new` 陈旧会话失败缺陷，当前 test 轴判 `FAIL`。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立运行 `tests/unit/test_t0372_core_decouple_and_unified_cli.py`、`test_t0370_legacy_cleanup_and_deps.py`、`test_p193_remote_audio_stream.py`、`test_next_core.py` 及 `tests/integration/test_next_core_asgi_lifecycle.py` 均通过，且已核验 `guest_daemon` 导入后 `sys.modules` 仅含沙箱轻量模块。
- AC-0002：TICK-VALID，re_verified。独立运行全量 `tests/unit`（412 passed, 34 subtests passed）与 `tests/integration`（22 passed，含 ASGI 生命周期、56662 导入围栏、持久化会话、静态缓存与 `CdpTunnelFilter`）全部通过。
- AC-0003：TICK-VOID，re_verified。`test_t0372` 过度用桩掩盖了 `--target new` 在过期会话缓存下 `403 import_auth_required` 的实测失败、跳过了轮询等待循环且漏测 `partial` 终态；`test_t0364` 的 `export` 用例均因替换 `_login` 落入兼容分支 `_handle_patched_export`，未触达 `scripts/import_chrome_to_container.py` 重构后的薄转发主路径（见 `t0372_test_f0001`、`t0372_test_f0002`）。
- AC-0004：TICK-VALID，re_verified。`test_cli_rejects_os_linux_and_accepts_windows_macos` 通过，且独立子进程运行 `python -m cbrowser.agent_executor.cli profiles create --name BadLinux --os linux` 实测以退出码 2 拒绝并输出明确参数可选值错误。
- AC-0005：TICK-VALID，re_verified。独立复验 `requirements_check`、`protocol_drift_check`、`contract`（416 passed, 1 skipped）、`unit`（412 passed）、`integration`（22 passed）、`design_lint`、`design_check`、`frontend_test`（841 passed）、`verify_frontend_dist.py --check-freshness`、`md_format.py --check --all`（`格式一致`）及全仓大小写敏感 Markdown/图片链接扫描全部通过，并与门禁证据 `manifest.json`（`all_passed: true`）一致。

coverage = 5 / 5

verdict: FAIL

## Round 2 (2026-12-13T02:17:36+08:00)

- round：2
- target：`git diff 461fb741c3b59af448212f9e976076c5a638dbb8`
- reviewed_at：2026-12-13T02:17:36+08:00

reviewed_scope: 4aa5305688f1a517

### Findings

本轮无新 finding。

### 结论

- 前轮 finding 复核：
    - `t0372_test_f0001`（important）：已消除。`src/backend/cbrowser/agent_executor/control_client.py:319-324` 已改为先调用 `/api/v1/auth/me` 验活并触发自动重登刷新陈旧会话；`tests/unit/test_t0372_core_decouple_and_unified_cli.py:304-393`（`test_live_asgi_amain_stale_cache_base_url_and_script_thin_forwarding`）已直接通过 `cli.amain(["chrome-import", "export", ...])` 对双端口实时 `create_asgi_app`（control + import）跑通 `--target new`、预置 `stale_tok` 缓存自愈、`CBROWSER_BASE_URL` 继承与真实导出提交轮询至 `"complete"`；`tests/unit/test_t0372_core_decouple_and_unified_cli.py:456-609`（`test_chrome_import_wait_states_no_wait_timeout_and_prechecks`）经真实 `ControlPlaneClient.wait_for_import_job`（仅缩短轮询间隔至 `0.005s`）覆盖 `running -> running -> complete` 多轮等待（`polls_seen == ["running", "running", "complete"]`）、`partial`（`rc == 0`）、`failed` / `cancelled`（`rc == 1`）、`--no-wait`、`--wait-timeout` 与全套前置拦截。
    - `t0372_test_f0002`（important）：已消除。`scripts/import_chrome_to_container.py:135-156` 已移除重复编排函数并统一转发至 `execute_chrome_import_command`；`tests/unit/test_t0372_core_decouple_and_unified_cli.py:394-449` 在不替换 `_login` / `resolve_existing_target` / `wait_for_job` 的条件下通过 `script_mod.main(["export", ...])` 对实时双端口 ASGI 实测薄转发成功（`--env #1`，`rc == 0`）与运行态拦截（`--env Live-Env`，`rc == 2`，`error == "target_not_stopped"`），同时 `tests/unit/test_t0364_import_chrome_script.py`（11 passed）继续完整覆盖兼容 hook。
    - `t0372_test_f0003`（minor）：已消除。`tests/integration/test_t120_asgi_persistent_sessions.py:119-126` 已扩展为扫描 `src/backend/cbrowser/next_core/*.py` 全目录全部模块（核实该目录下无子包目录）。
    - `t0372_test_f0004`（minor）：已消除。`tests/unit/test_t0372_core_decouple_and_unified_cli.py:120-149` 已在无 `shared/` 的隔离拷贝树中真实执行 `python -m cbrowser.next_core.guest_daemon prepare-profile ...` 并校验证件与 `fonts.conf` 产出；`224-250` 补齐了 `bridge_cdp_call` 超时及 `ws_cdp_call` 忽略无关事件/错误 id、匹配返回、error 负载、超时与断连异常测试；`289-302` 已通过 `await amain(...)` 覆盖 `profiles create --os linux` 与 `chrome-import export --platform linux` 校验拒绝（`SystemExit(2)`）。
- 改测方向复核：无。既有测试修改仅限 `tests/unit/test_p193_remote_audio_stream.py:33-37`（按 spec 将音频编解码导入源从 `control_server` 迁至 `surface_stream`）与 `tests/integration/test_t120_asgi_persistent_sessions.py:119-126`（扩大 `_sessions` AST 守卫扫描面至 `next_core/*.py`），未见任何迁就实现的改测或危险模式。
- 本轮新发现：0 条
- 未进表的提示：1）`tests/unit/test_t0372_core_decouple_and_unified_cli.py:429` 对 `#1` 书签导入断言 `status in {"complete", "partial"}`（而第 391 行断言 `== "complete"`），独立复现确认实际返回 `"complete"`，可收紧为 `== "complete"`；2）`chrome_import_ops.default_password_file` 的 cwd 回退路径与仅凭有效缓存会话（无口令文件）路径可按需补单测；3）`tests/e2e/` 容器级 E2E 归 `t0373` 重建镜像后验收。
- 总体判断：Round 1 全部 4 条 finding 均经代码、diff 与独立测试运行核实消除，本轮无新 finding，全部 AC 复验成立，test 轴判 `PASS`。
- 系统性 follow-up：无（已只读核对 `task.py list`，无关联或重复遗留任务）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立导入 `cbrowser.next_core.guest_daemon` 验证 `sys.modules` 仅含轻量沙箱模块（无 `control_server` / `state_store` / `asgi_app` / `sandbox_zygote` / `cbrowser.shared`），且 `tests/unit/test_t0372_core_decouple_and_unified_cli.py`、`test_t0370_legacy_cleanup_and_deps.py`、`test_next_core.py`、`tests/integration/test_next_core_asgi_lifecycle.py`、`test_t0352_chrome_exporter_e2e.py`（28 passed）与 `tests/unit/test_p193_remote_audio_stream.py`（3 passed）全过。
- AC-0002：TICK-VALID，re_verified。独立运行全量 `tests/unit`（413 passed, 34 subtests passed）、全量 `tests/integration`（22 passed，含持久化会话、`next_core/*.py` 无 `_sessions` AST 守卫、静态缓存、`CdpTunnelFilter` 与 56662 导入围栏）与 `.repo_template/tests -m contract`（416 passed, 1 skipped）全过，并核对 Round 2 门禁证据 `manifest.json`（`protocol_drift_check` / `design_lint` / `design_check` / `frontend_test` 841 cases / `frontend_build` 全过）。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0372_core_decouple_and_unified_cli.py`、`test_t0364_import_chrome_script.py`、`test_cbrowser_agent_unified_cli.py` 与真实双端口 `create_asgi_app` 实测确认：`cli.amain` 支持按 `#N` / 名称定位、`stopped` 预检、陈旧 `admin_session.json` 自动重登刷新、`CBROWSER_BASE_URL` 继承、多轮轮询与 `complete`/`partial`/`failed`/`cancelled`/`--no-wait`/`--wait-timeout` 终态判定，且 `scripts/import_chrome_to_container.py` 不打桩薄转发与历史 hook 路径均通过。
- AC-0004：TICK-VALID，re_verified。`test_cli_rejects_os_linux_and_accepts_windows_macos` 通过，且独立子进程运行 `python -m cbrowser.agent_executor.cli profiles create --name BadLinux --os linux` 实测以 exit 2 拒绝并提示可选平台仅限 `windows`、`macos`。
- AC-0005：TICK-VALID，re_verified。`test_skill_guide_and_case_sensitive_markdown_links`（含 `docs/handoff.md`、`![...]` 图片与大小写敏感校验）通过；`md_format.py --changed --check` 与 `md_format.py --check` 对全仓修改文档、活跃蓝图/规范/指南与根目录 `README*.md` 校验均输出 `格式一致`，并与 Round 2 门禁证据 `manifest.json`（`all_passed: true`）一致。

coverage = 5 / 5

verdict: PASS
