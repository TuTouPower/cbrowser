---
tid: "t0378"
slug: "container_data_cutover_and_redeploy_rebased"
title: "容器存量数据冷备迁移、双镜像重建切换与本机桌面卸载验收（含 t0377 修复重开）"
kind: "entry"
created_at: "2026-12-13T03:15:06+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0378_container_data_cutover_and_redeploy_rebased"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "b967bf5408848481db3366de5d673a153aeba991"
spec_source_sha: "b967bf5408848481db3366de5d673a153aeba991"
depends_on: "t0370,t0371,t0372,t0376,t0377"
conflicts_with: ""
spec: "release_deployment"
note: "方案 A 等价接替 t0373：基于已含 t0370-t0372 与 t0377 修复的最新 main 完成双镜像重建上线、CBROWSER_RUN_E2E=1 全绿验收与交接收尾"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 冷备完整性核查（AC-0001）：确认旧双镜像 ID（`cbrowser-core:2.0.0`=`sha256:f93cfc21fecfe0c500b5464e29aa63438937d3ab3a980ed6cd1d70253d1f57f0`、`cbrowser-zygote:2.0.0`=`sha256:69873f5e1c11d679e74f9774063c307e40615707c61dfa09abf7a39d7fa4d4f0`）与 `<repo>/config/deploy/backups/pre_t0373_20261213/` 6 卷离线归档（`state`/`auth`/`storage`/`vault`/`artifacts`/`imports`）通过 `shasum -a 256 -c SHA256SUMS`（全部 `OK`）且此前已抽检解包完整（`state_checkpoint.json`、`state_wal.jsonl`、`admin_sessions.json` 等完整可读）。
- 基于最新 `main` 重建与切换上线（AC-0002）：在 `../cbrowser_t0378` 构建前端 `dist`（通过 `verify:dist`）并以 `Dockerfile.core`/`Dockerfile.zygote` 重建最新镜像（`cbrowser-core:2.0.0`=`sha256:9a06eb859a5518f168b847015133545c50c3fe84fddeb40e834cd18efd711b64`、`cbrowser-zygote:2.0.0`=`sha256:29f36564c5df137e4fb21f9fb079a9f15b4c2bb60052974983e34d4687dd8e49`），经 `compose.core.yaml` 优雅重启后 `/api/v1/health` 返回 `ok`，存量 11 环境 / 0 分组 / 173 代理 / 2 字体集 / 2 扩展 / 0 导入绑定及清理后系统设置（已移除 `allow_lan_access`）与在线恢复点 `rp-1797100426624-4f6c2875` 全部零丢失。
- 实机全链路验收与全量 E2E 门禁（AC-0003 / AC-0004）：实机启动 `#1`（`prf_3674abad89c9`）验证 `WS /stream/{pid}/surface` `CBSF` 帧、PNG 截图（43470B）、`table inet cbrowser_egress` `nftables`、代理测速、`cbrowser-agent` CLI（`status` + `run` 受控 CDP `new_page`/`wait_for`/`extract`/`cleanup`）及 Zygote 零 `fastapi`/`httpx`/`uvicorn` 隔离后正常停机；核查 `/Applications/CBrowser.app`、`~/Applications/CBrowser.app`、`dist_native/`、`src/frontend/dist-clean-slate/`、`config/deploy/releases/` 与 `release_pointer.json` 均不存在且宿主机其它容器均正常；完成 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 全量 10 套件通过（12/12 E2E 全绿）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-13T03:28:15+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0378_test_f0001|minor|已修|更正 docs/handoff.md 与 progress.md 中 e2e 并行与串行子阶段计数标签|docs/handoff.md:25|

### Round 2 (2026-12-13T03:33:16+08:00)

Round 2 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 证据模式（`<repo>/.scratch/t0378_gate_evidence_e2e_r2/manifest.json`，`all_passed: true`，`cleanup_exit_code: 0`）：`protocol_drift_check`、`requirements_check`、`design_lint`、`design_check`、`frontend_build` 全 `exit_code=0`；`contract` 416 passed / 1 skipped（417 cases >= 417）、`unit` 412 passed + 34 subtests + 1 serial（413 cases >= 400）、`integration` 22 passed（22 cases >= 22）、`frontend_test` 106 文件 842 passed（>= 835）。
- 黑盒：1）同次 `CBROWSER_RUN_E2E=1` `e2e` 套件（注入最新双镜像 digest 及 `CBROWSER_RUNTIME_{ENGINE,GEOIP}_CACHE`）12 / 12 全部通过（1 passed parallel in 6.39s + 11 passed serial in 24.52s >= 7）；2）宿主机实机运行栈验证 11/173/0/2/2 数据对账、#1 `CBSF` 流、43470B PNG 预览、`nftables`、代理测速、`cbrowser-agent status` 与 `run` CDP 往返及停机清理、冷备 `SHA256SUMS` 6/6 `OK`、遗留桌面路径全清理与 `docker ps` 无关容器零影响。
- review：`review_code`（`review_code.md` Round 2）与 `review_test`（`review_test.md` Round 2）双路均 PASS（`reviewed_scope: e4fde08185c54ff2`，全部 4 条 `[deploy]` AC 均为 `TICK-VALID`；Round 1 唯一 `minor` 发现 `t0378_test_f0001` 已修复并经 Round 2 核验，Round 2 零新 finding）。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 基于已含 `t0376`/`t0370`–`t0372`/`t0377` 的最新 `main` 重建生产前后端与双运行镜像并完成无损切换上线、全量真实容器/Chromium `CBROWSER_RUN_E2E=1` 10 套件全绿验收、`docs/handoff.md` 与 `docs/specs/release_deployment.md` 更新及冷备/桌面残留核查闭环。

### 长期文档闭环

- 已更新 [`docs/handoff.md`](../../handoff.md) 记录最终上线分支、`head_commit` 基线、冷备校验路径占位与最新双镜像摘要；已在 `docs/specs/release_deployment.md` front matter `tasks` 登记 `t0378`。
