# Task review t0370（reviewer_focus: 测试）

- task：`t0370_retire_legacy_assets_and_unify_deps`
- spec：`docs/tasks/t0370_retire_legacy_assets_and_unify_deps/task.md`
- diff_anchor：`4ec88799282fc9c5aa3caa828e2ced753cebe4c8`
- target：`git diff 4ec88799282fc9c5aa3caa828e2ced753cebe4c8`
- round：1
- reviewed_at：2026-12-13T00:36:31+08:00

reviewed_scope: 724890630653e149

## Findings

### t0370_test_f0001 - AC-0002 自包含验证未在仅含锁定核心依赖的隔离虚拟环境中执行，黑名单 Guard 在全量门禁环境中存在假绿盲区

- 严重度：important
- 锚点：违反 `AC-0002`（「在仅安装锁定核心依赖、不借助宿主机全局环境的隔离虚拟环境中，单核控制面启动校验、引擎制品 Ed25519 签名验证与本机 Chrome AES 解密流程均可无缺失依赖报错正常执行」）及「测试策略」第 1 条
- 位置：`tests/unit/test_t0370_legacy_cleanup_and_deps.py:137-215`（`test_core_and_zygote_execution_self_contained_against_locked_requirements`）
- 问题：
    1. 该用例直接调用 `subprocess.run([sys.executable, "-c", probe_core])` 与 `probe_zygote`，运行在已安装 `scripts/gate-requirements.txt` 全部 45 个包（含 `pytest`、`docker`、`playwright`、`cloakbrowser`、`packaging`、`greenlet`、`pyee`、`typing_extensions` 等）的门禁虚拟环境中，既未新建仅安装 `config/docker/single_core/requirements.core.txt` / `requirements.zygote.txt` 的隔离虚拟环境，也未传入 `-I` 隔离外部路径，且完全未读取两份锁定清单文件。
    2. `Guard(importlib.abc.MetaPathFinder)` 仅使用静态 12 项黑名单 `blocked_for_core`（`zygote` 为 16 项 `blocked_for_zygote`）拦阻旧依赖，而非基于锁定清单的白名单：
        - 若从 `requirements.core.txt` 删去 `cryptography`、`cffi`、`pycparser`、`maxminddb`、`socksio` 等运行时或传递依赖，门禁环境仍自带这些包，该测试依旧通过（直到生产容器构建运行才报 `ModuleNotFoundError`）；
        - 若 `cbrowser.next_core`、`engine_artifacts` 或 `chrome_host_crypto` 意外引入了仅存在门禁环境中的包（如 `packaging`、`pytest`、`greenlet`、`pyee`、`typing_extensions`），或 `guest_daemon` 引入 `requests`/`aiohttp`/`anyio`/`pyyaml`（均不在 `requirements.zygote.txt` 中），黑名单均不拦截，导致假绿。
- 建议：
    - 将该测试改为真正按锁定清单隔离执行：优先基于本地 `uv` 缓存建立仅含 `requirements.core.txt` 与 `requirements.zygote.txt` 的独立临时 `venv` 并使用 `python -I` 运行核心/沙箱探针；或（在无完整离线轮子缓存的沙箱前提下）至少以 `python -I` 启动子进程并通过 `importlib.metadata` 从 `requirements.core.txt` 与 `requirements.zygote.txt` 动态解析允许分发模块集合，在 `MetaPathFinder` 中实施**严格白名单**拦截（仅允许 stdlib、`cbrowser` 与对应锁定清单真实拥有的模块），消除与锁定清单脱节的假绿盲区。

### t0370_test_f0002 - AST 导入守卫仍豁免已退役的 `PIL` 且通过 `find_spec` 回退接收任意 `pythonpath` 模块

- 严重度：important
- 锚点：违反 `AC-0001` / `AC-0003` 及「测试策略」第 2 条（静态 AST 校验全部 `scripts/*.py` 与 `src/backend/cbrowser/**/*.py` 无坏死导入）
- 位置：`tests/unit/test_t0370_legacy_cleanup_and_deps.py:98-134`（`test_all_surviving_scripts_and_backend_modules_parse_and_resolve_internal_imports`）
- 问题：
    1. 第 102 行 `allowed_third_party = gate_pkgs | {"PIL", "dotenv", "yaml"}` 仍硬编码豁免 `"PIL"`，但 `pillow` 已在本 task 中从 `pyproject.toml`、`requirements.core.txt` 与 `scripts/gate-requirements.txt` 全部删除且门禁环境中未安装 `PIL`。若任意存活源码或脚本残留 `import PIL` 或 `from PIL import Image`，该守卫直接放行并误报 PASS。
    2. 第 114 行 `importlib.util.find_spec(top) is not None` 回退会命中 `pyproject.toml` 配置的 `pythonpath = [".", "tests/fixtures", "src/backend"]` 及门禁 `site-packages` 中任意模块。例如若 `src/backend/cbrowser/` 内误引入 `tests/fixtures` 模块（如 `e2e_env`）或未声明的门禁期第三方库，测试同样会假绿（仅 `scripts/gate_evidence_manifest.py` 在 `try` 中按需导入 `tests/fixtures/e2e_env.py`，不应把 `tests/fixtures` 全局放行给生产后端代码）。
    3. 另外第 128-131 行处理相对导入时，若出现 `from . import missing_submod`（`node.module is None`），`base` 会退化为父包名从而仅检查父包存在性（当前仓内暂未命中该写法，属于解析边界缺陷）。
- 建议：
    - 从 `allowed_third_party` 中移除 `"PIL"`，对 `src/backend/cbrowser/` 去掉泛化的 `find_spec` 兜底（严格按标准库 + `cbrowser` 内部模块 + 声明的锁定依赖映射检查，仅对 `scripts/gate_evidence_manifest.py` 显式允许 `e2e_env`），并分别校验 `next_core` 业务运行路径不导入仅属 `gate` 组的包（如 `pytest`/`docker`/`playwright`）以及 `node.module is None` 的相对导入目标。

### t0370_test_f0003 - 测试函数命名与测试意图/断言内容脱节，且硬编码 `uvicorn` 具体版本号

- 严重度：minor
- 锚点：测试可维护性与契约习惯（命名误导 + 测试内硬编码三方库版本号）
- 位置：`tests/unit/test_t0370_legacy_cleanup_and_deps.py:171,218-222`
- 问题：
    1. 第 218 行测试命名为 `test_gate_docker_ignores_missing_requirements_when_legacy_files_absent`，但函数体内并未调用或测试 `scripts/gate_docker.py`，也未构造任何缺失文件或旧文件场景，仅断言 `requirements.core.txt` 与 `requirements.zygote.txt` 包含若干包名。
    2. 第 171 行 `assert uvicorn.__version__ == "0.54.0"` 在功能探针中硬编码具体第三方包版本号，后续 `uv.lock` 常规升级 `uvicorn` 时会产生非功能性误报。
- 建议：
    - 将第 218 行测试重命名为准确反映语义的名称（如 `test_single_core_and_zygote_requirement_exports_contain_expected_packages`），并移除第 171 行的硬编码版本号断言（锁文件版本一致性已由 `test_t034_dependency_lock.py` 与 `generate_requirements.sh --check` 守卫）。

## 结论

- 改测方向复核：未发现「迁就当前实现」的改测。逐一核对了全部 34 个删除的单测文件、10 个废弃 `tests/fixtures/*` 探针目录与 18 个修改的测试/夹具文件：
    - 删除的 34 个单测与夹具均专测已退役多容器架构（`auth`、`domain`、`fingerprint_verification`、`network_config`、`preview`、`secret_files`、`udp_mux`、`shared/{egress,fencing,profile_locks,state_protocol,viewer_grants,agent_credentials}`、`compose.yaml`、旧 `deploy.sh` / `db_*` / `caddy` / 探针脚本及 `api_runtime` SQLAlchemy/greenlet），其中 `test_t034_runtime_paths.py` 经核实实为校验 `api` 组 `sqlalchemy[asyncio]` 与 `config/docker/api_runtime/requirements.txt`，并非误删存活测试；
    - 修改的保留测试均为移除退役架构耦合同时保留现行单核有效断言（如 `test_next_core.py` 将 `test_step1_and_step6_offline_legacy_seal_and_lossless_migration` 拆留为 `test_cow_snapshot_preflight_disk_headroom`，`test_t123_managed_extension_icons_and_metadata.py` 保留扩展目录回填与图标校验，`test_evidence_redaction.py` 从 `gateway_probe.evidence` 迁至真实生产 `scripts/redact_evidence.py`，`test_t051_deploy_scripts.py` 保留 `check_font_sets` 全部 3 条用例，`test_t060_gate_wiring.py` 保留顺序变异可观测性预言机，`test_t028_image_identity.py` / `test_t044_e2e_prerequisites.py` / `test_e2e_prerequisites.py` / `test_t041_font_hygiene.py` / `test_t034_dependency_lock.py` / `test_t044_gate_contract.py` / `test_t051_generation_hygiene.py` / `test_t126_http_deploy_and_cookie_security.py` 均忠实切换到单核对象并保持失败封闭语义）。
- 本轮新发现：3 条（2 important, 1 minor）
- 未进表的提示：
    - `tests/unit/test_t044_gate_contract.py:42-45` 的 `exceptions` 集合仍列有此前已退役的两个 E2E 文件名（历史遗留，不影响当前失败封闭检查）；
    - `tests/unit/test_t0370_legacy_cleanup_and_deps.py:28-69` 仅枚举检查了部分已删脚本与 `shared/` 子文件；可通过断言 `cbrowser/shared` 与 `schemas/` 精确白名单进一步收紧防回流（扩展覆盖建议）；
    - `tests/unit/test_t034_dependency_lock.py` 已检验 `Dockerfile.{core,zygote}` 消费锁定清单，未顺带断言同名 `.dockerignore` 的 `!config/docker/single_core/requirements.*.txt` 放行规则（经人工 diff 核对两份 `.dockerignore` 均已正确放行）；
    - 真实容器重建与 `CBROWSER_RUN_E2E=1` 执行归属 `t0373`（符合 spec「有意不测」约定），本轮仅复验 `tests/e2e --collect-only` 收集 12 条用例通过。
- 总体判断：存在 2 条未解决的 `important` 测试缺陷（AC-0002 自包含隔离依赖测试未能真实隔离并按锁定清单白名单拦截，AST 守卫误保留已删 `PIL` 豁免与 `find_spec` 兜底），判 `FAIL`。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已独立运行 `scripts/generate_requirements.sh --check` 退出码 0、重跑 `tests/unit/test_t034_dependency_lock.py`（6/6 通过）与 `tests/unit/test_t044_gate_contract.py`（2/2 通过），并核对 `pyproject.toml`、`uv.lock`、`requirements.{core,zygote}.txt`、`scripts/gate-requirements.txt` 与两份单核 Dockerfile/dockerignore 一致无退役多服务或数据库迁移依赖。
- AC-0002：TICK-VOID，re_verified。虽然审查侧临时自建仅安装 `requirements.core.txt` / `requirements.zygote.txt` 的隔离 `uv venv`（`python -I`）证实运行时代码本身可执行通过，但仓内正式提交的自动化测试 `tests/unit/test_t0370_legacy_cleanup_and_deps.py::test_core_and_zygote_execution_self_contained_against_locked_requirements` 运行在包含全量 45 个 `gate` 依赖的当前解释器中且仅用 12 项黑名单过滤，不读取锁定清单也不能阻止非核心包偷渡，无法真实充当 AC-0002 的自动化回归门禁（见 `t0370_test_f0001`）。
- AC-0003：TICK-VALID，re_verified。已独立验证 `test_retired_legacy_modules_configs_scripts_and_schemas_are_absent`、`test_default_https_port_consolidated_in_next_core_and_mihomo_uses_plain_http` 及全量存活文件扫描，确认 61+ 项退役配置/脚本/Schema/后端模块与夹具已清除且 `import_mihomo_proxies.DEFAULT_API_BASE` 指向 `http://127.0.0.1:56661`，存活源码/脚本独立 AST 检查无坏死导入（但 `test_all_surviving_scripts_and_backend_modules_parse_and_resolve_internal_imports` 自身存在 `t0370_test_f0002` 豁免漏洞待修）。
- AC-0004：TICK-VALID，re_verified。已独立在工作树重跑 18 个核心/改写单测文件（121 passed）、全量 `tests/unit`（405 passed, 34 subtests）、`tests/integration`（22 passed）、`.repo_template/tests -m contract`（416 passed, 1 skipped = 417 cases）、`scripts/check_gate_count.py` 校验 JUnit（417/405/22 对照基线 417/400/22）、`tests/e2e --collect-only`（12 项）及前端 `check:api` / `test:types` 均通过，并核对证据目录 `manifest.json` 与 `frontend_test.log`（854 passed >= 850）及 `test_t060_gate_wiring.py` / `test_t028_run_gates_evidence.py` 的门禁秩序与失败封闭断言。

coverage = 4 / 4

verdict: FAIL

## Round 2 (2026-12-13T00:56:58+08:00)

- round：2
- reviewed_at：2026-12-13T00:56:58+08:00

reviewed_scope: a2a086d15bcd4236

## Findings

本轮零 finding。

## 结论

- 前轮 finding 复核：
    - `t0370_test_f0001`（important）：**已消除**。`tests/unit/test_t0370_legacy_cleanup_and_deps.py:58-101, 235-317` 已改由 `_build_allowlist_site_dir` 逐条读取 `config/docker/single_core/requirements.core.txt` 与 `requirements.zygote.txt` 构造仅含锁定分发包符号链接的隔离目录 `iso_core_site` / `iso_zygote_site`，子进程以 `python -I` 启动并从 `sys.path` 剔除宿主 `purelib`/`platlib` 后仅挂载隔离目录与 `src/backend`。经在 `python -I` 下独立查证：`importlib.metadata.distributions()` 在 core 隔离路径下仅见 31 个锁定分发包、在 zygote 隔离路径下仅见 `websockets`（1 个），全部 14 个 gate 专属包在隔离环境下抛出 `ModuleNotFoundError`，且真实执行了 `cli_main`、`create_asgi_app`、`engine_artifacts.verify_signed_manifest_ed25519`、`chrome_host_crypto._aes_cbc_decrypt_cryptography` 与 `guest_daemon` 导入校验。
    - `t0370_test_f0002`（important）：**已消除**。`tests/unit/test_t0370_legacy_cleanup_and_deps.py:39-55, 174-232` 已通过 `_distribution_top_levels` 从 `requirements.core.txt` 与 `scripts/gate-requirements.txt` 动态解析第三方顶层模块名，移除 `"PIL"` 豁免并显式断言 `"PIL" not in core_third_party and "PIL" not in gate_third_party`，移除泛化 `importlib.util.find_spec` 兜底（仅对 `scripts/gate_evidence_manifest.py` 显式放行 `e2e_env`、`src/backend` 严格限制为 stdlib + `core_third_party` + `cbrowser` 且仅 `engine_artifacts.py` 允许延迟导入 `cloakbrowser`），并修复 `node.module is None`（`from . import alias`）的相对导入子模块解析。
    - `t0370_test_f0003`（minor）：**已消除**。`tests/unit/test_t0370_legacy_cleanup_and_deps.py:319-323` 已重命名为 `test_locked_requirements_contain_core_and_zygote_runtime_packages` 与 assertions 一致；第 `274` 与 `313` 行已改为动态比对 `locked_core["uvicorn"]` 与 `locked_zygote["websockets"]`，`_build_allowlist_site_dir` 第 `69` 行逐包校验 `dist.version == expected_ver`，不再硬编码具体第三方版本号。
- 改测方向复核：无（Round 2 仅补强 `tests/unit/test_t0370_legacy_cleanup_and_deps.py` 自身隔离与 AST 守卫逻辑，未将既有测试预期改写为迁就实现）。
- 本轮新发现：0 条
- 未进表的提示：
    - `test_core_and_zygote_execution_self_contained_against_locked_requirements` 使用 `python -I`（未加 `-S`）时 `site.py` 会执行门禁 venv 的 `_virtualenv.pth`（仅挂载 `distutils`/`setuptools` 补丁，未暴露三方包）；后续如进一步加固，可附加 `-S` 或同时剔除 `site.getsitepackages()`，并在 `probe_core` / `probe_zygote` 顺带调用 `guest_daemon.encode_rgba_to_png` 与 `httpx`/`geoip2` 导入验证。
    - 真实容器重建与 `CBROWSER_RUN_E2E=1` 执行按 spec「有意不测」归属 `t0373`。
- 总体判断：Round 1 全部 3 条 finding 均经 diff 与独立执行复验消除，本轮无新增 finding，全部 4 条 AC 均 `TICK-VALID` 且独立复验通过，判 `PASS`。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已独立运行 `UV_OFFLINE=1 UV_NO_SYNC=1 bash scripts/generate_requirements.sh --check` 退出码 0，重跑 `tests/unit/test_t034_dependency_lock.py`（6/6 通过）、`tests/unit/test_t044_gate_contract.py`（2/2 通过）与 `tests/unit/test_t0370_legacy_cleanup_and_deps.py::test_locked_requirements_contain_core_and_zygote_runtime_packages`，确认锁定清单与单核 Dockerfile/dockerignore 一致且不含已退役依赖。
- AC-0002：TICK-VALID，re_verified。已重跑 `tests/unit/test_t0370_legacy_cleanup_and_deps.py::test_core_and_zygote_execution_self_contained_against_locked_requirements` 通过，并独立在 `python -I` 下复核 `_build_allowlist_site_dir` 仅符号链接锁定清单内的 31 个 core 包与 1 个 zygote 包（`websockets`）、14 个非核心 gate 包不可导入，且控制面启动校验、Ed25519 验签与 Chrome AES 解密均在隔离环境实际执行通过。
- AC-0003：TICK-VALID，re_verified。已重跑 `test_retired_legacy_modules_configs_scripts_and_schemas_are_absent`、`test_default_https_port_consolidated_in_next_core_and_mihomo_uses_plain_http` 与修复后的 `test_all_surviving_scripts_and_backend_modules_parse_and_resolve_internal_imports`（5/5 通过），确认退役编排/脚本/Schema/旧模块已删除、代理导入脚本默认指向 `http://127.0.0.1:56661`，且全仓存活脚本与后端模块按锁定清单和相对导入子模块严格 AST 校验无坏死导入。
- AC-0004：TICK-VALID，re_verified。已在工作树独立全量运行 `tests/unit`（405 passed, 34 subtests passed）、`tests/integration`（22 passed）、`.repo_template/tests -q -m contract`（416 passed, 1 skipped = 417 cases）、`tests/e2e --collect-only`（12 项）、前端 `check:api` / `test:types` / `design:lint` / `design:check`，并用 `scripts/check_gate_count.py` 校验 r3 证据目录 JUnit（417/405/22 对照基线 417/400/22）及核对 r3 证据 `manifest.json`（`all_passed: true`，含 `frontend_test` 854 passed 与 `frontend_build`）及 `test_t028_run_gates_evidence.py`（11/11 通过）。

coverage = 4 / 4

verdict: PASS
