---
tid: "t0370"
slug: "retire_legacy_assets_and_unify_deps"
title: "清退旧多服务架构残留、统一依赖真源并重定门禁基线"
kind: "entry"
created_at: "2026-12-12T21:26:35+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0370_retire_legacy_assets_and_unify_deps"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "4ec88799282fc9c5aa3caa828e2ced753cebe4c8"
spec_source_sha: "7ca6e2df59d6eb67e9dce8db581ea664b3367f12"
depends_on: "t0376"
conflicts_with: ""
spec: "engine_upgrade_fingerprint_gate,gate_verification,profile_preview,release_deployment"
note: "依据 review_20261212_211536 清退全部废弃多服务代码/配置/脚本/死单测并统一锁定依赖，用户已授权重定门禁基线"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-12T21:26:35+08:00 | promoted: draft -> todo
- 已完成 `t0370` 全部历史多服务架构残留清退、唯一锁定依赖真源收敛及门禁基线重定：
    - 将 `pyproject.toml` 与 `uv.lock` 收敛为 `core` / `zygote` / `gate` 三组（补齐缺失的 `cryptography==50.0.2`，移除 `fastapi`/`pydantic`/`sqlalchemy`/`alembic`/`aiosqlite`/`argon2-cffi`/`pillow`/`jsonschema` 及废弃多服务分组）；更新 `scripts/generate_requirements.sh` 导出 `config/docker/single_core/requirements.{core,zygote}.txt` 与 `scripts/gate-requirements.txt`，并更新 `Dockerfile.{core,zygote}` 及对应 `.dockerignore` 从锁定清单安装依赖。
    - 将 `DEFAULT_HTTPS_PORT = 56661` 收口至 `src/backend/cbrowser/next_core/state_store.py` 并在 `next_core/__init__.py` 导出；删除 35 个零可达旧模块（`auth/`、`domain/`、`fingerprint_verification/`、`shared/` 11 模块与 7 个顶层旧模块）及离线 SQLite `next_core/migration_pipeline.py`；保留 `engine_artifacts.py`、`redact.py`、`extensions/manifest.py`、`font_sets/` 与 `shared/{atomic_write,endpoints,error_response}.py`。
    - 删除 `compose.yaml`、`install.sh`、`config/caddy/`、4 组废弃 `config/docker/*` 目录、5 份零消费 `schemas/{runtime,stream}/*.json` 与 26 个坏死/旧运维探针脚本（含 `cutover_clean_slate.py`、`deploy.sh`、`restore_point.py`、`verify_image_packages.py` 等）；修复 `scripts/import_mihomo_proxies.py` 默认 `DEFAULT_API_BASE` 为 `http://127.0.0.1:56661`。
    - 清理 `scripts/run_gates.sh` 与 `tests/e2e/conftest.py` / `tests/fixtures/e2e_env.py`（移除僵尸 `export_state_protocol.py`、`image_packages` 校验及 WebRTC UDP 端口基址分配）；删除 31 个纯旧架构单测文件、`policy_agent_test_support.py`、`tests/unit/data/t056_fresh_schema_before.txt` 与 8 个废弃 `tests/fixtures/*` 资产，更新 `test_t034_dependency_lock.py`、`test_t041_font_hygiene.py`、`test_t051_deploy_scripts.py`、`test_evidence_redaction.py`、`test_t028_*`、`test_t044_*`、`test_t060_*` 及 `test_next_core.py`/`test_t123_*`，新增 `tests/unit/test_t0370_legacy_cleanup_and_deps.py`，并将 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` `unit` 基线重定为实测活跃水位 `400`（实测 405）。
- Round 1 review 修复：更新 `docs/specs/profile_preview.md` 移除已删除的 `preview.py` 与 `Pillow` 引用（并在 front matter 登记 `t0370`）；重构 `tests/unit/test_t0370_legacy_cleanup_and_deps.py` 为按 `requirements.{core,zygote}.txt` 物化最小 allowlist `site-packages` 配合 `python -I` 隔离探针（动态读取锁定版本）、AST 守卫去除 `"PIL"` 与 `find_spec` 兜底并兼容相对导入，最后全量重跑 `scripts/run_gates.sh` 证据模式（`r3`，`all_passed: true`）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-13T00:36:31+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0370_code_f0001|minor|已修|已更新规约改引现行 `next_core/guest_daemon.py:encode_rgba_to_png` 并登记 `t0370`|`docs/specs/profile_preview.md:4-15`|
|t0370_test_f0001|important|已修|改由 `_build_allowlist_site_dir` 仅软链 `requirements.{core,zygote}.txt` 锁定包并配合 `python -I` 实测真实核心 CLI、ASGI、`engine_artifacts` 与 `chrome_host_crypto`|`tests/unit/test_t0370_legacy_cleanup_and_deps.py:58-316`|
|t0370_test_f0002|important|已修|移除 `"PIL"` 白名单与 `find_spec` 兜底，仅按 `requirements.{core,zygote}.txt` 与 `gate-requirements.txt` 严格解析顶层包，精确解析相对导入并仅对 `gate_evidence_manifest.py -> e2e_env` 放行|`tests/unit/test_t0370_legacy_cleanup_and_deps.py:174-231`|
|t0370_test_f0003|minor|已修|重命名为 `test_locked_requirements_contain_core_and_zygote_runtime_packages` 并从锁定清单动态读取版本断言|`tests/unit/test_t0370_legacy_cleanup_and_deps.py:274-323`|

### Round 2 (2026-12-13T00:56:58+08:00)

Round 2 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh` 证据模式（`.scratch/t0370_gate_evidence_r3/manifest.json`，`all_passed: true`）：`protocol_drift_check`（`npm run check:api`）、`requirements_check`（`generate_requirements.sh --check`）、`contract`（416 passed, 1 skipped / 417 cases >= 417）、`unit`（404 passed, 34 subtests passed + 1 serial passed / 405 cases >= 400）、`integration`（22 passed / 22 cases >= 22）、`design_lint`（0 error / 0 warning）、`design_check`、`frontend_test`（109/109 文件，854/854 用例 >= 850）与 `frontend_build` 全部 exit 0；`tests/e2e` 可收集 12 条（>= 7）。
- 黑盒：真实创建不带全局包隔离虚拟环境验证：1）`venv_core`（仅安装 `requirements.core.txt` 31 包）成功执行 `cbrowser.next_core.cli issue-automation-token`、`uvicorn` 监听真实回环 TCP 返回 `GET /api/v1/health` 200、`engine_artifacts.verify_signed_manifest_ed25519` Ed25519 验签及 `chrome_host_crypto._aes_cbc_decrypt_cryptography` AES 解密，确认 `fastapi`/`pydantic`/`sqlalchemy` 等均缺失且零报错；2）`venv_zygote`（仅安装 `requirements.zygote.txt` 1 包 `websockets`）成功导入 `cbrowser.next_core.guest_daemon`；3）`scripts/import_mihomo_proxies.py --dry-run` 正常解析并确认默认地址 `http://127.0.0.1:56661`；真实 Chromium `tests/e2e`（`test_t131_real_browser_ui_e2e.py`、`test_t132_real_browser_ime_e2e.py`、`test_t133_country_flag_font_e2e.py`）全部通过。
- review：`review_code`（`review_code.md` Round 2）与 `review_test`（`review_test.md` Round 2）双路均 PASS（`reviewed_scope: a2a086d15bcd4236`，Round 2 零 finding，4/4 AC 全部 `TICK-VALID`）。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 彻底清退旧多服务架构残留模块、编排、脚本、Schema 与废弃测试/夹具，将 `pyproject.toml` + `uv.lock` 收敛为 `core`/`zygote`/`gate` 三组单源锁定清单（补齐 `cryptography==50.0.2`），使两份单核 Dockerfile、隔离核心运行与门禁体系全量对齐并通过。

### 长期文档闭环

- 已在 `docs/specs/gate_verification.md`、`docs/specs/release_deployment.md`、`docs/specs/engine_upgrade_fingerprint_gate.md` 与 `docs/specs/profile_preview.md` 的 front matter `tasks` 中登记 `t0370`，并同步更新 `docs/blueprint/{testing,conventions,architecture}.md`。
