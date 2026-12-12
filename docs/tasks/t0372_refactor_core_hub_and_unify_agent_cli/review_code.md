# Task review t0372（reviewer_focus: 代码）

- task：`t0372_refactor_core_hub_and_unify_agent_cli`
- spec：`docs/tasks/t0372_refactor_core_hub_and_unify_agent_cli/task.md`
- diff_anchor：`461fb741c3b59af448212f9e976076c5a638dbb8`
- target：`git diff 461fb741c3b59af448212f9e976076c5a638dbb8`
- round：1
- reviewed_at：2026-12-13T02:03:00+08:00

reviewed_scope: 60f9effad621ec65

## Findings

### t0372_code_f0001 - `ControlPlaneClient.session_headers()` 未校验过期缓存导致 `chrome-import export --target new` 在传入有效口令文件时仍报 `403 import_auth_required`

- 严重度：important
- 锚点：AC-0003（`cbrowser-agent chrome-import export` 保持凭据仅经文件传入与提交契约）及可观测行为回归
- 位置：`src/backend/cbrowser/agent_executor/control_client.py:319-322`、`src/backend/cbrowser/agent_executor/chrome_import_ops.py:267-277`、`src/backend/cbrowser/chrome_exporter.py:787-791`
- 问题：`ControlPlaneClient.session_headers()` 直接调用 `await self._ensure_session()` 并返回 `(cookie, csrf, origin)`，而 `_ensure_session()` 在 `force_refresh=False` 时只要本地 `~/.cache/cbrowser/admin_session.json` 命中当前 `base_url` 即直接返回缓存令牌，不向服务端校验有效性。当 `--target new` 路径（`chrome_import_ops.py:267-277`）触发提交时，此前未发起任何 `request_json` 调用，若缓存文件中存有已过期、已注销或属于已重建容器实例的旧会话记录，即使调用方显式传入有效 `--password-file` / `$CBROWSER_ADMIN_PASSWORD_FILE` / `$CBROWSER_PASSWORD`，`execute_chrome_import_command` 仍会把失效 Cookie 写入 `ExportOptions.session_headers`，随后 `submit_import_bundle`（`chrome_exporter.py:787-791`）不做刷新重试直接 POST 至 `56662/api/v1/import-jobs`，被服务端以 `403 {"error": "import_auth_required"}` 拒绝并退出码 `1`。经独立 Python 复现验证：`admin_session.json` 含 `stale_tok` 且传入有效 `--password-file` 时，`execute_chrome_import_command` 未触发 `/api/v1/auth/login`，直接将 `stale_tok` 注入请求头并返回 `rc=1` / `403 import_auth_required`；旧版 `scripts/import_chrome_to_container.py` 在 `--target new` 时始终执行新鲜登录，无此缺陷。
- 建议：在 `ControlPlaneClient.session_headers()` 中于当前客户端尚未经网络校验会话时先通过 `await self.request_json("GET", "/api/v1/auth/me", auth=True)` 验活（利用 `request_json` 既有的 `401 -> force_refresh=True` 自动重登与缓存覆盖逻辑），再读取 `self._session_pair` 返回。

### t0372_code_f0002 - `guest_daemon.py` 存在未使用的 `decode_cdp_json_text` 死导入

- 严重度：minor
- 锚点：代码质量（死代码 / 未使用导入）
- 位置：`src/backend/cbrowser/next_core/guest_daemon.py:37`
- 问题：`from .cdp_rpc import decode_cdp_json_text, open_cdp_websocket, ws_cdp_call` 中的 `decode_cdp_json_text` 在 `guest_daemon.py` 全文无任何引用。
- 建议：删除未使用的 `decode_cdp_json_text` 导入。

### t0372_code_f0003 - 活跃文档仍有 3 处残余「浏览器前端签发一次性导入命令」过时描述

- 严重度：minor
- 锚点：AC-0005（非阻断文档细节一致性）
- 位置：`docs/blueprint/architecture.md:86`、`docs/specs/chrome_data_import.md:50`、`DOCKER_DEPLOYMENT.md:105`
- 问题：`docs/specs/chrome_data_import.md:119` 与 `docs/blueprint/frontend.md:48` 已明确容器 UI 在 `t0368`/`t0371` 后清理了无入口的 `ChromeImportDialog` 命令弹窗，仅保留详情页 `ImportSource` 展示与解绑，`docs/guides/chrome_import.md` 也同步更新；但上述 3 处仍写有「浏览器前端（`t0353`）只签发一次性命令并展示作业/绑定」（且 `docs/specs/chrome_data_import.md:28` 仍写 `158 -> 145/146`），造成内部表述前后矛盾。
- 建议：将上述 3 处统一改为说明前端仅展示导入作业与 `ImportSource` 绑定/解绑，宿主侧通过 `cbrowser-agent chrome-import` 或 `POST /api/v1/import-tokens` 发起导出提交。

### t0372_code_f0004 - `SingleCoreControlHub.handle_request` 构造元组导致 4 个路由分发函数每次请求全量求值

- 严重度：minor
- 锚点：代码质量 / 控制流（无意义求值）
- 位置：`src/backend/cbrowser/next_core/control_server.py:429-436`
- 问题：`for handler in (await handle_profile_routes(...), handle_group_routes(...), handle_proxy_routes(...), handle_system_routes(...)):` 先构造 4 元素元组再迭代，导致命中首个 `handle_profile_routes` 的请求仍无条件执行后 3 个路由匹配链。
- 建议：改为顺序短路判断（命中非 `None` 即直接 `return`）。

### t0372_code_f0005 - `chrome_import_ops.py` 缺 `cwd` 默认口令回退、未复用无口令文件场景缓存会话且未拦截 `cancelled` 终态

- 严重度：minor
- 锚点：AC-0003（边界行为与 `SKILL.md` 一致性）
- 位置：`src/backend/cbrowser/agent_executor/chrome_import_ops.py:39-40, 63-71, 186-191, 267-277, 334-335`
- 问题：
    1. `default_password_file()` 仅回退 `Path(__file__).resolve().parents[4] / "config/deploy/secrets/admin_password"`，在非 editable 安装（`site-packages`）时不会检查 `Path.cwd() / "config/deploy/secrets/admin_password"`，与 `ControlPlaneClient.discover_admin_password()`（`control_client.py:146`）及 `SKILL.md:68` 不一致。
    2. `_can_authenticate()` 不识别已存在的 `admin_session.json` 缓存，致使 `--target new` 在仅靠缓存会话登录时无法复用会话；且作业若以 `ImportJobStatus.CANCELLED` 终结，`result["submitted"]` 仍保持 `True` 并返回退出码 `0`。
- 建议：对齐 `ControlPlaneClient` 的口令与缓存发现口径，并将 `ImportJobStatus.CANCELLED` 一并视作非成功终态（`result["submitted"] = False`）。

### t0372_code_f0006 - `scripts/import_chrome_to_container.py` 兼容分支重复实现导出编排且跳过回环 URL 校验

- 严重度：minor
- 锚点：代码质量（DRY）
- 位置：`scripts/import_chrome_to_container.py:142-229`
- 问题：`_handle_patched_export` 为兼容既有单元测试 monkeypatch 保留，与 `agent_executor/chrome_import_ops.py:220-345` 重复实现参数校验、目标解析、导出构造与等待轮询逻辑；且在 `target == "new"` 分支未像 `execute_chrome_import_command` 那样前置调用 `_validate_loopback_url(control_url)` / `import_url`。
- 建议：通过向 `execute_chrome_import_command` 注入可替换回调（或统一适配层）消除重复编排分支。

### t0372_code_f0007 - 本次新建或扩枝的部分业务逻辑函数圈复杂度偏高（CC ≥ 15）

- 严重度：minor
- 锚点：圈复杂度标准（CC ≥ 15 且为新建或增枝函数）
- 位置：`src/backend/cbrowser/agent_executor/chrome_import_ops.py:114, 194`、`scripts/import_chrome_to_container.py:142`、`src/backend/cbrowser/chrome_exporter.py:987`、`src/backend/cbrowser/next_core/asgi_ws_streams.py:200`、`src/backend/cbrowser/next_core/profile_queries.py:61, 128`
- 问题：上述新建/改写函数的自身圈复杂度达到阈值上限：`execute_chrome_import_command`（CC=39）、`filter_and_sort_profiles`（CC=35）、`handle_surface_websocket`（CC=31）、`filter_serialized_proxies`（CC=28）、`_handle_patched_export`（CC=24）、`resolve_stopped_profile_from_items`（CC=20）、`handle_cli_args`（CC 13→19），后续维护可读性下降。
- 建议：将 `execute_chrome_import_command` 按认证解析/导出执行/作业等待拆分为小函数，并将 `handle_surface_websocket` 的消息动作分支拆为处理器映射表。

## 结论

- 本轮新发现：7 条（1 条 `important` blocking，6 条 `minor`）。
- 未进表的提示：
    1. **文件过大提示**（按规范降级出表）：`src/backend/cbrowser/chrome_exporter.py`（1033 → 1065 行，超 800 行）；`src/backend/cbrowser/agent_executor/control_client.py`（660 → 708 行，超 400 行）；`src/backend/cbrowser/next_core/asgi_ws_streams.py`（新建 440 行，超 400 行）；`src/backend/cbrowser/next_core/serializers.py`（新建 417 行，超 400 行）；`src/backend/cbrowser/next_core/linux_sandbox_driver.py`（507 → 510 行，仅 `TYPE_CHECKING` 导入调整）。另 `control_server.py`（1990 → 448）、`asgi_app.py`（1349 → 384）、`guest_daemon.py`（1425 → 1410）、`cli.py`（845 → 843）、`sandbox_zygote.py`（618 → 602）均为净减行，未触发膨胀告警。
    2. **CC 提示与路由分发函数说明**：`validate_combinations`（11）、`CdpClient._read_loop`（14）、`is_tls_request`（10）、`serve_static_http`（10）、`_client_to_browser`（10）、`_serve_stub_cdp`（10）、`handle_events_sse`（10）、`import_binding_routes`（11）、`normalize_profile_patch`（13）、`_serialize_proxy`（14）、`_serialize_profile_runtime`（12）、`submit_import_bundle`（11→12）落在 10–14 区间，建议后续逐步简化；`handle_profile_routes`（115）、`handle_extension_artifact_and_automation_routes`（64）、`handle_proxy_routes`（54）、`handle_system_routes`（44）、`handle_group_routes`（30）、`handle_binary_media_get`（24）、`import_job_routes`（20）、`serialize_extension_v1`（15）为由原巨石函数（`handle_request` CC=283、`app` CC=204）拆出的路由/字段分发体，建议后续进一步按子资源拆细。
    3. **范围外观察**：契约范围提及 `cdp_automation.py` 复用共享 CDP 传输辅助，实际该文件仅负责令牌鉴权与 `CdpTunnelFilter` 消息规则过滤，真正承担 WebSocket JSON-RPC 帧解析的 `asgi_ws_streams.py` 已复用 `cdp_rpc.decode_cdp_json_text`，属合理的模块归位。
    4. **独立复验命令**：`cbrowser.next_core.guest_daemon` 导入后 `sys.modules` 仅含 `cdp_rpc`、`guest_daemon`、`linux_sandbox_driver`、`sandbox_types`、`surface_stream`，无 `control_server` / `state_store`；`cbrowser.next_core.__all__` 全部导出可正常加载；全仓后端 `unit` + `integration`（433 + 1 passed）、`contract`（416 passed, 1 skipped）、`check:api`、`generate_requirements.sh --check`、`design:lint`、`design:check`、前端 `test`（841 passed）与 `build`、`md_format.py --check --all` 及活跃文档大小写敏感链接检查全部通过。
- 总体判断：存在 1 条因缓存会话未验活引发的 `403 import_auth_required` 阻塞缺陷（`t0372_code_f0001`），修复并复验前判 FAIL。
- 系统性 follow-up：无（`task.py list` 只读核对无等价既有任务，修复均收口于本 task）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `surface_stream.py`、`sandbox_types.py`、`cdp_rpc.py`、`next_core/__init__.py` 懒加载与 `guest_daemon.py` 导入树，实跑确认导入 `guest_daemon` 不加载 `control_server` / `state_store` 且 `CBSF`/`CBAU` 编解码与单测/集成测试全过。
- AC-0002：TICK-VALID，re_verified。逐路由对照拆分后的 `control_server.py`、`asgi_app.py` 及其子模块，全部既有 HTTP/SSE/表面流 WS/受控 CDP 过滤、会话/CSRF/Origin 与 56662 回环门禁完整保留，全量后端单元/集成与 OpenAPI 校验通过。
- AC-0003：TICK-VOID，re_verified。`--env` 定位、stopped 预检与作业终态轮询主体已实现，但 `ControlPlaneClient.session_headers()` 未验活本地缓存即复用，实测复现存在过期 `admin_session.json` 时携带有效 `--password-file` 执行 `chrome-import export --target new` 会以 `403 import_auth_required` 失败（`t0372_code_f0001`）。
- AC-0004：TICK-VALID，re_verified。核查 `agent_executor/cli.py:415-421` 与 `chrome_exporter.py:921` 仅允许 `windows` 与 `macos`，传入 `linux` 在 argparse 校验阶段即以 exit 2 拒绝。
- AC-0005：TICK-VALID，re_verified。全仓活跃文档大小写敏感链接检查 0 断链、`md_format.py --check --all` 通过，且规范/蓝图/手册主体已对齐现行单核实现（3 处残余 UI 描述已记 `t0372_code_f0003` 为 `minor`）。

coverage = 5 / 5

verdict: FAIL

## Round 2 (2026-12-13T02:18:30+08:00)

- diff_anchor：`461fb741c3b59af448212f9e976076c5a638dbb8`
- target：`git diff 461fb741c3b59af448212f9e976076c5a638dbb8`
- round：2
- reviewed_at：2026-12-13T02:18:30+08:00

reviewed_scope: 4aa5305688f1a517

## Findings

本轮未发现新的 finding。

## 结论

- 前轮 finding 复核：
    - `t0372_code_f0001`（important，过期缓存会话导致 `--target new` 报 `403`）：**已消除**。`src/backend/cbrowser/agent_executor/control_client.py:319-325` 的 `session_headers()` 改为先执行 `await self.request_json("GET", "/api/v1/auth/me", auth=True)` 验活，命中 `401` 时自动走 `force_refresh=True` 重登刷新并覆盖本地 `admin_session.json`；`tests/unit/test_t0372_core_decouple_and_unified_cli.py:304-393` 实跑双端口真实 ASGI 与 `cli.amain` 验证 `--target new` 在预置过期缓存下提交成功并完成作业。
    - `t0372_code_f0002`（minor，`guest_daemon.py` 死导入）：**已消除**。`src/backend/cbrowser/next_core/guest_daemon.py:37` 已移除未使用的 `decode_cdp_json_text`，且全增量 Python AST 扫描未发现生产源码残留未使用导入。
    - `t0372_code_f0003`（minor，3 处活跃文档过时前端命令弹窗描述）：**已消除**。`docs/blueprint/architecture.md:86`、`docs/specs/chrome_data_import.md:50`、`DOCKER_DEPLOYMENT.md:105` 均已更新为宿主 CLI 提交与前端仅展示作业及 `ImportSource` 绑定/解绑。
    - `t0372_code_f0004`（minor，`SingleCoreControlHub.handle_request` 路由元组全量求值）：**已消除**。`src/backend/cbrowser/next_core/control_server.py:429-437` 已改为顺序短路判空分发。
    - `t0372_code_f0005`（minor，`cwd` 口令回退、缓存会话复用、`cancelled` 终态及 `CBROWSER_BASE_URL` 继承）：**已消除**。`src/backend/cbrowser/agent_executor/chrome_import_ops.py:69-78, 90-97, 198-210, 332-333` 与 `src/backend/cbrowser/chrome_exporter.py:926` 已补全 `Path.cwd() / config/deploy/secrets/admin_password` 回退、`$CBROWSER_BASE_URL` 继承、缓存会话识别并将 `ImportJobStatus.CANCELLED` 判为 `submitted=False`（exit 1）。
    - `t0372_code_f0006`（minor，`scripts/import_chrome_to_container.py` 重复编排与漏校验）：**已消除**。`_handle_patched_export` 已整段移除，`scripts/import_chrome_to_container.py:135-156` 统一经 `execute_chrome_import_command` 注入旧 hook 回调（统一前置校验回环 URL）；薄转发与 `target_not_stopped` 实跑已覆盖。
    - `t0372_code_f0007`（minor，高圈复杂度函数）：**修不彻底（非阻断 minor）**。`_handle_patched_export`（24）已删除，`filter_serialized_proxies`（28→3）、`resolve_stopped_profile_from_items`（20→5）、`handle_cli_args`（19→3）均已压降至 `< 15`；`execute_chrome_import_command`（39→18）、`filter_and_sort_profiles`（35→9）与 `handle_surface_websocket`（31→17）已完成主拆分，但拆分后的 `_profile_matches`（20）、`_prepare_export_auth_and_target`（18）、`execute_chrome_import_command`（18）、`handle_surface_websocket`（17）与 `_await_import_job_result`（16）仍落在 16–20 区间（无分支漏处理或状态不一致缺陷，不阻断 PASS，建议后续可选拆细）。
- 本轮新发现：0 条。
- 未进表的提示：
    1. **文件过大提示（按降级规则不进 finding 表）**：`src/backend/cbrowser/chrome_exporter.py`（1033 → 1087 行，超 800 行）、`src/backend/cbrowser/agent_executor/control_client.py`（660 → 710 行，超 400 行）、`src/backend/cbrowser/next_core/asgi_ws_streams.py`（新建 471 行，超 400 行）、`src/backend/cbrowser/agent_executor/chrome_import_ops.py`（新建 438 行，超 400 行）、`src/backend/cbrowser/next_core/serializers.py`（新建 417 行，超 400 行）、`src/backend/cbrowser/next_core/linux_sandbox_driver.py`（507 → 510 行，仅 `TYPE_CHECKING` 调整）、`tests/unit/test_t0372_core_decouple_and_unified_cli.py`（新建 665 行，超 600 行）。其余改造文件均净减行或未超阈值（`control_server.py` 1990→449、`asgi_app.py` 1349→384、`guest_daemon.py` 1425→1410、`cli.py` 845→843、`sandbox_zygote.py` 618→602、`import_chrome_to_container.py` 580→160、`transport.py` 203→19）。
    2. **圈复杂度与分发函数提示（CC ≥ 10 / 路由分发体排除）**：非路由拆分函数中，`_profile_matches`（20）、`_prepare_export_auth_and_target`（18）、`execute_chrome_import_command`（18）、`handle_surface_websocket`（17）、`_await_import_job_result`（16）见上述 `f0007` 复核；CC 10–14 区间包括 `validate_combinations`（11）、`_match_profile_candidates`（13）、`submit_import_bundle`（11→12）、`_build_export_options_from_cli`（12）、`is_tls_request`（10）、`serve_static_http`（10）、`_client_to_browser`（10）、`_serve_stub_cdp`（10）、`_dispatch_surface_command`（13）、`handle_events_sse`（10）、`cdp_rpc._read_loop`（14）、`import_binding_routes`（11）、`normalize_profile_patch`（13）、`_proxy_matches`（13）、`sort_serialized_proxies`（12）、`_sort_profiles`（11）、`_serialize_proxy`（14）、`_serialize_profile_runtime`（12），及从 `asgi_app.py` 原样迁出的 `serialize_extension_v1`（15）；路由分发体 `handle_profile_routes`（115）、`handle_extension_artifact_and_automation_routes`（64）、`handle_proxy_routes`（54）、`handle_system_routes`（44）、`handle_group_routes`（30）、`handle_binary_media_get`（24）、`import_job_routes`（20）属原巨石拆出之多路由匹配表。
    3. **七视角复核与低置信度观察**：基线 vs 拆分后所有 `/api/v1/*`、`/stream/*` 路径与 `ErrorResponse` 机器码集合完全一致（0 增删）；`56662` 导入端口 + 回环 `Host` + 单次消费 `import_token` / 管理员会话与 CSRF/Origin 守卫、`CdpTunnelFilter`、`4401`/`4403`/`4404` WS 关闭码及静态资源防路径穿越均完整保留。低置信度细节：`chrome_import_ops.py:69-78` 在未传 `--password-file` 且未设 `CBROWSER_ADMIN_PASSWORD_FILE` 时先命中工作目录 `config/deploy/secrets/admin_password` 再交由 `ControlPlaneClient`，当本地密钥文件与 `$CBROWSER_PASSWORD` 并存时与 `cli.py:354` 顺序略有差异（正式契约以文件传参为准，且默认仓无密钥文件，未形成可观测回归）。
    4. **独立复验命令**：实跑确认导入 `cbrowser.next_core.guest_daemon` 后 `sys.modules` 仅含 `cdp_rpc`、`guest_daemon`、`linux_sandbox_driver`、`sandbox_types`、`surface_stream`，且 `next_core.__all__`（105 项）全部可解析；`python -m cbrowser.agent_executor.cli profiles create --os linux` 与 `chrome-import export --platform linux` 均以退出码 2 拒绝；`tests/unit` 全量 413 passed + 34 subtests passed、`tests/integration` 全量 22 passed、`scripts/generate_requirements.sh --check`、`npm --prefix src/frontend run check:api`、`design:lint`、`design:check`、`md_format.py --check --all`（全仓 1388 份文档 `格式一致`）、`git diff --check` 及活跃文档大小写敏感链接扫描（0 断链）全部通过；Round 2 门禁证据 `manifest.json`（`all_passed: true`，含 `contract` 416 passed / 1 skipped、`frontend_test` 841 passed、`frontend_build`）晚于全部源码与文档修改。
- 总体判断：Round 1 阻塞项（`t0372_code_f0001`）与其余可观测缺陷均已真实修复并经全量独立复验与门禁确认，无未解决 critical / important，判 PASS。
- 系统性 follow-up：无（`task.py list` 只读核对无等价遗留跟进项）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `surface_stream.py`、`sandbox_types.py`、`cdp_rpc.py`、`next_core/__init__.py` 懒加载与 `guest_daemon.py` 导入树，实跑确认导入 `guest_daemon` 不加载 `control_server` / `state_store` / `sandbox_zygote` / `asgi_app` 且全量单元与集成测试（含隔离启动 `guest_daemon.main` 与 `CBSF`/`CBAU` 编解码）全过。
- AC-0002：TICK-VALID，re_verified。基线与拆分模块比对确认全部 `/api/v1/*`、`/stream/*` 路径与 `ErrorResponse` 码完全一致，逐模块核查会话/CSRF/Origin、`56662` 回环导入围栏、静态文件边界及 `CdpTunnelFilter` 无任何降级，全量后端单元/集成与 `check:api` 门禁通过。
- AC-0003：TICK-VALID，re_verified。核查 `control_client.py:319-325`、`chrome_import_ops.py`、`chrome_exporter.py` 与 `scripts/import_chrome_to_container.py`，`session_headers()` 已通过 `/api/v1/auth/me` 验活并自动刷新过期缓存，支持按 `prf_`/`#N`/唯一名称定位并预检 `stopped`、轮询 `complete`/`partial`/`failed`/`cancelled` 终态与薄转发入口兼容，实跑双端口真实 ASGI + `cli.amain` + 薄脚本路径测试全过。
- AC-0004：TICK-VALID，re_verified。核查 `agent_executor/cli.py:415-421` 与 `chrome_exporter.py:921` 仅允许 `windows` 与 `macos`，实测子进程传入 `--os linux` 与 `--platform linux` 均在 argparse 校验阶段以退出码 2 拒绝。
- AC-0005：TICK-VALID，re_verified。核查 `docs/blueprint/architecture.md`、`docs/specs/chrome_data_import.md`、`DOCKER_DEPLOYMENT.md`、`README*.md`、`SKILL.md` 等全部活跃文档已与单核实现一致，大小写敏感链接扫描 0 断链，`md_format.py --check --all` 全仓 `格式一致`，且全量门禁 `manifest.json`（`all_passed: true`）通过。

coverage = 5 / 5

verdict: PASS
