# Task review t018（reviewer_focus: 代码）

- task：`t018_v2_test_gates_hygiene`
- spec：`docs/tasks/t018_v2_test_gates_hygiene/task.md`
- diff_anchor：`5a3da225fbccf59d410e708a3754e7ab2160e12b`
- target：`git -C '<repo>_t018' diff 5a3da225fbccf59d410e708a3754e7ab2160e12b`
- round：1
- reviewed_at：2026-11-03T10:44:35+08:00

reviewed_scope: bdba5aa92c5411d1

## Findings

### t0018_code_f0001 - 必需模式漏掉策略失败用例的镜像变量

- 严重度：important
- 锚点：AC-0001
- 位置：`tests/e2e/conftest.py:12-21`、`tests/e2e/test_supervisor_policy_failure_e2e.py:54-58`
- 问题：`REQUIRED_E2E_ENV` 未包含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`，而 `test_supervisor_policy_failure_e2e.py` 仍以 `pytest.skip` 处理该变量缺失。实跑 `CBROWSER_E2E_REQUIRED=1 ... pytest tests/e2e/test_supervisor_policy_failure_e2e.py --collect-only` 的缺失清单不含该变量；提供其余变量后该用例会静默 skip，必需模式无法做到“缺任何必需镜像即会话开始失败并列出缺项”。同类问题：`tests/e2e/test_runtime_profile_defaults_e2e.py:438-442` 在镜像/缓存实际不存在时仍 skip。
- 建议：把 `CBROWSER_INVALID_POLICY_TEST_IMAGE` 纳入必需清单；必需模式下将此类 skip 改为 fail，或在 conftest 统一检查镜像可解析。

### t0018_code_f0002 - AC-0002 的跨测试模块 fixture 借用与 sys.path 注入仍存在

- 严重度：important
- 锚点：AC-0002
- 位置：`tests/e2e/test_supervisor_policy_failure_e2e.py:41-49`、`tests/e2e/test_supervisor_startup_recovery_e2e.py:50-58`、`tests/unit/test_runtime_event_policy.py:11-12`、`tests/integration/test_supervisor_manual_retry.py:10`、`tests/integration/test_supervisor_start_capacity.py:14`、`tests/unit/test_baseline_fixture_regressions.py:1125-1130`、`tests/conftest.py:8-12`
- 问题：AC-0002 要求“共享 fixture 由 conftest 提供，不存在跨测试模块的 fixture 借用与 sys.path 注入”，但上述位置仍通过 `importlib` 加载另一个测试模块并取 `real_api_server`/`supervisor_api`/`db_context`，`tests/conftest.py` 也仍在执行 `sys.path.insert`。这会让 fixture 解析绕过 pytest fixture 图、重复执行模块导入副作用，并继续保留 AC 明确要删除的注入方式。
- 建议：把共享 fixture 移到 `tests/conftest.py`/`tests/unit/conftest.py`；删除 `spec_from_file_location` 与跨测试模块 import；用项目路径配置或安装包替代 `sys.path` 注入。

### t0018_code_f0003 - 首帧与输入延迟只有记录，没有上限断言

- 严重度：important
- 锚点：AC-0003
- 位置：`tests/e2e/test_frontend_app_e2e.py:629-631`、`tests/e2e/test_frontend_app_e2e.py:677-686`、`tests/e2e/test_frontend_app_e2e.py:752-753`
- 问题：`first_frame_ms` 与 `input_latency_ms` 只写入证据字典，没有任何上限断言。首帧退化到数十秒、输入延迟明显超标时测试仍会通过，AC-0003 声明的“首帧与输入延迟上限等断言覆盖其声明的行为”未实现。
- 建议：按 A36 的要求设置宽松但明确的上限断言，例如 `assert first_frame_ms <= <bound>`、`assert input_latency_ms <= <bound>`，并把阈值写入证据。

### t0018_code_f0004 - 冻结恢复后的帧增长在 app E2E 中仍未断言

- 严重度：important
- 锚点：AC-0003
- 位置：`tests/e2e/test_frontend_app_e2e.py:858-866`
- 问题：冻结前取 `before`，恢复后只断言 `after["video"]["framesDecoded"] > 0`，没有与 `before` 比较。恢复后即使不再产生新帧，旧计数仍大于 0，用例会通过。`test_frontend_session_e2e.py` 已补增长断言，但同一 AC 的 app E2E 分支仍保留弱断言。
- 建议：轮询到 `framesDecoded > before["video"]["framesDecoded"]` 后再断言，并保留 `tab_id` 不变断言。

### t0018_code_f0005 - 清理校验仍在 finally 中抛错，掩盖原始失败

- 严重度：important
- 锚点：AC-0003
- 位置：`tests/e2e/test_runtime_coordinator_e2e.py:407-491`、`tests/e2e/test_supervisor_recovery_e2e.py:1033-1070`、`tests/e2e/test_supervisor_container_graph_e2e.py:576-681`
- 问题：这些 `finally` 块在收集到 cleanup 错误后直接 `raise RuntimeError(...)`。若测试主体已失败，finally 的新异常会替换原始异常，pytest 只显示清理错误，原始失败现场丢失；这正是 AC-0003“清理校验不掩盖原始失败”要消除的模式（A37 也要求把零泄漏校验移出 finally 作为独立步骤）。
- 建议：保存主体异常并把 cleanup 错误作为附加信息重新抛出（如 `raise original from cleanup_error` / `ExceptionGroup`），或将清理校验移到 finally 之后单独执行。

### t0018_code_f0006 - 统一门禁脚本的 E2E 依赖不完整，脚本无法运行

- 严重度：important
- 锚点：AC-0006
- 位置：`scripts/run_gates.sh:30-35`、`tests/e2e/test_browser_runtime_e2e.py:33-38`、`tests/e2e/test_runtime_coordinator_e2e.py:167-168`
- 问题：E2E 分支的 `uv run` 只带 `pytest/pytest-asyncio/playwright/docker/httpx/aiohttp/pydantic/websockets`，缺少 `uvicorn`、`fastapi`、`sqlalchemy[asyncio]`、`aiosqlite`、`alembic`、`argon2-cffi`、`jsonschema`。`test_browser_runtime_e2e.py` 在模块顶层 `import uvicorn` 与 `from cbrowser.api.app import create_app`，`test_runtime_coordinator_e2e.py` 也会导入 uvicorn/fastapi；`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 会在收集/启动阶段失败，无法作为 AC-0006 的本地全量门禁入口。
- 建议：把 `testing.md` 前端 E2E 命令中的依赖补进脚本，至少包含 `uvicorn fastapi "sqlalchemy[asyncio]" aiosqlite alembic argon2-cffi jsonschema`。

### t0018_code_f0007 - 归档 spike 的 agent_token.secret 未被忽略

- 严重度：important
- 锚点：AC-0007
- 位置：`.gitignore:59-62`、`docs/archive/spikes/s006_gateway_media_recovery/code/probe/run_verification.py:35`
- 问题：s006 harness 把 `agent_token.secret` 写在脚本目录（`WORKSPACE/agent_token.secret`），但 `.gitignore` 只覆盖 `probe_work/`、`*secret*.txt`、`*token*.txt`。`git check-ignore docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 返回 1；若在仓库内直接运行该归档探针，秘密文件会进入可提交状态，与 AC-0007“harness 写出的秘密文件被忽略”不符。
- 建议：增加 `docs/archive/spikes/**/*.secret` 或显式忽略 `agent_token.secret`，或让 harness 写入 `probe_work/`。

### t0018_code_f0008 - verify_frontend_dist 的新鲜度检查破坏生产镜像构建

- 严重度：important
- 锚点：非范围“不改生产代码行为” + 行为缺陷
- 位置：`scripts/verify_frontend_dist.py:120`、`config/docker/Dockerfile:11-20`
- 问题：`verify_frontend_dist()` 现在无条件调用 `verify_frontend_build_freshness(dist_dir)`，后者默认用 `REPO_ROOT/src/frontend` 计算源哈希。生产 Dockerfile 只复制 `dist/`、`vendor_selkies_web.py` 与 `verify_frontend_dist.py`，不复制 `src/frontend`；把脚本按 `/app/scripts` 布局放入临时目录、仅提供刚构建的 dist 时，实跑得到 `Frontend dist is stale relative to current source`。即使 dist 是新鲜的，`docker compose build` 也会失败，属于本 task 引入的生产构建回归。
- 建议：将新鲜度检查移出 `verify_frontend_dist`（放到 E2E conftest 或 npm postbuild），或为 `verify_frontend_dist` 增加可选 `frontend_dir` 且源目录不存在时跳过；生产镜像路径不应依赖源码树。

### t0018_code_f0009 - 路径隐私守卫整体排除了 docs/reviews，未来审阅文档不受保护

- 严重度：important
- 锚点：AC-0007
- 位置：`tests/unit/test_repo_hygiene.py:24`、`docs/blueprint/conventions.md:29`
- 问题：守卫测试在扫描前跳过所有 `docs/reviews/` 文件，但 `docs/reviews` 不属于 `docs/archive`，AC-0007 与 conventions 都要求“已跟踪的非归档文本文件”不含家目录绝对路径。现存 `docs/reviews/review_20261101_075819/review_opencode_cpa_gemini_3_8_flash.md:348` 仍含 `<home>/...`；更关键的是，新增的审阅文档写入同样路径也会被整体跳过，守卫无法阻止后续泄露。A44 只豁免历史快照，不能推导出整个目录永久豁免。
- 建议：只 allowlist 历史文件，或先把历史 review 快照迁入 `docs/archive/reviews/` 后扫描其余 `docs/reviews`；至少让新增审阅文件受守卫约束。

### t0018_code_f0010 - ProductionGatewayService.stop 未关闭 ApiRuntimeLookup 的 httpx 客户端

- 严重度：minor
- 锚点：行为缺陷（资源泄漏）
- 位置：`tests/fixtures/supervisor_recovery_probe/gateway_service.py:27`、`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-171`
- 问题：`ApiRuntimeLookup.__init__` 创建 `httpx.AsyncClient`，`FakeGatewayApiClient.close()` 也会转发关闭，但 `ProductionGatewayService.stop()` 只停 aiohttp runner，不调用 `self.api.close()`。每个使用 `runtime_lookup` 的恢复 E2E 都会遗留未关闭的 AsyncClient，可能产生 unclosed socket/ResourceWarning，并在多次运行时累积。
- 建议：在 `stop()` 中调用 `await self.api.close()`，并保证幂等。

### t0018_code_f0011 - 移除 sys.path 注入后留下未使用的 sys 导入

- 严重度：minor
- 锚点：死代码
- 位置：`tests/e2e/test_frontend_adapter_build.py:12`、`tests/e2e/test_frontend_app_auth_e2e.py:15`、`tests/e2e/test_frontend_app_e2e.py:14`、`tests/e2e/test_frontend_media_e2e.py:15`、`tests/e2e/test_frontend_session_e2e.py:19`、`tests/e2e/test_frontend_display_apply_e2e.py:16`、`tests/e2e/test_frontend_session_vendor.py:6`、`tests/integration/test_gateway_control.py:14`、`tests/integration/test_gateway_signaling.py:14`、`tests/integration/test_runtime_coordinator_integration.py:14`
- 问题：这些文件移除 `sys.path` 操作后不再使用 `sys`，导入变为死代码；`test_frontend_session_vendor.py:8` 还保留“Ensure repo root is on sys.path”的过期注释。
- 建议：删除未使用导入与过期注释。

## 结论

- 前轮 finding 复核：Round 1，无前轮 finding。
- 本轮新发现：11 条（9 important + 2 minor）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_stream_runtime_e2e.py` 1663 行（本 task 净增 40）、`tests/unit/test_baseline_fixture_regressions.py` 1270 行（净增 31）、`tests/e2e/test_frontend_app_e2e.py` 1215 行（净增 4），均超过测试源码 1200 行阈值；`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_frontend_media_e2e.py` 949 行超过 600 行 minor 阈值。按规则只提示，不单列 finding。
    - 测试层观察（未进 finding）：`pytest tests/e2e/test_frontend_build_wiring.py -q` 为 2 failed；`test_package_build_runs_vendor_and_verification` 仍断言 `postbuild == "npm run verify:selkies"`，而 `src/frontend/package.json:12` 已改为先写 build stamp；`test_valid_dist_passes` 的合成 dist 没有 build stamp，修掉既有 CSS 失败后仍会撞上新鲜度检查。另 `tests/e2e/conftest.py` 的新鲜度检查仅在 `CBROWSER_E2E_REQUIRED=1` 时生效，普通本地 E2E 不校验。
    - AC-0004 / AC-0005 未打勾，按未完成处理；note 已自述剩余并行双跑、证据脱敏、私有断言与固定延迟，不能按完成计。
    - CI 全绿无真实 GitHub Actions 运行证据，只有 `ci.yml` 静态核对。
- 总体判断：AC-0001/002/003/006/007 存在已打勾但未完整实现的项，且 `verify_frontend_dist` 改动破坏生产镜像构建，当前不可 PASS。
- 系统性 follow-up：
    - 生产镜像与前端新鲜度解耦归 `t012`（v2 正式部署产物与部署文档）；本轮若不修，至少需保证 `docker compose build` 不因 stamp 检查失败。
    - AC-0004/AC-0005 仍属 t018，不另立 task。
    - 建议新增 pNNN（标题：归档历史 review 快照并恢复路径守卫；slug：archive_historical_reviews_home_paths），用于处理 `docs/reviews` 历史家目录路径与守卫 allowlist。

### AC 复验方式

- AC-0001：`re_verified`。核对 `tests/e2e/conftest.py` 必需变量与 `pytest.exit`，并实跑 required 模式 collection；发现缺 `CBROWSER_INVALID_POLICY_TEST_IMAGE`。
- AC-0002：`re_verified`。grep/读取测试导入，确认跨模块 fixture 借用与 `sys.path` 注入仍存在；生产 Gateway 的使用已静态核对。
- AC-0003：`re_verified`。逐项核对断言；实跑 `pytest tests/e2e/test_frontend_build_wiring.py -q`（2 failed）作为测试可运行性证据，完整 Docker E2E 未跑。
- AC-0004：未打勾，未实现，未复验。
- AC-0005：未打勾，未实现，未复验。
- AC-0006：`trust_prior`。静态核对 `ci.yml` 的 SHA 钉版、`release.yml` 删除与 `run_gates.sh`；CI 实际全绿依赖 GitHub Actions 运行，本轮无该证据。
- AC-0007：`re_verified`。实跑 `tests/unit/test_repo_hygiene.py` 与 `tests/unit/test_frontend_build_freshness.py`（3 passed）；`git check-ignore` 发现 `agent_token.secret` 未忽略，另静态核对归档 README 与 vendor 解包检查。

coverage = 4 / 7

verdict: FAIL

## Round 2 (2026-11-03T11:03:40+08:00)

reviewed_scope: da1eae9122b416a2

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/e2e/conftest.py:19-29` 已把 `CBROWSER_INVALID_POLICY_TEST_IMAGE` 纳入必需清单，required 模式在 collection 阶段 `pytest.exit`。非 required 模式的 skip 保留，但不影响 AC-0001 的必需模式语义。
- `t0018_code_f0002`：仍存在。`tests/conftest.py:9-12` 仍执行 `sys.path.insert`；`tests/unit/test_runtime_event_policy.py:11`、`tests/integration/test_supervisor_start_capacity.py:14`、`tests/integration/test_supervisor_manual_retry.py:10` 仍从其他测试模块借用 fixture；`tests/e2e/test_supervisor_policy_failure_e2e.py:41-48`、`tests/e2e/test_supervisor_startup_recovery_e2e.py:51-57`、`tests/unit/test_baseline_fixture_regressions.py:1123-1134` 仍用 `importlib` 加载生产无关的测试模块，且 policy/startup 文件中 `_core_module` 已无消费者，属于死加载。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:632` 与 `:688` 分别断言 `first_frame_ms <= 8000`、`input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:868` 断言恢复后 `framesDecoded` 大于冻结前值；`test_frontend_session_e2e.py:449-451` 同样有增长断言。
- `t0018_code_f0005`：仍存在。`tests/e2e/test_runtime_coordinator_e2e.py:489-491`、`tests/e2e/test_supervisor_recovery_e2e.py:1067-1070`、`tests/e2e/test_supervisor_container_graph_e2e.py:679-681` 仍在 `finally` 中直接 `raise RuntimeError`；若主体已失败，清理异常会替换原始异常，正是 AC-0003 要消除的模式。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:32-37` 已补 `fastapi/uvicorn/sqlalchemy[asyncio]/aiosqlite/alembic/argon2-cffi/jsonschema` 等 E2E 依赖。
- `t0018_code_f0007`：已消除。`git check-ignore docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63` 的 `docs/archive/spikes/**/*.secret`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:79-82` 的 `verify_frontend_dist` 默认 `check_freshness=False`，`config/docker/Dockerfile` 调用未带 `--check-freshness`，生产镜像不再依赖源码树。
- `t0018_code_f0009`：原「整体排除 `docs/reviews`」已消除，但 allowlist 不完整并直接导致守卫失败，见本轮 `t0018_code_f0012`。
- `t0018_code_f0010`：仍存在。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:156-171` 的 `ProductionGatewayService.stop()` 仍未调用 `self.api.close()`，使用 `ApiRuntimeLookup` 的恢复/重试用例每次遗留未关闭的 `httpx.AsyncClient`。
- `t0018_code_f0011`：仍存在并扩大。除前轮列出的 `sys` 未使用外，`ruff F401` 还命中 `tests/e2e/test_runtime_coordinator_e2e.py:14,20`、`tests/e2e/test_supervisor_container_graph_e2e.py:16,24`、`tests/e2e/test_supervisor_core_e2e.py:26,27,28,35`、`tests/integration/test_runtime_coordinator_integration.py:8,11`、`tests/integration/test_supervisor_rpc.py:3`、`tests/integration/test_v2_api_subprocess.py:6` 等；`tests/e2e/test_frontend_session_vendor.py:8` 的过期注释仍在。

### 本轮新发现

#### t0018_code_f0012 - 路径隐私守卫在当前交付树上直接失败

- 严重度：important
- 锚点：AC-0007（已跟踪的非归档文本文件不含家目录绝对路径，由测试守护）
- 位置：`tests/unit/test_repo_hygiene.py:29`、`tests/unit/review_privacy_allowlist.txt:2-5`、`docs/reviews/review_20261102_201727/bundle_global_system_properties.md:53`、`docs/reviews/review_20261102_201727/bundle_local_archive_tasks.md:46,83`、`docs/tasks/t018_v2_test_gates_hygiene/review_code.md:6`、`docs/tasks/t018_v2_test_gates_hygiene/review_test.md:6`
- 问题：allowlist 只列了 4 个历史文件，仍遗漏 `bundle_global_system_properties.md` 与 `bundle_local_archive_tasks.md`；同时当前任务已跟踪的两份 review 报告也包含绝对 worktree 路径。实跑 `pytest tests/unit/test_repo_hygiene.py -q` 得到 `1 failed, 1 passed`，失败消息列出上述 7 处开发者家目录前缀。该测试在 `tests/unit` 内，CI 的 v2 unit step 会因此变红，AC-0007「由测试守护」当前不成立。
- 建议：补齐两个历史文件到 allowlist；明确 task review 报告是否纳入守卫（若纳入则改用相对路径，若不纳入则在 allowlist 显式覆盖 `docs/tasks/**/review_*.md`）；最终以 `tests/unit/test_repo_hygiene.py` 通过为准。

#### t0018_code_f0013 - 移除 sys.path 注入时误删了 REPO_ROOT 定义，shutdown E2E 必 NameError

- 严重度：important
- 锚点：AC-0006（本地全量门禁须可执行）；行为缺陷：E2E 启动即失败
- 位置：`tests/e2e/test_supervisor_event_shutdown_e2e.py:80,104,156`
- 问题：diff 删除了 `REPO_ROOT = Path(__file__).resolve().parents[2]` 与 `FIXTURES_DIR` 的整段 sys.path 设置，但测试主体仍使用 `REPO_ROOT`。`ruff F821` 报告三处未定义名；实际执行该 E2E 会在 `test_supervisor_cli_graceful_shutdown_on_sigterm` 内抛 `NameError: name 'REPO_ROOT' is not defined`，`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 无法全绿。
- 建议：恢复 `REPO_ROOT = Path(__file__).resolve().parents[2]`（FIXTURES_DIR 不需要则只保留 REPO_ROOT），或从统一 conftest 暴露路径常量。

#### t0018_code_f0014 - stream_runtime E2E 动态端口 helper 缺少 socket 导入

- 严重度：important
- 锚点：AC-0006（本地全量门禁须可执行）；行为缺陷：测试启动即 NameError
- 位置：`tests/e2e/test_stream_runtime_e2e.py:45,52`
- 问题：本轮新增的 `_free_tcp_port()` / `_free_udp_port()` 调用 `socket.socket(...)`，但模块导入段（`:7-23`）没有 `import socket`；`test_stream_runtime_direct_media_matrix` 在 `:568` 首次调用即抛 `NameError`。`ruff F821` 也报告 `:45,52` 的 `socket` 未定义。此外 `:21` 的 `DEFAULT_GATEWAY_PORT` 已不再使用。
- 建议：补 `import socket`，删除未使用的 `DEFAULT_GATEWAY_PORT`；若希望两个 helper 端口绝不重复，可在一次分配中保留 socket 到容器启动后再释放。

#### t0018_code_f0015 - testing.md 与 stream_runtime.md 仍引用已删除的身份测试文件

- 严重度：minor
- 锚点：文档与实现不一致
- 位置：`docs/blueprint/testing.md:75`、`docs/blueprint/stream_runtime.md:49`
- 问题：`tests/e2e/test_stream_client_identity_e2e.py` 已在本 task 整体删除，但 testing.md 的 Stream Runtime 命令仍把它列为 pytest 输入，照文档执行会因文件不存在直接失败；stream_runtime.md 仍把它列为身份/重连覆盖来源。
- 建议：从 testing.md 命令中删除该路径，并在 stream_runtime.md 更新为实际的生产 adapter/前端 E2E 覆盖说明。

## 结论

- 前轮 finding 复核：f001/f003/f004/f006/f007/f008 已消除；f002/f005/f010/f011 仍存在；f009 主问题已修但留下 f012；本轮新发现 4 条（3 important + 1 minor）。
- 未进表的提示：
    - `tests/e2e/conftest.py:41-56` 的构建新鲜度检查仍只在 `CBROWSER_E2E_REQUIRED=1` 时生效；若 AC-0001 的「前端 E2E 在构建产物与当前源码内容不一致时拒绝运行」适用于普通本地 E2E，则这里仍是缺口，建议在非 required 模式也校验。
    - 前轮列出的文件过大项：`tests/e2e/test_stream_runtime_e2e.py` 1663 行、`tests/unit/test_baseline_fixture_regressions.py` 1270 行、`tests/e2e/test_frontend_app_e2e.py` 1215 行，均超过测试源码 1200 行阈值；本轮未新增同量级文件，按规则只提示。
    - `tests/e2e/test_supervisor_core_e2e.py:299` 在 `d_client.close()` 之后调用 `scan_active_containers()`；requests Session close 后可继续发请求，本轮不据此出 finding，但把零泄漏断言移到关闭客户端之后不够稳健。
    - `testing.md` 仍保留逐层命令，`scripts/run_gates.sh` 只是新增引用而未成为唯一入口；若按 AC-0006「testing.md 只引用该脚本」字面执行，需进一步收敛。
- 总体判断：AC-0002/003/007 仍有 blocker，且本轮引入的 E2E NameError 与守卫测试失败使当前树不可作为可信门禁，verdict 必须 FAIL。
- 系统性 follow-up：f012 的 allowlist/审查报告路径策略属 t018 收尾范围，不另立 task；历史 review 快照归档可沿用前轮建议的 `archive_historical_reviews_home_paths`。

### AC 复验方式

- AC-0001：`re_verified`。核对 `tests/e2e/conftest.py` 必需清单与 `pytest.exit`；`CBROWSER_INVALID_POLICY_TEST_IMAGE` 已加入。新鲜度仅在 required 模式生效的残余见未进表提示。
- AC-0002：`re_verified`。grep/ruff 确认跨测试模块 importlib 借用与 `tests/conftest.py` 的 `sys.path.insert` 仍在。
- AC-0003：`re_verified`。核对首帧/输入延迟上限与冻结帧增长断言已补；核对三处 `finally` 仍在抛清理异常。
- AC-0004：未打勾，未实现，未复验。
- AC-0005：未打勾，未实现，未复验。
- AC-0006：`trust_prior`。静态核对 `run_gates.sh` 依赖与 `ci.yml`；无真实 GitHub Actions 全绿证据；本轮另发现两处 E2E NameError。
- AC-0007：`re_verified`。`pytest tests/unit/test_repo_hygiene.py -q` 实跑失败（1 failed, 1 passed），失败项正是 allowlist 遗漏与 review 报告路径。

coverage = 4 / 7

verdict: FAIL

## Round 3 (2026-11-03T11:53:44+08:00)

- round：3
- reviewed_at：2026-11-03T11:53:44+08:00

reviewed_scope: 6c7ccfe25dc088c6

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/e2e/conftest.py:19-30` 已含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`；实跑 `CBROWSER_E2E_REQUIRED=1 pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项。
- `t0018_code_f0002`：仍存在。`tests/conftest.py:9-12` 仍执行 `sys.path.insert`；`tests/unit/test_runtime_event_policy.py:11-12`、`tests/integration/test_supervisor_manual_retry.py:10`、`tests/integration/test_supervisor_start_capacity.py:14` 仍从其他测试模块借用 fixture；`tests/unit/test_baseline_fixture_regressions.py:1126-1164` 仍用 `importlib` 加载 `tests/e2e/test_supervisor_recovery_e2e.py` 并驱动其 `real_api_and_sup` fixture；`tests/e2e/test_supervisor_policy_failure_e2e.py:42-48`、`tests/e2e/test_supervisor_startup_recovery_e2e.py:51-57` 的 `_core_module` 已无消费者，只剩死加载与模块导入副作用。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` 断言 `first_frame_ms <= 8000`，`:687` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除断言缺失。`tests/e2e/test_frontend_app_e2e.py:867` 已比较冻结前值；`test_frontend_session_e2e.py` 使用增长轮询。app E2E 未轮询增长，见未进表提示。
- `t0018_code_f0005`：仍存在。`tests/e2e/test_runtime_coordinator_e2e.py:490`、`tests/e2e/test_supervisor_recovery_e2e.py:1069-1070`、`tests/e2e/test_supervisor_container_graph_e2e.py:681` 仍在测试主体的 `finally` 中直接抛清理异常；主体先失败时新异常会替换原始异常，原始失败现场丢失（`tests/e2e/test_supervisor_recovery_e2e.py:228-229` 的 fixture teardown 属另一形态，仅增加 teardown error）。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:29-37` 已补 E2E 依赖；本轮实跑 `scripts/run_gates.sh`（非 E2E）全部通过，E2E collect 78 通过。
- `t0018_code_f0007`：已消除。`git check-ignore docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:80-82` 默认 `check_freshness=False`，`config/docker/Dockerfile:18-20` 未传 `--check-freshness`；生产镜像路径不再依赖源码树。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:24` 现在只跳过 `docs/archive/` 与逐文件 allowlist，`docs/reviews` 其余文件受扫描；实跑 `pytest tests/unit/test_repo_hygiene.py -q` 为 2 passed。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-172` 的 `stop()` 已调用 `await self.api.close()`。
- `t0018_code_f0011`：仍存在并扩大。当前 `ruff --select F401` 命中本轮触及文件：`tests/e2e/test_runtime_coordinator_e2e.py:14`（`importlib.util`）、`tests/e2e/test_supervisor_container_graph_e2e.py:16,24`、`tests/e2e/test_supervisor_core_e2e.py:26,27,34`、`tests/e2e/test_stream_runtime_e2e.py:21`（`DEFAULT_GATEWAY_PORT`）、`tests/e2e/test_frontend_session_vendor.py:5,6`、`tests/integration/test_runtime_coordinator_integration.py:8,11`、`tests/integration/test_supervisor_rpc.py:3`、`tests/integration/test_v2_api_subprocess.py:6`、`tests/unit/test_baseline_fixture_regressions.py:14`、`tests/fixtures/frontend_probe/harness.py:7`；`tests/e2e/test_frontend_session_vendor.py:8` 的过期注释仍在。
- `t0018_code_f0012`：已消除。实跑 `pytest tests/unit/test_repo_hygiene.py -q` 为 2 passed；allowlist 已补齐两个历史文件与 task review 报告。
- `t0018_code_f0013`：仍存在。`tests/e2e/test_supervisor_event_shutdown_e2e.py:80,104,156` 使用未定义的 `REPO_ROOT`（ruff F821）；提供镜像变量后该测试会 `NameError`。
- `t0018_code_f0014`：仍存在。`tests/e2e/test_stream_runtime_e2e.py:45,52` 使用未导入的 `socket`（ruff F821）；`:568-576` 首次调用即 `NameError`。
- `t0018_code_f0015`：仍存在。`docs/blueprint/testing.md:75` 与 `docs/blueprint/stream_runtime.md:49` 仍引用已删除的 `tests/e2e/test_stream_client_identity_e2e.py`。

### 本轮新发现

#### t0018_code_f0016 - AC-0002 测试前置条件仍分散在多个模块且语义不一致

- 严重度：important
- 锚点：AC-0002「测试前置条件由单一模块定义且语义一致」
- 位置：`tests/e2e/conftest.py:19-30`、`tests/e2e/test_supervisor_core_e2e.py:54-70`、`tests/e2e/test_supervisor_recovery_e2e.py:54-70`、`tests/e2e/test_supervisor_startup_recovery_e2e.py:62-76`、`tests/e2e/test_supervisor_policy_failure_e2e.py:52-80`、`tests/e2e/test_runtime_profile_defaults_e2e.py:42-56,439-442`、`tests/e2e/test_supervisor_resource_policy_e2e.py:20-24`
- 问题：新增的 `REQUIRED_E2E_ENV` 只在 conftest 定义，但至少 7 个 E2E 模块仍各自维护一份环境/镜像检查，且语义不同：conftest 在必需模式 `pytest.exit`，各模块在缺失时 `pytest.skip`，`test_runtime_profile_defaults_e2e.py` 还会在变量存在但镜像/缓存不可用时 skip。AC-0002 要求的「单一模块定义且语义一致」未实现；两套清单已经漂移（例如 policy failure 的 `CBROWSER_RUNTIME_ENGINE_CACHE` 在 :80 单独 skip）。
- 建议：把 env/镜像/缓存检查收敛到 `tests/e2e/conftest.py` 的单一 helper；非必需模式由 helper 统一返回 skip 理由，必需模式统一 fail；删除各模块本地检查与重复清单。

#### t0018_code_f0017 - AC-0004 动态端口先探测后释放，并行两轮仍可能端口冲突

- 严重度：important
- 锚点：AC-0004「同一台机器上并行两次运行互不干扰」
- 位置：`tests/e2e/test_stream_runtime_e2e.py:44-58`、`:568-576`、`:724`
- 问题：`_free_tcp_port()`/`_free_udp_port()` 绑定 0（或扫描固定 UDP 段）拿到端口后立即关闭 socket，Gateway 与 Docker 发布端口在之后才绑定。同一轮内 `gw_port` 与 `stream_http_port` 连续两次调用、以及并行两轮之间都可能拿到同一端口，导致 `web.TCPSite` 或 `docker run -p 127.0.0.1:{udp}:{udp}/udp` 绑定失败。`note.md:33` 也自述 AC-0004 的并行双跑实测尚未执行。
- 建议：端口探测与占用合一（保持监听 socket 到服务启动，或让 Docker 用 `-p 127.0.0.1::<port>/udp` 由系统分配后读回实际端口）；至少在绑定失败时重试并与并行双跑证据一起验证。

#### t0018_code_f0018 - AC-0005 已勾选，但单元测试仍普遍断言私有状态并使用固定时间等待

- 严重度：important
- 锚点：AC-0005「单元测试只经公开接口断言……时间相关逻辑使用注入时钟」
- 位置：`tests/unit/test_stream_capture_policy.py:116,126,132`、`tests/unit/test_supervisor_normal_exit_observation.py:719,733`、`tests/unit/test_docker_offload.py:134`、`tests/unit/test_stream_capture_policy.py:155,176`、`tests/unit/test_supervisor_normal_exit_observation.py:647,665`
- 问题：仍有大量单元测试直接断言 `agent._is_paused`、`core._terminal_observations`、`core._sessions` 等私有状态，并用固定 `asyncio.sleep` 等待；`note.md:33` 自述「AC-0005 范围外单元测试仍有私有断言/固定延迟」。本 task 的 AC-0005 已打勾，但实现并未覆盖这些单元测试；spec 的非范围只禁止改生产行为，允许为可观测性新增公开接口，不能支撑把 AC 降为部分完成。
- 建议：为被断言的状态增加公开只读访问器或改为断言公开可观察结果；时间等待改为注入时钟；若确实不纳入本 task，需改 AC 措辞而非勾选完成。

#### t0018_code_f0019 - AC-0006 已勾选，但 testing.md 仍完整复制门禁命令

- 严重度：important
- 锚点：AC-0006「本地全量门禁由单一入口脚本执行（含 E2E 必需模式），testing.md 只引用该脚本」
- 位置：`docs/blueprint/testing.md:44-49`、`:60-63`、`:75`、`:138-140`
- 问题：虽然新增了「本地全量门禁统一由 `scripts/run_gates.sh` 执行」一句，但 `test_cmd`、`blackbox_verify`、Stream Runtime 与 Supervisor 章节仍逐条复制 pytest/uv 命令，且与 `scripts/run_gates.sh` 的依赖列表持续漂移（例如 testing.md 的 E2E 命令省略 `cloakbrowser`、又保留已删除测试文件）。这正是 AC-0006 要消除的双入口。
- 建议：全量门禁段落只保留 `scripts/run_gates.sh` 与所需环境变量说明；分层命令若保留，需明确标为非门禁的开发调试命令并去掉重复依赖清单。

#### t0018_code_f0020 - run_gates.sh 的临时 scratch 目录从不清理

- 严重度：minor
- 锚点：资源泄漏
- 位置：`scripts/run_gates.sh:6-7`、`:34-37`
- 问题：未设置 `CBROWSER_GATE_SCRATCH` 时脚本创建 `mktemp -d`，E2E basetemp 也会写入该目录，但脚本结束后目录保留；反复运行会累积 Docker 证据、basetemp 与 uv cache。
- 建议：脚本内记录是否自建 scratch，并在 `EXIT` trap 中清理（用户显式传入的目录不删）。

#### t0018_code_f0021 - spec 修正后留下重复措辞

- 严重度：minor
- 锚点：文档质量
- 位置：`docs/specs/runtime_persistence.md:90`
- 问题：凭据字面量已抽象化，但句子变成「严禁泄漏注入的注入的密码……」，「注入的」重复。
- 建议：改为「严禁泄漏注入的密码、Token、Cookie、剪贴板文本或私密笔记文本」。

### 结论

- 前轮 finding 复核汇总：f001/f003/f004/f006/f007/f008/f009/f010/f012 已消除；f002/f005/f011/f013/f014/f015 仍存在；f011 未修且范围扩大。
- 本轮新发现：6 条（4 important + 2 minor）。
- 未进表的提示：
    - AC-0001 的新鲜度校验仍只在 `CBROWSER_E2E_REQUIRED=1` 时执行（`tests/e2e/conftest.py:41-48`）；若「前端 E2E 在构建产物不一致时拒绝运行」不限定必需模式，则仍是缺口（test reviewer 已按 important 报告）。
    - `tests/e2e/test_frontend_build_wiring.py::test_valid_dist_passes` 仍因 diff anchor 前已存在的合成 dist CSS 断言失败（实跑 1 failed, 7 passed），非本 task 引入，但 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 仍无法全绿。
    - `tests/e2e/test_frontend_app_e2e.py:864-867` 在恢复后直接读取 `wait_iframe_stats`（该 helper 在 `framesDecoded > 0` 即返回），未轮询增长，存在偶发假红风险；session E2E 的同类断言已正确轮询。
    - `tests/unit/test_repo_hygiene.py:12-15,27` 只扫描固定后缀，`Dockerfile`、`.gitignore` 等无后缀文本不在守卫范围（当前无实际泄露）。
    - `tests/e2e/test_stream_runtime_e2e.py:31-34,853` 仍注入 `web_lock_shim.js` 并断言 tab 身份，建议后续清理（test reviewer 已提示）。
- 总体判断：f002/f005/f013/f014 与 AC-0002/004/005/006 的新 blocker 未解决，当前树不能 PASS。
- 系统性 follow-up：无新增跨 task 缺口；阻断项均属 t018 收尾范围。历史 review 快照归档可沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。实跑必需模式 collection，exit 2 并列出 9 个缺项；实跑 `python3 scripts/verify_frontend_dist.py --check-freshness` 通过；非必需模式不检查新鲜度的残余见未进表提示。
- AC-0002：`re_verified`。grep/ruff 查证 `sys.path` 注入、跨模块 fixture 借用与生产 Gateway 替换；发现 f002/f016。
- AC-0003：`re_verified`。实跑 contract 169 passed、unit 540 passed、integration 79 passed；逐项核对首帧/输入延迟、冻结帧增长与清理异常路径；发现 f005 仍未消除。
- AC-0004：`trust_prior`。并行两轮门禁需真实 Docker 双跑，本轮未执行，依赖实施侧 note 声明；静态查证端口、回环绑定、秘密权限与证据脱敏，发现 f017。
- AC-0005：`re_verified`。grep 查证 unit 测试仍断言私有状态/固定时间等待；note 自述未完成，见 f018。
- AC-0006：`trust_prior`。无真实 GitHub Actions 全绿证据；本地 `scripts/run_gates.sh` 实跑通过（非 E2E），`testing.md` 与单入口要求仍有差距（f019）。
- AC-0007：`re_verified`。实跑 `pytest tests/unit/test_repo_hygiene.py -q` 2 passed；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 相关 e2e 5 passed。

coverage = 5 / 7

verdict: FAIL

## Round 4 (2026-11-03T12:25:08+08:00)

- round：4
- reviewed_at：2026-11-03T12:25:08+08:00

reviewed_scope: 12d0d1493026e812

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/e2e/conftest.py:19-30` 含 9 个必需变量；实跑 required 模式 collection 以 exit 2 列出 9 个缺项（含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`）。
- `t0018_code_f0002`：仍存在。`tests/conftest.py:8-12` 仍 `sys.path.insert`；`tests/unit/test_runtime_event_policy.py:11-12`、`tests/integration/test_supervisor_manual_retry.py:10`、`tests/integration/test_supervisor_start_capacity.py:14` 仍从其他测试模块借用 `db_context`/`temp_db_path`/`supervisor_api` fixture；`tests/unit/test_baseline_fixture_regressions.py:1126-1164` 仍用 `importlib.util.spec_from_file_location` 加载 `tests/e2e/test_supervisor_recovery_e2e.py` 并直接驱动其 `real_api_and_sup` fixture。AC-0002 的「不存在跨测试模块的 fixture 借用与 sys.path 注入」仍不成立。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` `first_frame_ms <= 8000`、`:687` `input_latency_ms <= 3000` 均在。
- `t0018_code_f0004`：已消除断言缺失。`tests/e2e/test_frontend_app_e2e.py:867` 比较冻结前帧数；`tests/e2e/test_frontend_session_e2e.py:425-452` 已改为增长轮询。app E2E 的单次读取残余见未进表提示。
- `t0018_code_f0005`：仍存在。`tests/e2e/test_runtime_coordinator_e2e.py:490`、`tests/e2e/test_supervisor_recovery_e2e.py:1068-1070`、`tests/e2e/test_supervisor_container_graph_e2e.py:681` 仍在测试主体的 `finally` 里直接抛清理异常；主体验证先失败时该异常替换原始失败。仅 IPv6 零泄漏断言被移出 finally，A37 目标的三个主体清理点未改。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:39-43` 已含 fastapi/uvicorn/sqlalchemy/aiosqlite/alembic/argon2-cffi/jsonschema 等 E2E 依赖；E2E collect 78 通过。
- `t0018_code_f0007`：已消除。`git check-ignore docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore` 的 `docs/archive/spikes/**/*.secret`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:80-82` 默认 `check_freshness=False`；`config/docker/Dockerfile` 未传 `--check-freshness`，生产镜像不依赖源码树。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:26-34` 只跳过 `docs/archive/` 与逐文件 allowlist，`docs/reviews` 其余文件受扫描；`pytest tests/unit/test_repo_hygiene.py -q` 2 passed。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-168` 的 `stop()` 先 `await self.api.close()`，再停 site/runner。
- `t0018_code_f0011`：仍存在。`ruff --select F401,F811,F821,F841 tests scripts src/backend/tests` 仍命中本 task 触及文件的未使用导入：`tests/e2e/test_runtime_coordinator_e2e.py:14`、`tests/e2e/test_stream_runtime_e2e.py:22`、`tests/e2e/test_supervisor_container_graph_e2e.py:16,24`、`tests/e2e/test_supervisor_core_e2e.py:26,27,34`、`tests/e2e/test_frontend_session_vendor.py:5,6`、`tests/fixtures/frontend_probe/harness.py:7`、`tests/integration/test_gateway_control.py:6`、`tests/integration/test_gateway_signaling.py:5`、`tests/integration/test_runtime_coordinator_integration.py:8,11`、`tests/integration/test_supervisor_rpc.py:3`、`tests/integration/test_v2_api_subprocess.py:6`、`tests/unit/test_baseline_fixture_regressions.py:14`。本轮已确认 F821 清零，`f013`/`f014` 的 NameError 已修。
- `t0018_code_f0012`：已消除。`tests/unit/review_privacy_allowlist.txt` 补齐历史文件与两份 task review 报告；`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:20` 恢复 `REPO_ROOT = Path(__file__).resolve().parents[2]`，`:82,106,158` 正常引用；ruff F821 清零。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`，`:45-58` 的 helper 可执行；ruff F821 清零。
- `t0018_code_f0015`：仍存在。`docs/blueprint/testing.md:62` 的 Stream Runtime 命令仍包含已删除的 `tests/e2e/test_stream_client_identity_e2e.py`；`docs/blueprint/stream_runtime.md:49` 仍把它列为身份/重连覆盖来源。
- `t0018_code_f0016`：仍存在。`REQUIRED_E2E_ENV` 只在 `tests/e2e/conftest.py:19-30` 定义并在必需模式 `pytest.exit`，但 `test_supervisor_core_e2e.py:70`、`test_supervisor_recovery_e2e.py:70`、`test_supervisor_startup_recovery_e2e.py:65`、`test_supervisor_policy_failure_e2e.py:45,69`、`test_supervisor_retry_e2e.py:86`、`test_runtime_profile_defaults_e2e.py:442`（镜像实际不可用仍 skip）、`test_supervisor_resource_policy_e2e.py:20` 等仍各自维护清单并在缺失时 skip，语义与 conftest 不一致。AC-0002「测试前置条件由单一模块定义且语义一致」仍不成立。
- `t0018_code_f0017`：仍存在。`tests/e2e/test_stream_runtime_e2e.py:45-58,569-577` 仍是探测即释放：`_free_tcp_port()`/`_free_udp_port()` 关闭 socket 后才由 aiohttp/Docker 绑定，并行两轮或同轮两次调用可撞端口；`note.md` 仍自述 AC-0004 并行双跑未执行，而 AC-0004 已打勾。
- `t0018_code_f0018`：仍存在。`tests/unit/test_stream_capture_policy.py:116,126,132,155,176`、`tests/unit/test_supervisor_normal_exit_observation.py:719,733,647,665`、`tests/unit/test_docker_offload.py:134` 仍直接断言 `agent._is_paused`、`core._sessions`、`core._terminal_observations` 等私有状态并用固定 `asyncio.sleep` 等待；AC-0005 已打勾但实现未收敛。
- `t0018_code_f0019`：仍存在（部分收敛）。`docs/blueprint/testing.md:40-54` 的 `test_cmd`/`blackbox_verify` 已只引用脚本，但 `:118-136` 的 Supervisor 阶段仍复制全量 `pytest tests/unit tests/integration` 命令，且该命令未带 `--with pytest` 与后端依赖，实跑 `uv run --no-project --with docker --with aiohttp python -m pytest --version` 得到 `No module named pytest`；`:91` 仍称「test_cmd 中 tests/unit」「blackbox_verify 中 tests/integration」，与当前章节内容不符。「testing.md 只引用该脚本」仍不成立。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:6-15` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 中清理自建 `mktemp -d`，用户传入的 `CBROWSER_GATE_SCRATCH` 不删。
- `t0018_code_f0021`：仍存在。`docs/specs/runtime_persistence.md:90` 仍为「严禁泄漏注入的注入的密码……」。

### 本轮新发现

#### t0018_code_f0022 - testing.md 收敛为单入口后，模板契约测试与整条本地门禁变红

- 严重度：important
- 锚点：AC-0006「每次 push 由 CI ... 并全绿；本地全量门禁由单一入口脚本执行」
- 位置：`docs/blueprint/testing.md:40-46`、`.repo_template/tests/test_contract_suite.py:82-96`、`scripts/run_gates.sh:19`
- 问题：`test_cmd` 章节删掉 `pytest .repo_template/tests -q -m contract` 后，模板契约 `test_testing_md_default_commands_use_contract_marker` 失败（该测试只在存在 `sync_state.json` 时跳过，本仓没有）。实跑 `uv run --no-project --with pytest python -m pytest .repo_template/tests/test_contract_suite.py::test_testing_md_default_commands_use_contract_marker -q` 为 `1 failed`；实跑 `scripts/run_gates.sh` 在第一步 contract 得到 `1 failed, 168 passed` 并因 `set -e` 直接退出，后续 legacy/unit/integration/frontend 一步都不会执行。CI 的 `Contract tests` 步骤执行同一命令，同样会红。AC-0006 已打勾但当前门禁与 CI 均不可能全绿，`note.md` 的「contract 169」也不再成立。
- 建议：在 `test_cmd` 代码块保留模板契约要求的 `pytest .repo_template/tests -q -m contract`（同时保留 `scripts/run_gates.sh` 为唯一全量入口的说明），或按 `repo_sync.py` 流程生成 `.repo_template/sync_state.json` 走消费仓定制分支；两者择一，并同步修正 `testing.md:91-92` 对已不存在的命令位置的引用。不要通过弱化模板契约测试来过关。

#### t0018_code_f0023 - 新增 conftest 以空行结尾，仓库门禁命令报 whitespace 错误

- 严重度：minor
- 锚点：仓库卫生（`docs/blueprint/testing.md` 记录的 `git diff --check` 检查）
- 位置：`tests/e2e/conftest.py:139`
- 问题：`git diff --check 5a3da225fbccf59d410e708a3754e7ab2160e12b -- . ':(exclude)docs/archive/**'` 报 `tests/e2e/conftest.py:139: new blank line at EOF` 并以非零码退出；该命令是 testing.md 声明的活跃变更检查项。
- 建议：删除文件末尾多余空行。

### 结论

- 前轮 finding 复核：`f001/f003/f004/f006/f007/f008/f009/f010/f012/f013/f014/f020` 已消除；`f002/f005/f011/f015/f016/f017/f018/f019/f021` 仍存在（`f019` 部分收敛但门禁仍未单入口化）。
- 本轮新发现：2 条（1 important + 1 minor）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_stream_runtime_e2e.py` 1682 行（净增 59）、`tests/unit/test_baseline_fixture_regressions.py` 1270 行（净增 31）、`tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5），均超测试源码 1200 行阈值；`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行超 600 行提示线。按规则只提示。
    - 复杂度：本轮人工扫描未发现新增 ≥15 的函数；`tests/fixtures/wait.py`/`scripts/verify_frontend_dist.py` 新增函数分支简单，无工具可用的 CC 结论。
    - `tests/e2e/test_frontend_build_wiring.py::test_valid_dist_passes` 仍因 diff anchor 前就存在的合成 dist CSS 断言失败（实跑 1 failed, 7 passed），非本 task 引入，但即使修掉 f022，`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 仍无法全绿。
    - `tests/e2e/conftest.py:42-56` 的构建新鲜度检查仍只在 `CBROWSER_E2E_REQUIRED=1` 时执行；若 AC-0001 后半句不限定必需模式，普通本地 E2E 仍不拒绝陈旧 dist。
    - `tests/e2e/test_frontend_app_e2e.py:864-867` 冻结恢复后直接读一次 `wait_iframe_stats` 再断言增长，未像 session E2E 那样轮询，存在偶发假红。
    - `python3 .repo_template/scripts/md_format.py --check` 退出 1，命中历史 `docs/reviews/` 快照与两份 task review 报告；历史文件属既有状态，review 报告由 reviewer 写入，非本 task 实现可改。
    - `tests/e2e/test_runtime_coordinator_e2e.py:180` 的 API uvicorn 绑定 `0.0.0.0`（anchor 前已存在，容器需经 host 访问）；与 AC-0004「测试服务只绑定回环」字面有张力，未单列 finding。
    - 本地实跑：legacy 384 passed、unit 540 passed、integration 79 passed、前端 Vitest 95 passed、`verify_frontend_dist.py --check-freshness` 通过、`git ls-files --eol` 无 CRLF；仅 contract 1 failed 阻断 `run_gates.sh`。
- 总体判断：`f002`（AC-0002）、`f005`（AC-0003）、`f016`（AC-0002）、`f017`（AC-0004）、`f018`（AC-0005）、`f019` 与新增 `f022`（AC-0006）仍阻断；AC-0004/005/006 已打勾但实现未满足，当前树不能 PASS。
- 系统性 follow-up：`f022` 的 AC-0006 与模板契约冲突属 t018 收尾决策；若最终判定模板契约不适用于定制消费仓，应经 `repo-template-sync` 流程生成状态文件，而不是改模板测试。历史 review 快照归档仍沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。required 模式 collection exit 2 并列出 9 个缺项；`python3 scripts/verify_frontend_dist.py --check-freshness` exit 0；非 required 模式的新鲜度缺口见未进表提示。
- AC-0002：`re_verified`。grep/ruff 查证 `sys.path` 注入、跨模块 fixture 借用、生产 Gateway 替身删除（`gateway_fixture.py` 已删，`test_supervisor_gateway_control_auth.py` 使用 `ProductionGatewayService`）；f002/f016 仍开放。
- AC-0003：`re_verified`。核对首帧/输入延迟上限、冻结帧增长、关闭页面后容器 running 且实例不变；f005 的 finally 清理异常仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。并行两轮真实 Docker 门禁未执行；静态核对端口派生、秘密权限（0o600）、回环绑定与证据默认写系统临时目录，f017 的端口竞态仍在。
- AC-0005：`re_verified`。grep 确认单元测试仍断言私有状态并用固定 sleep 等待；f018 仍开放。
- AC-0006：`re_verified`（本地门禁实跑；CI 真实运行仍 `trust_prior`）。本地 `scripts/run_gates.sh` 在 contract 步骤 1 failed 后退出，f022 成立；legacy/unit/integration/frontend 分层单独实跑全绿。
- AC-0007：`re_verified`。`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 穿越拒绝与目录集合校验静态核对通过。

coverage = 6 / 7

verdict: FAIL

## Round 5 (2026-11-03T12:47:00+08:00)

- round：5
- reviewed_at：2026-11-03T12:47:00+08:00

reviewed_scope: 8a91451b6f27a76d

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/e2e/conftest.py:19-29` 含 9 个必需变量；实跑 `CBROWSER_E2E_REQUIRED=1 pytest tests/e2e --collect-only`（补 httpx 依赖）以 exit 2 列出 9 个缺项，含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`。
- `t0018_code_f0002`：仍存在。`tests/conftest.py:8-12` 仍执行 `sys.path.insert`；`tests/unit/test_runtime_event_policy.py:11-12`、`tests/integration/test_supervisor_manual_retry.py:10`、`tests/integration/test_supervisor_start_capacity.py:14` 仍从其他测试模块借用 fixture；`tests/unit/test_baseline_fixture_regressions.py:1123-1130` 仍用 `importlib.util.spec_from_file_location` 加载 `tests/e2e/test_supervisor_recovery_e2e.py`。AC-0002 的「不存在跨测试模块的 fixture 借用与 sys.path 注入」仍不成立。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` 断言 `first_frame_ms <= 8000`，`:687` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 断言恢复后 `framesDecoded` 大于冻结前值；`tests/e2e/test_frontend_session_e2e.py:425-452` 使用增长轮询。
- `t0018_code_f0005`：仍存在。`tests/e2e/test_runtime_coordinator_e2e.py:489-490`、`tests/e2e/test_supervisor_recovery_e2e.py:1067-1070`、`tests/e2e/test_supervisor_container_graph_e2e.py:675-681` 仍在测试主体的 `finally` 中抛清理异常（graph 还有 finally 内 assert）；主体先失败时清理异常会替换原始失败，违反 AC-0003「清理校验不掩盖原始失败」。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:39-43` 已含 E2E 依赖；本轮 `scripts/run_gates.sh` 非 E2E 全绿。
- `t0018_code_f0007`：已消除。`git check-ignore docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:83` 默认 `check_freshness=False`，`config/docker/Dockerfile` 未传 `--check-freshness`。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:26-34` 只跳过 `docs/archive/` 与逐文件 allowlist；`pytest tests/unit/test_repo_hygiene.py -q` 2 passed。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-172` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：仍存在（minor）。`ruff --select F401` 仍命中本 task 触及文件：`tests/e2e/test_frontend_session_vendor.py:5-6`、`tests/e2e/test_runtime_coordinator_e2e.py:14`、`tests/e2e/test_stream_runtime_e2e.py:22`、`tests/e2e/test_supervisor_container_graph_e2e.py:16,24`、`tests/e2e/test_supervisor_core_e2e.py:26,27,34`、`tests/fixtures/frontend_probe/harness.py:7`、`tests/integration/test_gateway_control.py:6`、`tests/integration/test_gateway_signaling.py:5`、`tests/integration/test_runtime_coordinator_integration.py:8,11`、`tests/integration/test_supervisor_rpc.py:3`、`tests/integration/test_v2_api_subprocess.py:6`、`tests/unit/test_baseline_fixture_regressions.py:14`；`tests/e2e/test_frontend_session_vendor.py:8` 的过期注释仍在。
- `t0018_code_f0012`：已消除。`tests/unit/review_privacy_allowlist.txt` 补齐历史文件与两份 review 报告；`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:20` 已定义 `REPO_ROOT`；ruff F821 清零。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`；ruff F821 清零。
- `t0018_code_f0015`：仍存在（minor）。`docs/blueprint/testing.md:63` 的 Stream Runtime 命令仍包含已删除的 `tests/e2e/test_stream_client_identity_e2e.py`；`docs/blueprint/stream_runtime.md:49` 仍把它列为身份/重连覆盖来源。
- `t0018_code_f0016`：仍存在。`REQUIRED_E2E_ENV` 只在 `tests/e2e/conftest.py:19-29` 定义，但 `tests/e2e/test_supervisor_core_e2e.py:57-70`、`tests/e2e/test_supervisor_recovery_e2e.py:53-70`、`tests/e2e/test_supervisor_startup_recovery_e2e.py:54-65`、`tests/e2e/test_supervisor_policy_failure_e2e.py:42-69`、`tests/e2e/test_supervisor_retry_e2e.py:73-86`、`tests/e2e/test_runtime_profile_defaults_e2e.py:439-442`、`tests/e2e/test_supervisor_resource_policy_e2e.py:18-22` 仍各自维护清单并在缺失时 skip；AC-0002「测试前置条件由单一模块定义且语义一致」仍不成立。
- `t0018_code_f0017`：仍存在。`tests/e2e/test_stream_runtime_e2e.py:45-58` 仍是探测即释放，`:569-577` 关闭 socket 后才由 aiohttp/Docker 绑定；同轮两次调用与并行两轮都可能撞端口。`note.md` 仍自述 AC-0004 并行双跑未执行，而 `task.md` 已勾选 AC-0004。
- `t0018_code_f0018`：仍存在。`tests/unit/test_stream_capture_policy.py:116,126,132`、`tests/unit/test_supervisor_normal_exit_observation.py:695-733`、`tests/unit/test_docker_offload.py:134` 仍直接断言 `agent._is_paused`、`core._sessions`、`core._terminal_observations` 等私有状态；AC-0005 已勾选但未满足。
- `t0018_code_f0019`：修不彻底。`test_cmd`/`blackbox_verify` 已只引用 `scripts/run_gates.sh`（`docs/blueprint/testing.md:40-55`），但 `:119-128` 的 Supervisor 章节仍复制 `pytest tests/unit tests/integration` 全量命令，且该命令只带 `--with docker --with aiohttp`，实跑 `uv run ... python -m pytest --version` 得到 `No module named pytest`；AC-0006「testing.md 只引用该脚本」仍不成立。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-15` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：仍存在（minor）。`docs/specs/runtime_persistence.md:90` 仍为「严禁泄漏注入的注入的密码……」。
- `t0018_code_f0022`：已消除。`docs/blueprint/testing.md:44` 恢复 `pytest .repo_template/tests -q -m contract`；实跑该模板契约测试 1 passed，完整 contract 169 passed，`scripts/run_gates.sh` 非 E2E 全绿。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da22... -- . ':(exclude)docs/archive/**'` exit 0。

### 本轮新发现

#### t0018_code_f0024 - 前端新鲜度哈希漏掉 postcss 构建输入

- 严重度：minor
- 锚点：AC-0001「构建产物与当前源码内容不一致时拒绝运行」
- 位置：`scripts/verify_frontend_dist.py:33-36`
- 问题：`frontend_source_hash()` 的候选列表包含 `index.html`、`package.json`、`vite.config.ts`、`vite.selkies.config.ts`、`tailwind.config.ts`、`tsconfig.json`、`package-lock.json` 与 `src`/`public`，但没有 `src/frontend/postcss.config.js`。该文件参与 Vite CSS 构建；修改 tailwind/autoprefixer 配置后 dist 已陈旧，但 stamp 不变，E2E 新鲜度门禁不会拒绝运行。
- 建议：把 `postcss.config.js`（以及其他参与生产构建的根配置）加入 `frontend_source_hash` 候选列表，并补一条修改该文件后 stamp 失效的测试。

#### t0018_code_f0025 - Supervisor/RuntimeCoordinator E2E 仍用固定宿主端口，并行两轮会冲突

- 严重度：important
- 锚点：AC-0004「端口……按运行派生或由系统分配……同一台机器上并行两次运行互不干扰」
- 位置：`tests/e2e/test_supervisor_core_e2e.py:141,191,221`、`tests/e2e/test_supervisor_recovery_e2e.py:572,586,621,623`、`tests/e2e/test_runtime_coordinator_e2e.py:34-37,98-99`、`src/backend/cbrowser/supervisor/container_spec.py:156-157`
- 问题：Supervisor E2E 用 `PortAllocator(min_port=30000, max_port=30010)` 分配 UDP mux 端口，并断言恰好为 30000/30001；`stream_ports()` 把该端口发布到宿主 `127.0.0.1:{port}/udp`。并行两轮时先启动的一轮占用宿主 30000，后一轮的 allocator 在自身容器网络命名空间内仍可能选中 30000（或选中 30001 后断言 30000 失败），导致 `port is already allocated` 或断言失败。`test_runtime_coordinator_e2e.py:34-37` 的 `find_free_port()` 同样是探测后释放的竞态。AC-0004 的并行互不干扰未实现。
- 建议：E2E 端口范围按运行派生（随机基址）或由 Docker 分配后读回实际端口；断言改为「在本次运行的派生范围内」而非固定 30000/30001；并用真实并行双跑验证。

#### t0018_code_f0026 - testing.md 仍引用已变更的 test_cmd 内容

- 严重度：minor
- 锚点：文档与实现不一致
- 位置：`docs/blueprint/testing.md:91-92`
- 问题：`test_cmd` 已收敛为 `scripts/run_gates.sh`，但 Schema/codegen 章节仍写「在上述 test_cmd 已设置的 TMPDIR / UV_CACHE_DIR 下」以及「test_cmd 中 `tests/unit`……blackbox_verify 中 `tests/integration`」；这些命令已不在对应章节，照文档查找会落空。
- 建议：改为引用 `scripts/run_gates.sh`（及脚本内部设置的 TMPDIR/UV_CACHE_DIR），或把分层命令明确标为脚本内部步骤。

### 结论

- 前轮 finding 复核汇总：`f001/f003/f004/f006/f007/f008/f009/f010/f012/f013/f014/f020/f022/f023` 已消除；`f002/f005/f016/f017/f018` 仍存在；`f019` 修不彻底；`f011/f015/f021` 仍为 minor。
- 本轮新发现：3 条（1 important + 2 minor）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_stream_runtime_e2e.py` 1682 行（净增 59）、`tests/unit/test_baseline_fixture_regressions.py` 1270 行（净增 31）、`tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5），均超测试源码 1200 行阈值；`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行超 600 行提示线。按规则只提示。
    - 复杂度：本轮新增/修改函数未发现 CC ≥ 15；`pytest_collection_modifyitems`、`frontend_source_hash` 分支简单，无工具级 CC 结论。
    - `tests/e2e/conftest.py:41-56` 的构建新鲜度检查仍只在 `CBROWSER_E2E_REQUIRED=1` 时执行；普通本地前端 E2E 不校验陈旧 dist。若 AC-0001 后半句不限定必需模式，这是残余缺口。
    - `tests/e2e/test_runtime_coordinator_e2e.py:180` 的 API uvicorn 仍绑定 `0.0.0.0`（anchor 前已存在，容器需经 host 访问）；与 AC-0004「测试服务只绑定回环」字面有张力。
    - `scripts/run_gates.sh:19` 的契约步骤使用裸 `pytest`，其余步骤用 `uv run`；无全局 pytest 的干净环境会在第一步失败。
    - `tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-172` 的 `stop()` 先 `api.close()` 再停 site/runner；若 close 抛错会跳过 site/runner 清理（低概率健壮性提示）。
    - `python3 .repo_template/scripts/md_format.py --check` 仍因历史 `docs/reviews/` 快照与两份 review 报告退出 1；历史文件属既有状态，review 报告由 reviewer 写入，非本 task 实现可改。
    - 本地实跑：`scripts/run_gates.sh` 非 E2E 全绿（contract 169 passed，legacy/unit/integration/frontend 全绿）；`python3 scripts/verify_frontend_dist.py --check-freshness` exit 0；`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed。
- 总体判断：AC-0002/003/004/005/006 均已打勾但仍有未解决 blocker（f002/f005/f016/f017/f018/f019/f025），当前树不能 PASS。
- 系统性 follow-up：`f025` 的并行端口派生属 t018 收尾范围；若决定把 Supervisor/RuntimeCoordinator E2E 的固定端口保留为单机串行假设，应改 AC-0004 措辞而非继续勾选。历史 review 快照归档仍沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。实跑 required 模式 collection，exit 2 列出 9 个缺项；`python3 scripts/verify_frontend_dist.py --check-freshness` exit 0；非 required 模式不校验新鲜度的残余见未进表提示。
- AC-0002：`re_verified`。grep/ruff 确认 `tests/conftest.py` 的 `sys.path.insert`、三处跨测试模块 fixture 导入与 `test_baseline_fixture_regressions.py` 的 importlib 加载仍在；生产 Gateway 替身已删除并使用 `ProductionGatewayService`。
- AC-0003：`re_verified`。核对首帧/输入延迟上限、冻结帧增长、关闭页面后容器 running 且实例不变；f005 的 finally 清理异常仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。并行两轮真实 Docker 门禁未执行，依赖 note 声明；静态核对端口派生、秘密权限、回环绑定与证据脱敏，发现 f017/f025。
- AC-0005：`re_verified`。grep 确认单元测试仍断言私有状态；f018 仍开放。
- AC-0006：`re_verified`（本地门禁实跑；CI 真实运行仍 `trust_prior`）。`scripts/run_gates.sh` 非 E2E 全绿、contract 169 passed；f019 的 testing.md 残余仍在。
- AC-0007：`re_verified`。`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 穿越拒绝与目录集合校验静态核对通过。

coverage = 6 / 7

verdict: FAIL

## Round 6 (2026-11-03T13:12:00+08:00)

- round：6
- reviewed_at：2026-11-03T13:12:00+08:00

reviewed_scope: 0bb96e6d2f5a5fcd

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/e2e/conftest.py:19-29` 的 `REQUIRED_E2E_ENV` 含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`；实跑 `CBROWSER_E2E_REQUIRED=1 ... pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项。
- `t0018_code_f0002`：仍存在。`tests/conftest.py:8-12` 仍执行 3 条 `sys.path.insert`；`tests/unit/test_runtime_event_policy.py:11-12`、`tests/integration/test_supervisor_manual_retry.py:10`、`tests/integration/test_supervisor_start_capacity.py:14` 仍从其他测试模块借用 fixture；`tests/unit/test_baseline_fixture_regressions.py:1126` 仍用 `importlib.util.spec_from_file_location` 加载 `tests/e2e/test_supervisor_recovery_e2e.py`。AC-0002「共享 fixture 由 conftest 提供，不存在跨测试模块的 fixture 借用与 sys.path 注入」不成立。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` 断言 `first_frame_ms <= 8000`，`:687` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 断言恢复后 `framesDecoded` 大于冻结前值；`tests/e2e/test_frontend_session_e2e.py:432-450` 使用增长轮询。app E2E 仍非轮询，见未进表提示。
- `t0018_code_f0005`：修不彻底。`tests/e2e/test_supervisor_container_graph_e2e.py:675-681` 已把所有权断言与清理异常移出 `finally`；但 `tests/e2e/test_runtime_coordinator_e2e.py:488-490` 与 `tests/e2e/test_supervisor_recovery_e2e.py:1067-1070` 仍在测试主体的 `finally` 内直接 `raise`。主体先失败时清理异常会替换原始失败，违反 AC-0003「清理校验不掩盖原始失败」。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:38-43` 含 E2E 依赖；本轮实跑 `scripts/run_gates.sh` 非 E2E 全绿（EXIT=0）。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:83` 默认 `check_freshness=False`，`config/docker/Dockerfile:18` 未传该开关。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:26-34` 只跳过 `docs/archive/` 与逐文件 allowlist，`docs/reviews` 其余文件受扫描。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-168` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：仍存在。`uv run --with ruff ruff check --select F401,F811,F821,F841 tests scripts` 命中本 task 触及文件 18 处未使用导入（`tests/e2e/test_frontend_session_vendor.py:5-6`、`test_runtime_coordinator_e2e.py:14`、`test_stream_runtime_e2e.py:22`、`test_supervisor_container_graph_e2e.py:16,24`、`test_supervisor_core_e2e.py:26,27,34`、`tests/fixtures/frontend_probe/harness.py:7`、`tests/integration/test_gateway_control.py:6`、`test_gateway_signaling.py:5`、`test_runtime_coordinator_integration.py:8,11`、`test_supervisor_rpc.py:3`、`test_v2_api_subprocess.py:6`、`tests/unit/test_baseline_fixture_regressions.py:14`、`test_stream_capture_policy.py:7`）与 1 处未使用变量（`tests/unit/test_supervisor_normal_exit_observation.py:718`）；`test_frontend_session_vendor.py:8` 的过期注释仍在。修复过程新增 `test_stream_capture_policy.py:7` 的 `asyncio` 与 `test_supervisor_normal_exit_observation.py:718` 的 `key` 两处死代码。
- `t0018_code_f0012`：已消除。`tests/unit/review_privacy_allowlist.txt` 覆盖历史文件与两份 task review 报告；实跑 `pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:20` 定义 `REPO_ROOT`；ruff F821 清零。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`；ruff F821 清零。
- `t0018_code_f0015`：仍存在。`docs/blueprint/testing.md:63` 的 Stream Runtime 命令仍包含已删除的 `tests/e2e/test_stream_client_identity_e2e.py`；`docs/blueprint/stream_runtime.md:49` 仍把它列为身份/重连覆盖来源。
- `t0018_code_f0016`：仍存在。`REQUIRED_E2E_ENV` 只在 `tests/e2e/conftest.py:19-29` 定义并在必需模式 `pytest.exit`，但 12 个 E2E 模块仍各自维护清单并在缺失时 `pytest.skip`：`test_supervisor_core_e2e.py:54-70`、`test_supervisor_recovery_e2e.py:53-70`、`test_supervisor_startup_recovery_e2e.py:51-65`、`test_supervisor_policy_failure_e2e.py:42-69`、`test_supervisor_retry_e2e.py:70-86`、`test_runtime_profile_defaults_e2e.py:439-442`、`test_supervisor_resource_policy_e2e.py:18-22`、`test_supervisor_ipv6_policy_e2e.py:14-17` 等。AC-0002「测试前置条件由单一模块定义且语义一致」不成立。
- `t0018_code_f0017`：同意撤回。AC-0004 已由用户删除「同一台机器上并行两次运行互不干扰」，改为「单次门禁运行不与宿主已有资源冲突」；`tests/e2e/test_stream_runtime_e2e.py:45-58` 的 `_free_tcp_port`/`_free_udp_port` 在单次运行前探测宿主可用性，原并行前提消失。残余「探测后释放」竞态窗口极小，本轮只作提示，不再作为 blocking。
- `t0018_code_f0018`：仍存在。AC-0005 已勾选，但 `tests/unit` 仍有 116 行私有属性访问/断言（如 `tests/unit/test_supervisor_recovery.py:394-395`、`test_supervisor_normal_exit_observation.py:351,439,695`、`test_resource_fault_isolation.py:32`、`test_supervisor_reconcile_fences.py:65,150-151`），`test_supervisor_normal_exit_observation.py:647,665` 仍用固定 `asyncio.sleep` 等待。`tests/unit/test_stream_capture_policy.py` 已改为公开 pipeline 状态并注入时钟，属部分修复；note 的「剩余存量不在本 task 触碰范围」不构成 AC 豁免。
- `t0018_code_f0019`：修不彻底。`test_cmd`/`blackbox_verify`（`docs/blueprint/testing.md:40-55`）已只引用脚本，但 `:63`（Stream Runtime）、`:114`（Gateway）、`:126-128`（Supervisor）、`:149-155`（前端）仍复制直接命令；其中 `:126` 的 `pytest tests/unit tests/integration` 只带 `--with docker --with aiohttp`，无 `pytest`/`httpx`，按文档执行会在 `tests/e2e/conftest.py:13` 导入 `httpx` 或启动 `python -m pytest` 时失败。AC-0006「testing.md 只引用该脚本」不成立。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-15` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：仍存在。`docs/specs/runtime_persistence.md:90` 仍为「严禁泄漏注入的注入的密码……」。
- `t0018_code_f0022`：已消除。`docs/blueprint/testing.md:45` 恢复模板契约命令；实跑 `pytest .repo_template/tests -q -m contract` 169 passed，`scripts/run_gates.sh` 全绿。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da225... -- . ':(exclude)docs/archive/**'` exit 0。
- `t0018_code_f0024`：仍存在。`scripts/verify_frontend_dist.py:30-36` 的 `frontend_source_hash` 候选仍缺 `src/frontend/postcss.config.js`。
- `t0018_code_f0025`：仍存在（按新 AC-0004 重述）。`tests/e2e/test_supervisor_core_e2e.py:141,191,221`、`test_supervisor_recovery_e2e.py:563-586`、`test_supervisor_startup_recovery_e2e.py:187,361`、`test_supervisor_policy_failure_e2e.py:115` 仍固定使用 `PortAllocator(min_port=30000, ...)` 并断言 30000/30001；`src/backend/cbrowser/supervisor/container_spec.py:156-157` 的 `stream_ports()` 把该 UDP 端口发布到宿主 `127.0.0.1:{port}`。若 Docker 宿主已有服务占用 30000/30001（例如本机正在运行 cbrowser），单次门禁会因端口已占用失败；端口也未按运行派生或由系统分配。AC-0004 两个分句均不满足。
- `t0018_code_f0026`：仍存在。`docs/blueprint/testing.md:91-92` 仍写「在上述 test_cmd 已设置的 TMPDIR / UV_CACHE_DIR 下」「test_cmd 中 `tests/unit`……blackbox_verify 中 `tests/integration`」，对应章节已无这些命令。

### 本轮新发现：0 条

修复过程引入的两处死代码并入 `t0018_code_f0011`，其余残余只在结论段提示。

### 结论

- 前轮 finding 复核汇总：`f001/f003/f004/f006/f007/f008/f009/f010/f012/f013/f014/f020/f022/f023` 已消除；`f002/f005/f011/f015/f016/f018/f019/f021/f024/f025/f026` 仍存在（`f005`/`f019` 修不彻底）；`f017` 同意撤回（AC-0004 并行条款已由用户删除）。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_stream_runtime_e2e.py` 1682 行（净增 59）、`tests/unit/test_baseline_fixture_regressions.py` 1270 行（净增 31）、`tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5），均超测试源码 1200 行阈值；`tests/e2e/test_supervisor_recovery_e2e.py` 1070 行、`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_supervisor_container_graph_e2e.py` 681 行超 600 行提示线。按规则只提示。
    - 复杂度：本轮人工扫描新增/修改函数未发现 CC ≥ 15；`pytest_collection_modifyitems`、`real_api_server`、`frontend_source_hash`、`_redact` 分支均低于 minor 阈值。
    - AC-0001 的构建新鲜度检查仍只在 `CBROWSER_E2E_REQUIRED=1` 时执行（`tests/e2e/conftest.py:42-50`）；若「前端 E2E 在构建产物不一致时拒绝运行」不限定必需模式，普通本地前端 E2E 仍不校验陈旧 dist。
    - `tests/e2e/test_runtime_coordinator_e2e.py:180` 的 uvicorn 仍绑定 `0.0.0.0`（anchor 前已存在，容器需经 `host.docker.internal` 访问），与 AC-0004「测试服务只绑定回环」字面有张力，本轮不单列 finding。
    - `tests/e2e/test_supervisor_ipv6_policy_e2e.py:151-156` 在 `client.close()` 之后用同一 Docker client 做零泄漏查询，属健壮性风险（requests session close 后通常可重建连接），本轮不单列 finding。
    - `scripts/run_gates.sh:19` 的契约步骤使用裸 `pytest`，其余步骤用 `uv run`；无全局 pytest 的干净环境会在第一步失败。
    - `python3 .repo_template/scripts/md_format.py --check` 仍 exit 1，命中历史 `docs/reviews/` 快照与两份 task review 报告（历史状态 + reviewer 产物，非本 task 实现可改）。
    - `tests/e2e/test_frontend_app_e2e.py:864-867` 冻结恢复后只读一次统计再断言增长，未像 session E2E 那样轮询，存在偶发假红风险。
    - `docs/blueprint/testing.md:147,153` 仍称 `src/frontend/tsconfig.tsbuildinfo` 已入库，但该文件当前未跟踪且被 `.gitignore:57` 忽略；属 anchor 前既有文档状态，非本 task diff 引入。
    - 本地实跑：`scripts/run_gates.sh` 非 E2E 全绿（contract 169、legacy/unit/integration/frontend 全绿）；`pytest tests/e2e/test_frontend_build_wiring.py -q` 8 passed；`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed；`python3 scripts/verify_frontend_dist.py --check-freshness` exit 0；`git diff --check` exit 0；ruff F821 清零。完整 Docker E2E 未执行（缺镜像/Chrome 前置）。
- 总体判断：AC-0002/003/004/005/006 已打勾但仍有未解决 blocker（f002/f005/f016/f018/f019/f025），当前树不能 PASS。
- 系统性 follow-up：无新增跨 task 缺口；阻断项均属 t018 收尾范围。历史 review 快照归档仍沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。实跑 required 模式 collection（exit 2 列出 9 个缺项，含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`）；实跑 `python3 scripts/verify_frontend_dist.py --check-freshness` exit 0；`tests/e2e/test_frontend_build_wiring.py` 8 passed。非 required 模式不校验新鲜度的残余见未进表提示。
- AC-0002：`re_verified`。核对 `tests/conftest.py` 的 `sys.path.insert`、3 处跨测试模块 fixture 导入与 `test_baseline_fixture_regressions.py` 的 importlib 加载仍在；生产 Gateway 替身文件（`gateway_fixture.py`、`gateway_container.py`、`gateway_runtime.Dockerfile`）已删除，Supervisor 集成/恢复 E2E 驱动 `ProductionGatewayService`。
- AC-0003：`re_verified`。核对首帧/输入延迟上限、冻结帧增长、IPv6 无条件下阻断、退避上下限、关闭页面后容器 running 且实例不变；f005 的两处 `finally` 清理异常仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。本轮未跑真实 Docker 门禁（缺镜像/Chrome 前置），依赖实施侧环境与静态检查；静态核对端口派生、秘密权限（0600）、证据脱敏与回环绑定，发现 f025 的固定端口。建议合并前人工抽查该项。
- AC-0005：`re_verified`。grep 确认 `tests/unit` 仍有 116 行私有属性访问与固定 sleep；`test_stream_capture_policy.py` 已部分改为公开接口与注入时钟，f018 仍开放。
- AC-0006：`re_verified`。实跑 `scripts/run_gates.sh` 非 E2E 全绿；`.github/workflows/`（含 `ci.yml`、`release.yml`）已删除；required 模式 collection 证明 E2E 必需模式生效；f019 的 testing.md 多入口残余仍在。真实 E2E 全量未执行。
- AC-0007：`re_verified`。`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 解包穿越拒绝/清单集合校验静态核对；spec 凭据字面量已抽象化。

coverage = 6 / 7

verdict: FAIL

## Round 7 (2026-11-03T13:47:27+08:00)

reviewed_scope: 67b51ace6478e8ad

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/e2e/conftest.py:19-29` 的 `REQUIRED_E2E_ENV` 含 9 个变量；实跑 `CBROWSER_E2E_REQUIRED=1 ... pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项，含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`。
- `t0018_code_f0002`：仍存在。`tests/unit/test_baseline_fixture_regressions.py:1126-1140` 仍用 `importlib.util.spec_from_file_location` 加载 `tests/e2e/test_supervisor_recovery_e2e.py` 并直接驱动其 `real_api_and_sup` fixture；`tests/e2e/test_supervisor_recovery_e2e.py:92` 的 fixture 未移入 conftest。AC-0002「不存在跨测试模块的 fixture 借用」不成立。`tests/conftest.py` 的 `sys.path.insert` 已删除，`pyproject.toml` 的 `pythonpath` 替代了该注入。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` 断言 `first_frame_ms <= 8000`，`:687` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 断言恢复后 `framesDecoded` 大于冻结前值；`test_frontend_session_e2e.py:432-450` 使用增长轮询。app E2E 仍为单次读取，见未进表提示。
- `t0018_code_f0005`：已消除。`tests/e2e/test_runtime_coordinator_e2e.py:488-490`、`tests/e2e/test_supervisor_recovery_e2e.py:1067-1070`、`tests/e2e/test_supervisor_container_graph_e2e.py:675-681` 的清理异常与所有权断言已移出 `finally`，主体先失败时原始异常不再被替换。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:38-43` 含 E2E 依赖；本轮实跑 `scripts/run_gates.sh` 非 E2E 全绿（EXIT=0）。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:83` 默认 `check_freshness=False`，`config/docker/Dockerfile:18` 未传该开关。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:26-34` 只跳过 `docs/archive/` 与逐文件 allowlist，`docs/reviews` 其余文件受扫描。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-168` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：仍存在（minor）。`uv run --with ruff ruff check --select F401,F811,F821,F841 tests scripts` 仍命中本 task 触及文件：`tests/e2e/test_stream_x11_keymap_e2e.py:4,9`、`tests/e2e/test_supervisor_resource_capacity_e2e.py:3,8`、`tests/e2e/test_supervisor_resource_monitor_e2e.py:5`、`tests/integration/test_gateway_control.py:6`、`tests/integration/test_gateway_signaling.py:5`、`tests/integration/test_runtime_coordinator_integration.py:8,11`、`tests/integration/test_supervisor_rpc.py:3,5,7,8`、`tests/integration/test_v2_api_subprocess.py:6`。`tests/e2e/test_frontend_session_vendor.py:8` 的「Ensure repo root is on sys.path」过期注释仍在；`tests/fixtures/frontend_probe/harness.py:12` 的 `FIXTURES_DIR` 已无消费者。
- `t0018_code_f0012`：已消除。`tests/unit/review_privacy_allowlist.txt` 覆盖历史文件与两份 task review 报告；实跑 `pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:20` 定义 `REPO_ROOT`；ruff F821 清零。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`；ruff F821 清零。
- `t0018_code_f0015`：仍存在（minor）。`docs/blueprint/stream_runtime.md:49` 仍把已删除的 `tests/e2e/test_stream_client_identity_e2e.py` 列为身份/重连覆盖来源；`docs/blueprint/testing.md` 的对应命令已收敛。
- `t0018_code_f0016`：仍存在。`tests/e2e/conftest.py:19-29` 的 `REQUIRED_E2E_ENV` 与 `tests/fixtures/e2e_env.py:11-26` 的 `require_e2e_env` 是两套定义；`tests/e2e/test_supervisor_event_shutdown_e2e.py:49-59`、`tests/e2e/test_frontend_display_apply_e2e.py:281`、`tests/e2e/test_stream_runtime_e2e.py:37-39` 仍各自读取/断言镜像变量，`tests/e2e/test_runtime_profile_defaults_e2e.py:442` 仍在必需模式下 `pytest.skip`。AC-0002「测试前置条件由单一模块定义且语义一致」不成立。
- `t0018_code_f0017`：同意撤回。AC-0004 的「同一台机器上并行两次运行互不干扰」已由用户删除；本报告不再按并行前提判定 `_free_tcp_port`/`_free_udp_port` 的探测即释放竞态。
- `t0018_code_f0018`：已消除（断言层）。`tests/unit/test_stream_capture_policy.py`、`test_supervisor_recovery_coordinator.py`、`test_stream_agent_lifecycle.py`、`test_runtime_agent_faults.py` 已改用公开访问器/注入时钟；`core.get_session`、`terminal_observation_acknowledged` 等公开接口已落地。残余私有读取只在轮询条件或测试 setup 中（`test_stream_resume.py:150,209`、`test_runtime_coordinator_background_tasks.py:49`、`test_runtime_coordinator_stop_paths.py:221`、`test_supervisor_startup_recovery.py:49-54`），见未进表提示。
- `t0018_code_f0019`：已消除。`docs/blueprint/testing.md:40-55` 的 `test_cmd`/`blackbox_verify` 只引用 `scripts/run_gates.sh` 与模板契约标记行，各阶段章节也只保留统一入口。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-15` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：仍存在（minor）。`docs/specs/runtime_persistence.md:90` 仍为「严禁泄漏注入的注入的密码……」。
- `t0018_code_f0022`：已消除。`docs/blueprint/testing.md:45` 恢复模板契约命令；实跑 contract 169 passed，`scripts/run_gates.sh` 全绿。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da225... -- . ':(exclude)docs/archive/**'` exit 0。
- `t0018_code_f0024`：仍存在（minor）。`scripts/verify_frontend_dist.py:30-36` 的 `frontend_source_hash` 候选仍缺 `src/frontend/postcss.config.js`。
- `t0018_code_f0025`：仍存在。`tests/e2e/test_supervisor_offline_recovery_e2e.py:145` 与 `tests/e2e/test_supervisor_retry_e2e.py:167` 的 `RealSupervisorContainer` 仍未传 `udp_mux_min_port/max_port`，沿用 `tests/fixtures/supervisor_recovery_probe/offline_fixture.py:342-343` 的默认 30000-30991；宿主已有服务占用 30000 时单次门禁仍会冲突。其余 Supervisor E2E 已改为运行内空闲范围，但该范围本身越界，见 `t0018_code_f0027`。
- `t0018_code_f0026`：仍存在（minor）。`docs/blueprint/testing.md:90-91` 仍写「在上述 test_cmd 已设置的 TMPDIR / UV_CACHE_DIR 下」「test_cmd 中 `tests/unit`……blackbox_verify 中 `tests/integration`」，对应章节已无这些命令。

### 本轮新发现

#### t0018_code_f0027 - free_udp_port_span 返回超出协议允许范围的端口，四个 Supervisor E2E 在创建 Stream 容器时必失败

- 严重度：important
- 锚点：AC-0004「端口……按运行派生或由系统分配」+ AC-0006「本地全量门禁可执行」；行为缺陷：`NetworkPolicySpec` 校验拒绝
- 位置：`tests/fixtures/e2e_env.py:29-42`、`tests/e2e/test_supervisor_core_e2e.py:133`、`tests/e2e/test_supervisor_recovery_e2e.py:291,522,763`、`tests/e2e/test_supervisor_startup_recovery_e2e.py:182,357`、`tests/e2e/test_supervisor_policy_failure_e2e.py:113`、`src/backend/cbrowser/supervisor/network_policy.py:88`、`src/backend/cbrowser/supervisor/protocol.py:26`、`src/backend/cbrowser/stream_agent/config.py:107-108`
- 问题：`free_udp_port_span()` 默认从 `start=32000` 扫描，但所有下游校验都把 UDP mux 端口限制在 `[30000, 30991]`。实跑 `PYTHONPATH=tests/fixtures:src/backend ... free_udp_port_span(2)` 返回 `32000`；`NetworkPolicySpec(role="stream", udp_mux_port=32000)` 抛 `ValidationError: Input should be less than or equal to 30991`。`SupervisorCore.start_profile` → `DockerAdapter.start_stream_container` → `_install_network_policy` 会对该 policy 做同样的 `model_validate`，因此上述四个 E2E 文件在创建 Stream 容器时直接失败；`StartProfileResponse` 与 `StreamAgentConfig` 也会拒绝同一端口。最新提交新增的 `CBROWSER_UDP_MUX_MIN/MAX_PORT` 只放宽了 `PortAllocator` 的范围，没有同步协议/网络策略/Agent 校验，属于用测试辅助函数引入的确定性红灯。
- 建议：把 `free_udp_port_span()` 的默认扫描范围改为 `[30000, 30991]`（例如 `start=30000, end=30991`），并补一条单元测试断言返回的 `base` 与 `base+count-1` 都在协议允许范围内；若确实要扩大生产端口范围，则必须同时修改 `protocol.py`、`network_policy.py`、`stream_agent/config.py` 与文档，不能只改测试 helper。

#### t0018_code_f0028 - namespace policy E2E 仍有固定 sleep 后断言进程状态的模式

- 严重度：minor
- 锚点：AC-0003「测试中不存在固定 sleep 后断言状态的模式」
- 位置：`tests/e2e/test_supervisor_namespace_policy_e2e.py:173-176,192-196,209-213,226-230,245-249`
- 问题：`time.sleep(0.3); assert proc.poll() is None`、`time.sleep(0.1)` 后写 marker 再断言 gate 行为，仍是固定等待后读取状态；同 task 其他文件已用 `wait_until`/`poll_until` 或显式注释说明负断言采样窗口，本文件既无有界轮询也无注释。该模式在慢机器上可能把“gate 尚未退出”误判为“gate 接受了非法 marker”。
- 建议：对负断言保留固定采样窗口时补注释说明其必要性，或改为在可控事件（子进程输出/文件出现）上做有界等待；至少不要无说明地 `sleep` 后直接断言。

#### t0018_code_f0029 - 连续两次探测空闲 TCP 端口可能返回同一端口

- 严重度：minor
- 锚点：AC-0004「单次门禁运行不与宿主已有资源冲突」
- 位置：`tests/e2e/test_stream_runtime_e2e.py:44-48,568-569`、`tests/e2e/test_runtime_coordinator_e2e.py:33-37,97-98`
- 问题：`_free_tcp_port()`/`find_free_port()` 绑定 `0` 后立即关闭 socket；同一轮紧接着再调用一次时，操作系统可能复用同一端口，导致 Gateway 与 Stream HTTP 服务、Supervisor 与 API 宿主端口相同并在绑定阶段冲突。单次运行不涉及并行双跑，但同轮内两次调用仍是竞态。
- 建议：一次调用分配多个端口并保持监听 socket 到服务启动，或对重复端口做重试；至少在返回前确认两个端口不同。

#### t0018_code_f0030 - run_gates.sh 第一步依赖未声明的全局 pytest

- 严重度：minor
- 锚点：AC-0006「本地全量门禁由单一入口脚本执行」
- 位置：`scripts/run_gates.sh:19`
- 问题：契约步骤使用裸 `pytest`，其余步骤用 `uv run --no-project`；`pyproject.toml` 没有把 pytest 声明为运行依赖。干净环境/仅安装项目依赖的机器会在第一步 `pytest: command not found` 失败，无法作为可复现的单一入口。
- 建议：第一步同样使用 `uv run --no-project --with pytest python -m pytest .repo_template/tests -q -m contract`，保留模板契约命令语义即可。

### 结论

- 前轮 finding 复核汇总：`f001/f003/f004/f005/f006/f007/f008/f009/f010/f012/f013/f014/f019/f020/f022/f023` 已消除；`f002/f016/f025` 仍为 important；`f011/f015/f021/f024/f026` 仍为 minor；`f017` 同意撤回；`f018` 断言层已消除，残余私有读取仅作提示。
- 本轮新发现：4 条（1 important + 3 minor）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_stream_runtime_e2e.py` 1681 行、`tests/unit/test_baseline_fixture_regressions.py` 1270 行、`tests/e2e/test_frontend_app_e2e.py` 1216 行，均超测试源码 1200 行阈值；`tests/e2e/test_supervisor_recovery_e2e.py` 1075 行、`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_supervisor_container_graph_e2e.py` 679 行超 600 行提示线。按规则只提示。
    - 复杂度：本轮人工扫描新增/修改函数未发现 CC ≥ 15；`free_udp_port_span`、`_redact`、`pytest_collection_modifyitems` 分支均低于 minor 阈值。
    - AC-0001 的前端新鲜度检查仍只在 `CBROWSER_E2E_REQUIRED=1` 时执行（`tests/e2e/conftest.py:41-50`）；普通本地前端 E2E 不校验陈旧 dist。
    - `tests/e2e/test_frontend_app_e2e.py:864-867` 冻结恢复后只读一次统计再断言增长，未像 session E2E 那样轮询，存在偶发假红风险。
    - `tests/e2e/test_supervisor_core_e2e.py:289-295` 在 `d_client.close()` 之后用同一 Docker client 做零泄漏查询；docker-py 7.2 可继续发请求，但属脆弱写法。
    - `src/backend/cbrowser/supervisor/runner.py:108-111` 新增 `CBROWSER_UDP_MUX_MIN/MAX_PORT` 生产行为开关；note 有记录，但非范围只允许“为可观测性新增公开接口”，该开关不是可观测性接口，建议后续在 blueprint/decisions 或 spec 中明确其测试专用语义。
    - `tests/e2e/test_runtime_profile_defaults_e2e.py:439-442` 仍在必需模式下 `pytest.skip`，且默认镜像/缓存路径指向 `.scratch`；该文件不在本 task diff，属既有测试前置条件缺口。
    - `python3 .repo_template/scripts/md_format.py --check` 仍 exit 1，命中历史 `docs/reviews/` 快照；历史文件属既有状态，非本 task 实现可改。
    - 本地实跑：`scripts/run_gates.sh` 非 E2E 全绿（contract 169、legacy 384、unit 540、integration 79、frontend Vitest 95 + build）；required 模式 collection exit 2 列出 9 个缺项；`python3 scripts/verify_frontend_dist.py --check-freshness` exit 0；`git diff --check` exit 0；ruff F821 清零。完整 Docker E2E 未执行（缺镜像/Chrome 前置），`t0018_code_f0027` 为静态+最小复现证据。
- 总体判断：AC-0004 的新端口隔离实现把四个 E2E 直接推入确定性失败（f027），且 AC-0002 的 fixture 借用/前置条件单一来源（f002/f016）与离线/重试 E2E 固定端口（f025）仍未解决；当前树不能 PASS。
- 系统性 follow-up：无新增跨 task 缺口；`f027` 的端口范围修复属 t018 收尾范围。历史 review 快照归档仍沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。实跑 required 模式 collection（exit 2 列出 9 个缺项，含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`）；`python3 scripts/verify_frontend_dist.py --check-freshness` exit 0；`scripts/run_gates.sh` 中前端 build/verify 通过。非 required 模式不校验新鲜度的残余见未进表提示。
- AC-0002：`re_verified`。grep/ruff 确认 `tests/conftest.py` 的 `sys.path.insert` 已删除，但 `test_baseline_fixture_regressions.py` 仍 importlib 借用 E2E fixture，且前置条件仍有两套定义；f002/f016 开放。
- AC-0003：`re_verified`（代码层）。核对首帧/输入延迟上限、冻结帧增长、IPv6 无条件下阻断、退避上下限、关闭页面后容器 running 且实例不变；f005 已消除；f028 的固定 sleep 负断言仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。本轮未跑真实 Docker 门禁（缺镜像/Chrome 前置），依赖实施侧环境与静态检查；静态核对秘密权限、证据脱敏与回环绑定，复现 f027 的端口越界与 f025 的固定端口。建议合并前人工抽查该项。
- AC-0005：`re_verified`。实跑 `scripts/run_gates.sh` 的 unit 层 540 passed；grep 确认断言已改用公开访问器/注入时钟，残余私有读取仅在轮询与 setup；f018 按断言层视为已消除。
- AC-0006：`re_verified`（本地非 E2E）。`scripts/run_gates.sh` EXIT=0，`.github/workflows/` 已删除，required 模式生效；完整 E2E 未执行，f030 的裸 pytest 与 f027 的端口越界仍影响入口可复现性。
- AC-0007：`re_verified`。`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 解包穿越拒绝/清单集合校验静态核对；spec 凭据字面量已抽象化。

coverage = 6 / 7

verdict: FAIL

## Round 8 (2026-11-03T14:07:04+08:00)

- round：8
- reviewed_at：2026-11-03T14:07:04+08:00

reviewed_scope: 59c4147af0c39ad0

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`REQUIRED_E2E_ENV` 已移入 `tests/fixtures/e2e_env.py:10-20`，conftest 复用；实跑 `CBROWSER_E2E_REQUIRED=1 pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项（含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`），`78 tests collected` 无 collection error。
- `t0018_code_f0002`：仍存在。`tests/unit/test_baseline_fixture_regressions.py:1127-1134` 仍用 `importlib.util.spec_from_file_location` 加载 `tests/e2e/test_supervisor_recovery_e2e.py`，取 `real_api_and_sup.__wrapped__` 直接驱动其 fixture；AC-0002「不存在跨测试模块的 fixture 借用」仍不成立。本轮 `tests/conftest.py` 已不存在，`sys.path` 注入已由 pyproject `pythonpath` 替代。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` `first_frame_ms <= 8000`、`:687` `input_latency_ms <= 3000` 仍在。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 比较冻结前帧数；session E2E 仍为增长轮询。
- `t0018_code_f0005`：已消除。`tests/e2e/test_runtime_coordinator_e2e.py:488-490`、`tests/e2e/test_supervisor_recovery_e2e.py:1069-1070`、`tests/e2e/test_supervisor_container_graph_e2e.py:675-681` 的清理异常与所有权断言均在 `finally` 之后。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:39-43` 的 E2E 依赖完整；本轮实跑 unit 540 passed。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:122` 仅在 `check_freshness=True` 时校验，`config/docker/Dockerfile` 未传该开关。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:26-34` 只跳过 `docs/archive/` 与逐文件 allowlist；本轮 `pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:166` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：仍存在（minor）。`uvx ruff check --select F401,F811,F821,F841 tests scripts` 命中 14 处未使用导入与 1 处未使用变量：`tests/e2e/test_stream_x11_keymap_e2e.py:4,9`、`test_supervisor_resource_capacity_e2e.py:3,8`、`test_supervisor_resource_monitor_e2e.py:5`、`tests/integration/test_gateway_control.py:6`、`test_gateway_signaling.py:5`、`test_runtime_coordinator_integration.py:8,11`、`test_supervisor_rpc.py:3,5,7,8`、`test_v2_api_subprocess.py:6`（`test_auth_service.py:262` 不在本 task diff，未计入）；`test_frontend_session_vendor.py:6` 的「Ensure repo root is on sys.path」过期注释仍在；F821 已清零。
- `t0018_code_f0012`：已消除。allowlist 覆盖历史文件与两份 task review 报告；repo hygiene 测试本轮 3 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:20` 定义 `REPO_ROOT`；ruff F821 清零。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`；ruff F821 清零。
- `t0018_code_f0015`：仍存在（minor）。`docs/blueprint/stream_runtime.md:49` 仍把已删除的 `tests/e2e/test_stream_client_identity_e2e.py` 列为身份/重连覆盖来源；`testing.md` 的对应命令已收敛。
- `t0018_code_f0016`：仍存在。`REQUIRED_E2E_ENV` 与 `require_e2e_env` 现已集中到 `tests/fixtures/e2e_env.py`，但各文件仍维护第二套检查且语义不一：`tests/e2e/test_runtime_profile_defaults_e2e.py:28-58,437-442` 用硬编码默认镜像并在不可用时整类 `pytest.skip`（required 模式也会零覆盖绿）；`tests/e2e/test_stream_runtime_e2e.py:37-39,473-475` 与 `tests/e2e/test_supervisor_event_shutdown_e2e.py:48-63` 在测试内自行读取并 `assert`/`pytest.fail`；`tests/e2e/test_frontend_display_apply_e2e.py:280-282` 直接 `assert` 镜像变量；`tests/fixtures/supervisor_recovery_probe/offline_fixture.py:43-70` 另行维护 skip 语义。AC-0002「测试前置条件由单一模块定义且语义一致」仍不成立。
- `t0018_code_f0017`：同意撤回。AC-0004 的「同一台机器上并行两次运行互不干扰」已由用户删除；本报告不再按并行前提判定探测即释放的竞态。
- `t0018_code_f0018`：已消除（断言层）。`test_stream_capture_policy.py`、`test_supervisor_recovery_coordinator.py`、`test_stream_agent_lifecycle.py`、`test_runtime_agent_faults.py` 已改用公开访问器/注入时钟；本轮 `runtime_coordinator`、`artifact_service`、`profile_service`、`stream_agent`、`policy`、`recovery_coordinator` 也新增只读观测接口并被单测使用。残余私有读取只在轮询/setup（`tests/unit/test_stream_resume.py:150,209`、`test_runtime_coordinator_background_tasks.py:49`、`test_runtime_coordinator_stop_paths.py:221`），未作为最终断言。
- `t0018_code_f0019`：已消除。`docs/blueprint/testing.md:40-55` 的 `test_cmd`/`blackbox_verify` 只引用 `scripts/run_gates.sh` 与模板契约标记行；其余章节未再复制全量门禁命令。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:7-11` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：仍存在（minor）。`docs/specs/runtime_persistence.md:90` 仍为「严禁泄漏注入的注入的密码……」。
- `t0018_code_f0022`：已消除。`docs/blueprint/testing.md:45` 保留模板契约命令；实跑 `pytest .repo_template/tests -q -m contract` 169 passed。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da22... -- . ':(exclude)docs/archive/**'` exit 0。
- `t0018_code_f0024`：仍存在（minor）。`scripts/verify_frontend_dist.py:29-35` 的 `frontend_source_hash` 候选仍缺 `src/frontend/postcss.config.js`；修改该构建输入不会使 stamp 失效。
- `t0018_code_f0025`：已消除。`tests/e2e/test_supervisor_offline_recovery_e2e.py:145,164-165` 与 `tests/e2e/test_supervisor_retry_e2e.py:169,186-187` 已传 `udp_mux_min_port/max_port`；全部 E2E `RealSupervisorContainer` 调用点均带运行内范围，不再沿用宿主 30000 默认段。
- `t0018_code_f0026`：仍存在（minor）。`docs/blueprint/testing.md:90-91` 仍写「在上述 test_cmd 已设置的 TMPDIR / UV_CACHE_DIR 下」「test_cmd 中 `tests/unit`……blackbox_verify 中 `tests/integration`」，对应章节已无这些命令。
- `t0018_code_f0027`：已消除。`tests/fixtures/e2e_env.py:40-56` 默认扫描 `[30000, 30990]`，`free_udp_port_span(2)` 实跑返回 30000，`NetworkPolicySpec(role="stream", udp_mux_port=30000/30001)` 均通过；四个 Supervisor E2E 的端口不再越界。
- `t0018_code_f0028`：仍存在（minor）。`tests/e2e/test_supervisor_namespace_policy_e2e.py:173-176,192-196,209-213,226-230,245-249` 仍是固定 `time.sleep` 后断言进程状态，且无采样窗口说明。
- `t0018_code_f0029`：仍存在（minor）。`tests/e2e/test_stream_runtime_e2e.py:44-48,568-569` 与 `tests/e2e/test_runtime_coordinator_e2e.py:33-37,97-98` 仍是连续两次「bind 0 后立即关闭」探测，同轮两次调用可能返回同一端口。
- `t0018_code_f0030`：仍存在（minor）。`scripts/run_gates.sh:19` 契约步骤仍用裸 `pytest`，其余步骤用 `uv run --no-project`；干净环境第一步不可复现。

### 本轮新发现

#### t0018_code_f0031 - Selkies token E2E 把容器内服务绑到 127.0.0.1，发布端口后所有用例连接失败

- 严重度：important
- 锚点：AC-0006「本地全量门禁由单一入口脚本执行（含 E2E 必需模式）」+ 行为缺陷（必需模式 E2E 确定性红灯）；AC-0004 的主机侧回环发布已由 `-p 127.0.0.1:...` 满足
- 位置：`tests/e2e/test_stream_selkies_tokens_e2e.py:71`、`tests/e2e/test_stream_selkies_tokens_e2e.py:98`
- 问题：服务在容器内 `settings.addr = "127.0.0.1"`，宿主用 `-p 127.0.0.1:{port}:{port}` 发布。Docker 端口转发目标是容器 eth0 地址，不是容器 loopback；容器内只监听 127.0.0.1 时宿主连接被重置。实测用 `cbrowser-t015-stream:e2e`（selkies 2.1.0）按同样参数启动服务，宿主 `curl --noproxy '*' http://127.0.0.1:$port/` 返回 `Empty reply from server`；同参数改 `0.0.0.0` 返回 200。直接跑 `test_e2e_ac008_dual_mode_disabled_negative_and_positive` 得到 `aiohttp.client_exceptions.ServerDisconnectedError: Server disconnected`（14.97s）。本文件三个用例（`:163`、`:209`、`:307`）共用该 runner，必需模式下确定性失败，`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 无法全绿。该改动是本轮为满足 AC-0004「测试服务只绑定回环」而 over-correct：宿主机边界已经由 `-p 127.0.0.1` 收口，容器内监听地址不能同时改成回环。
- 建议：容器内监听 `0.0.0.0`（保持宿主 publish 仅 `127.0.0.1`），或改用 host network / 容器内 unix socket 并让客户端走对应路径；修复后跑该文件三个用例验证。

### 结论

- 前轮 finding 复核汇总：`f001/f003/f004/f005/f006/f007/f008/f009/f010/f012/f013/f014/f018/f019/f020/f022/f023/f025/f027` 已消除；`f017` 同意撤回；`f002/f016` 仍为 important；`f011/f015/f021/f024/f026/f028/f029/f030` 仍为 minor。
- 本轮新发现：1 条（1 important）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_stream_runtime_e2e.py` 1681 行、`tests/unit/test_baseline_fixture_regressions.py` 1274 行、`tests/e2e/test_frontend_app_e2e.py` 1216 行，均超测试源码 1200 行阈值；`tests/e2e/test_supervisor_recovery_e2e.py` 1075 行、`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_supervisor_container_graph_e2e.py` 679 行超 600 行提示线。按规则只提示。
    - 复杂度：本轮人工扫描新增/修改函数未发现 CC ≥ 15；`free_udp_port_span`、`_redact`、`pytest_collection_modifyitems` 分支简单。
    - AC-0005 的 offload 单测本轮仍不可信：test reviewer 已登记 `t0018_test_f0027`（`tests/unit/test_docker_offload.py:42-54,124-133` 的 `ticks == 1` 是测试自身常量返回值，阻塞实现也能通过）；本报告不重复登记，AC-0005 复验据此仍不成立。
    - 真实 Docker E2E 全量门禁未执行（缺 `.scratch/images_env.txt` 中的镜像/缓存变量）；AC-0004 仍依赖实施侧环境，f031 的复现仅覆盖 Selkies 连接路径。
    - `tests/e2e/test_supervisor_core_e2e.py:134` 与 `test_supervisor_startup_recovery_e2e.py:183,358` 的 `PortAllocator(max_port=udp_base + 10)` 超出 `free_udp_port_span(2)` 已验证的空闲跨度；当前只启动 1-2 个 Profile 不会命中，但后续新增第三个 Profile 时可能分配宿主已占用端口。
    - `tests/e2e/test_supervisor_retry_e2e.py:43-46` 重复 `from e2e_env import ...`（风格）；`tests/fixtures/e2e_env.py:24` 的 docstring「fail in required mode, skip otherwise」与路径错误总是 fail 的现状不一致。
    - 新增公开观测接口（`RuntimeCoordinator.has_active_task`、`publish_task_count`、`ArtifactService.locks_idle`、`ProfileService.locks_idle`、`StreamAgent.has_detached_upstream`、`detached_upstream_count`、`LiveCapturePolicyAgent.has_sdk_peer_mapping`、`sdk_peer_for_conn`、`RecoveryCoordinator.has_in_flight_task`、`has_reported_dead_instance`）在 note 只以类别记录，未逐一列名；建议在 note 补齐以满足非范围条款的「须在 note 记录」。
    - `python3 .repo_template/scripts/md_format.py --check` 仍因历史 `docs/reviews/` 快照与两份 review 报告退出 1（历史状态 + reviewer 产物，非本 task 实现可改）。
- 总体判断：f002、f016 与新 f031 均未解决，且 test reviewer 的 offload 恒真断言使 AC-0005 仍不可信；当前树不能 PASS。
- 系统性 follow-up：f031 属 t018 收尾范围，不另立 task；历史 review 快照归档沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。实跑 `CBROWSER_E2E_REQUIRED=1 pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项；默认模式 `78 tests collected`；`tests/e2e/conftest.py:31-46` 的新鲜度校验已前置于必需模式判断；`python3 scripts/verify_frontend_dist.py --check-freshness` exit 0；`tests/e2e/test_frontend_build_wiring.py` 8 passed。
- AC-0002：`re_verified`。核对 `tests/fixtures/e2e_env.py:10-20` 的单一必需清单与 conftest 复用；grep 确认 `sys.path` 注入已移除，但 `test_baseline_fixture_regressions.py` 的 importlib 借用与各文件第二套前置检查仍在，见 f002/f016。
- AC-0003：`re_verified`（代码层）。核对首帧/输入延迟上限（8000/3000ms）、冻结帧增长、IPv6 无条件下阻断、退避上下限、关闭页面后容器 running 且实例不变；f005 已消除，f028 的固定 sleep 仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。本轮未执行真实 Docker 全量门禁（缺镜像/缓存变量），仅做静态核对与最小 Docker 探针（Selkies 回环连接、control 目录权限）；f025/f027 已消除，f029 与 f031 仍影响资源/回环结论。
- AC-0005：`re_verified`。实跑 unit 540 passed；公开访问器落地，残余私有读取仅轮询/setup；但 test reviewer `t0018_test_f0027` 的恒真断言使 AC-0005 仍不成立。
- AC-0006：`re_verified`（本地非 E2E）。实跑 contract 169 passed、unit 540 passed、`tests/e2e --collect-only` 78；`.github/` 已不存在，`testing.md` 只引用脚本；`CBROWSER_RUN_E2E=1` 的真实 Docker 全链路未执行，f030 与 f031 仍影响入口可复现性。
- AC-0007：`re_verified`。`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 解包穿越拒绝/清单集合校验静态核对；扫描 `docs/specs` 无凭据字面量。

coverage = 6 / 7

verdict: FAIL

## Round 9 (2026-11-03T14:32:00+08:00)

- round：9
- reviewed_at：2026-11-03T14:32:00+08:00

reviewed_scope: 06dd68eaa92d59b2

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/fixtures/e2e_env.py:10-20` 是单一必需清单；实跑 `CBROWSER_E2E_REQUIRED=1 ... pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项，非必需模式收集 79 个用例无 collection error。
- `t0018_code_f0002`：已消除。`grep spec_from_file_location` 在 `tests/` 已无跨测试模块加载；`sys.path` 注入已清除（仅剩 `tests/e2e/test_frontend_session_vendor.py:6` 的过期注释）；共享 fixture 已落到 `tests/e2e/conftest.py`、`tests/integration/conftest.py`、`tests/unit/conftest.py`。f139540 把原 `test_baseline_fixture_regressions.py` 的 importlib 借用测试移入 `tests/e2e/test_supervisor_recovery_e2e.py:1077`，同模块内使用 `real_api_and_sup.__wrapped__`，不再跨测试模块。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` `first_frame_ms <= 8000`、`:687` `input_latency_ms <= 3000` 仍在。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 比较冻结前帧数；`test_frontend_session_e2e.py` 使用增长轮询。
- `t0018_code_f0005`：已消除。`tests/e2e/test_runtime_coordinator_e2e.py:489-491`、`test_supervisor_recovery_e2e.py:1074-1076`、`test_supervisor_container_graph_e2e.py:671-681` 的清理异常/所有权断言已在 `finally` 之后。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:39-43` 的 E2E 依赖完整；本轮实跑 `scripts/run_gates.sh`（非 E2E）EXIT=0。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore` 的 `docs/archive/spikes/**/*.secret`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:122-123` 仅在 `check_freshness=True` 时校验，`config/docker/Dockerfile` 未传该开关。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:26-34` 只跳过 `docs/archive/` 与逐文件 allowlist；本轮 repo hygiene 2 passed。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-172` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：仍存在（minor）。`ruff --select F401,F811,F821,F841` 仍命中本 task 触及文件 9 处未使用导入：`tests/integration/test_gateway_control.py:6`、`test_gateway_signaling.py:5`、`test_runtime_coordinator_integration.py:8,11`、`test_supervisor_rpc.py:3,5,7,8`、`test_v2_api_subprocess.py:6`；`tests/e2e/test_frontend_session_vendor.py:6` 的「Ensure repo root is on sys.path」过期注释仍在。F821 为零。
- `t0018_code_f0012`：已消除。`tests/unit/review_privacy_allowlist.txt` 覆盖历史快照与两份 task review 报告；`test_repo_hygiene.py` 2 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:22` 定义 `REPO_ROOT`，`:125` 正常使用。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`；F821 为零。
- `t0018_code_f0015`：仍存在（minor）。`docs/blueprint/stream_runtime.md:49` 仍把已删除的 `tests/e2e/test_stream_client_identity_e2e.py` 列为身份/重连覆盖来源。
- `t0018_code_f0016`：仍存在（important）。`tests/e2e/test_runtime_profile_defaults_e2e.py:32-43` 已改走 `require_e2e_env`，但 `:46-68` 的 `check_prerequisites` 仍是第二套检查，`:443-446` 在镜像/缓存不可用时无条件 `pytest.skip`（必需模式也会零覆盖通过）；`tests/fixtures/supervisor_recovery_probe/offline_fixture.py:43-70` 另行硬编码同一清单并在缺失时 `pytest.skip`；`tests/e2e/test_stream_runtime_e2e.py:38-40,473-481` 仍保留导入期环境常量，`tests/e2e/test_supervisor_event_shutdown_e2e.py:50-63`、`tests/e2e/test_frontend_display_apply_e2e.py:280-282` 仍各自读取/断言镜像变量。AC-0002「测试前置条件由单一模块定义且语义一致」不成立。
- `t0018_code_f0017`：同意撤回。AC-0004 的并行双跑条款已由用户删除；本报告不再按并行前提判定探测即释放的竞态。
- `t0018_code_f0018`：已消除（断言层）。公开访问器与注入时钟已落地；本轮 unit 539 passed，残余私有读取仅在轮询/setup。
- `t0018_code_f0019`：已消除。`docs/blueprint/testing.md:40-55` 的 `test_cmd`/`blackbox_verify` 只引用 `scripts/run_gates.sh` 与模板契约标记行。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-12` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：仍存在（minor）。`docs/specs/runtime_persistence.md:90` 仍为「严禁泄漏注入的注入的密码……」。
- `t0018_code_f0022`：已消除。模板契约命令保留；`scripts/run_gates.sh` 非 E2E 全绿。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da22... -- . ':(exclude)docs/archive/**'` exit 0。
- `t0018_code_f0024`：仍存在（minor）。`scripts/verify_frontend_dist.py:29-35` 的 `frontend_source_hash` 候选仍缺 `src/frontend/postcss.config.js`。
- `t0018_code_f0025`：已消除。所有 E2E `RealSupervisorContainer` 调用点均传 `udp_mux_min_port/max_port`；`tests/fixtures/supervisor_recovery_probe/offline_fixture.py:338-339` 的默认段只被不启动容器的 unit 基线使用。
- `t0018_code_f0026`：仍存在（minor）。`docs/blueprint/testing.md:90-91` 仍写「test_cmd 中 `tests/unit`……blackbox_verify 中 `tests/integration`」，对应章节已无这些命令。
- `t0018_code_f0027`：已消除。`tests/fixtures/e2e_env.py:40-56` 默认扫描 `[30000, 30990]`，返回端口与 `NetworkPolicySpec`/协议范围一致。
- `t0018_code_f0028`：仍存在（minor）。`tests/e2e/test_supervisor_namespace_policy_e2e.py:173,192,209,226,245` 仍是固定 `time.sleep` 后断言进程状态，且无采样窗口说明。
- `t0018_code_f0029`：仍存在（minor）。`tests/e2e/test_stream_runtime_e2e.py:44-48,568-569` 与 `tests/e2e/test_runtime_coordinator_e2e.py:33-37,97-98` 仍是连续两次「bind 0 后立即关闭」探测，同轮两次调用可能返回同一端口。
- `t0018_code_f0030`：仍存在（minor）。`scripts/run_gates.sh:19` 契约步骤仍用裸 `pytest`，其余步骤用 `uv run --no-project`；干净环境第一步不可复现。
- `t0018_code_f0031`：已消除。`tests/e2e/test_stream_selkies_tokens_e2e.py:71` 容器内监听恢复为 `0.0.0.0`，`:98` 宿主发布仍为 `127.0.0.1:{port}:{port}`，AC-0004 的主机侧回环边界保留。

### 本轮新发现

#### t0018_code_f0032 - 前置条件迁移后留下无效果的 globals 更新与未使用常量

- 严重度：minor
- 锚点：死代码 / 可维护性（无运行时失败场景）
- 位置：`tests/e2e/test_stream_runtime_e2e.py:480`、`tests/e2e/test_runtime_profile_defaults_e2e.py:25-28`
- 问题：`test_stream_runtime_direct_media_matrix` 调用 `globals().update(env)`，但后续断言与容器参数使用的是导入期常量 `BROWSER_IMAGE`/`STREAM_IMAGE`/`ENGINE_CACHE`（`:38-40`），env 字典的键是 `CBROWSER_*`，不会更新这些常量，该行是无效更新。`DEFAULT_IMAGE` 与 `DEFAULT_CACHE` 在 f139540 后已无任何引用，成为死代码。
- 建议：删除 `globals().update(env)` 与两个未使用常量；若确实要在测试内读取 env，显式赋值给 `BROWSER_IMAGE`/`STREAM_IMAGE`/`ENGINE_CACHE` 并删除导入期常量。

### 结论

- 前轮 finding 复核汇总：`f001/f002/f003/f004/f005/f006/f007/f008/f009/f010/f012/f013/f014/f018/f019/f020/f022/f023/f025/f027/f031` 已消除；`f017` 同意撤回；`f016` 仍为 important；`f011/f015/f021/f024/f026/f028/f029/f030` 仍为 minor。
- 本轮新发现：1 条（0 important + 1 minor）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_stream_runtime_e2e.py` 1688 行（净增 65）、`tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5）超过测试源码 1200 行阈值且本 task 仍净增；`tests/unit/test_baseline_fixture_regressions.py` 1200 行但本 task 净减 39，不再符合「仍净增」条件；`tests/e2e/test_supervisor_recovery_e2e.py` 1142 行、`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_supervisor_container_graph_e2e.py` 679 行超 600 行提示线。按规则只提示。
    - 复杂度：本轮人工扫描新增/修改函数未发现 CC ≥ 15。
    - 测试层观察（未进 finding）：`tests/unit/test_docker_offload.py:139-145` 的 `test_scan_inspect_offloads_blocking_docker_call` 在阻塞调用之后还有 `await self.ports.restore(...)` 等让出点，若实现去掉 `asyncio.to_thread`，`unblocked_while_running` 仍可能为 True；同文件 teardown 用例本轮已能检测该回归（以最小脚本复现：直接调用阻塞函数时 `unblocked_while_running=False`）。offload 断言可信度仍归 test reviewer 判定。
    - `tests/e2e/test_supervisor_core_e2e.py:289-295` 与 `tests/e2e/test_supervisor_ipv6_policy_e2e.py:150-152` 在 `docker_client.close()` 之后继续用同一 client 做零泄漏查询；docker-py 当前可继续发请求，但属脆弱写法。
    - `src/backend/cbrowser/supervisor/runner.py:108-111` 新增 `CBROWSER_UDP_MUX_MIN/MAX_PORT` 生产行为开关，note 有记录；非范围只允许可观测性接口，建议后续在 blueprint/decisions 说明其测试专用语义。
    - `tests/fixtures/e2e_env.py:31-36` 的 `paths` 校验失败时始终 `pytest.fail`，docstring「fail in required mode, skip otherwise」只描述缺失变量分支。
    - `tests/e2e/test_supervisor_retry_e2e.py:44-46` 仍重复 `from e2e_env import ...`（风格）。
    - `python3 .repo_template/scripts/md_format.py --check` 仍 exit 1，命中历史 `docs/reviews/` 快照与两份 task review 报告（历史状态 + reviewer 产物，非本 task 实现可改）。
    - 本轮实跑：`scripts/run_gates.sh`（非 E2E）EXIT=0；`tests/unit` 539 passed；`tests/integration` 79 passed（门禁输出）；required 模式 collection exit 2 列出 9 个缺项；`tests/e2e/test_supervisor_recovery_e2e.py::test_real_api_and_sup_finally_propagates_cleanup_error_and_reaps_remaining` 单跑 1 passed；`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py tests/unit/test_docker_offload.py -q` 5 passed；`git diff --check` exit 0；`git ls-files --eol` 无 CRLF。完整 Docker E2E 未执行（缺镜像/缓存变量）。
- 总体判断：f139540 已消除 f002 与 f031，并增强了 offload teardown 断言；但 AC-0002 的前置条件单一来源（f016）仍未解决，当前树不能 PASS。
- 系统性 follow-up：f016 属 t018 收尾范围，不另立 task；历史 review 快照归档沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。实跑 required 模式 collection（exit 2 列出 9 个缺项，含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`）与非必需模式收集（79 个用例）；`scripts/run_gates.sh` 的前端 build/verify 通过；`python3 scripts/verify_frontend_dist.py --check-freshness` 在生产构建路径中由 postbuild 执行并通过。
- AC-0002：`re_verified`。grep 确认 `sys.path` 注入与跨测试模块 importlib 借用已清除，共享 fixture 位于各层 conftest；生产 Gateway 替身文件已删除，Supervisor 集成/恢复测试驱动 `ProductionGatewayService`。前置条件单一来源与语义一致仍不成立，见 f016。
- AC-0003：`re_verified`（代码层）。核对首帧/输入延迟上限、冻结帧增长、IPv6 无条件下阻断、退避上下限、关闭页面后容器 running 且实例不变；f028 的固定 sleep 负断言仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。真实 Docker 单次门禁未执行（缺镜像/缓存变量）；静态核对端口按运行派生、秘密文件 0600/控制目录 0700、证据目录默认系统临时目录、Selkies 容器内 0.0.0.0 + 宿主仅 127.0.0.1 发布；f029 与 test reviewer 的 `.scratch` 写状态项仍影响资源隔离结论。建议合并前人工抽查该项。
- AC-0005：`re_verified`（代码层）。实跑 `tests/unit` 539 passed；公开访问器/注入时钟落地，残余私有读取仅在轮询/setup；offload 第二个用例的断言强度见结论段提示，测试层最终判定归 test reviewer。
- AC-0006：`re_verified`（本地非 E2E）。实跑 `scripts/run_gates.sh` EXIT=0（contract/legacy/unit/integration/frontend/build 全绿）；`.github/` 已删除；`docs/blueprint/testing.md:40-55` 只引用脚本；`CBROWSER_RUN_E2E=1` 的真实 Docker 全链路未执行。
- AC-0007：`re_verified`。`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 解包穿越拒绝/清单集合校验静态核对；`docs/specs` 扫描无凭据字面量。

coverage = 6 / 7

verdict: FAIL

## Round 10 (2026-11-03T14:50:25+08:00)

- round：10
- reviewed_at：2026-11-03T14:50:25+08:00

reviewed_scope: ee0bcb5a5cd459c4

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/fixtures/e2e_env.py:10-20` 仍是单一必需清单；实跑 `CBROWSER_E2E_REQUIRED=1 pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项（含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`），默认模式收集 79 个用例无 collection error。
- `t0018_code_f0002`：已消除。`grep spec_from_file_location` 在 `tests/` 无命中，`sys.path` 注入仅剩 `tests/e2e/test_frontend_session_vendor.py:6` 的过期注释；共享 fixture 位于 `tests/e2e/conftest.py`、`tests/integration/conftest.py`、`tests/unit/conftest.py`；Supervisor 恢复测试驱动 `ProductionGatewayService`（`tests/fixtures/supervisor_recovery_probe/gateway_service.py:147`），旧 Gateway 替身文件已删除。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` 断言 `first_frame_ms <= 8000`，`:687` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 比较冻结前帧数；`test_frontend_session_e2e.py:387` 同样是增长断言。
- `t0018_code_f0005`：已消除。`tests/e2e/test_runtime_coordinator_e2e.py:488-490`、`test_supervisor_recovery_e2e.py:1074-1076`、`test_supervisor_container_graph_e2e.py:671-681` 的清理异常与所有权断言均在 `finally` 之外。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:39-43` 的 E2E 依赖完整；本轮实跑非 E2E 全量门禁 EXIT=0。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore` 的 `docs/archive/spikes/**/*.secret`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:122-123` 仅在 `check_freshness=True` 时校验；`config/docker/Dockerfile:18-19` 未传该开关。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:26-34` 只跳过 `docs/archive/` 与逐文件 allowlist，`docs/reviews` 其余文件受扫描。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:166` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：仍存在（minor）。`ruff --select F401,F811,F821,F841` 仍命中本 task 触及文件 9 处未使用导入：`tests/integration/test_gateway_control.py:6`、`test_gateway_signaling.py:5`、`test_runtime_coordinator_integration.py:8,11`、`test_supervisor_rpc.py:3,5,7,8`、`test_v2_api_subprocess.py:6`；`tests/e2e/test_frontend_session_vendor.py:6` 的「Ensure repo root is on sys.path」过期注释仍在。F821 为零。
- `t0018_code_f0012`：已消除。allowlist 覆盖历史快照与两份 task review 报告；unit 全量 539 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:22` 定义 `REPO_ROOT`；F821 为零。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`；F821 为零。
- `t0018_code_f0015`：仍存在（minor）。`docs/blueprint/stream_runtime.md:49` 仍把已删除的 `tests/e2e/test_stream_client_identity_e2e.py` 列为身份/重连覆盖来源。
- `t0018_code_f0016`：已消除。88528f9 把 `offline_fixture.py`、`test_stream_runtime_e2e.py`、`test_supervisor_event_shutdown_e2e.py`、`test_frontend_display_apply_e2e.py` 全部迁到 `require_e2e_env`；`test_runtime_profile_defaults_e2e.py:444-450` 在必需模式改为 `pytest.fail`，其 `check_prerequisites` 仅保留 docker/image/cache 可用性检查且复用单一 getter。残余同名拼写错误另见 f033。
- `t0018_code_f0017`：同意撤回。AC-0004 的并行双跑条款已由用户删除；本报告不再按并行前提判定探测即释放的竞态。
- `t0018_code_f0018`：已消除（断言层）。公开访问器与注入时钟已落地；本轮 unit 539 passed，残余私有读取仅在轮询/setup。
- `t0018_code_f0019`：已消除。`docs/blueprint/testing.md:40-55` 的 `test_cmd`/`blackbox_verify` 只引用 `scripts/run_gates.sh` 与模板契约标记行。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-12` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：仍存在（minor）。`docs/specs/runtime_persistence.md:90` 仍为「严禁泄漏注入的注入的密码……」。
- `t0018_code_f0022`：已消除。模板契约命令行保留，`scripts/run_gates.sh` 非 E2E 全绿。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da22... -- . ':(exclude)docs/archive/**'` exit 0。
- `t0018_code_f0024`：仍存在（minor）。`scripts/verify_frontend_dist.py:29-35` 的 `frontend_source_hash` 候选仍缺 `src/frontend/postcss.config.js`。
- `t0018_code_f0025`：已消除。所有 E2E `RealSupervisorContainer` 调用点均传 `udp_mux_min_port/max_port`。
- `t0018_code_f0026`：仍存在（minor）。`docs/blueprint/testing.md:90-91` 仍写「test_cmd 中 `tests/unit`……blackbox_verify 中 `tests/integration`」，对应章节已无这些命令。
- `t0018_code_f0027`：已消除。`tests/fixtures/e2e_env.py:40-56` 默认扫描 `[30000, 30990]`，与 `NetworkPolicySpec`/协议范围一致。
- `t0018_code_f0028`：仍存在（minor）。`tests/e2e/test_supervisor_namespace_policy_e2e.py:173,192,209,226,245` 仍是固定 `time.sleep` 后断言进程状态，且无采样窗口说明。
- `t0018_code_f0029`：仍存在（minor）。`tests/e2e/test_stream_runtime_e2e.py:42-56` 与 `tests/e2e/test_runtime_coordinator_e2e.py:33-37,97-98` 仍是连续两次「bind 后立即关闭」探测，同轮两次调用可能返回同一端口。
- `t0018_code_f0030`：仍存在（minor）。`scripts/run_gates.sh:19` 契约步骤仍用裸 `pytest`，其余步骤用 `uv run --no-project`；干净环境第一步不可复现。
- `t0018_code_f0031`：已消除。`tests/e2e/test_stream_selkies_tokens_e2e.py:71` 容器内监听 `0.0.0.0`，`:98` 宿主发布仍为 `127.0.0.1:{port}:{port}`。
- `t0018_code_f0032`：修不彻底（minor）。`globals().update(env)` 已删除并改为显式局部变量（`tests/e2e/test_stream_runtime_e2e.py:477-479`），但 `tests/e2e/test_runtime_profile_defaults_e2e.py:26-29` 的 `DEFAULT_IMAGE`/`DEFAULT_CACHE` 仍零引用。

### 本轮新发现

#### t0018_code_f0033 - stream_runtime E2E 前置变量大小写写错，必需模式确定性红灯、普通模式静默跳过

- 严重度：important
- 锚点：AC-0006（本地全量门禁含 E2E 必需模式须可执行）；AC-0001（必需模式缺项语义）；AC-0002（前置条件单一来源须语义一致）
- 位置：`tests/e2e/test_stream_runtime_e2e.py:474-475,479`
- 问题：88528f9 迁移到 `require_e2e_env` 时把第三个变量写成 `CBROWSER_RUNTIME_engine_cache`（`engine` 小写），而规范变量与 `tests/fixtures/e2e_env.py:17` 的 `REQUIRED_E2E_ENV` 均为 `CBROWSER_RUNTIME_ENGINE_CACHE`。实跑：9 个必需变量（含正确大写缓存路径）齐备且 `CBROWSER_E2E_REQUIRED=1` 时，`pytest tests/e2e/test_stream_runtime_e2e.py::test_stream_runtime_direct_media_matrix` 直接 `FAILED ... Missing required E2E environment variables: CBROWSER_RUNTIME_engine_cache`；默认模式同用例 `1 skipped`。因此 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 无法全绿，Direct Media 矩阵在提供正确前置时也根本不执行（假绿/漏测）。
- 建议：把三处恢复为 `CBROWSER_RUNTIME_ENGINE_CACHE`；在 `tests/e2e/conftest.py` 或 `run_gates.sh` 加一条断言「测试代码引用的 `CBROWSER_*` 变量名 ⊆ `REQUIRED_E2E_ENV`」，防止同类拼写漂移。

#### t0018_code_f0034 - event shutdown E2E 前置迁移留下重复调用与错误镜像回退

- 严重度：minor
- 锚点：死代码 / 可维护性
- 位置：`tests/e2e/test_supervisor_event_shutdown_e2e.py:51-69`
- 问题：`require_e2e_env(...)` 连续调用两次，第二次重绑定 `env`；随后 `browser_image = browser_image or env[...]`、`stream_image = stream_image or env[...]` 的左值必然非空，属死代码。另 `policy_image` 的回退从 `CBROWSER_SUPERVISOR_TEST_IMAGE` 改成 `CBROWSER_RUNTIME_TEST_IMAGE`；本用例当前不启动 Profile 所以无即时失败，但语义上把网络策略 helper 指到了 runtime 镜像。
- 建议：删除第二次 `require_e2e_env` 与两个 `or` 赋值；`policy_image` 回退恢复为 `CBROWSER_SUPERVISOR_TEST_IMAGE`，或只读 `CBROWSER_NETWORK_POLICY_IMAGE`。

### 结论

- 前轮 finding 复核汇总：`f001/f002/f003/f004/f005/f006/f007/f008/f009/f010/f012/f013/f014/f016/f018/f019/f020/f022/f023/f025/f027/f031` 已消除；`f017` 同意撤回；`f011/f015/f021/f024/f026/f028/f029/f030` 仍为 minor；`f032` 修不彻底（minor）。
- 本轮新发现：2 条（1 important + 1 minor）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_stream_runtime_e2e.py` 1687 行（净增 64）与 `tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5）超测试源码 1200 行阈值且本 task 仍净增；`tests/e2e/test_supervisor_recovery_e2e.py` 1142 行、`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_supervisor_container_graph_e2e.py` 679 行超 600 行提示线。按规则只提示。
    - 复杂度：本轮人工扫描新增/修改函数未发现 CC ≥ 15；`require_e2e_env`、`_redact` 分支简单。
    - `docs/blueprint/testing.md:129-134` 的「Supervisor 控制契约导出使用」标题下只剩门禁说明，`scripts/export_supervisor_protocol.py` 的导出命令已无处可查；这是 AC-0006 收敛带来的文档副作用，建议后续补回非门禁的导出说明。
    - `tests/e2e/test_supervisor_event_shutdown_e2e.py:44-48` 在非必需模式 Docker daemon 不可达仍 `pytest.fail`，与「缺失=skip」语义不完全一致（测试层归 test reviewer）。
    - `tests/e2e/test_supervisor_core_e2e.py:289-295` 与 `tests/e2e/test_supervisor_ipv6_policy_e2e.py:150-152` 在 `docker_client.close()` 之后继续用同一 client 做零泄漏查询；docker-py 当前可继续发请求，但属脆弱写法。
    - `src/backend/cbrowser/supervisor/runner.py:108-111` 新增 `CBROWSER_UDP_MUX_MIN/MAX_PORT` 生产行为开关，note 有记录；非范围只允许可观测性接口，建议后续在 blueprint/decisions 说明其测试专用语义。
    - `python3 .repo_template/scripts/md_format.py --check` 仍 exit 1，命中历史 `docs/reviews/` 快照与两份 task review 报告（历史状态 + reviewer 产物）。
    - 本轮实跑：`scripts/run_gates.sh`（非 E2E）EXIT=0；`tests/unit` 539 passed；`tests/integration` 79 passed；required 模式 collection exit 2 列出 9 个缺项，默认模式 79 tests collected；`git diff --check` exit 0；`git ls-files --eol` 无 CRLF。完整 Docker E2E 未执行（缺镜像/缓存变量）。
- 总体判断：88528f9 消除了 f016 和 f032 的主问题，但新引入的 `CBROWSER_RUNTIME_engine_cache` 拼写错误使 E2E 必需模式确定性失败、普通模式静默跳过，AC-0006 门禁仍不可信，当前树不能 PASS。
- 系统性 follow-up：f033 属 t018 收尾范围，不另立 task；历史 review 快照归档沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。实跑 required 模式 collection（exit 2 列出 9 个缺项，含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`）与默认模式收集（79）；`scripts/run_gates.sh` 的前端 build/verify 通过；f033 使测试体误报缺项。
- AC-0002：`re_verified`。grep 确认无 `spec_from_file_location`/`sys.path` 注入，共享 fixture 位于各层 conftest，Supervisor 测试驱动生产 `create_gateway_app`；f016 已消除，f033 破坏 stream 文件的前置语义。
- AC-0003：`re_verified`（代码层）。核对首帧/输入延迟上限、冻结帧增长、IPv6 无条件下阻断、退避上下限、关闭页面后容器 running 且实例不变；f028 的固定 sleep 负断言仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。真实 Docker 单次门禁未执行（缺镜像/缓存变量）；静态核对端口按运行派生、秘密文件 0600/控制目录 0700、证据默认写入系统临时目录、Selkies 容器内 `0.0.0.0` + 宿主仅 `127.0.0.1` 发布。建议合并前人工抽查该项。
- AC-0005：`re_verified`。实跑 `tests/unit` 539 passed；公开访问器/注入时钟落地，残余私有读取仅在轮询/setup。
- AC-0006：`re_verified`（本地非 E2E）。`scripts/run_gates.sh` EXIT=0；`.github/` 已删除；`docs/blueprint/testing.md:40-55` 只引用脚本；f033 证明 E2E 必需模式仍会确定性红灯。
- AC-0007：`re_verified`。`tests/unit` 539 passed（含 `test_repo_hygiene.py`）；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 解包穿越拒绝/清单集合校验静态核对；`docs/specs` 扫描无凭据字面量。

coverage = 6 / 7

verdict: FAIL

## Round 11 (2026-11-03T15:12:17+08:00)

- round：11
- reviewed_at：2026-11-03T15:12:17+08:00

reviewed_scope: 455e4795e8c343cb

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/fixtures/e2e_env.py:10-20` 仍是单一必需清单；实跑 `CBROWSER_E2E_REQUIRED=1 pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项（含 `CBROWSER_CADDY_TEST_IMAGE`），默认模式 79 tests collected。
- `t0018_code_f0002`：已消除。`tests/` 无 `spec_from_file_location`，`sys.path` 注入仅剩 `tests/e2e/test_frontend_session_vendor.py:6` 的过期注释；共享 fixture 位于各层 conftest；Supervisor 恢复测试驱动 `ProductionGatewayService`（`tests/fixtures/supervisor_recovery_probe/gateway_service.py:147`）。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` 断言 `first_frame_ms <= 8000`，`:687` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 比较冻结前帧数；`tests/e2e/test_frontend_session_e2e.py:387` 为帧增长断言。
- `t0018_code_f0005`：已消除。清理异常与所有权断言均在 `finally` 之后：`tests/e2e/test_runtime_coordinator_e2e.py:500-502`、`tests/e2e/test_supervisor_container_graph_e2e.py:690-692`、`tests/e2e/test_supervisor_recovery_e2e.py:1074-1076`。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:39-43` 的 E2E 依赖完整；本轮实跑非 E2E 全量门禁 EXIT=0。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63` 的 `docs/archive/spikes/**/*.secret`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:122-123` 仅在 `check_freshness=True` 时校验，`config/docker/Dockerfile` 未传该开关。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:22-39` 只跳过 `docs/archive/` 与逐文件 allowlist，其余 `docs/reviews` 文件受扫描；unit 全量 539 passed。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-166` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：仍存在（minor）。`uvx ruff check --select F401,F811,F821,F841` 仍命中本 task 触及文件 9 处未使用导入：`tests/integration/test_gateway_control.py:6`、`test_gateway_signaling.py:5`、`test_runtime_coordinator_integration.py:8,11`、`test_supervisor_rpc.py:3,5,7,8`、`test_v2_api_subprocess.py:6`；`tests/e2e/test_frontend_session_vendor.py:6` 的过期注释仍在。F821 为零。本轮新增的同类位点另见 f035。
- `t0018_code_f0012`：已消除。`tests/unit/review_privacy_allowlist.txt` 覆盖历史快照与两份 task review 报告；unit 全量 539 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:25` 定义 `REPO_ROOT` 并正常使用；F821 为零。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py` 已 `import socket`；F821 为零。
- `t0018_code_f0015`：仍存在（minor）。`docs/blueprint/stream_runtime.md:49` 仍把已删除的 `tests/e2e/test_stream_client_identity_e2e.py` 列为身份/重连覆盖来源。
- `t0018_code_f0016`：已消除（保持 Round 10 结论）。489ce00 继续把 `tests/e2e/test_runtime_coordinator_e2e.py:77-86` 与 `tests/e2e/test_supervisor_container_graph_e2e.py:63-72` 迁到 `require_e2e_env`；本轮实测无环境变量时这两个文件与 `test_supervisor_event_shutdown_e2e.py` 均为 `3 skipped`，不再出现 KeyError。测试层残余的本地变量回退（browser_runtime/selkies）归 review_test f029，本层不重复出 finding。
- `t0018_code_f0017`：同意撤回。AC-0004 的并行双跑条款已由用户删除。
- `t0018_code_f0018`：已消除（断言层）。公开访问器与注入时钟已落地；unit 539 passed，残余私有读取仅在轮询/setup。
- `t0018_code_f0019`：已消除。`docs/blueprint/testing.md:40-55` 的 `test_cmd`/`blackbox_verify` 只引用 `scripts/run_gates.sh` 与模板契约标记行。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-12` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：仍存在（minor）。`docs/specs/runtime_persistence.md:90` 仍为「严禁泄漏注入的注入的密码……」。
- `t0018_code_f0022`：已消除。模板契约命令行保留；本轮实跑门禁全绿。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da22..HEAD` exit 0。
- `t0018_code_f0024`：仍存在（minor）。`scripts/verify_frontend_dist.py:29-36` 的 `frontend_source_hash` 候选仍缺 `src/frontend/postcss.config.js`（另缺 `vitest.config.ts`，后者不影响生产构建产物）。
- `t0018_code_f0025`：已消除。E2E 的 `RealSupervisorContainer` 调用点均传 `udp_mux_min_port/max_port`。
- `t0018_code_f0026`：仍存在（minor）。`docs/blueprint/testing.md:90-91` 仍写「test_cmd 中 `tests/unit`……blackbox_verify 中 `tests/integration`」，对应章节已无这些命令。
- `t0018_code_f0027`：已消除。`tests/fixtures/e2e_env.py:40-56` 默认扫描 `[30000, 30990]`，与协议范围一致。
- `t0018_code_f0028`：仍存在（minor）。`tests/e2e/test_supervisor_namespace_policy_e2e.py:173,192,209,226,245` 仍是固定 `time.sleep` 后断言进程状态。
- `t0018_code_f0029`：仍存在（minor）。`tests/e2e/test_stream_runtime_e2e.py:47-56` 的 `_free_udp_port` 与 `tests/e2e/test_runtime_coordinator_e2e.py:35-38` 的 `find_free_port` 仍是 bind 后立即关闭的探测。
- `t0018_code_f0030`：仍存在（minor）。`scripts/run_gates.sh:19` 契约步骤仍用裸 `pytest`，其余步骤用 `uv run --no-project`。
- `t0018_code_f0031`：已消除。`tests/e2e/test_stream_selkies_tokens_e2e.py:98` 宿主发布仍为 `127.0.0.1:{port}:{port}`。
- `t0018_code_f0032`：修不彻底（minor）。`tests/e2e/test_runtime_profile_defaults_e2e.py:26-29` 的 `DEFAULT_IMAGE`/`DEFAULT_CACHE` 仍零引用（仅定义处命中）。
- `t0018_code_f0033`：已消除。489ce00 把 `tests/e2e/test_stream_runtime_e2e.py:474-479` 三处恢复为 `CBROWSER_RUNTIME_ENGINE_CACHE`；全仓 `tests/` 再扫描无大小写变体变量名，`REQUIRED_E2E_ENV` 的 9 个变量与测试引用一致。Docker E2E 未执行，此项以 diff 与静态扫描复验。
- `t0018_code_f0034`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:51-61` 的重复 `require_e2e_env` 与两个 `or` 赋值已删除；`policy_image` 回退改为 `CBROWSER_SUPERVISOR_TEST_IMAGE`，与 `test_supervisor_container_graph_e2e.py:217-218` 的 network policy 镜像语义一致。

### 本轮新发现

#### t0018_code_f0035 - topology 夹具迁移后遗留未使用 os 导入

- 严重度：minor
- 锚点：死代码 / 可维护性（无运行时失败场景）
- 位置：`tests/fixtures/gateway_probe/topology.py:7`
- 问题：489ce00 把 `GatewayTopologyHarness` 的镜像与缓存读取全部改为 `require_e2e_env`，文件中已无任何 `os.` 使用，但 `import os` 保留。`uvx ruff check --select F401` 报 `tests/fixtures/gateway_probe/topology.py:7:8: F401 'os' imported but unused`；该文件是本 task 改动的交付文件，属新增死代码。
- 建议：删除 `import os`。

### 结论

- 前轮 finding 复核汇总：`f001/f002/f003/f004/f005/f006/f007/f008/f009/f010/f012/f013/f014/f016/f018/f019/f020/f022/f023/f025/f027/f031` 已消除；`f017` 同意撤回；`f011/f015/f021/f024/f026/f028/f029/f030` 仍为 minor；`f032` 修不彻底（minor）；`f033/f034` 已消除。
- 本轮新发现：1 条（0 important + 1 minor）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_stream_runtime_e2e.py` 1687 行（净增 64）与 `tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5）超测试源码 1200 行阈值且本 task 仍净增；`tests/e2e/test_supervisor_recovery_e2e.py` 1142 行、`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_supervisor_container_graph_e2e.py` 691 行超 600 行提示线；`tests/unit/test_baseline_fixture_regressions.py` 1201 行但本 task 净减 38，不满足「仍净增」。按规则只提示。
    - 复杂度：本轮 delta（489ce00）仅新增前置校验调用与变量改名，人工扫描未发现 CC ≥ 15。
    - 测试层观察（未进 finding，归 review_test f029）：`tests/e2e/test_browser_runtime_e2e.py:44-52` 与 `tests/e2e/test_stream_selkies_tokens_e2e.py:26-29` 仍直接读环境变量并回退到可变标签/硬编码 sha256/`.scratch` 缓存；`tests/e2e/test_supervisor_event_shutdown_e2e.py:44-48` 在非必需模式 Docker 不可达仍 `pytest.fail`。
    - `tests/e2e/test_supervisor_event_shutdown_e2e.py:85` 的 `if policy_image:` 在回退保证非空后恒真，属死分支（无行为缺陷）。
    - `tests/fixtures/gateway_probe/topology.py:73-92` 在 `require_e2e_env` 之前创建 docker client，跳过路径不显式 close（客户端惰性连接，无实际泄漏证据）。
    - `docs/blueprint/testing.md:129-134` 的「Supervisor 控制契约导出使用」标题下仍只剩门禁说明，`scripts/export_supervisor_protocol.py` 的导出命令无处可查。
    - 本轮实跑：`bash scripts/run_gates.sh` EXIT=0（contract 169、legacy 384、unit 539、integration 79、frontend 20 文件 95 用例、build/verify 通过）；required 模式 collection exit 2 列出 9 个缺项，默认模式 79 tests collected；`pytest tests/e2e/test_runtime_coordinator_e2e.py tests/e2e/test_supervisor_container_graph_e2e.py tests/e2e/test_supervisor_event_shutdown_e2e.py -q` 得 3 skipped；`uvx ruff check --select F401,F811,F821,F841` 在 91 个 diff 触及 py 文件中命 10 处（9 处历史 + f035 新增），F821 为零；`git diff --check 5a3da22..HEAD` exit 0；`git ls-files --eol` 无 CRLF；`git status --porcelain` 为空。完整 Docker E2E 未执行（缺镜像/缓存变量）。
- 总体判断：489ce00 修复了 f033/f034，并保持 f001/f016 等前轮结论；本轮仅新增一处未使用导入（minor），代码轴无未解决 blocking finding。
- 系统性 follow-up：无新增；f035 与既有 minors 属 t018 收尾范围。

### AC 复验方式

- AC-0001：`re_verified`。实跑 required 模式 collection（exit 2 列出 9 个缺项）与默认模式（79 collected）；postbuild 的 `--check-freshness` 在门禁构建中通过；f033 已修复。
- AC-0002：`re_verified`（实现层）。单一前置模块 `tests/fixtures/e2e_env.py`；无 `spec_from_file_location`/`sys.path` 注入；Supervisor 恢复测试驱动生产 Gateway；RuntimeCoordinator/ContainerGraph/EventShutdown 迁移后默认模式均 skip 而非 KeyError。测试层残余回退由 review_test f029 跟踪，本层不重复出 finding。
- AC-0003：`re_verified`（代码层）。核对首帧/输入延迟上限、冻结帧增长、IPv6 无条件下阻断、退避上下限、关闭页面后容器 running 且实例不变；f028 的固定 sleep 负断言仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。真实 Docker 单次门禁未执行（缺镜像/缓存变量）；静态核对端口按运行派生、秘密文件 0600/控制目录 0700、证据默认系统临时目录、Selkies 容器内 `0.0.0.0` + 宿主仅 `127.0.0.1` 发布。建议合并前人工抽查该项。
- AC-0005：`re_verified`。实跑 `tests/unit` 539 passed；公开访问器与注入时钟落地，残余私有读取仅在轮询/setup。
- AC-0006：`re_verified`（本地非 E2E）。实跑 `scripts/run_gates.sh` EXIT=0；`.github/` 已删除；`docs/blueprint/testing.md:40-55` 只引用脚本；E2E 必需模式的变量拼写问题已由 f033 修复消除。
- AC-0007：`re_verified`。实跑 unit 539 passed（含 `test_repo_hygiene.py`）；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 解包穿越拒绝/清单集合校验静态核对；`docs/specs` 扫描无凭据字面量。

coverage = 6 / 7

verdict: PASS

## Round 12 (2026-11-03T15:40:58+08:00)

- round：12
- reviewed_at：2026-11-03T15:40:58+08:00

reviewed_scope: c333b4c83e8133c2

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/fixtures/e2e_env.py:10-20` 仍是单一必需清单；实跑 `CBROWSER_E2E_REQUIRED=1 ... pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项（含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`），默认模式 `79 tests collected`。
- `t0018_code_f0002`：已消除。`grep --include='*.py' "spec_from_file_location\|sys.path.insert" tests/` 无命中；共享 fixture 位于 `tests/e2e/conftest.py`、`tests/integration/conftest.py`、`tests/unit/conftest.py`；Supervisor 恢复测试驱动 `ProductionGatewayService`（`tests/fixtures/supervisor_recovery_probe/gateway_service.py:147` 调用生产 `create_gateway_app`）。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` 断言 `first_frame_ms <= 8000`，`:687` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 比较冻结前帧数；session E2E 为增长轮询。
- `t0018_code_f0005`：已消除。清理异常与所有权断言均在 `finally` 之后：`tests/e2e/test_runtime_coordinator_e2e.py:500-502`、`tests/e2e/test_supervisor_container_graph_e2e.py:690-692`、`tests/e2e/test_supervisor_recovery_e2e.py:1074-1076`。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:39-43` 的 E2E 依赖完整；本轮实跑 `scripts/run_gates.sh` EXIT=0。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:122-123` 仅在 `check_freshness=True` 时校验；`config/docker/Dockerfile` 未传该开关。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:22-39` 只跳过 `docs/archive/` 与逐文件 allowlist，其余 `docs/reviews` 文件受扫描。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-166` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：仍存在（minor）。`ruff --select F401,F811,F821,F841` 仍命中本 task 触及文件 9 处未使用导入：`tests/integration/test_gateway_control.py:6`、`test_gateway_signaling.py:5`、`test_runtime_coordinator_integration.py:8,11`、`test_supervisor_rpc.py:3,5,7,8`、`test_v2_api_subprocess.py:6`。`tests/e2e/test_frontend_session_vendor.py:6` 的过期 sys.path 注释仍在。F821 为零。
- `t0018_code_f0012`：已消除。allowlist 覆盖历史快照与两份 task review 报告；unit 全量 539 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:22` 定义 `REPO_ROOT` 并在 `:84` 使用。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py` 已 `import socket`；F821 为零。
- `t0018_code_f0015`：仍存在（minor）。`docs/blueprint/stream_runtime.md:49` 仍把已删除的 `tests/e2e/test_stream_client_identity_e2e.py` 列为身份/重连覆盖来源。
- `t0018_code_f0016`：修不彻底（残余归 review_test f029）。主 E2E 路径已统一走 `require_e2e_env`；但 `tests/fixtures/supervisor_recovery_probe/offline_fixture.py:361,492-493` 仍直接读 `CBROWSER_SUPERVISOR_TEST_IMAGE` / `CBROWSER_RUNTIME_TEST_IMAGE` / `CBROWSER_STREAM_TEST_IMAGE`，属第二套来源；该点已由 test reviewer 的 `t0018_test_f0029` 跟踪，本层不重复登记。
- `t0018_code_f0017`：同意撤回。AC-0004 的并行双跑条款已由用户删除。
- `t0018_code_f0018`：已消除（断言层）。公开访问器与注入时钟已落地；unit 539 passed。
- `t0018_code_f0019`：已消除。`docs/blueprint/testing.md:40-55` 的 `test_cmd`/`blackbox_verify` 只引用 `scripts/run_gates.sh` 与模板契约标记行。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-12` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：仍存在（minor）。`docs/specs/runtime_persistence.md:90` 仍为「严禁泄漏注入的注入的密码……」。
- `t0018_code_f0022`：已消除。模板契约命令行保留；`scripts/run_gates.sh` EXIT=0（contract 169）。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da22..HEAD` exit 0。
- `t0018_code_f0024`：仍存在（minor）。`scripts/verify_frontend_dist.py:29-36` 的 `frontend_source_hash` 候选仍缺 `src/frontend/postcss.config.js`（该文件存在且参与生产构建）。
- `t0018_code_f0025`：已消除。全部 E2E `RealSupervisorContainer` 调用点均传 `udp_mux_min_port/max_port`。
- `t0018_code_f0026`：仍存在（minor）。`docs/blueprint/testing.md:90-91` 仍写「test_cmd 中 `tests/unit`……blackbox_verify 中 `tests/integration`」，对应章节已无这些命令。
- `t0018_code_f0027`：已消除。`tests/fixtures/e2e_env.py:40-57` 默认扫描 `[30000, 30990]`，与协议/网络策略范围一致。
- `t0018_code_f0028`：仍存在（minor）。`tests/e2e/test_supervisor_namespace_policy_e2e.py:173,192,209,226,245` 仍是固定 `time.sleep` 后断言进程状态。
- `t0018_code_f0029`：仍存在（minor）。`tests/e2e/test_stream_runtime_e2e.py:47-56` 的 `_free_udp_port` 与 `tests/e2e/test_runtime_coordinator_e2e.py:35-38` 的 `find_free_port` 仍是 bind 后立即关闭的探测。
- `t0018_code_f0030`：仍存在（minor）。`scripts/run_gates.sh:19` 契约步骤仍用裸 `pytest`，其余步骤用 `uv run --no-project`。
- `t0018_code_f0031`：已消除。`tests/e2e/test_stream_selkies_tokens_e2e.py:78` 容器内监听 `0.0.0.0`，`:105` 宿主发布仍为 `127.0.0.1:{port}:{port}`。
- `t0018_code_f0032`：仍存在（minor）。`tests/e2e/test_runtime_profile_defaults_e2e.py:26-29` 的 `DEFAULT_IMAGE`/`DEFAULT_CACHE` 仍零引用。
- `t0018_code_f0033`：已消除。`tests/e2e/test_stream_runtime_e2e.py:474-479` 三处均为 `CBROWSER_RUNTIME_ENGINE_CACHE`，全仓 `tests/` 无大小写变体。
- `t0018_code_f0034`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:55-65` 的重复 `require_e2e_env` 与 `or` 赋值已删除；`policy_image` 回退为 `CBROWSER_SUPERVISOR_TEST_IMAGE`。
- `t0018_code_f0035`：已消除。7526763 删除 `tests/fixtures/gateway_probe/topology.py:7` 的 `import os`；本轮 `ruff` 对该文件无 F401。

### 本轮新发现

#### t0018_code_f0036 - autouse 前置 fixture 晚于 session fixture，browser runtime E2E 默认模式报错而非 skip

- 严重度：important
- 锚点：AC-0002「测试前置条件由单一模块定义且语义一致」
- 位置：`tests/e2e/test_browser_runtime_e2e.py:46,53-63,190-239`
- 问题：7526763 把模块级镜像回退改为 autouse 前置，但 `_require_runtime_prerequisites` 是 function 作用域，`http_server` 是 session 作用域。pytest 先实例化高作用域 fixture（已用最小样例复验：session fixture 先于 function autouse 执行），`http_server` 在 `:229` 用导入期 `IMAGE_TAG` 启动容器，而该值在无环境变量时已是 `""`（`:46`）。实跑 `pytest tests/e2e/test_browser_runtime_e2e.py::test_ac001_persistence_and_dual_profile_isolation -q`（无 `CBROWSER_*` 环境、非必需模式）得到 `ERROR` 与 `subprocess.CalledProcessError: ... docker run ... '' ... exit status 125`，并在报错前创建了一个 Docker 网络；`require_e2e_env` 的 `pytest.skip` 根本没有机会执行。同文件 11 个用例全部请求 `http_server`，因此“缺失=skip”的语义在该文件失效，与 `test_stream_selkies_tokens_e2e.py`（本轮已验证 3 skipped）不一致。该文件在必需模式下因 conftest 在 collection 前 `pytest.exit` 不受影响，但 AC-0002 的“语义一致”仍不成立，也让本轮修复 review_test f029 的目标未达成。
- 建议：让前置校验先于 `http_server` 执行：在 `http_server` 内直接调用 `require_e2e_env("CBROWSER_RUNTIME_TEST_IMAGE", "CBROWSER_RUNTIME_ENGINE_CACHE", paths=...)` 并赋值，或另设 session 作用域的 autouse 前置 fixture（不要把 function 作用域 fixture 作为 session fixture 的依赖，会触发 ScopeMismatch），`LOGS_DIR.mkdir` 也放到该 session 前置中。

### 结论

- 前轮 finding 复核汇总：`f001/f002/f003/f004/f005/f006/f007/f008/f009/f010/f012/f013/f014/f018/f019/f020/f022/f023/f025/f027/f031/f033/f034/f035` 已消除；`f017` 同意撤回；`f011/f015/f021/f024/f026/f028/f029/f030/f032` 仍为 minor；`f016` 修不彻底（残余归 review_test f029）。
- 本轮新发现：1 条（1 important）。
- 未进表的提示：
    - 文件过大（本轮未变动，按规则只提示）：`tests/e2e/test_stream_runtime_e2e.py` 1687 行（净增 64）、`tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5）超测试源码 1200 行阈值；`tests/e2e/test_supervisor_recovery_e2e.py` 1142 行、`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_supervisor_container_graph_e2e.py` 691 行超 600 行提示线。
    - 复杂度：本轮 delta（7526763）只新增 autouse fixture 与变量读取，`_require_runtime_prerequisites` 分支简单，未发现 CC ≥ 15。
    - 7526763 在 `tests/e2e/test_browser_runtime_e2e.py:35` 与 `tests/e2e/test_stream_selkies_tokens_e2e.py:21` 把 `from e2e_env import ...` 插在第三方 import 之间；无 isort/ruff I 规则门禁，仅风格提示。
    - `tests/fixtures/supervisor_recovery_probe/offline_fixture.py:361,492-493` 的直读环境变量仍属 AC-0002 第二来源，已并入 review_test f029，本报告不重复登记。
    - 真实 Docker E2E 全量门禁未执行（worktree 无 `.scratch/images_env.txt`，缺 9 个镜像/缓存变量）；AC-0004 仍依赖实施侧环境，建议合并前人工抽查。
    - 本轮实跑：`scripts/run_gates.sh` EXIT=0（contract 169、legacy/unit 539/integration 79、frontend 95 + build/verify）；required 模式 collection exit 2 列出 9 个缺项；默认模式 79 tests collected；`pytest tests/e2e/test_stream_selkies_tokens_e2e.py tests/e2e/test_supervisor_event_shutdown_e2e.py -q` 得 5 skipped；`ruff --select F401,F811,F821,F841` 在 diff 触及 py 文件命中 9 处（均为历史 F401）；`git diff --check 5a3da22..HEAD` exit 0；`git ls-files --eol` 无 CRLF；`git status --porcelain` 为空。
- 总体判断：7526763 消除了 f035 并清理了两个文件的模块级回退，但 autouse 与 session fixture 顺序使 `test_browser_runtime_e2e.py` 在缺前置时仍以 Docker 报错代替 skip，AC-0002 的语义一致性未闭合，因此本轮 FAIL。
- 系统性 follow-up：无新增跨 task 缺口；f036 属 t018 收尾范围。历史 review 快照归档沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。实跑 required 模式 collection（exit 2 列出 9 个缺项）与默认模式（79 collected）；`scripts/run_gates.sh` 的 frontend build/postbuild 现跑 `--check-freshness` 通过。
- AC-0002：`re_verified`。确认 `tests/fixtures/e2e_env.py` 为单一前置模块、无 `spec_from_file_location`/`sys.path` 注入、Supervisor 测试驱动生产 Gateway；发现 f036 的顺序缺陷与 f016 的 offline_fixture 直读残余。
- AC-0003：`re_verified`（代码层）。核对首帧/输入延迟上限、冻结帧增长、IPv6 无条件下阻断、退避上下限、关闭页面后容器 running 且实例不变；f028 的固定 sleep 负断言仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。无镜像/缓存变量，未执行真实 Docker 单次门禁；静态核对端口按运行派生、秘密文件 0600/控制目录 0700、证据默认系统临时目录、Selkies 容器内 `0.0.0.0` + 宿主仅 `127.0.0.1` 发布。建议合并前人工抽查该项。
- AC-0005：`re_verified`。实跑 `tests/unit` 539 passed；公开访问器与注入时钟落地，残余私有读取仅在轮询/setup。
- AC-0006：`re_verified`（本地非 E2E）。实跑 `scripts/run_gates.sh` EXIT=0；`.github/` 已删除；`docs/blueprint/testing.md:40-55` 只引用脚本；required 模式 collection 生效。
- AC-0007：`re_verified`。实跑 unit 539 passed（含 `test_repo_hygiene.py`）；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 解包穿越拒绝/清单集合校验静态核对；`docs/specs` 扫描无凭据字面量。

coverage = 6 / 7

verdict: FAIL

## Round 13 (2026-11-03T16:04:01+08:00)

- round：13
- reviewed_at：2026-11-03T16:04:01+08:00

reviewed_scope: 027ac3d407446845

### 前轮 finding 复核

- `t0018_code_f0036`：已消除。e465691 把 `_require_runtime_prerequisites` 改为 `scope="session", autouse=True`（`tests/e2e/test_browser_runtime_e2e.py:53`），并让 `http_server` 显式依赖它（`:191`）。实跑无 `CBROWSER_*` 环境 `pytest tests/e2e/test_browser_runtime_e2e.py -q` → `11 skipped`；仅设 `CBROWSER_RUNTIME_TEST_IMAGE` 而不设缓存 → 仍 `11 skipped`；默认模式全量 `pytest tests/e2e -q` → `17 passed, 62 skipped`（无 error）；required 模式 `--collect-only` 仍 exit 2 列出 9 个缺项。Docker 报错路径不再触发。
- `t0018_code_f0001`–`f035`：沿用 Round 12 结论并本轮抽查。仍存在（均 minor）：f011（ruff 对我 diff 触及的 py 文件仍报 9 处 F401，且 `tests/e2e/test_frontend_session_vendor.py:6` 过期 sys.path 注释仍在）、f015（`docs/blueprint/stream_runtime.md:49` 仍列已删除的 `test_stream_client_identity_e2e.py`）、f021（`docs/specs/runtime_persistence.md:90` 「注入的注入的」重复措辞）、f024（`scripts/verify_frontend_dist.py:29-36` 仍缺 `postcss.config.js`，该文件存在且参与构建）、f026（`docs/blueprint/testing.md:90-91` 仍描述 test_cmd/blackbox_verify 中不存在的命令位置）、f028（`tests/e2e/test_supervisor_namespace_policy_e2e.py:173,192,209,226,245` 固定 `time.sleep` 后断言状态）、f029（`tests/e2e/test_stream_runtime_e2e.py:48-56`、`tests/e2e/test_runtime_coordinator_e2e.py:35-38` 仍是 bind 后立即关闭的端口探测）、f030（`scripts/run_gates.sh:19-20` 契约步骤仍用裸 `pytest`）、f032（`tests/e2e/test_runtime_profile_defaults_e2e.py:26-30` 的 `DEFAULT_IMAGE`/`DEFAULT_CACHE` 仍零引用）。f016 残余（`tests/fixtures/supervisor_recovery_probe/offline_fixture.py:488-492` 仍直读 browser/stream 变量）继续由 review_test f029 跟踪，本层不重复登记；f017 维持撤回。f035 已消除（ruff 对 `gateway_probe/topology.py` 无 F401）。其余前轮已消除项本轮抽查（e2e_env 单清单、生产 Gateway、清理断言位置、freshness 开关、路径守卫、归档秘密忽略、行尾规则）未回退。

### 本轮新发现

#### t0018_code_f0037 - conventions.md 新增章节后保留重复的 `## 4` 编号

- 严重度：minor
- 锚点：文档与实现一致性（新增「路径与隐私规范」时未顺延编号，无运行时失败场景）
- 位置：`docs/blueprint/conventions.md:32`、`docs/blueprint/conventions.md:42`
- 问题：本 task 在 `:27` 新增 `## 3. 路径与隐私规范`，把原 `## 3. 编码与安全规范` 改为 `## 4`，但原 `## 4. 原子写原则`（`:42`）仍是 `## 4`，同一文档出现两个第 4 节。对照基线 `5a3da22` 为「3 编码与安全规范 / 4 原子写原则」，可确认是本 diff 引入。
- 建议：把 `docs/blueprint/conventions.md:42` 改为 `## 5. 原子写原则`，或恢复原编号另编排新增章节。

### 结论

- 前轮 finding 复核汇总：f036 已消除；f001–f035 中已消除项抽查未回退；f011/f015/f021/f024/f026/f028/f029/f030/f032 仍为 minor；f016 残余并入 review_test f029；f017 撤回维持。
- 本轮新发现：1 条（0 important + 1 minor）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_browser_runtime_e2e.py` 2920 行（本 task 净增 8）超测试源码 1200 行阈值且仍净增，前轮未列入，本轮补记；`tests/e2e/test_stream_runtime_e2e.py` 1687 行（净增 64）、`tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5）同样超阈值；`tests/e2e/test_supervisor_recovery_e2e.py` 1142 行（净增 48）、`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_supervisor_container_graph_e2e.py` 691 行超 600 行提示线。按规则只提示。
    - 复杂度：e465691 delta 仅改 fixture scope/依赖与镜像取值；`require_e2e_env`、`ProductionGatewayService`、`_redact` 等新增函数人工估算 CC < 10，未发现 ≥ 15。
    - 前轮已提示、本轮维持不计：`tests/e2e/test_supervisor_core_e2e.py:291` 与 `tests/e2e/test_supervisor_ipv6_policy_e2e.py:152` 在 `client.close()` 后用同一 client 做零泄漏查询（实测 docker-py 当前版本可继续发请求，属脆弱写法）。
    - 真实 Docker E2E 未执行（worktree 无镜像/缓存变量），AC-0004 仍依赖实施侧证据。
    - 本轮实跑：`bash scripts/run_gates.sh` EXIT=0（contract 169、legacy 384、unit 539、integration 79、frontend 95 + build/verify）；required 模式 collection exit 2 列出 9 个缺项；默认模式 `pytest tests/e2e -q` → 17 passed / 62 skipped；`pytest tests/e2e/test_browser_runtime_e2e.py -q` 在无环境和仅设镜像两种情形均 11 skipped；ruff 在 diff 触及 py 文件仍 9 处 F401（无新增）；`git diff --check 5a3da22..HEAD` exit 0；`git ls-files --eol` 无 CRLF；写本报告前 `git status --porcelain` 为空。
- 总体判断：e465691 修复了 f036 的 fixture 顺序缺陷（默认模式干净 skip、全量 e2e 无 error），未引入新 blocking；本轮仅一条文档编号 minor，代码轴可 PASS。
- 系统性 follow-up：无新增。

### AC 复验方式

- AC-0001：`re_verified`。required 模式 collection exit 2 列出 9 个缺项；默认模式 e2e 全量 17 passed / 62 skipped；门禁 `npm run build` 的 `--check-freshness` 通过；`tests/unit/test_frontend_build_freshness.py` 通过。
- AC-0002：`re_verified`。f036 顺序缺陷已消除并实跑验证；`tests/` 无 `spec_from_file_location`/`sys.path` 注入；共享 fixture 位于三层 conftest；Supervisor 测试驱动 `ProductionGatewayService`；offline fixture 的 supervisor 镜像已统一走 `require_e2e_env`（browser/stream 直读残余见 review_test f029）。
- AC-0003：`re_verified`（代码层）。核对首帧 8000ms/输入 3000ms 上限、冻结恢复帧增长、IPv6 无条件下阻断、退避双边界、清理断言在 finally 之后、会话关闭后容器 running 且 instance-id 不变；f028 固定 sleep 的负断言仍在；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。无镜像/缓存变量，未执行真实 Docker 单次门禁；静态核对端口按运行派生、秘密文件 0600/控制目录 0700、证据默认系统临时目录、Selkies 宿主发布仅 127.0.0.1。建议合并前人工抽查。
- AC-0005：`re_verified`。实跑 unit 539 passed；公开访问器与注入时钟落地；e465691 未新增私有断言（diff 扫描 `+assert .*._` 零命中）。
- AC-0006：`re_verified`（本地非 E2E）。`scripts/run_gates.sh` EXIT=0；`.github/` 不存在；`docs/blueprint/testing.md:40-55` 只引用脚本与模板契约标记行。
- AC-0007：`re_verified`。unit 539 passed（含 repo hygiene）；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 解包安全与目录集合校验静态核对；`docs/specs` 无凭据字面量。

coverage = 6 / 7

verdict: PASS

## Round 16 (2026-11-03T17:22:55+08:00)

- round：16
- reviewed_at：2026-11-03T17:22:55+08:00

reviewed_scope: 1d1e069822000fd7

本文件上一轮记录为 Round 13（review_test.md 有 Round 14）；Round 14/15 的代码审查记录未写入本文件，以下按当前 HEAD `0821e47` 全量复核 f001–f037 并续编。

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/fixtures/e2e_env.py:10-20` 是单一 9 项必需清单；实跑 `CBROWSER_E2E_REQUIRED=1 pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项，默认模式 79 collected。
- `t0018_code_f0002`：已消除。`grep -rn 'spec_from_file_location\|sys.path.insert' tests/` 无命中；共享 fixture 在 `tests/{unit,integration,e2e}/conftest.py`；Supervisor 恢复/重试测试驱动 `ProductionGatewayService`（`tests/fixtures/supervisor_recovery_probe/gateway_service.py:147`）。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` 断言 `first_frame_ms <= 8000`，`:687` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 比较冻结前帧数；`test_frontend_session_e2e.py:387` 为帧增长断言。
- `t0018_code_f0005`：已消除。清理异常与所有权断言均在 `finally` 之后：`tests/e2e/test_runtime_coordinator_e2e.py:500-502`、`test_supervisor_container_graph_e2e.py:684-692`、`test_supervisor_recovery_e2e.py:1074-1076`。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:38-45` 的 E2E 依赖完整；本轮 `bash scripts/run_gates.sh` EXIT=0。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63` 的 `docs/archive/spikes/**/*.secret`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:83` 默认 `check_freshness=False`；`config/docker/Dockerfile` 未传该开关，生产镜像不依赖源码树。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:22-39` 仅跳过 `docs/archive/` 与逐文件 allowlist，`docs/reviews` 其余文件受扫描；本轮该测试 3 passed。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:166` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：已消除。`uvx ruff check --select F401,F811,F821,F841 tests scripts` 输出 `All checks passed!`；`test_frontend_session_vendor.py` 的过期 sys.path 注释已删除。
- `t0018_code_f0012`：已消除。allowlist 覆盖历史快照与两份 task review 报告；`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 3 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:20` 定义 `REPO_ROOT` 并在测试体内使用；F821 为零。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`；F821 为零。
- `t0018_code_f0015`：已消除。`docs/blueprint/stream_runtime.md` 不再引用已删除的 `test_stream_client_identity_e2e.py`。
- `t0018_code_f0016`：已消除。主路径全部走 `require_e2e_env`；全仓仅剩 `test_runtime_profile_defaults_e2e.py:446` 与 `test_supervisor_event_shutdown_e2e.py:52` 两处 `pytest.skip`，均仅限非必需模式的运行时前置，必需模式改为 fail。
- `t0018_code_f0017`：同意撤回。用户已删除 AC-0004 的并行双跑条款。
- `t0018_code_f0018`：已消除（断言层）。公开只读访问器与注入时钟落地；本轮 unit 547 passed，diff 未新增 `assert .*._` 私有断言。
- `t0018_code_f0019`：已消除。`docs/blueprint/testing.md:40-55` 的 `test_cmd`/`blackbox_verify` 只引用 `scripts/run_gates.sh` 与模板契约标记行；contract 169 passed。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-12` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：已消除。`docs/specs/runtime_persistence.md:90` 不再含重复「注入的」。
- `t0018_code_f0022`：已消除。模板契约命令保留在 `testing.md`；`scripts/run_gates.sh` 全绿。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da22..HEAD` exit 0。
- `t0018_code_f0024`：已消除。`scripts/verify_frontend_dist.py:34` 已把 `postcss.config.js` 纳入源码哈希。
- `t0018_code_f0025`：已消除。所有 E2E `RealSupervisorContainer` 调用点均传 `udp_mux_min_port/max_port`。
- `t0018_code_f0026`：已消除。`docs/blueprint/testing.md:90-91` 已改为引用 `scripts/run_gates.sh` 的 unit/integration 层，不再指向不存在的命令位置。
- `t0018_code_f0027`：已消除。`tests/fixtures/e2e_env.py:40-56` 默认扫描 `[30000, 30990]`，与协议/网络策略范围一致。
- `t0018_code_f0028`：已消除（字面）。`tests/e2e/test_supervisor_namespace_policy_e2e.py` 不再有 `time.sleep` 后断言；但修复引入 f038 并弱化了两个负断言，见结论段提示。
- `t0018_code_f0029`：同意撤回。用户明确：不做并行双跑，bind-close 端口探测不再按此前提判定；本轮不重开。
- `t0018_code_f0030`：已消除。`scripts/run_gates.sh:19` 契约步骤已用 `uv run --no-project --with pytest`。
- `t0018_code_f0031`：已消除。`tests/e2e/test_stream_selkies_tokens_e2e.py:78` 容器内监听 `0.0.0.0`，宿主发布仍为 `127.0.0.1:{port}:{port}`。
- `t0018_code_f0032`：已消除。`tests/e2e/test_runtime_profile_defaults_e2e.py` 的 `DEFAULT_IMAGE`/`DEFAULT_CACHE` 已删除。
- `t0018_code_f0033`：已消除。`tests/e2e/test_stream_runtime_e2e.py:474-479` 三处均为 `CBROWSER_RUNTIME_ENGINE_CACHE`。
- `t0018_code_f0034`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:55-65` 的重复 `require_e2e_env`、`or` 死赋值与错误 policy 镜像回退已清除。
- `t0018_code_f0035`：已消除。`tests/fixtures/gateway_probe/topology.py` 无 `import os`；ruff 通过。
- `t0018_code_f0036`：已消除。`tests/e2e/test_browser_runtime_e2e.py:53-63` 的 `_require_runtime_prerequisites` 为 session 级 autouse，`:191-192` 的 `http_server` 显式依赖；实跑无环境时 11 skipped。
- `t0018_code_f0037`：已消除。`docs/blueprint/conventions.md` 章节编号已顺延为 1–5。

### 本轮新发现

#### t0018_code_f0038 - 删除固定 sleep 时把超时抛出缩进进轮询循环，READY 等待退化为一次性检查

- 严重度：important
- 锚点：AC-0006（本地全量门禁含 E2E 必需模式可执行）；行为缺陷：容器首次日志未含 READY 时门禁误报失败
- 位置：`tests/e2e/test_supervisor_namespace_policy_e2e.py:260-264`
- 问题：`0821e47` 删除 `time.sleep(0.1)` 时，把原本位于循环之后的 `raise TimeoutError(...)`（4 空格）误改为循环体内（8 空格）。当前函数在首轮 `container.logs()` 不含 `READY` 时立即抛错，声明的 10s 有界等待完全失效。最小复现：用首次 `logs()` 返回空字节的假容器调用该函数，0.000s 即抛 `TimeoutError` 且 `logs()` 只被调用 1 次。目标容器由 `python3 -u -c` 启动，`_wait_for_server_ready(target_b)` 在三次 `docker start()` 后调用；本轮用 t016 镜像实跑该用例 5/5 通过（含 CPU 过载一次），所以不是稳定红灯，但慢启动或 Docker 日志延迟时会得到假红，错误信息却声称已等 10s。该用例属于 `CBROWSER_RUN_E2E=1` 必经的 `tests/e2e` 集合，AC-0006 的门禁可信度受影响。
- 建议：把 `raise` 缩进退回函数级（循环之后），或改用 `tests/fixtures/wait.py` 的 `wait_until_sync` 实现有界轮询；同时复核该文件 `test_startup_gate_subprocess_sentinel` 中被删除采样窗口的两个 `proc.poll() is None` 负断言（断言强度归 test review 判定）。

### 结论

- 前轮 finding 复核：f001–f016、f018–f028、f030–f037 已逐条复核并确认修复；f017、f029 同意撤回（用户决策）。本文件 Round 14/15 无记录，无法核对对应编号；本轮以 HEAD 全量 diff 为准。
- 本轮新发现：1 条（1 important）。
- 未进表的提示：
    - 文件过大：`tests/e2e/test_browser_runtime_e2e.py` 2921 行（本 task 净增 9）、`tests/e2e/test_stream_runtime_e2e.py` 1687 行（净增 64）、`tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5）超测试源码 1200 行阈值；`tests/e2e/test_supervisor_recovery_e2e.py` 1142 行（净增 48）、`tests/e2e/test_frontend_media_e2e.py` 948 行（净增 11）、`tests/unit/test_stream_agent_lifecycle.py` 713 行（净增 66）、`tests/e2e/test_supervisor_container_graph_e2e.py` 691 行（净增 35）超 600 行提示线；`tests/unit/test_baseline_fixture_regressions.py` 1201 行但净减 38，不符合「仍净增」，不列。按规则只提示。
    - 复杂度：本轮新增/修改函数未发现 CC ≥ 15；`_wait_for_server_ready`、`require_e2e_env`、`free_udp_port_span` 分支简单。
    - `0821e47` 同时删除了 `test_startup_gate_subprocess_sentinel` 中 5 处固定 sleep。进程启动后立即 `assert proc.poll() is None` 只剩近乎恒真的采样，gate 提前退出的负断言实际失效；若保留负断言，应改为有界等待/短采样窗口。该点属测试层，交 test review 判定，未重复计 finding。
    - `tests/e2e/test_supervisor_container_graph_e2e.py:83,99` 与 `tests/e2e/test_runtime_coordinator_e2e.py:75` 的 data/metadata 子目录仍为 0777；这些目录不含本轮定义的控制密钥（密钥在 0700 的 `control`），父 `tmp_path` 为 0700，未作为 finding。
    - `0821e47` 在 `tests/e2e/test_browser_runtime_e2e.py:49,51`、`tests/integration/test_v2_api_subprocess.py:24`、`tests/integration/test_automation_cdp_flow.py:89,245` 引入 mkdtemp；测试状态已移出仓库 `.scratch`，但模块导入即创建 /tmp 目录且不清理，属轻微资源残留。
    - `src/backend/cbrowser/supervisor/runner.py:108-111` 的 `CBROWSER_UDP_MUX_MIN/MAX_PORT` 仍是测试专用生产开关，note 有记录；建议后续在 blueprint/decisions 明示语义。
    - 完整 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 未执行（worktree 无 9 个镜像/缓存变量）；AC-0004 的单次真实门禁仍依赖实施侧证据，本轮仅用 t016 镜像实跑 namespace E2E 一次/5 次以支撑 f038。
    - 本轮实跑：`bash scripts/run_gates.sh` EXIT=0（contract 169、legacy 384、unit 547、integration 79、frontend Vitest 95 + build/verify）；`pytest tests/e2e -q` 17 passed / 62 skipped；required 模式 collection exit 2 列出 9 个缺项；`tests/e2e/test_frontend_build_wiring.py` 8 passed；ruff tests/scripts 全通过；`git diff --check` exit 0；`git ls-files --eol` 无 CRLF；写报告前工作树仅 review_test.md 被并发测试 review 修改（review 过程文件，排除于 scope 指纹）。
- 总体判断：f038 是最后一轮清理引入的逻辑错误（首轮日志未含 READY 即立即失败，等待退化），在慢启动/日志延迟时会让 AC-0006 的 E2E 必需门禁误红，属 important，当前树不能 PASS。
- 系统性 follow-up：无新增跨 task 缺口；f038 属 t018 收尾范围，一行缩进即可修复。

### AC 复验方式

- AC-0001：`re_verified`。required 模式 collection exit 2 列出 9 个缺项（含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`），默认模式 79 collected；`scripts/run_gates.sh` 的 postbuild `--check-freshness` 通过；`test_frontend_build_wiring.py` 8 passed。
- AC-0002：`re_verified`。检索 `tests/` 无 `spec_from_file_location`/`sys.path.insert`；共享 fixture 位于三层 conftest；重写 Gateway 替身已删除，恢复/重试测试驱动 `ProductionGatewayService`；`require_e2e_env` 为单一前置来源，非必需模式仅两处条件 skip。
- AC-0003：`re_verified`（代码层）。核对首帧 8000ms/输入 3000ms 上限、冻结恢复帧增长、IPv6 无条件下阻断（`after["tcp_response"] == "PONG"` 且 `after["echo_ok"] is False`）、退避 1→30 序列、清理断言在 finally 之后、会话关闭后容器 running 且 instance-id 不变；f038 是等待 helper 缺陷，不影响这些断言的语义。
- AC-0004：`trust_prior`。完整真实 Docker 单次门禁未执行（缺 9 个镜像/缓存变量）；静态核对端口按运行派生、秘密文件 0600/控制目录 0700、证据默认系统临时目录并脱敏、Selkies 宿主发布仅 `127.0.0.1`；另用 t016 镜像实跑 namespace E2E 验证容器/网络清理路径。
- AC-0005：`re_verified`。实跑 unit 547 passed；公开访问器/注入时钟已落地；本轮 diff 未新增私有状态断言。
- AC-0006：`re_verified`（本地非 E2E）。`scripts/run_gates.sh` EXIT=0（contract/legacy/unit/integration/frontend/build 全绿）；`.github/` 不存在；`docs/blueprint/testing.md` 只引用脚本与模板契约标记行；E2E 必需分支未全量执行，且 f038 影响该分支可靠性。
- AC-0007：`re_verified`。unit 547 passed（含 repo hygiene、vendor 穿越/清单外、freshness fail-closed、证据脱敏）；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；`docs/specs` 扫描无凭据字面量。

coverage = 6 / 7

verdict: FAIL

## Round 17 (2026-11-03T17:49:03+08:00)

- round：17
- reviewed_at：2026-11-03T17:49:03+08:00

reviewed_scope: d849d5179612e92c

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/fixtures/e2e_env.py:10-20` 仍是单一 9 项必需清单；实跑 `CBROWSER_E2E_REQUIRED=1 ... pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项，默认模式 79 collected。
- `t0018_code_f0002`：已消除。`grep -rn 'spec_from_file_location\|sys.path.insert' tests/` 无命中；共享 fixture 在 `tests/{unit,integration,e2e}/conftest.py`；恢复/重试测试驱动 `ProductionGatewayService`，旧 `gateway_fixture.py` 已删除。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631`、`:687` 保留 8000ms / 3000ms 上限断言。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 比较冻结前帧数；`test_frontend_session_e2e.py` 为帧增长轮询。
- `t0018_code_f0005`：已消除。清理异常断言在 `finally` 之后：`tests/e2e/test_runtime_coordinator_e2e.py:500`、`test_supervisor_container_graph_e2e.py:682-690`、`test_supervisor_recovery_e2e.py:1073`。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:38-45` 的 E2E 依赖完整；本轮实跑至 frontend build/postbuild 全绿。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63` 的 `docs/archive/spikes/**/*.secret`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:83` 默认 `check_freshness=False`；`config/docker/Dockerfile` 未传该开关，生产镜像不依赖源码树。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:22-39` 只跳过 `docs/archive/` 与逐文件 allowlist，`docs/reviews` 其余文件受扫描。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:166` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：已消除。`uvx ruff check --select F401,F811,F821,F841 tests scripts` 输出 `All checks passed!`。
- `t0018_code_f0012`：已消除。`tests/unit/review_privacy_allowlist.txt` 覆盖历史快照与两份 task review 报告；`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py -q` 14 passed（含 vendor 测试）。
- `t0018_code_f0013`–`t0018_code_f0016`：已消除。`REPO_ROOT` 已恢复（`test_supervisor_event_shutdown_e2e.py:20`）；`socket` 已导入；`docs/blueprint/stream_runtime.md` 不再引用已删除的身份 E2E；主路径统一 `require_e2e_env`，仅余 `offline_fixture.py:491` 的 `CBROWSER_STREAM_TEST_IMAGE` 直读，继续由 review_test f029 跟踪。
- `t0018_code_f0017`：同意撤回。用户已删除 AC-0004 的并行双跑条款。
- `t0018_code_f0018`：已消除（断言层）。`tests/unit` 无 `assert .*\._` 命中；公开只读访问器与注入时钟已落地；unit 551 collected 全绿。
- `t0018_code_f0019`–`t0018_code_f0028`：已消除。`docs/blueprint/testing.md:40-55` 只引用 `scripts/run_gates.sh` 与模板契约标记行（f019）；`run_gates.sh` 清理自建 scratch（f020）；`docs/specs/runtime_persistence.md` 重复措辞已修（f021）；模板契约行保留且门禁全绿（f022）；`git diff --check` exit 0（f023）；`verify_frontend_dist.py:34` 已含 `postcss.config.js`（f024）；全部 E2E `RealSupervisorContainer` 调用点传 `udp_mux_min_port/max_port`（f025）；`testing.md` 命令描述已改（f026）；`e2e_env.py:40-56` 端口范围 30000-30990（f027）；`test_supervisor_namespace_policy_e2e.py` 已无固定 sleep 后断言（f028，其断言强度残余交 test review）。
- `t0018_code_f0029`：同意撤回。用户明确不做并行双跑，bind-close 端口探测不再按该前提判定。
- `t0018_code_f0030`–`t0018_code_f0037`：已消除。契约步骤改用 `uv run`（f030）；Selkies 宿主发布仅 `127.0.0.1`（f031）；`DEFAULT_IMAGE`/`DEFAULT_CACHE` 已删除（f032）；三处 `CBROWSER_RUNTIME_ENGINE_CACHE` 拼写一致（f033）；event shutdown 重复调用与死赋值已删（f034）；`gateway_probe/topology.py` 无未使用 `os`（f035）；browser runtime 前置为 session autouse 且 `http_server` 显式依赖（f036）；`conventions.md` 章节编号 1–5（f037）。
- `t0018_code_f0038`：已消除。`tests/e2e/test_supervisor_namespace_policy_e2e.py:257-265` 的 `raise TimeoutError` 已退回循环外，循环内保留 50ms 轮询；以假容器复验「首次 logs 无 READY、第二次出现 READY」时 `logs()` 被调用 2 次、0.06s 返回，声明等待恢复为有界轮询。

### 本轮新发现

无。4b1739b 的改动（READY 轮询、vendor 绝对路径/反斜杠/真实 zip 解包负例、freshness 三态与 E2E 接线测试）经当前树实跑未引入新缺陷。

### 结论

- 前轮 finding 复核：`f001`–`f016`、`f018`–`f028`、`f030`–`f038` 已消除；`f017`、`f029` 同意撤回；无仍存在或修不彻底的 blocking finding。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大（本 task 仍净增，按规则只提示）：`tests/e2e/test_browser_runtime_e2e.py` 2921 行（净增 9）、`tests/e2e/test_stream_runtime_e2e.py` 1687 行（净增 64）、`tests/e2e/test_frontend_app_e2e.py` 1216 行（净增 5）超测试源码 1200 行阈值；`tests/e2e/test_supervisor_recovery_e2e.py` 1142 行（净增 48）、`tests/e2e/test_frontend_media_e2e.py` 948 行（净增 11）、`tests/unit/test_stream_agent_lifecycle.py` 713 行（净增 66）、`tests/e2e/test_supervisor_container_graph_e2e.py` 691 行（净增 35）超 600 行提示线；`tests/unit/test_baseline_fixture_regressions.py` 1201 行但净减 38，不符合「仍净增」，不列。
    - 复杂度：本轮 4b1739b 仅改轮询与安全校验；抽查 `_wait_for_server_ready`、`_safe_relative_path`、`free_udp_port_span` 未发现 CC ≥ 15。
    - `tests/unit/test_frontend_build_freshness.py:57` 的新测试用相对路径 `runpy.run_path("tests/e2e/conftest.py")`，仅从仓库根运行成立；门禁脚本从根执行，当前不影响结果，属测试健壮性 minor。
    - `docs/blueprint/testing.md:90` 仍写「在上述 test_cmd 已设置的 TMPDIR / UV_CACHE_DIR 下」，但 test_cmd 已不再设置这两个变量（改由 `run_gates.sh` 设置）；另 `Supervisor 控制契约导出使用` 段落的命令被统一入口替换后并未实际执行 `scripts/export_supervisor_protocol.py`，属文档与实现不一致的 minor。
    - `tests/e2e/test_gateway_ac003_media_e2e.py` 重连轮询的注释仍写「appears at least twice in logs」，实际改为按 offset 后的切片计数 `>= 1`；注释过期，无行为缺陷。
    - 4b1739b 把部分测试状态迁到 `/tmp` 时新增的多处 `mkdtemp`（`test_frontend_adapter_build.py:66,96,124`、`test_runtime_profile_defaults_e2e.py:369`、`test_automation_cdp.py:57`、`test_browser_runtime_e2e.py:49,51`）未在用例结束删除，属轻微临时资源残留；不影响 AC-0004 的「只写临时目录」语义。
    - `tests/integration/test_normal_exit_replay.py` 仍写仓库 `.scratch/normal_exit_fix`；该项由 review_test f021 跟踪，本报告不重复登记。
    - 完整 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 未执行（缺 9 个镜像/缓存变量与 Chrome 前置）；AC-0004 仍为 `trust_prior`。
    - 本轮实跑：`bash scripts/run_gates.sh` 全绿完成（contract/legacy/unit/integration/frontend + build/postbuild 至 "Verified frontend dist"）；`pytest tests/e2e -q` 17 passed / 62 skipped；required 模式 collection exit 2 列出 9 个缺项；默认模式 79 collected；`uvx ruff check --select F401,F811,F821,F841 tests scripts` 全通过；`git diff --check 5a3da22..HEAD` exit 0；`git ls-files --eol` 无 CRLF；写报告前 `git status --short` 为空。
    - 4b1739b 的 `_wait_for_server_ready` 未新增「首轮无 READY、次轮出现 READY」的回归测试；该建议属 test reviewer 范围，不构成本层 finding。
- 总体判断：f038 的唯一 blocking 缺陷已修复，当前 diff 未发现新的 critical / important；代码轴可 PASS。
- 系统性 follow-up：无新增跨 task 缺口；历史 review 快照归档沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。required 模式 collection exit 2 列出 9 个缺项（含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`），默认模式 79 collected；`scripts/run_gates.sh` 的 postbuild `--check-freshness` 通过。
- AC-0002：`re_verified`。检索 `tests/` 无 `spec_from_file_location`/`sys.path.insert`；共享 fixture 位于三层 conftest；恢复/重试测试驱动 `ProductionGatewayService`/`create_gateway_app`；`require_e2e_env` 为单一前置来源，非必需模式仅两处条件 skip；默认模式 browser runtime 11 skipped、全量 E2E 无 error。
- AC-0003：`re_verified`（代码层）。核对首帧 8000ms/输入 3000ms 上限、冻结恢复帧增长、IPv6 无条件下阻断、退避 1→30 序列、清理断言在 `finally` 之后、会话关闭后容器 running 且 instance-id 不变；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。完整真实 Docker 单次门禁未执行（缺 9 个镜像/缓存变量）；静态核对端口按运行派生、秘密文件 0600/控制目录 0700、证据默认系统临时目录并脱敏、Selkies 宿主发布仅 `127.0.0.1`、测试临时目录均在 `/tmp` 或 `tmp_path`。
- AC-0005：`re_verified`。unit 551 collected 全绿（`run_gates.sh` 内执行）；公开访问器/注入时钟已落地；`grep 'assert .*\._' tests/unit` 无命中。
- AC-0006：`re_verified`（本地非 E2E）。`scripts/run_gates.sh` 全绿完成；`.github/` 不存在；`docs/blueprint/testing.md` 的 `test_cmd`/`blackbox_verify` 只引用脚本与模板契约标记行。
- AC-0007：`re_verified`。`tests/unit` 全绿（含 repo hygiene、vendor 穿越/清单外、freshness fail-closed、证据脱敏）；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；vendor 解包绝对路径/反斜杠/真实 zip 负例通过；`docs/specs` 无凭据形态字面量。

coverage = 6 / 7

verdict: PASS

## Round 18 (2026-11-03T18:07:59+08:00)

- round：18
- reviewed_at：2026-11-03T18:07:59+08:00

reviewed_scope: 11b5c51143e4e5e4

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/fixtures/e2e_env.py:10-20` 仍是 9 项单一必需清单；实跑 `CBROWSER_E2E_REQUIRED=1 pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项，默认模式 80 tests collected。
- `t0018_code_f0002`：已消除。`grep -rn 'spec_from_file_location\|sys.path.insert' tests/` 无命中；共享 fixture 位于 `tests/{unit,integration,e2e}/conftest.py`；Supervisor 恢复/重试测试驱动 `ProductionGatewayService`/`create_gateway_app`，旧 Gateway 替身文件已删除。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:631` 断言 `first_frame_ms <= 8000`，`:687` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:867` 比较冻结前帧数；`tests/e2e/test_frontend_session_e2e.py:438,449` 为帧增长断言。
- `t0018_code_f0005`：已消除。清理异常与所有权断言均在 `finally` 之后：`tests/e2e/test_runtime_coordinator_e2e.py:500-502`、`test_supervisor_container_graph_e2e.py:682-690`、`test_supervisor_recovery_e2e.py:1073-1076`。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:38-45` 含 E2E 依赖；本轮实跑 `bash scripts/run_gates.sh` 以 EXIT=0 完成至 “Verified frontend dist”。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore` 的 `docs/archive/spikes/**/*.secret`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:82-83` 默认 `check_freshness=False`；`config/docker/Dockerfile:18-20` 未传该开关，生产镜像不依赖源码树。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:22-39` 只跳过 `docs/archive/` 与逐文件 allowlist；其余 `docs/reviews` 受扫描。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-166` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：修不彻底（minor）。ruff `F401/F811/F821/F841` 已清零，但删除 `sys.path` 注入后留下死路径常量：`tests/e2e/test_frontend_app_e2e.py:26-27`、`test_frontend_app_auth_e2e.py:24-25`、`test_frontend_session_e2e.py:22-23`、`test_frontend_display_apply_e2e.py:29-31`、`test_frontend_media_e2e.py:35-37`、`tests/fixtures/frontend_probe/harness.py:12`、`tests/unit/test_baseline_fixture_regressions.py:21-22`、`tests/e2e/test_runtime_profile_defaults_e2e.py:27` 的 `REPO_ROOT`/`FIXTURES_DIR`/`BACKEND_DIR`/`PROJECT_ROOT` 已无消费者。
- `t0018_code_f0012`：已消除。`tests/unit/review_privacy_allowlist.txt` 覆盖历史快照与两份 task review 报告；`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py tests/unit/test_vendor_selkies_security.py tests/unit/test_evidence_redaction.py -q` 得 16 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:22` 定义 `REPO_ROOT` 并在测试体使用。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`。
- `t0018_code_f0015`：已消除。`docs/blueprint/stream_runtime.md` 与 `testing.md` 不再引用已删除的 `test_stream_client_identity_e2e.py`。
- `t0018_code_f0016`：主问题已消除。主路径统一 `require_e2e_env`/`REQUIRED_E2E_ENV`；仅 `tests/fixtures/supervisor_recovery_probe/offline_fixture.py:489-491` 仍直接读取 browser/stream 镜像变量，属残余第二来源，由 review_test f029 跟踪，不构成本轮 blocker。
- `t0018_code_f0017`：同意撤回。用户已删除 AC-0004 的并行双跑条款。
- `t0018_code_f0018`：已消除（断言层）。实跑 unit 551 passed；`grep 'assert .*\._' tests/unit` 仅命中 `__cause__` 等非私有属性，公开访问器与注入时钟已落地。
- `t0018_code_f0019`：已消除。`docs/blueprint/testing.md:40-55` 的 `test_cmd`/`blackbox_verify` 只引用 `scripts/run_gates.sh` 与模板契约标记行。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-12` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：已消除（代码轴）。`docs/specs/runtime_persistence.md:90` 不再含重复的「注入的」。`tests/integration/test_normal_exit_replay.py` 的仓库内 `.scratch` 属用户已知接受的 test 轴 minor，不重开。
- `t0018_code_f0022`：已消除。`docs/blueprint/testing.md:45` 保留模板契约命令行；`scripts/run_gates.sh` 实跑全绿。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da22..HEAD` exit 0。
- `t0018_code_f0024`：已消除。`scripts/verify_frontend_dist.py:34` 已把 `postcss.config.js` 纳入源码哈希。
- `t0018_code_f0025`：已消除。全部 E2E `RealSupervisorContainer` 调用点均传 `udp_mux_min_port/max_port`；`offline_fixture.py:332-333` 的默认段仅保留给不启动容器的单测路径。
- `t0018_code_f0026`：修不彻底（minor）。`docs/blueprint/testing.md:90` 仍写「在上述 test_cmd 已设置的 TMPDIR / UV_CACHE_DIR 下」，而这两个变量现由 `scripts/run_gates.sh` 设置；无行为影响。
- `t0018_code_f0027`：已消除。`tests/fixtures/e2e_env.py:40-56` 默认扫描 `[30000, 30990]`，与协议/网络策略允许范围一致。
- `t0018_code_f0028`：已消除。`tests/e2e/test_supervisor_namespace_policy_e2e.py` 无固定 `time.sleep` 后断言；`:264` 的 50ms 位于 READY 轮询循环内。
- `t0018_code_f0029`：同意撤回。用户明确不做并行双跑，bind-close 端口探测不再按该前提判定。
- `t0018_code_f0030`：已消除。`scripts/run_gates.sh:19` 契约步骤已使用 `uv run --no-project --with pytest`。
- `t0018_code_f0031`：已消除。`tests/e2e/test_stream_selkies_tokens_e2e.py:78` 容器内监听 `0.0.0.0`，`:105` 宿主发布仅 `127.0.0.1:{port}:{port}`。
- `t0018_code_f0032`：已消除。`tests/e2e/test_runtime_profile_defaults_e2e.py` 的 `DEFAULT_IMAGE`/`DEFAULT_CACHE` 已删除（残留 `PROJECT_ROOT` 并入 f011）。
- `t0018_code_f0033`：已消除。`tests/e2e/test_stream_runtime_e2e.py:474-479` 三处均为 `CBROWSER_RUNTIME_ENGINE_CACHE`。
- `t0018_code_f0034`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:55-65` 的重复调用、`or` 死赋值与错误 policy 镜像回退已清除。
- `t0018_code_f0035`：已消除。`tests/fixtures/gateway_probe/topology.py` 无未使用 `os`；ruff 通过。
- `t0018_code_f0036`：已消除。`tests/e2e/test_browser_runtime_e2e.py:53-63` 为 session 级 autouse 前置，`:191-192` 的 `http_server` 显式依赖；默认模式该文件不再 Docker 报错。
- `t0018_code_f0037`：已消除。`docs/blueprint/conventions.md` 章节编号已顺延为 1–5。
- `t0018_code_f0038`：已消除。`tests/e2e/test_supervisor_namespace_policy_e2e.py:257-265` 的 `raise TimeoutError` 在循环外；新增 `test_wait_for_server_ready_polls_until_log_marker`（`:558-571`）覆盖首次无 READY、第二次出现的成功路径。

### 本轮新发现

无。`ac2b00d` 仅把 RuntimeCoordinator E2E 的宿主测试 API 从 `0.0.0.0` 收口到 `127.0.0.1`，并新增 READY 轮询成功路径回归测试；前者保留 Gateway/Supervisor 通过 `host.docker.internal` 访问，已用宿主 127.0.0.1 服务 + OrbStack 容器实测返回 200；后者实跑通过。未发现新的 critical / important。

### 结论

- 前轮 finding 复核：f001–f010、f012–f025、f027–f038 已消除；f011、f026 修不彻底但均为 minor；f016 主问题消除、残余直读由 review_test f029 跟踪；f017、f029 同意撤回（用户决策）。代码轴无未解决 blocker。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大（本 task 仍净增，按规则只提示）：`tests/e2e/test_browser_runtime_e2e.py` 2921 行、`tests/e2e/test_stream_runtime_e2e.py` 1687 行、`tests/e2e/test_frontend_app_e2e.py` 1216 行超测试源码 1200 行阈值；`tests/e2e/test_supervisor_recovery_e2e.py` 1142 行、`tests/e2e/test_frontend_media_e2e.py` 948 行、`tests/unit/test_stream_agent_lifecycle.py` 713 行、`tests/e2e/test_supervisor_container_graph_e2e.py` 691 行超 600 行提示线。
    - 复杂度：`ac2b00d` 新增的 `test_wait_for_server_ready_polls_until_log_marker` 与 `_wait_for_server_ready` 分支简单，未发现本轮新增 CC ≥ 15 的函数。
    - `tests/fixtures/supervisor_recovery_probe/offline_fixture.py:489-491` 的 browser/stream 直读环境变量、`docs/blueprint/testing.md:90` 的 TMPDIR 措辞、`tests/e2e/test_gateway_ac003_media_e2e.py` 重连注释（仍写 “at least twice”，实际为 offset 后 `>= 1`）均属 minor 文档/结构残余，无行为缺陷。
    - `tests/unit/test_frontend_build_freshness.py:57` 的 `runpy.run_path("tests/e2e/conftest.py")` 依赖从仓库根运行；门禁脚本固定从根执行，当前不影响结果。
    - `tests/e2e/test_frontend_adapter_build.py:66,96,124` 每次 `mkdtemp` 使用全新 wheel 缓存，失去跨轮复用并增加网络依赖；`test_automation_cdp.py:57`、`test_runtime_profile_defaults_e2e.py:369`、`test_browser_runtime_e2e.py:49,51` 的 `mkdtemp` 未清理，属轻微临时资源残留。
    - `tests/e2e/test_supervisor_namespace_policy_e2e.py:570` 的新测试只覆盖成功轮询，未覆盖始终无 READY 的 `TimeoutError` 路径；该点由 review_test f034 跟踪，属测试层 minor。
    - 完整 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 未执行（worktree 缺 9 项镜像/缓存变量与 Chrome 前置）；AC-0004 的单次真实 Docker 门禁仍为 `trust_prior`，建议合并前人工抽查。
    - 本轮实跑：`bash scripts/run_gates.sh` EXIT=0（contract/legacy/unit/integration/frontend + build/postbuild 至 “Verified frontend dist”）；`tests/unit` 551 passed；默认 `pytest tests/e2e -q` 18 passed / 62 skipped；required 模式 collection exit 2 列出 9 个缺项；`uvx ruff check --select F401,F811,F821,F841 tests scripts` 全通过；`git diff --check 5a3da22..HEAD` exit 0；`git ls-files --eol` 无 CRLF；写本报告时 `git status --short` 仅显示 `review_test.md`（并行 test review）与本报告 `review_code.md` 两处 review 过程文件修改，无代码/task 状态改动。
- 总体判断：`ac2b00d` 修复了 review_test Round 17 的 f033（宿主 API 回环）并补充 READY 轮询回归测试，代码轴无未解决 critical / important；仅余死常量与文档措辞等 minor，代码轴可 PASS。test 轴由 test reviewer 并行复核；最终 overall 由两轴门禁决定。
- 系统性 follow-up：无新增跨 task 缺口；f011/f026 属 t018 收尾清理，历史 review 快照归档沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。required 模式 collection exit 2 列出 9 个缺项（含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`），默认模式 80 collected；`scripts/run_gates.sh` 的 postbuild `--check-freshness` 通过。
- AC-0002：`re_verified`。检索 `tests/` 无 `spec_from_file_location`/`sys.path.insert`；共享 fixture 位于三层 conftest；恢复/重试测试驱动 `ProductionGatewayService`；`require_e2e_env` 为单一前置来源。残余 `offline_fixture` 直读见未进表提示。
- AC-0003：`re_verified`（代码层）。核对首帧 8000ms/输入 3000ms 上限、冻结恢复帧增长、IPv6 无条件下阻断、退避 1→30 序列、清理断言在 `finally` 之后、会话关闭后容器 running 且 instance-id 不变；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。完整真实 Docker 单次门禁未执行（缺 9 个镜像/缓存变量）；静态核对端口按运行派生、秘密文件 0600/控制目录 0700、证据默认系统临时目录并脱敏、Selkies 宿主发布仅 `127.0.0.1`；另用宿主 127.0.0.1 HTTP 服务 + OrbStack 自定义 bridge 容器经 `host.docker.internal` 访问返回 200，验证了 `ac2b00d` 的回环绑定不阻断容器访问。建议合并前人工抽查该项。
- AC-0005：`re_verified`。实跑 `tests/unit` 551 passed；公开访问器/注入时钟已落地；`grep 'assert .*\._' tests/unit` 无私有状态断言。
- AC-0006：`re_verified`（本地非 E2E）。`scripts/run_gates.sh` EXIT=0；`.github/` 不存在；`docs/blueprint/testing.md` 的 `test_cmd`/`blackbox_verify` 只引用脚本与模板契约标记行；完整 E2E 分支未执行。
- AC-0007：`re_verified`。unit 551 passed（含 repo hygiene、vendor 穿越/清单外、freshness fail-closed、证据脱敏）；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；tracked 非归档文本扫描 0 处开发者家目录路径；`docs/specs` 无凭据形态字面量。

coverage = 6 / 7

verdict: PASS

## Round 19 (2026-11-03T18:25:26+08:00)

- round：19
- reviewed_at：2026-11-03T18:25:26+08:00
- reviewed_head：`b02df0b`

reviewed_scope: 3ad040187e116824

### 前轮 finding 复核

- `t0018_code_f0001`：已消除。`tests/fixtures/e2e_env.py:10-20` 仍是单一 9 项必需清单；实跑 `CBROWSER_E2E_REQUIRED=1 pytest tests/e2e --collect-only` 以 exit 2 列出 9 个缺项（含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`）；默认模式 `pytest tests/e2e -q` 19 passed / 62 skipped。
- `t0018_code_f0002`：已消除。`grep -rn 'spec_from_file_location\|sys.path.insert' tests/` 仅命中 `.pyc` 缓存，无源码命中；共享 fixture 位于 `tests/{unit,integration,e2e}/conftest.py`；Supervisor 恢复/重试测试驱动 `ProductionGatewayService`/`create_gateway_app`。
- `t0018_code_f0003`：已消除。`tests/e2e/test_frontend_app_e2e.py:629` 断言 `first_frame_ms <= 8000`，`:685` 断言 `input_latency_ms <= 3000`。
- `t0018_code_f0004`：已消除。`tests/e2e/test_frontend_app_e2e.py:865` 比较冻结前 `framesDecoded`；`tests/e2e/test_frontend_session_e2e.py:438,449` 为帧增长断言。
- `t0018_code_f0005`：已消除。清理异常与所有权断言在 `finally` 之后：`tests/e2e/test_runtime_coordinator_e2e.py:417` 之后、`test_supervisor_container_graph_e2e.py:682-690`、`test_supervisor_recovery_e2e.py:1073-1076`；主体失败时清理错误只记录，不替换原始异常。
- `t0018_code_f0006`：已消除。`scripts/run_gates.sh:38-45` 的 E2E 依赖完整；本轮 `bash scripts/run_gates.sh` 第二次运行 EXIT=0（contract 169、legacy 384、unit 551、integration 79、Vitest 95、build/postbuild 至 “Verified frontend dist”）。
- `t0018_code_f0007`：已消除。`git check-ignore -v docs/archive/spikes/s006_gateway_media_recovery/code/probe/agent_token.secret` 命中 `.gitignore:63` 的 `docs/archive/spikes/**/*.secret`。
- `t0018_code_f0008`：已消除。`scripts/verify_frontend_dist.py:82-83` 默认 `check_freshness=False`；`config/docker/Dockerfile` 未传该开关，生产镜像不依赖源码树。
- `t0018_code_f0009`：已消除。`tests/unit/test_repo_hygiene.py:22-39` 只跳过 `docs/archive/` 与逐文件 allowlist；其余 `docs/reviews` 受扫描。
- `t0018_code_f0010`：已消除。`tests/fixtures/supervisor_recovery_probe/gateway_service.py:165-166` 的 `stop()` 先 `await self.api.close()`。
- `t0018_code_f0011`：已消除。`b02df0b` 删除全部死路径常量；复核剩余 `REPO_ROOT` 定义均有消费者（`tests/e2e/conftest.py`、`test_stream_runtime_e2e.py`、`test_frontend_adapter_build.py`、`test_frontend_build_wiring.py`、`test_supervisor_event_shutdown_e2e.py`、`test_baseline_runtime_regressions.py`、`frontend_probe/harness.py`、`frontend_probe/host_builder.py`）；`uvx ruff check --select F401,F811,F821,F841 tests scripts` 全通过。仅残留多余空行与过期 `# noqa: E402`，纯格式，无行为影响。
- `t0018_code_f0012`：已消除。`tests/unit/review_privacy_allowlist.txt` 覆盖历史快照与两份 task review 报告；`pytest tests/unit/test_repo_hygiene.py tests/unit/test_frontend_build_freshness.py tests/unit/test_vendor_selkies_security.py tests/unit/test_evidence_redaction.py -q` 得 15 passed。
- `t0018_code_f0013`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:22` 定义 `REPO_ROOT` 并在测试体使用。
- `t0018_code_f0014`：已消除。`tests/e2e/test_stream_runtime_e2e.py:12` 已 `import socket`；ruff F821 为零。
- `t0018_code_f0015`：已消除。`grep` 确认 `docs/blueprint/stream_runtime.md` 与 `testing.md` 不再引用已删除的 `test_stream_client_identity_e2e.py`。
- `t0018_code_f0016`：主问题已消除。主路径统一 `require_e2e_env`/`REQUIRED_E2E_ENV`；仅 `tests/fixtures/supervisor_recovery_probe/offline_fixture.py:489-491` 仍直接读取 browser/stream 镜像变量，属残余第二来源，由 review_test f029 跟踪，不构成本轮 blocker。
- `t0018_code_f0017`：同意撤回。用户已删除 AC-0004 的并行双跑条款。
- `t0018_code_f0018`：已消除（断言层）。实跑 unit 551 passed；`grep 'assert .*\._' tests/unit` 仅命中 `__cause__` 等非私有属性；`b02df0b` 后仍无新增私有状态断言。测试 setup 中 patch 私有方法属 mock 设置，不在断言层。
- `t0018_code_f0019`：已消除。`docs/blueprint/testing.md:40-55` 的 `test_cmd`/`blackbox_verify` 只引用 `scripts/run_gates.sh` 与模板契约标记行。
- `t0018_code_f0020`：已消除。`scripts/run_gates.sh:5-12` 记录 `CLEAN_SCRATCH` 并在 EXIT trap 清理自建目录。
- `t0018_code_f0021`：已消除（代码轴）。`docs/specs/runtime_persistence.md:90` 不再含重复的「注入的」；`tests/integration/test_normal_exit_replay.py` 的仓库内 `.scratch` 属用户已知接受的 test 轴 minor，不重开。
- `t0018_code_f0022`：已消除。`docs/blueprint/testing.md:45` 保留模板契约命令行；`scripts/run_gates.sh` 实跑全绿。
- `t0018_code_f0023`：已消除。`git diff --check 5a3da22..HEAD` exit 0。
- `t0018_code_f0024`：已消除。`scripts/verify_frontend_dist.py:34` 已把 `postcss.config.js` 纳入源码哈希。
- `t0018_code_f0025`：已消除。E2E `RealSupervisorContainer` 调用点均传 `udp_mux_min_port/max_port`；`tests/unit/test_baseline_fixture_regressions.py:80` 等 mock 路径不启动容器，不受影响。
- `t0018_code_f0026`：已消除。`b02df0b` 把 `docs/blueprint/testing.md:90` 改为「在 `scripts/run_gates.sh` 设置的 TMPDIR / UV_CACHE_DIR 下」，与脚本实现一致。
- `t0018_code_f0027`：已消除。`tests/fixtures/e2e_env.py:40-56` 默认扫描 `[30000, 30990]`，与协议/网络策略范围一致。
- `t0018_code_f0028`：已消除。`tests/e2e/test_supervisor_namespace_policy_e2e.py` 无固定 `time.sleep` 后断言；`:264` 的 50ms 位于 READY 轮询循环内。
- `t0018_code_f0029`：同意撤回。用户明确不做并行双跑，bind-close 端口探测不再按此前提判定。
- `t0018_code_f0030`：已消除。`scripts/run_gates.sh:19` 契约步骤已使用 `uv run --no-project --with pytest`。
- `t0018_code_f0031`：已消除。`tests/e2e/test_stream_selkies_tokens_e2e.py:78` 容器内监听 `0.0.0.0`，`:105` 宿主发布仅 `127.0.0.1:{port}:{port}`。
- `t0018_code_f0032`：已消除。`grep` 确认 `tests/e2e/test_runtime_profile_defaults_e2e.py` 无 `DEFAULT_IMAGE`/`DEFAULT_CACHE`/`PROJECT_ROOT`。
- `t0018_code_f0033`：已消除。`tests/e2e/test_stream_runtime_e2e.py:474-479` 三处均为 `CBROWSER_RUNTIME_ENGINE_CACHE`。
- `t0018_code_f0034`：已消除。`tests/e2e/test_supervisor_event_shutdown_e2e.py:55-65` 无重复调用、`or` 死赋值与错误 policy 镜像回退；policy 回退到 supervisor 测试镜像，语义正确。
- `t0018_code_f0035`：已消除。`tests/fixtures/gateway_probe/topology.py` 无未使用 `os`；ruff 通过。
- `t0018_code_f0036`：已消除。`tests/e2e/test_browser_runtime_e2e.py:53-63` 为 session 级 autouse 前置，`:191-192` 的 `http_server` 显式依赖；默认模式该文件不再 Docker 报错。
- `t0018_code_f0037`：已消除。`docs/blueprint/conventions.md` 章节编号已顺延为 1–5。
- `t0018_code_f0038`：已消除。`tests/e2e/test_supervisor_namespace_policy_e2e.py:257-265` 的 `raise TimeoutError` 在循环外；`b02df0b` 新增 `test_wait_for_server_ready_times_out`（`:574-584`）覆盖始终无 READY 的 timeout 分支，实跑 `-k wait_for_server_ready` 2 passed。

### 本轮新发现

无。`b02df0b` 仅清理死常量、修正 `testing.md` 措辞并补 READY timeout 分支测试；`git status --short` 干净，未发现新的 critical / important。

### 结论

- 前轮 finding 复核：f001–f038 已逐条复核；f001–f010、f012–f015、f018–f028、f030–f038 已消除；f011、f026 的残余 minor 由 `b02df0b` 修复；f016 主问题消除、残余直读由 review_test f029 跟踪；f017、f029 同意撤回（用户决策）。代码轴无未解决 blocker。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大（本 task 仍净增，按规则只提示）：`tests/e2e/test_browser_runtime_e2e.py` 2921 行（净增 9）、`tests/e2e/test_stream_runtime_e2e.py` 1687 行（净增 64）、`tests/e2e/test_frontend_app_e2e.py` 1214 行（净增 3）超测试源码 1200 行阈值；`tests/e2e/test_supervisor_recovery_e2e.py` 1142 行（净增 48）、`tests/e2e/test_frontend_media_e2e.py` 945 行（净增 8）、`tests/unit/test_stream_agent_lifecycle.py` 713 行（净增 66）、`tests/e2e/test_supervisor_container_graph_e2e.py` 691 行（净增 35）超 600 行提示线；`tests/unit/test_baseline_fixture_regressions.py` 1199 行且净减 40，不符合「仍净增」，不列。
    - 复杂度：`b02df0b` 仅改常量与新增一个短测试，未发现本轮新增 CC ≥ 15 的函数。
    - 首次 `bash scripts/run_gates.sh` 在 frontend build 的 vite copy 阶段出现一次 `ENOENT .../public/selkies/jsdb/windows/11ff-3331.json`；随后同一 worktree 连续 3 次 `npm run build` 与第二次 gates 全绿。`scripts/vendor_selkies_web.py:178` 的 `shutil.rmtree` 与并发 build 会竞争，属并行双跑场景（用户已排除），串行不可复现，不列 finding。
    - `tests/fixtures/supervisor_recovery_probe/offline_fixture.py:489-491` 的 browser/stream 直读环境变量、`docs/blueprint/testing.md` 已修、`tests/e2e/test_gateway_ac003_media_e2e.py` 重连注释（仍写 “at least twice”，实际为 offset 后 `>= 1`）属 minor 文档/结构残余，无行为缺陷。
    - `tests/unit/test_frontend_build_freshness.py:57` 的 `runpy.run_path("tests/e2e/conftest.py")` 依赖从仓库根运行；门禁脚本固定从根执行，当前不影响结果。
    - `tests/e2e/test_frontend_adapter_build.py:66,96,124` 每次 `mkdtemp` 使用全新 wheel 缓存；`test_automation_cdp.py:57`、`test_runtime_profile_defaults_e2e.py:369`、`test_browser_runtime_e2e.py:49,51` 的 `mkdtemp` 未清理，属轻微临时资源残留。
    - `b02df0b` 清理常量后留下多余空行与过期 `# noqa: E402`（`test_frontend_app_auth_e2e.py:20-22`、`test_frontend_session_e2e.py:22-23`），纯格式。
    - 完整 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 未执行（worktree 缺 9 项镜像/缓存变量与 Chrome 前置）；AC-0004 的单次真实 Docker 门禁仍为 `trust_prior`，建议合并前人工抽查。
    - 本轮实跑：`bash scripts/run_gates.sh` EXIT=0（contract 169、legacy 384、unit 551、integration 79、Vitest 95 + build/postbuild）；`pytest tests/e2e -q` 19 passed / 62 skipped；required 模式 collection exit 2 列出 9 个缺项；`pytest -k wait_for_server_ready` 2 passed；`tests/unit` 目标四文件 15 passed；`uvx ruff check --select F401,F811,F821,F841 tests scripts` 全通过；`git diff --check 5a3da22..HEAD` exit 0；`git ls-files --eol` 无 CRLF；`git status --short` 干净。
- 总体判断：`b02df0b` 清除了 f011/f026 的最后残余并补齐 READY timeout 覆盖，当前 diff 无未解决 critical / important，代码轴可 PASS。
- 系统性 follow-up：无新增跨 task 缺口；历史 review 快照归档沿用 `archive_historical_reviews_home_paths` 建议。

### AC 复验方式

- AC-0001：`re_verified`。required 模式 collection exit 2 列出 9 个缺项（含 `CBROWSER_INVALID_POLICY_TEST_IMAGE`），默认模式 19 passed / 62 skipped；`scripts/run_gates.sh` 的 postbuild `--check-freshness` 通过。
- AC-0002：`re_verified`。检索 `tests/` 无 `spec_from_file_location`/`sys.path.insert` 源码命中；共享 fixture 位于三层 conftest；恢复/重试测试驱动 `ProductionGatewayService`；`require_e2e_env` 为单一前置来源。残余 `offline_fixture` 直读见未进表提示。
- AC-0003：`re_verified`（代码层）。核对首帧 8000ms/输入 3000ms 上限、冻结恢复帧增长、IPv6 无条件下阻断、退避 1→30 序列、清理断言在 `finally` 之后、会话关闭后容器 running 且 instance-id 不变；完整 Docker E2E 未执行。
- AC-0004：`trust_prior`。完整真实 Docker 单次门禁未执行（缺 9 个镜像/缓存变量）；静态核对端口按运行派生、秘密文件 0600/控制目录 0700、证据默认系统临时目录并脱敏、Selkies 宿主发布仅 `127.0.0.1`。建议合并前人工抽查该项。
- AC-0005：`re_verified`。实跑 unit 551 passed；公开访问器/注入时钟已落地；`grep 'assert .*\._' tests/unit` 无私有状态断言。
- AC-0006：`re_verified`（本地非 E2E）。`scripts/run_gates.sh` EXIT=0；`.github/` 不存在；`docs/blueprint/testing.md` 的 `test_cmd`/`blackbox_verify` 只引用脚本与模板契约标记行；完整 E2E 分支未执行。
- AC-0007：`re_verified`。unit 551 passed（含 repo hygiene、vendor 穿越/清单外、freshness fail-closed、证据脱敏）；`git check-ignore` 命中归档秘密；`git ls-files --eol` 无 CRLF；tracked 非归档文本扫描 0 处开发者家目录路径；`docs/specs` 无凭据形态字面量。

coverage = 6 / 7

verdict: PASS
