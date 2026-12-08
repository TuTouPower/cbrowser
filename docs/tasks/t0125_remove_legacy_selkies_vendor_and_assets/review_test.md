# Task review t125（reviewer_focus: 测试）

- task：`t125_remove_legacy_selkies_vendor_and_assets`
- spec：`docs/tasks/t125_remove_legacy_selkies_vendor_and_assets/task.md`
- diff_anchor：`0f12cdacbdbae404ab3b7f1526bf4d427bd65c04`
- target：`git diff 0f12cdacbdbae404ab3b7f1526bf4d427bd65c04`
- round：1
- reviewed_at：2026-12-05T02:48:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：对因 Selkies 退役而移除或更新的旧测试断言（`test_frontend_build_wiring.py`、`test_e2e_prerequisites.py`、`test_t034_runtime_paths.py`、`test_t028_run_gates_evidence.py`）均在源码注释中写明了 `t125` 契约变更依据，且 `test_t028_run_gates_evidence.py` 继续完整保留 `environment.log` 凭据脱敏强断言。
- 总体判断：测试严格遵循 TDD 先红后绿，全面覆盖 `package.json` 脚本接线、遗留文件与依赖缺席契约、`verify_frontend_dist.py` 的全部分支失败封闭行为（缺失 `index.html`、缺失模块脚本、残留 `dist/selkies`、缺失设计 token、调色板泄漏、构建戳过期）及门禁前置/证据脱敏回归，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。运行 `tests/unit/test_frontend_build_wiring.py`（`test_package_build_eliminates_selkies_vendor_and_runs_dist_verification`、`test_retired_selkies_assets_scripts_and_dependencies_are_absent`）与真实 `npm run build` 离线构建验证通过。
- AC-0002：TICK-VALID，re_verified。运行 `tests/unit/test_frontend_build_wiring.py`（正例及 6 个反例失败封闭测试）与 `tests/unit/test_frontend_build_freshness.py` 全部通过。
- AC-0003：TICK-VALID，re_verified。运行 `tests/unit/test_t034_dependency_lock.py`、`tests/unit/test_e2e_prerequisites.py`、`tests/unit/test_t028_run_gates_evidence.py`、`npm run design:lint`、`npm run design:check`、`npm run test:types` 与 Vitest 套件（55 个文件 430 条用例）全部通过。
- AC-0004：TICK-VALID，re_verified。运行 `.repo_template/tests -m contract` 文档与任务契约测试通过，核对 `gate_verification.md` 与 `webrtc_remote_display.md` front matter `tasks` 已登记 `t125`。

coverage = 4 / 4

reviewed_scope: 115cea2ebd229a50

verdict: PASS
