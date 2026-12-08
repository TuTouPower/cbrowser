# Task review t125（reviewer_focus: 代码）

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
- 未进表的提示：无
- 总体判断：彻底移除了 `src/frontend/public/selkies/`（1,994 个 `jsdb` 手柄映射 JSON 静态文件）、`vite.selkies.config.ts`、前端遗留 Selkies iframe 适配代码、`config/selkies/`、`vendor_selkies_web.py` / `build_selkies_controlled.py` / `ensure_selkies_wheel_cache.py` 及 `pyproject.toml` / `uv.lock` 中无消费方的 `selkies` 依赖，并将 `scripts/verify_frontend_dist.py` 重构为纯离线原生 `dist/` 完整性、设计系统 CSS 语义类、构建新鲜度与禁止 `dist/selkies` 残留校验，同时保留了会话诊断面所需类型契约，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `src/frontend/package.json:10-16`、`src/frontend/src/features/browser-session/index.ts:1-2` 与工作树删除清单，`public/selkies/`、`vite.selkies.config.ts`、`config/selkies/`、Selkies 构建脚本与 iframe 适配源码均已彻底移除；实测 `npm run build --prefix src/frontend` 纯离线 402ms 完成，`dist/` 下无 `selkies/` 或 `jsdb`。
- AC-0002：TICK-VALID，re_verified。核验 `scripts/verify_frontend_dist.py:157-214`，独立校验 `dist/index.html`、模块脚本、JS/CSS 产物、`.bg-accent`/`--color-accent`/`--color-surface` 设计 token、默认调色板泄漏、`build-stamp.json` 新鲜度，并对残留 `dist/selkies` 目录失败封闭报错。
- AC-0003：TICK-VALID，re_verified。核验 `pyproject.toml:20-48`、`uv.lock`（`uv lock --check --offline` 通过）、`scripts/run_gates.sh:54-60,215-238`、`scripts/check_gate_count.py:12-18` 与 `tests/fixtures/e2e_prerequisites.py:123-185`，`selkies` 依赖与 `CBROWSER_SELKIES_WHEEL_CACHE` 检查均已移除，`generate_requirements.sh --check`、设计门禁与前后端单测全部通过。
- AC-0004：TICK-VALID，re_verified。核验 `AGENTS.md:3-11`、`docs/specs/gate_verification.md:4,51,58`、`docs/specs/webrtc_remote_display.md:4,10`、`docs/blueprint/frontend.md:37-38` 与 `docs/blueprint/testing.md:202,463`，文档描述已与单核原生 `CBSF/CBAU` 架构及新构建校验契约一致。

coverage = 4 / 4

reviewed_scope: 115cea2ebd229a50

verdict: PASS
