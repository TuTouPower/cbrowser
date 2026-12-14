---
tid: "t0125"
slug: "remove_legacy_selkies_vendor_and_assets"
title: "彻底清理单核架构不再使用的 Selkies 前端资源、jsdb 与构建校验链"
kind: "entry"
created_at: "2026-12-05T02:31:11+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0125_remove_legacy_selkies_vendor_and_assets"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "0f12cdacbdbae404ab3b7f1526bf4d427bd65c04"
spec_source_sha: "0f12cdacbdbae404ab3b7f1526bf4d427bd65c04"
depends_on: ""
conflicts_with: ""
spec: "gate_verification,webrtc_remote_display"
note: "来源 p201：彻底清理遗留 Selkies 前端静态资源、1994 个 jsdb JSON、vendor/wheel 脚本、未使用依赖与过时测试文档"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 按 TDD 先红后绿更新 `tests/unit/test_frontend_build_wiring.py`，在实施前确认 8 项新契约断言红灯，随后完成清理并全绿通过。
- 彻底移除 `src/frontend/public/selkies/`（含 1,994 个 `jsdb` 手柄映射 JSON 静态文件，约 10 MB）、`vite.selkies.config.ts`、前端遗留 Selkies iframe 适配代码（`selkies_adapter_entry.ts`、`selkies_profile_id.ts`、`adapter.ts`、`viewer_context.ts` 及对应旧单测）、`config/selkies/`、`scripts/vendor_selkies_web.py`、`scripts/build_selkies_controlled.py`、`scripts/ensure_selkies_wheel_cache.py` 及旧 Selkies E2E/单测夹具。
- 重构 `src/frontend/package.json` 与 `scripts/verify_frontend_dist.py` 为纯离线原生前端产物校验（入口 HTML、JS/CSS 资产、设计系统语义类、构建新鲜度及禁止 `dist/selkies` 残留），从 `pyproject.toml` 与 `uv.lock` 可达性裁剪移除无消费方的 `selkies` 及其独占传递依赖，并更新 `scripts/run_gates.sh`、`AGENTS.md`、`docs/specs/gate_verification.md`、`docs/specs/webrtc_remote_display.md`、`docs/blueprint/frontend.md` 与 `docs/blueprint/testing.md`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T02:48:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`uv lock --check --offline`、`bash scripts/generate_requirements.sh --check`、`pytest tests/unit/test_frontend_build_wiring.py tests/unit/test_frontend_build_freshness.py tests/unit/test_e2e_prerequisites.py tests/unit/test_t034_dependency_lock.py tests/unit/test_t028_run_gates_evidence.py`、`npm run design:lint`、`npm run design:check`、`npm run test:types`、Vitest 单测及 `npm run build`（含 `verify:dist`）全部通过
- 黑盒：实测离线执行 `npm run build --prefix src/frontend` 在无 `.scratch/selkies_wheels` 下 402ms 构建成功，`dist/` 仅含原生前端资产且 `verify_frontend_dist.py --check-freshness` 校验通过
- review：`review_code.md` PASS，`review_test.md` PASS（Round 1）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 彻底清理单核架构不再使用的 Selkies 前端静态目录（含 1,994 个 `jsdb` 手柄映射 JSON / 约 10 MB）、`vite.selkies.config.ts`、遗留 iframe 适配层、Selkies vendor/wheel 构建脚本、`pyproject.toml`/`uv.lock` 中的 `selkies` 依赖及过时测试与文档，收敛为纯离线原生前端构建与产物校验链。

### 长期文档闭环

- specs_index: `docs/specs/gate_verification.md` 与 `docs/specs/webrtc_remote_display.md` front matter `tasks` 均已登记 `t125`，并同步更新 `AGENTS.md`、`docs/blueprint/frontend.md` 与 `docs/blueprint/testing.md`。
