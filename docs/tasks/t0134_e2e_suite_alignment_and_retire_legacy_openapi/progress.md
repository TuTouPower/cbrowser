---
tid: "t0134"
slug: "e2e_suite_alignment_and_retire_legacy_openapi"
title: "对齐容器与真实浏览器 E2E 套件契约并清退遗留内部 OpenAPI 产物"
kind: "entry"
created_at: "2026-12-06T14:50:33+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0134_e2e_suite_alignment_and_retire_legacy_openapi"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "54ce743452e04cad595660f83c4d71ea94e9d053"
spec_source_sha: "54ce743452e04cad595660f83c4d71ea94e9d053"
depends_on: ""
conflicts_with: ""
spec: "gate_verification,release_deployment"
note: "来源 p207 + p208 + p209：修复 SessionPane 静音快照跨帧延迟与 test_p192 断言、对齐 test_clean_slate_container_e2e 默认 HTTP 与 /data/auth 挂载、清退已退役的 cbrowser_internal.json 与 export_openapi.py"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- **TDD 先行建红**：新增 `src/frontend/src/features/browser-session/t134_audio_toggle_sync.test.tsx`（以未 mock 的真实 `useBrowserSession` + `SessionPane` + `SessionPage` 在 `flushSync` 同步提交阶段复现 `aria-pressed` 首帧滞后为 `"false"`），并在 `tests/unit/test_frontend_build_wiring.py`（配合 `tests/unit/test_a30_build_wiring_suite.py` 按 `AGENTS.md` 铁律更新审定用例集合）新增退役内部 OpenAPI 产物防回流断言。
- **`p207` 根因修复与断言加固**：将 `src/frontend/src/features/browser-session/session_pane.tsx` 的 `onSnapshotChange` 同步由被动 `useEffect` 收敛为提交期 `useLayoutEffect`（配合 `SessionPage.handleSnapshotChange` 逐字段相等短路），使顶栏静音按钮在浏览器绘制前同一帧完成 `aria-pressed` 切换；同步在 `tests/e2e/test_p192_real_browser_ui_e2e.py` 增加 Playwright `expect(audio_btn).to_have_attribute(...)` 契约校验，并将画布键鼠输入等待条件修正为等待 `{"pointer_down", "pointer_up", "key_down", "key_up"}` 四类事件到齐（避免 `pointer_move` 占满 `len == 4` 提前退出循环）。
- **`p208` 容器 E2E 契约对齐**：按 `AGENTS.md` 测试铁律在 `tests/e2e/test_clean_slate_container_e2e.py` 整体移除 3 条陈旧容器测试方法并替换为对齐现行单核契约的 4 条真实容器测试（只读默认 HTTP 容器 + `/data/auth` 登录写盘、显式 `--tls-dir` HTTPS 容器及 `Secure` Cookie、默认 HTTP 容器 + `certifi/cacert.pem` 只读挂载下的 `host.docker.internal` 回环代理探测、复用原生 `ENTRYPOINT` 的跨容器重建会话持久化与登出吊销），全集 `tests/e2e` 共 12 条用例 `12 passed, 0 skipped`。
- **`p209` 退役产物清理**：从仓库移除 `schemas/openapi/cbrowser_internal.json` 与 `scripts/export_openapi.py`，保留唯一公开契约 `schemas/openapi/cbrowser_v1.json` 与 `npm run check:api` 防漂移门禁。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-06T15:45:13+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0134_gen_f0001|minor|已修|将默认 HTTP 与 `--tls-dir` HTTPS 容器用例的 `try:` 前移包裹 `docker run -d`，确保极端端口抢占启动失败路径同样受 `finally: docker rm -f` 兜底|tests/e2e/test_clean_slate_container_e2e.py:248-429|
|t0134_gen_f0002|minor|已修|删除回环代理探测默认 HTTP 容器用例中未使用的 `ssl_ctx` 与冗余 `verify=False`，并同步更新模块头注释为覆盖默认 HTTP 与显式 `--tls-dir` HTTPS 双路径|tests/e2e/test_clean_slate_container_e2e.py:13-15,673-688|

### Round 2 (2026-12-06T16:02:15+08:00)

Round 2 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh` 全绿（`protocol_drift_check`、`requirements_check`、`contract` 394 条、`unit` 603 条、`integration` 10 条、`design:lint` 0 error / 0 warning、`design:check`、`frontend_test` 104 文件 816 条、`frontend_build` + `verify:dist` 全部通过）
- 黑盒：开启 `CBROWSER_RUN_E2E=1` 与 `CBROWSER_E2E_REQUIRED=1` 基于真实 `cbrowser-core:2.0.0` / `cbrowser-zygote:2.0.0` `sha256` 镜像与真实无头 Chromium 运行 `tests/e2e/` 全集共 5 个测试文件 12 条用例全部通过（`12 passed, 0 skipped, 0 failed`），运行后核对宿主机零残留测试容器或网桥
- review：`single` 级独立通用评审（[`review_general.md`](review_general.md)）Round 1 检出 2 条 minor 全部修复闭环，Round 2 复审 0 新发现，`verdict: PASS`（`reviewed_scope: eb9801ecdbd9a945`，`coverage = 3 / 3`）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 将 `SessionPane` 向 `SessionPage` 的实时快照回传由被动 `useEffect` 收敛为提交期 `useLayoutEffect`，根因消除顶栏音频静音切换按钮的跨帧旧属性残留，并加固 `test_p192_real_browser_ui_e2e.py` 输入事件集合等待与 `expect(locator).to_have_attribute` 契约断言（闭环 `p207`）。
- 按现行单核默认 HTTP、`/data/auth` 独立会话卷挂载、可选 `--tls-dir` HTTPS 及 `certifi` 探针证书挂载契约更新 `test_clean_slate_container_e2e.py`，使 `tests/e2e/` 全集 12 条用例 100% 绿灯闭环（闭环 `p208`）。
- 彻底清退已退役无消费方的 `schemas/openapi/cbrowser_internal.json` 与 `scripts/export_openapi.py` 并建立单测防回流守卫（闭环 `p209`）。
- 无遗留待办或 follow-up。

### 长期文档闭环

- 已在 `docs/specs/gate_verification.md` 与 `docs/specs/release_deployment.md` 的 front matter `tasks` 清单登记 `t134`。
