# Task review t0378（reviewer_focus: 代码）

- task：`t0378_container_data_cutover_and_redeploy_rebased`
- spec：`docs/tasks/t0378_container_data_cutover_and_redeploy_rebased/task.md`
- diff_anchor：`b967bf5408848481db3366de5d673a153aeba991`
- target：`git diff b967bf5408848481db3366de5d673a153aeba991`
- round：1
- reviewed_at：2026-12-13T03:27:44+08:00

reviewed_scope: 4765a4b9fd578b58

## Findings

无

## 结论

- 本轮新发现：0 条
- 未进表的提示：
    1. 文件过大与圈复杂度：本 task diff 仅修改 `docs/handoff.md`、`docs/specs/release_deployment.md` 及 `task.md`/`progress.md` 四份 Markdown 文档，无源码/配置新增或修改，不触发文件行数与圈复杂度阈值。
    2. 范围外观察：`docs/specs/release_deployment.md` 第 28 行既有的命名卷枚举仍写为 `state、auth、storage、vault、artifacts、runtime`，未列出 `compose.core.yaml` 实际挂载的 `imports` 卷（本 task 仅更新该 spec front matter 的 `tasks` 清单，`docs/handoff.md` 已准确覆盖全部 6 个业务卷）。
    3. 宿主机工具观察：`~/.local/bin/cbrowser-agent` 符号链接当前指向未就绪的主仓 `.venv/bin/cbrowser-agent`，属未 merge 前的正常宿主机过渡态；`docs/handoff.md`「下一步建议」第 2 条已给出合入 `main` 后执行 `uv tool install --reinstall --editable .` 的收尾指引。
- 总体判断：交付内容严格限定在上线交接文档与 spec 登记，无源码越界改动、路径泄漏或代际违规；独立复核冷备完整性、在线双镜像与源码/前端产物字节一致性、健康状态、存量数据无损接管及本机遗留清理均满足契约，判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立实测 `<repo>/config/deploy/backups/pre_t0373_20261213/` 权限为 `0700`/`0600`，6 个业务卷归档通过 `shasum -a 256 -c SHA256SUMS`（全部 `OK`），`tar -tzf`/`gzip -t` 校验可读且备份内 `state_checkpoint.json` 含 11 环境 / 173 代理，旧双镜像 ID 与抽检结论已留存 `docs/handoff.md`（注：覆盖重建前旧镜像的原始 ID 字符串本身依据交接记录）。
- AC-0002：TICK-VALID，re_verified。独立核验运行中 `cbrowser-core:2.0.0`（`sha256:9a06eb85...`）与 `cbrowser-zygote:2.0.0`（`sha256:29f36564...`）内前端静态包及后端/沙箱模块（`index-BxlZJNg2.js`、`asgi_app.py`、`control_server.py`、`guest_daemon.py`、`linux_sandbox_driver.py`、`cdp_rpc.py`、`sandbox_types.py`）与工作区 `b967bf54` 逐字节 SHA-256 一致；`GET /api/v1/health` 返回 `ok`（`seq=3488`）；`cbrowser.agent_executor.cli status` 返回 `authenticated: true`；只读比对运行态与冷备确认 11 环境（展示编号 1–96）、0 分组、173 代理、2 字体集、2 受管扩展、0 导入绑定、管理员会话文件及 `rp-1797100426624-4f6c2875` 完整保留，且 `allow_lan_access` 已从 `settings` 剥离。
- AC-0003：TICK-VALID，trust_prior。独立验证了 `cbrowser.agent_executor.cli status` 实机连通、`cbrowser-zygote:2.0.0` 零 `fastapi`/`httpx`/`uvicorn` 依赖隔离、`cbrowser-core` 容器日志中 `#1`（`prf_3674abad89c9`）启动/surface WebSocket/preview/proxy probe/automation CDP/停机请求链，以及 `<repo>/.scratch/t0378_gate_evidence_e2e_r2/manifest.json` 与分套件日志（10 套件 `all_passed: true`、`cleanup_exit_code: 0`、12/12 `e2e` 通过且镜像 digest 吻合）；完整 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 与实机 `#1` 的 `CBSF`/`CBAU`/`nftables`/`cbrowser-agent run` CDP 往返未由本 reviewer 独立重跑，依赖上述门禁证据与容器日志。
- AC-0004：TICK-VALID，re_verified。独立核查 `/Applications/CBrowser.app`、`~/Applications/CBrowser.app`、主仓及 worktree 下的 `dist_native`、`src/frontend/dist-clean-slate`、`config/deploy/releases`、`config/deploy/release_pointer.json` 均不存在，且 `cbrowser-core` 运行健康、冷备目录完整、`cbrowser-data` 卷保留、`mihomo-proxy`/`kkmail-*`/`workbuddy*`/`haiwa` 等无关容器均正常运行。

coverage = 3 / 4

verdict: PASS

## Round 2 (2026-12-13T03:32:00+08:00)

- diff_anchor：`b967bf5408848481db3366de5d673a153aeba991`
- target：`git diff b967bf5408848481db3366de5d673a153aeba991`
- round：2
- reviewed_at：2026-12-13T03:32:00+08:00

reviewed_scope: e4fde08185c54ff2

### Findings

无

### 结论

- 前轮 finding 复核：Round 1 本路零 finding；已复核 `docs/handoff.md` 第 14、25 行与 `progress.md` 第 40–44、53 行针对 `t0378_test_f0001` 的修复（更正为 `1 passed parallel（6.39s）+ 11 passed serial（24.52s）`，与 `scripts/run_gates.sh` 两阶段执行顺序及 `e2e.log` 吻合；补充 `/data/storage/snapshots/` 保有 2 个在线 CoW 恢复点含 `rp-1797100426624-4f6c2875`），未引入格式错误、路径泄漏或代际违规（`test_repo_hygiene.py` 与 `test_t051_generation_hygiene.py` 11/11 通过、`md_format.py --check` 通过）。
- 本轮新发现：0 条
- 未进表的提示：同 Round 1（无源码变更，`docs/specs/release_deployment.md` 第 28 行既有卷枚举与 `~/.local/bin/cbrowser-agent` 过渡态提示保持不变）。
- 总体判断：Round 2 复核文档更新准确完整，零路径泄漏且门禁/格式校验通过，判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。沿用 Round 1 实测并复核更新后的 `docs/handoff.md`：`<repo>/config/deploy/backups/pre_t0373_20261213/` 权限 `0700`/`0600`、6 卷 `shasum -a 256 -c SHA256SUMS` 全 `OK`、`tar -tzf`/`gzip -t` 可读与旧镜像 ID 留存一致。
- AC-0002：TICK-VALID，re_verified。复核 `docs/handoff.md` 第 14 行已明确 `/data/storage/snapshots/` 含 2 个在线 CoW 恢复点（含 `rp-1797100426624-4f6c2875`），与 Round 1 实机校验的运行态双镜像、健康状态、`11` 环境（1–96）/`0` 分组/`173` 代理/`2` 字体集/`2` 扩展/`0` 导入绑定、会话及剥离 `allow_lan_access` 一致。
- AC-0003：TICK-VALID，trust_prior。复核 `docs/handoff.md` 第 25 行及 `progress.md` 第 53 行已更正为 `1 passed parallel（6.39s）+ 11 passed serial（24.52s）`，与 `scripts/run_gates.sh`、`e2e.log` 及 `manifest.json` 完全一致；完整 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 与实机 `#1` 的 `CBSF`/`CBAU`/`nftables`/`cbrowser-agent run` CDP 往返仍依赖既有门禁证据与容器日志。
- AC-0004：TICK-VALID，re_verified。沿用 Round 1 实机核查结果，`/Applications/CBrowser.app`、`~/Applications/CBrowser.app`、`dist_native/`、`src/frontend/dist-clean-slate/`、`config/deploy/releases/` 与 `release_pointer.json` 均不存在，冷备、容器运行态与宿主机其余容器均未受影响。

coverage = 3 / 4

verdict: PASS
