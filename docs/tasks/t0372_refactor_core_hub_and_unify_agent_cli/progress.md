---
tid: "t0372"
slug: "refactor_core_hub_and_unify_agent_cli"
title: "解耦单核控制面与沙箱依赖并统一代理自动化 CLI"
kind: "entry"
created_at: "2026-12-12T21:26:40+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0372_refactor_core_hub_and_unify_agent_cli"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "461fb741c3b59af448212f9e976076c5a638dbb8"
spec_source_sha: "7ca6e2df59d6eb67e9dce8db581ea664b3367f12"
depends_on: "t0370,t0376"
conflicts_with: "t0371"
spec: "agent_executor,chrome_data_import,runtime_lifecycle,webrtc_remote_display"
note: "依据 review_20261212_211536 解除沙箱反向导入、拆分控制面巨石、合入 Chrome 导入编排并校准漂移文档"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- `guest_daemon.py` 与沙箱隔离解耦：由于 `Dockerfile.zygote` 仅拷贝 `cbrowser/__init__.py` 与 `cbrowser/next_core/`（不拷贝 `cbrowser/shared/`），将 `CBSF`/`CBAU` 编解码移入 `next_core/surface_stream.py`，将 `EgressRuleSet`/`CdpBackendBridge` 拆出为仅依赖标准库的 `next_core/sandbox_types.py`，将共享 CDP JSON-RPC/WebSocket 传输抽为仅依赖标准库与按需 `websockets` 的 `next_core/cdp_rpc.py`，并将 `next_core/__init__.py` 改为 PEP 562 `__getattr__` 懒加载，彻底消除沙箱侧反向导入 `control_server`、`state_store`、`sandbox_zygote`、`asgi_app`。
- 控制面与 ASGI 巨石模块化拆分：将 `control_server.py`（1990 行 -> 448 行）按职责拆分为 `serializers.py`、`profile_queries.py`、`import_routes.py`、`profile_routes.py`、`proxy_and_system_routes.py`，并在 `control_server.py` 兼容重导出 `format_error_response`、`format_sse_frame`、`_serialize_proxy`；将 `asgi_app.py`（1349 行 -> 384 行）拆分为 `asgi_http_io.py`、`asgi_ws_streams.py`（CDP 隧道复用 `cdp_rpc.decode_cdp_json_text`）、`asgi_media_routes.py`（完整保留 `/preview`、`/artifacts`、`/extensions`、`56662` 专用回环端口流式 `/import-jobs` 与 `/automation/profiles/{selector}/session`）。
- Chrome 导入 CLI 收口与 `--os` 收敛：新增 `agent_executor/chrome_import_ops.py`，在 `ControlPlaneClient` 补充 `session_headers`、`resolve_stopped_profile`、`get_import_job`、`wait_for_import_job`，并让 `ExportOptions.session_headers` 复用单次会话免重复登录；`cbrowser-agent chrome-import` 与 `scripts/import_chrome_to_container.py` 共用同一组合校验前置、回环校验证据与终态轮询逻辑，保留脚本原有 `test_t0364` monkeypatch hook；移除 `profiles create --os`（及 `chrome-import export --platform`）的 `linux` 选项（仅留 `windows`/`macos`）。
- 文档对齐与去漂移：同步更新 `assets/skills/cbrowser-agent/SKILL.md`、`agent_executor/skill_guide.py`、`docs/blueprint/{architecture,automation,conventions,domain}.md`、`docs/specs/{agent_executor,chrome_data_import,runtime_lifecycle,webrtc_remote_display}.md`、`docs/guides/chrome_import.md`，修正 `display_number` 复用语义、模块化结构与统一 CLI 示例，并清理 `engine_artifacts.py` 与 `scripts/run_gates.sh` 过时注释。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-13T02:03:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0372_code_f0001|important|已修|`session_headers()` 先调用 `/api/v1/auth/me` 验活并自动重登刷新陈旧会话后再注入提交头|`src/backend/cbrowser/agent_executor/control_client.py:319-325`|
|t0372_code_f0002|minor|已修|移除 `guest_daemon.py` 未使用的 `decode_cdp_json_text` 导入|`src/backend/cbrowser/next_core/guest_daemon.py:37`|
|t0372_code_f0003|minor|已修|同步修正 3 处关于前端签发一次性命令的过时描述为 CLI 发起与详情展示绑定/解绑|`docs/blueprint/architecture.md:86`, `docs/specs/chrome_data_import.md:50`, `DOCKER_DEPLOYMENT.md:105`|
|t0372_code_f0004|minor|已修|`handle_request` 改为顺序短路派发而非一次性元组全求值|`src/backend/cbrowser/next_core/control_server.py:429-436`|
|t0372_code_f0005|minor|已修|`default_password_file` 补齐 cwd 口令回退、对齐 `CBROWSER_BASE_URL` 继承、识别缓存会话并把 `cancelled` 终态判为失败|`src/backend/cbrowser/agent_executor/chrome_import_ops.py:69-98`, `src/backend/cbrowser/chrome_exporter.py:926`|
|t0372_code_f0006|minor|已修|移除 `scripts/import_chrome_to_container.py` 重复编排函数，改为全路径回调注入统一走 `execute_chrome_import_command`|`scripts/import_chrome_to_container.py:130-156`, `src/backend/cbrowser/agent_executor/chrome_import_ops.py`|
|t0372_code_f0007|minor|已修|按认证/靶标解析/等待与过滤/排序/帧动作拆分函数，压低各新增业务函数圈复杂度|`src/backend/cbrowser/agent_executor/chrome_import_ops.py`, `src/backend/cbrowser/chrome_exporter.py`, `src/backend/cbrowser/next_core/profile_queries.py`, `src/backend/cbrowser/next_core/asgi_ws_streams.py`|
|t0372_test_f0001|important|已修|新增实跑双端口 live `create_asgi_app` + `cli.amain` 覆盖 `--target new` 陈旧会话自动刷新、`CBROWSER_BASE_URL` 继承、真实多轮轮询与 `partial`/`cancelled`/`--no-wait`/超时|`tests/unit/test_t0372_core_decouple_and_unified_cli.py:293-582`|
|t0372_test_f0002|important|已修|补齐不打桩走 `scripts/import_chrome_to_container.py` 重构后薄转发主路径（成功导入与 `target_not_stopped`）|`tests/unit/test_t0372_core_decouple_and_unified_cli.py:381-438`|
|t0372_test_f0003|minor|已修|`test_no_bare_sessions_dict_in_next_core_sources` 扩展至扫描 `next_core/*.py` 全目录|`tests/integration/test_t120_asgi_persistent_sessions.py:119-126`|
|t0372_test_f0004|minor|已修|补齐 `cdp_rpc.ws_cdp_call` / `bridge_cdp_call` 超时、隔离目录实际执行 `guest_daemon.main` 与 `cli.amain` `--os linux` 拒绝测试|`tests/unit/test_t0372_core_decouple_and_unified_cli.py:113-290`|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`bash scripts/run_gates.sh` Round 2 全量门禁 `manifest.json` 全部通过（`protocol_drift_check`、`requirements_check`、`contract`、`unit`、`integration`、`design_lint`、`design_check`、`frontend_test`、`frontend_build` 全部 `exit 0`）；`md_format.py --changed --check` 格式一致；`test_t0372_core_decouple_and_unified_cli.py` + `test_t0364` + `test_t0352` + `test_cbrowser_agent_unified_cli` + `test_t120`（35 passed）。
- 黑盒：双端口真实 `uvicorn` ASGI 服务器（控制端口 + 56662 专用回环导入端口）配真实子进程 `cbrowser-agent`、`scripts/import_chrome_to_container.py` 与 `WS .../cdp` 完成全链路与陈旧会话缓存自愈验证（`BLACKBOX_T0372_PASS` + `test_live_asgi_amain_stale_cache_base_url_and_script_thin_forwarding` 通过）。
- review：Round 1 全部 finding 已按对照表修复并经全量门禁复验通过；具体裁定见 [`review_code.md`](review_code.md) 与 [`review_test.md`](review_test.md)
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成 `next_core` 沙箱零重依赖解耦、控制面/ASGI 分层拆分、`cbrowser-agent chrome-import` 与 `--os windows|macos` 收口、以及活跃规范/蓝图/手册一致性校准。

### 长期文档闭环

- 在 `docs/specs/agent_executor.md`、`docs/specs/chrome_data_import.md`、`docs/specs/runtime_lifecycle.md`、`docs/specs/webrtc_remote_display.md` 的 front matter `tasks` 中登记 `t0372`。
