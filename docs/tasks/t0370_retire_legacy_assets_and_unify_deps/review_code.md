# Task review t0370（reviewer_focus: 代码）

- task：`t0370_retire_legacy_assets_and_unify_deps`
- spec：`docs/tasks/t0370_retire_legacy_assets_and_unify_deps/task.md`
- diff_anchor：`4ec88799282fc9c5aa3caa828e2ced753cebe4c8`
- target：`git diff 4ec88799282fc9c5aa3caa828e2ced753cebe4c8`
- round：1
- reviewed_at：2026-12-13T00:36:30+08:00

reviewed_scope: 724890630653e149

## Findings

### t0370_code_f0001 - 活跃规约 `docs/specs/profile_preview.md` 仍引用已删除的 `preview.py` 与 Pillow

- 严重度：minor
- 锚点：文档与实现不一致（`t0370` 删除了 `src/backend/cbrowser/preview.py` 与 `pillow` 依赖，但未同步清理活跃 spec 中的模块与库引用）
- 位置：`docs/specs/profile_preview.md:15`
- 问题：`docs/specs/profile_preview.md` 的 front matter 状态为 `active`，其第 15 行仍写明「共享文件辅助模块 `src/backend/cbrowser/preview.py` 亦保留基于 `_verify_jpeg_bitstream` 霍夫曼熵流扫描与 Pillow 解码的零子进程校验实现」。本 task 已删除 `src/backend/cbrowser/preview.py` 并从 `pyproject.toml` 与 `uv.lock` 移除 `pillow`，且 `t0372` 的文档校准清单未覆盖 `profile_preview.md`，导致该活跃规约存在过时模块与依赖描述。
- 建议：删除或改写 `docs/specs/profile_preview.md:15` 中关于 `src/backend/cbrowser/preview.py` 与 Pillow 的括号说明，仅保留现行单核架构进程内 PNG 校验描述。

## 结论

- 本轮新发现：1 条（0 critical / 0 important / 1 minor）
- 未进表的提示：
    - 文件过大标准：`src/backend/cbrowser/next_core/state_store.py`（982 行，本 task 净增 1 行 `DEFAULT_HTTPS_PORT = 56661`）；同批仅修改 1 行 import、净增为 0 的存量大文件 `src/backend/cbrowser/next_core/control_server.py`（1990 行）、`src/backend/cbrowser/next_core/asgi_app.py`（1349 行）、`src/backend/cbrowser/chrome_exporter.py`（1033 行）、`src/backend/cbrowser/agent_executor/control_client.py`（660 行），其中 `asgi_app.py` 与 `control_server.py` 拆分已明确划归非范围及 `t0372`；`uv.lock`（997 行）属 lockfile 依规排除。
    - 圈复杂度：diff 触及文件内 McCabe `CC >= 10` 的生产函数（如 `asgi_app.py:create_asgi_app` / `app`、`control_server.py:handle_request` / `_filter_and_sort_profiles`、`state_store.py:query_profiles` / `upsert_proxy`、`scripts/import_mihomo_proxies.py:main` 等）均为存量函数，本 task 未向其中新增分支或嵌套；新增测试函数 `tests/unit/test_t0370_legacy_cleanup_and_deps.py:test_all_surviving_scripts_and_backend_modules_parse_and_resolve_internal_imports`（`CC = 20`）留供 `review_test` 审视。
    - 零引用导出与附带残留注释：`src/backend/cbrowser/shared/endpoints.py` 按 spec 显式保留，但全仓 grep 目前零生产与测试引用且仍定义 `DEFAULT_GATEWAY_PORT` / `DEFAULT_SUPERVISOR_PORT`；`src/backend/cbrowser/engine_artifacts.py:10` 文档字符串及 `scripts/run_gates.sh:213` 注释仍提及已退役 `deploy.sh` / `Supervisor` / `API`（可在 `t0372` 文档校准时顺带清理）；`docs/specs/runtime_persistence.md:97` 与 `docs/specs/automation_compatibility.md:12` 已标 `status: retired`，属历史记录不处理。
- 总体判断：实现完整收口 `pyproject.toml`/`uv.lock` 三组依赖与双单核容器构建清单、`DEFAULT_HTTPS_PORT` 收口至 `next_core`、全仓废弃模块/编排/Schema/脚本清理、`scripts/import_mihomo_proxies.py` 明文回环默认值修复及 `scripts/run_gates.sh` 门禁裁剪，安全、正确性与契约合规性均满足要求；仅 1 条非阻断文档过时问题（`minor`），建议合入前或由后续 `t0372` 顺带修正。
- 系统性 follow-up：已有 `t0372`（`refactor_core_hub_and_unify_agent_cli`）承接控制面巨石文件拆分与全仓漂移文档校准，无需重复立项。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对 `pyproject.toml`（仅 `core`/`zygote`/`gate` 三组并移除 `fastapi`/`pydantic`/`sqlalchemy`/`alembic`/`aiosqlite`/`argon2-cffi`/`pillow`/`jsonschema`）、`uv.lock` 差异、`scripts/generate_requirements.sh`、`Dockerfile.{core,zygote}` 及对应 `.dockerignore` 均从锁定清单安装；实测 `bash scripts/generate_requirements.sh --check` 与 `tests/unit/test_t034_dependency_lock.py` 全绿。
- AC-0002：TICK-VALID，re_verified。使用 `uv venv` 新建无全局包离线隔离环境分别仅安装 `config/docker/single_core/requirements.core.txt` 与 `requirements.zygote.txt`，实测 `cbrowser.next_core.cli.main(["issue-automation-token", ...])`、`create_asgi_app`、`engine_artifacts.verify_signed_manifest_ed25519`、`chrome_host_crypto.aes_128_cbc_decrypt` 及全部 core/zygote 模块导入均零缺失依赖报错，且 `tests/unit/test_t0370_legacy_cleanup_and_deps.py` 通过。
- AC-0003：TICK-VALID，re_verified。核查 `git diff --diff-filter=D` 与残留目录确认 `compose.yaml`、`install.sh`、`config/caddy`、4 个旧镜像目录、5 份 `schemas/{runtime,stream}/*.json`、25 个废弃脚本及 `auth/`/`domain/`/`fingerprint_verification/`/`shared/` 11 模块/`migration_pipeline.py` 等已清除；`DEFAULT_HTTPS_PORT=56661` 已收口 `next_core/state_store.py` 并更新 6 处调用方，`scripts/import_mihomo_proxies.py:21` 默认 `http://127.0.0.1:56661`；AST 遍历 `src/backend/cbrowser`、`scripts/` 与 `tests/` 确认零坏死导入。
- AC-0004：TICK-VALID，re_verified。核查 `scripts/run_gates.sh`（已移除 `export_state_protocol.py`、`verify_image_packages_all`、`CBROWSER_E2E_UDP_BASE`、`CBROWSER_REQUIRE_REAL_ENGINE`）、`tests/e2e/conftest.py`、`tests/fixtures/e2e_env.py`、`scripts/check_gate_count.py`（`unit` 基线调至 `400`）与 `docs/blueprint/testing.md`；实测 `npm --prefix src/frontend run check:api`、pytest 收集基线（`contract=417` / `unit=405` / `integration=22` / `e2e=12`）及 16 个定向/修改单元测试文件（26 + 78 passed）全部通过（完整 `run_gates.sh` 证据复验由 `review_test` 负责）。

coverage = 4 / 4

verdict: PASS

## Round 2 (2026-12-13T00:56:18+08:00)

- round：2
- reviewed_at：2026-12-13T00:56:18+08:00

reviewed_scope: a2a086d15bcd4236

## Findings

本轮零 finding。

## 结论

- 前轮 finding 复核：`t0370_code_f0001`（`docs/specs/profile_preview.md:15` 仍引用已删除的 `src/backend/cbrowser/preview.py` 与 `Pillow`）已消除；核对 `docs/specs/profile_preview.md:4,15` 已登记 `t0370` 并将该句改写为现行 `next_core/guest_daemon.py` 内置 `encode_rgba_to_png`（零外部二进制或 Pillow 依赖），且已核实 `encode_rgba_to_png` 定义于 `src/backend/cbrowser/next_core/guest_daemon.py:59`。
- 本轮新发现：0 条（0 critical / 0 important / 0 minor）。
- 未进表的提示：
    - 文件过大标准：与前轮一致，`src/backend/cbrowser/next_core/state_store.py`（982 行，净增 1 行 `DEFAULT_HTTPS_PORT = 56661`）及仅修改 1 行导入、净增为 0 的存量大文件 `control_server.py`（1990 行）、`asgi_app.py`（1349 行）、`chrome_exporter.py`（1033 行）、`agent_executor/control_client.py`（660 行）均属既有体量，`asgi_app.py` / `control_server.py` 拆分已划归非范围及 `t0372`；`uv.lock` 属 lockfile 依规排除。
    - 圈复杂度：diff 触及的生产函数均为存量函数，本 task 未向其中新增分支或嵌套；`tests/unit/test_t0370_legacy_cleanup_and_deps.py` 重构后的测试辅助与校验函数属测试层，留供 `review_test` 审视。
    - 零引用导出与附带残留注释：`src/backend/cbrowser/shared/endpoints.py` 按 spec 显式保留但目前零外部引用且仍含 `DEFAULT_GATEWAY_PORT` / `DEFAULT_SUPERVISOR_PORT`；`src/backend/cbrowser/engine_artifacts.py:10` 文档字符串及 `scripts/run_gates.sh:213` 注释仍提及历史 `deploy.sh` / `Supervisor` / `API`（非功能行为，可由 `t0372` 文档/代码校准顺带清理）。
- 总体判断：Round 1 唯一 `minor` 文档过时项已彻底修复，全量 diff 相对 `4ec88799282fc9c5aa3caa828e2ced753cebe4c8` 无新增代码、安全、契约或规格合规缺陷，4 条 AC 经直接复验全部成立。
- 系统性 follow-up：已有 `t0372`（`refactor_core_hub_and_unify_agent_cli`）承接控制面文件拆分与全仓文档校准，无需重复立项。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对 `pyproject.toml:11-34` 仅声明 `core` / `zygote` / `gate` 三组并清除 `fastapi` / `pydantic` / `sqlalchemy` / `alembic` / `aiosqlite` / `argon2-cffi` / `pillow` / `jsonschema`，`uv.lock` 同步收敛至 48 个锁定包，`scripts/generate_requirements.sh:26-30` 仅导出三份清单且 `config/docker/single_core/Dockerfile.{core,zygote}` 与对应 `.dockerignore` 均从锁定清单安装；实测 `bash scripts/generate_requirements.sh --check` 与 `tests/unit/test_t034_dependency_lock.py` 全部通过。
- AC-0002：TICK-VALID，re_verified。核查 `config/docker/single_core/requirements.core.txt` 显式锁定 `cryptography==50.0.2` / `uvicorn==0.54.0` / `httpx==0.28.1` / `geoip2==5.3.0` / `websockets==17.4`、`requirements.zygote.txt` 锁定 `websockets==17.4`，全仓 AST 扫描 `src/backend/cbrowser/**/*.py` 确认运行时仅依赖标准库与 `core` 声明包（仅 `engine_artifacts.py:402-403` 在 `verify_wrapper_package` 中惰性导入仅由 `gate` 单测调用的 `cloakbrowser`）；重跑 `tests/unit/test_t0370_legacy_cleanup_and_deps.py` 通过，验证基于锁定清单的 `python -I` 隔离环境可正常执行控制面 CLI/ASGI、Ed25519 验签、`chrome_host_crypto` AES 解密及 `guest_daemon.encode_rgba_to_png`。
- AC-0003：TICK-VALID，re_verified。核查 `git diff --name-status 4ec88799282fc9c5aa3caa828e2ced753cebe4c8` 及剩余目录确认已删除 `compose.yaml`、`install.sh`、`config/caddy/`、4 组旧镜像目录、5 份 `schemas/{runtime,stream}/*.json`、26 个废弃/坏死脚本与 35 个后端旧模块；`DEFAULT_HTTPS_PORT = 56661` 收口 `src/backend/cbrowser/next_core/state_store.py:29` 并同步全部 6 处引用方，`scripts/import_mihomo_proxies.py:21` 默认 `DEFAULT_API_BASE` 改为 `http://127.0.0.1:56661` 并实测 `--dry-run` 正常；独立 AST 遍历 `src/backend/cbrowser/`、`scripts/` 与 `tests/` 确认零坏死内部或相对导入。
- AC-0004：TICK-VALID，re_verified。核对 `scripts/run_gates.sh`（已移除 `export_state_protocol.py`、`verify_image_packages_all`、`CBROWSER_E2E_UDP_BASE`、`CBROWSER_REQUIRE_REAL_ENGINE`）、`tests/e2e/conftest.py`、`tests/fixtures/e2e_env.py`、`scripts/check_gate_count.py:14`（`unit` 基线调整为 `400`）与 `docs/blueprint/testing.md:66`；实测 `npm --prefix src/frontend run check:api`、`design:lint`（0 error / 0 warning）、`design:check`、`npm --prefix src/frontend test`（109 文件 854 用例 >= 850）、`.repo_template/tests -m contract`（416 passed, 1 skipped / 417 collected >= 417）、全量 `tests/unit`（404 parallel + 1 serial = 405 passed >= 400）、`tests/integration`（22 passed >= 22）及 `tests/e2e --collect-only`（12 collected >= 7）全部通过。

coverage = 4 / 4

verdict: PASS
