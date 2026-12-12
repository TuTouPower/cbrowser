# Task review t0378（reviewer_focus: 测试）

- task：`t0378_container_data_cutover_and_redeploy_rebased`
- spec：`docs/tasks/t0378_container_data_cutover_and_redeploy_rebased/task.md`
- diff_anchor：`b967bf5408848481db3366de5d673a153aeba991`
- target：`git diff b967bf5408848481db3366de5d673a153aeba991`
- round：1
- reviewed_at：2026-12-13T03:28:15+08:00

reviewed_scope: 4765a4b9fd578b58

## Findings

### t0378_test_f0001 - `docs/handoff.md` 与 `progress.md` 将 `e2e` 并行与串行子阶段计数对调

- 严重度：minor
- 锚点：测试报告与门禁日志对账一致性（非阻断文档描述偏差；不影响 `AC-0003` 12/12 全通过事实）
- 位置：`docs/handoff.md:25`、`docs/tasks/t0378_container_data_cutover_and_redeploy_rebased/progress.md:55`
- 问题：`docs/handoff.md:25` 与 `progress.md:55` 将 `e2e` 套件记录为「`1 passed serial（6.39s）+ 11 passed parallel（24.52s）`」；但核对 `scripts/run_gates.sh:72-75` 执行顺序（先 `-m "not serial" -n 4` 并行阶段，再 `-m "serial" -n 0` 串行阶段）、`tests/e2e/*.py` 中的 `pytest.mark.serial` 标记（仅 `tests/e2e/test_p192_real_browser_ui_e2e.py` 未标 `serial`，其余 11 个用例均标为 `serial`）及 `<repo>/.scratch/t0378_gate_evidence_e2e_r2/logs/e2e.log:18-21` 与 `junit/e2e.xml`，实际执行结果为 **1 passed parallel（6.39s）+ 11 passed serial（24.52s）**，两处文字将 `serial` 与 `parallel` 对调。
- 建议：将 `docs/handoff.md:25` 与 `docs/tasks/t0378_container_data_cutover_and_redeploy_rebased/progress.md:55` 修正为 `1 passed parallel（6.39s）+ 11 passed serial（24.52s）`。

## 结论

- 改测方向复核：无（本 task 无测试改动；`git diff b967bf5408848481db3366de5d673a153aeba991` 仅修改 `docs/handoff.md`、`docs/specs/release_deployment.md` 及当前 task 的 `progress.md` / `task.md`，无新增/修改/删除测试文件及未跟踪交付文件）
- 本轮新发现：1 条（0 blocking / 1 minor）
- 未进表的提示：1）`~/.local/bin/cbrowser-agent` 当前为指向主仓缺失路径 `<repo>/.venv/bin/cbrowser-agent` 的悬空软链，Worktree 内通过 `PYTHONPATH=src/backend python -m cbrowser.agent_executor.cli status` 可正常直连线上 `127.0.0.1:56661` 并返回 11 环境 / 173 代理 / 0 分组 / 2 恢复点；`docs/handoff.md:30` 已如实提示合入 `main` 后需运行 `uv tool install --reinstall --editable .` 重装全局入口。2）`docs/handoff.md:14` 记述「保有在线 CoW 恢复点 `rp-1797100426624-4f6c2875`」，线上 `/api/v1/restore-points` 实查实际保留 2 个恢复点（`rp-1797100426624-4f6c2875` 与 `rp-1796813695561-5b7701a9`），存于 `/data/storage/snapshots/`，并非存放在 `state_checkpoint.json` 键内。3）真实 Zygote 沙箱内 PulseAudio `CBAU` 采集目前由单测 `tests/unit/test_p193_remote_audio_stream.py` 覆盖，真实浏览器 E2E `tests/e2e/test_p192_real_browser_ui_e2e.py` 中 `CBAU` 数据包来自 `SimulatedDesktopBackend`，而实机 `#1` 验收未单独记录 `WS /stream/{pid}/audio` 实流抓包。
- 总体判断：本 task 无测试改动且不存在未解决 blocking finding（4 条 `[deploy]` AC 均已核验成立，全部 10 个门禁套件及 12/12 `e2e` 用例与最新双镜像摘要一致，仅存在 1 处 `minor` 报告文字对调），测试视角判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立进入 `<repo>/config/deploy/backups/pre_t0373_20261213/` 验证目录权限 `0700`、6 个卷归档权限 `0600`、`shasum -a 256 -c SHA256SUMS` 全部 6 项 `OK`、全部 6 个 `.tar.gz` 经 `tar -tzf`/`tar -xOzf` 解包可读且 `state_checkpoint.json` 含 11 环境/173 代理、`docs/handoff.md` 已留存旧双镜像不可变摘要与可恢复性结论（旧 `:2.0.0` 标签已被新镜像覆盖无法对旧镜像再执行 `docker image inspect`）。
- AC-0002：TICK-VALID，re_verified。独立核验 `docker image inspect` 确认 `cbrowser-core:2.0.0`（`sha256:9a06eb859a5518f168b847015133545c50c3fe84fddeb40e834cd18efd711b64`）与 `cbrowser-zygote:2.0.0`（`sha256:29f36564c5df137e4fb21f9fb079a9f15b4c2bb60052974983e34d4687dd8e49`）全部 `.py` 与 `/app/static/*` 与 worktree `b967bf54` 零字节差异；`curl -fsS http://127.0.0.1:56661/api/v1/health` 返回 `status="ok"`；线上 `/data/auth/admin_sessions.json` 保留 2 条会话且以现有口令文件 `POST /api/v1/auth/login` 返回 200；只读对账线上 API 与冷备一致保留 11 环境（展示编号 `[1, 2, 84, 87, 88, 89, 90, 91, 94, 95, 96]`）、0 分组、173 代理、2 字体集、2 受管扩展、0 导入绑定及 2 个恢复点，且 `settings` 已剥离 `allow_lan_access`。
- AC-0003：TICK-VALID，trust_prior。独立核查 `<repo>/.scratch/t0378_gate_evidence_e2e_r2/manifest.json`（`all_passed: true`、`cleanup_exit_code: 0`、`image_identity` 匹配线上双镜像）、`logs/*.log` 与 `junit/*.xml` 确认 10 套件全部通过（`contract` 416 passed/1 skipped、`unit` 412+34+1、`integration` 22、`frontend_test` 106 文件 842、`e2e` 12/12），并在只读前提下复测 `python -m cbrowser.agent_executor.cli status` 返回 `ok`、验证 `cbrowser-zygote:2.0.0` 无 `fastapi`/`httpx`/`uvicorn`、核查 `/data/state/state_wal.jsonl` `seq 3471..3488` 的代理测速/#1 启停/自动化令牌审计记录；未重跑耗时 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 或在生产环境写操作启停 `#1` 执行 `cbrowser-agent run` 与实流音频采集，该部分依赖 `t0378_gate_evidence_e2e_r2` 与 `progress.md` 实机记录。
- AC-0004：TICK-VALID，re_verified。独立核查 `/Applications/CBrowser.app`、`~/Applications/CBrowser.app` 及主仓与 worktree 的 `dist_native/`、`src/frontend/dist-clean-slate/`、`config/deploy/releases/`、`config/deploy/release_pointer.json` 均不存在；`docker ps -a` 确认 `cbrowser-core` 与宿主机其余容器运行态不受影响，`cbrowser-data` `/data/engine-cache` 完整保留且 `pre_t0373_20261213/` 冷备校验全绿。

coverage = 3 / 4

verdict: PASS

## Round 2 (2026-12-13T03:31:55+08:00)

- round：2
- reviewed_at：2026-12-13T03:31:55+08:00

reviewed_scope: e4fde08185c54ff2

### Findings

无（本轮零新发现）

### 结论

- 前轮 finding 复核：`t0378_test_f0001` **已消除**。经 `git diff b967bf5408848481db3366de5d673a153aeba991` 核实，`docs/handoff.md:25` 与 `docs/tasks/t0378_container_data_cutover_and_redeploy_rebased/progress.md:53` 均已修正为 `1 passed parallel（6.39s）+ 11 passed serial（24.52s）`（`progress.md:40-44` Round 1 处置表已记账 `已修`）；同时 `docs/handoff.md:14` 已补充准确表述「`/data/storage/snapshots/` 保有 2 个在线 CoW 恢复点（含 `rp-1797100426624-4f6c2875`）」，全增量文档零开发者本机家目录路径泄漏。
- 改测方向复核：无（本 task 无测试改动）
- 本轮新发现：0 条
- 未进表的提示：宿主机 `~/.local/bin/cbrowser-agent` 悬空软链与真实 Zygote `CBAU` 覆盖边界说明同 Round 1（无新增范围外问题）。
- 总体判断：Round 1 唯一 `minor` finding（`t0378_test_f0001`）已实证修复，Round 2 零新发现，全部 4 条 `[deploy]` AC 仍成立，测试视角判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。沿用 Round 1 独立实测证据（`<repo>/config/deploy/backups/pre_t0373_20261213/` 权限 `0700`/`0600`、`shasum -a 256 -c SHA256SUMS` 6/6 `OK`、`tar -tzf`/`tar -xOzf` 解包可读、旧双镜像不可变摘要与可恢复性结论已留存 `docs/handoff.md`）；Round 2 diff 未触及冷备或旧镜像记录。
- AC-0002：TICK-VALID，re_verified。沿用 Round 1 独立实测证据（`cbrowser-core:2.0.0` `sha256:9a06eb85...` 与 `cbrowser-zygote:2.0.0` `sha256:29f36564...` 与 worktree 零字节差异、`/api/v1/health` 返回 `ok`、`admin_sessions.json` 保留 2 条会话且口令登录 200、11/0/173/2/2/0/2 线上对账一致且 `settings` 剥离 `allow_lan_access`）；Round 2 仅同步修正 `docs/handoff.md:14` 恢复点路径表述。
- AC-0003：TICK-VALID，trust_prior。独立核查 `<repo>/.scratch/t0378_gate_evidence_e2e_r2/manifest.json`（`all_passed: true`、`cleanup_exit_code: 0`）、`logs/*.log`、`junit/*.xml`（10 套件及 12/12 `e2e` 全通过）、只读 `cbrowser.agent_executor.cli status` 返回 `ok`、Zygote 零重依赖隔离与 `/data/state/state_wal.jsonl` `seq 3471..3488` 审计记录，且 Round 2 已核实 `docs/handoff.md:25` 与 `progress.md:53` 的并串行计数描述与 `logs/e2e.log:18-21` 一致；完整 `CBROWSER_RUN_E2E=1` 重跑与写操作启停 `#1` 仍依赖门禁与实机记录。
- AC-0004：TICK-VALID，re_verified。沿用 Round 1 独立实测证据（`/Applications/CBrowser.app`、`~/Applications/CBrowser.app`、`dist_native/`、`src/frontend/dist-clean-slate/`、`config/deploy/releases/` 与 `release_pointer.json` 均不存在，`docker ps -a` 无关容器正常、`cbrowser-data` 与冷备完整）；Round 2 diff 未引入任何残留产物。

coverage = 3 / 4

verdict: PASS
