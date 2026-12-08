# Task review t134（reviewer_focus: 通用）

- task：`t134_e2e_suite_alignment_and_retire_legacy_openapi`
- spec：`docs/tasks/t134_e2e_suite_alignment_and_retire_legacy_openapi/task.md`
- diff_anchor：`54ce743452e04cad595660f83c4d71ea94e9d053`
- target：`git diff 54ce743452e04cad595660f83c4d71ea94e9d053`
- round：1
- reviewed_at：2026-12-06T15:45:13+08:00

reviewed_scope: ab1ef9a49a360a70

## Findings

### t0134_gen_f0001 - 默认 HTTP 与 `--tls-dir` 容器用例将 `docker run` 置于 `try` 之外，端口抢占失败时可能遗留 `Created` 态容器

- 严重度：minor
- 锚点：测试异常清理健壮性（`_free_tcp_port()` 释放套接字后至 `docker run -d` 绑定宿主机端口间的窗口若发生并发端口占用，`docker create` 成功但 `start` 失败抛出 `CalledProcessError` 会绕过后续 `finally` 的 `docker rm -f`）
- 位置：`tests/e2e/test_clean_slate_container_e2e.py:247-280`、`tests/e2e/test_clean_slate_container_e2e.py:361-398`
- 问题：`test_single_core_default_http_container_serves_api_spa_and_sse` 与新增 `test_single_core_tls_dir_container_serves_https_and_secure_cookies` 在 `try:` 块之前执行 `subprocess.run(["docker", "run", "-d", "--rm", "--name", cname, ...], check=True)`；Docker `--rm` 仅对已启动后退出的容器生效，若守护进程在 `start` 阶段因端口冲突报错退出则不会进入 `finally` 执行强制删除（同文件第 627 行与第 795 行均已将 `docker run` 置于 `try:` 块内）。
- 建议：将上述两处 `try:` 前移至 `subprocess.run(["docker", "run", ...])` 之前，使创建即失败的路径同样受 `finally: docker rm -f` 兜底。

### t0134_gen_f0002 - 回环代理探测容器用例迁移至默认 HTTP 后残留未使用的 `ssl_ctx` 局部变量与过期模块头注释

- 严重度：minor
- 锚点：测试代码整洁度与注释一致性（Ruff `F841` 未使用局部变量及模块级文档描述滞后）
- 位置：`tests/e2e/test_clean_slate_container_e2e.py:13-14`、`tests/e2e/test_clean_slate_container_e2e.py:672-674`、`tests/e2e/test_clean_slate_container_e2e.py:690`
- 问题：`test_single_core_container_loopback_proxy_probe_reaches_host_gateway_over_default_http` 将控制面 `origin` 切换为明文 `http://` 后，第 672-674 行仍构造但从未引用 `ssl_ctx` 局部变量，第 690 行 `httpx.Client` 仍保留对 `http://` 无效的 `verify=False`（对比第 782/797/829 行已清理），且模块顶部 docstring 第 13-14 行仍只描述旧的单一 HTTPS 容器。
- 建议：删除第 672-674 行未使用的 `ssl_ctx` 与第 690 行冗余的 `verify=False`，并同步更新模块顶部 docstring 第 4 项以反映默认 HTTP 与可选 `--tls-dir` HTTPS 双路径覆盖。

## 结论

- 本轮新发现：2 条（均为 minor，0 条 critical / important）
- 未进表的提示：`tests/e2e/test_clean_slate_container_e2e.py` 当前共 834 行，后续若继续扩展容器端到端用例可按控制面与沙箱职责拆分子文件；此外范围外的 `src/frontend/src/features/browser-session/SessionPage.tsx:129-138` 中 `handleSnapshotChange` 短路条件仅比对数据字段而未比对 `cur.toggleAudio === snap.toggleAudio`，若多窗模式下移除某窗格后在同一 `UnifiedWorkbench` 实例内再次选回且命中未变更的 React Query 缓存引用，旧窗格回调引用可能被保留。
- 总体判断：`SessionPane` 改用 `useLayoutEffect` 在渲染提交期向父级工作台同步快照，从根因消除顶栏静音按钮跨帧旧值残留；容器与真实浏览器 E2E 套件全面对齐单核默认 HTTP、`/data/auth` 隔离挂载及可选 `--tls-dir` HTTPS 契约，并按 TDD 铁律完整替换失效旧测试且清理已退役内部 OpenAPI 产物；全部 3 条 AC 经独立重跑全量门禁与 12 条真实容器/浏览器 E2E 复验通过，仅有 2 条非阻断 minor 建议，判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `src/frontend/src/features/browser-session/session_pane.tsx:226-250` 提交期 `useLayoutEffect` 快照同步实现，并独立重跑 Vitest（含 `src/frontend/src/features/browser-session/t134_audio_toggle_sync.test.tsx` 基于真实 `SessionPage` + `flushSync` 的未排空被动 effect 同帧断言，104 文件 / 816 用例全绿）与真实无头 Chromium 端到端用例 `tests/e2e/test_p192_real_browser_ui_e2e.py`（验证即时 `get_attribute` 与 Playwright `expect(audio_btn).to_have_attribute("aria-pressed", ...)` 在 `"false" -> "true" -> "false"` 切换中零跨帧残留稳定通过）。
- AC-0002：TICK-VALID，re_verified。在 `CBROWSER_RUN_E2E=1`、`CBROWSER_E2E_REQUIRED=1` 与真实 `cbrowser-core` / `cbrowser-zygote` `sha256` 镜像摘要下独立重跑 `tests/e2e/test_clean_slate_container_e2e.py` 全部 7 条容器用例（只读默认 HTTP 容器 + `/data/auth` 登录写盘、显式 `--tls-dir` HTTPS 容器与 `Secure` Cookie、容器内回环代理 `host.docker.internal` 探测、跨容器 `c1 -> c2 -> c3` 会话保持与登出吊销、Zygote 字体隔离与 X11 `CBSF` 抓帧、`nftables` 原子阻断及 `DockerSandboxBackend` 实时流）全部通过，且前后核对 `docker ps -a` 与 `docker network ls` 确认零残留测试容器或网桥、宿主机生产容器未受触碰。
- AC-0003：TICK-VALID，re_verified。确认 `schemas/openapi/cbrowser_internal.json` 与 `scripts/export_openapi.py` 已移除、`schemas/openapi/cbrowser_v1.json` 保持未改，独立重跑 `export_state_protocol.py --check`、`npm run check:api`、`generate_requirements.sh --check`、模板 `contract`（393 passed）、后端 `unit`（603 passed，含 `test_frontend_build_wiring.py`、`test_a30_build_wiring_suite.py` 与 `test_repo_hygiene.py`）、`integration`（10 passed）、`design:lint`、`design:check`、`test:types`、前端 Vitest（816 passed）、`verify_frontend_dist.py --check-freshness` 及 `tests/e2e/` 全部 5 文件 12 条用例（`12 passed, 0 skipped, 0 failed`）全部通过。

coverage = 3 / 3

verdict: PASS

## Round 2 (2026-12-06T16:02:15+08:00)

reviewed_scope: eb9801ecdbd9a945

### Findings

无

### 结论

- 前轮 finding 复核：
    - `t0134_gen_f0001`（minor）：**已消除**。`tests/e2e/test_clean_slate_container_e2e.py:248-340` 与 `tests/e2e/test_clean_slate_container_e2e.py:362-429` 已将 `try:` 前移包裹 `subprocess.run(["docker", "run", "-d", "--rm", "--name", cname, ...])`，即使守护进程在 `start` 阶段因并发端口冲突报错也会进入 `finally` 执行 `docker rm -f` 兜底清理。
    - `t0134_gen_f0002`（minor）：**已消除**。`tests/e2e/test_clean_slate_container_e2e.py:673-688` 已删除未使用的 `ssl_ctx` 局部变量与明文 `http://` `httpx.Client` 上冗余的 `verify=False`，且顶部模块头注释 `tests/e2e/test_clean_slate_container_e2e.py:13-15` 已同步更新为覆盖默认 HTTP 与显式 `--tls-dir` HTTPS（`Secure` Cookie）双路径。
- 本轮新发现：0 条
- 未进表的提示：无新增提示（Round 1 范围外观察维持不变）
- 总体判断：前轮全部 2 条 minor 建议均已彻底修复且未引入新问题，重新独立运行 `tests/e2e/test_clean_slate_container_e2e.py` 全量 7 条真实容器用例零失败通过、零残留容器或网桥，全部 3 条 AC 持续成立，判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查本轮相对 Round 1 未改动 `src/frontend/src/features/browser-session/session_pane.tsx`、`src/frontend/src/features/browser-session/t134_audio_toggle_sync.test.tsx` 与 `tests/e2e/test_p192_real_browser_ui_e2e.py`，结合 Round 1 独立重跑的全量 Vitest（104 文件 / 816 用例）与真实无头 Chromium `test_p192_real_browser_ui_e2e.py` 通过结果，确认工作台静音切换同帧 `aria-pressed` 同步契约完整成立。
- AC-0002：TICK-VALID，re_verified。针对本轮修订后的 `tests/e2e/test_clean_slate_container_e2e.py`，在 `CBROWSER_RUN_E2E=1`、`CBROWSER_E2E_REQUIRED=1` 与真实 `cbrowser-core` / `cbrowser-zygote` `sha256` 镜像摘要下再次独立重跑全部 7 条容器端到端用例（`7 passed in 12.59s`），并核对运行后 `docker ps -a` 与 `docker network ls` 确认零残留容器或测试网桥、宿主机生产实例未受影响。
- AC-0003：TICK-VALID，re_verified。确认 `schemas/openapi/cbrowser_internal.json` 与 `scripts/export_openapi.py` 保持清退、`schemas/openapi/cbrowser_v1.json` 保持未改，结合本轮修改文件容器 E2E 重验、路径卫生单测 `tests/unit/test_repo_hygiene.py` 及 Round 1 全量契约/单元/集成/前端/设计系统/E2E 复验结果，全部门禁零失败通过。

coverage = 3 / 3

verdict: PASS
