# 项目交接记录（Handoff）

- 更新时间：2026-12-13T03:22:00+08:00
- 当前分支：`t0378_container_data_cutover_and_redeploy_rebased`（基于已合入 `t0376`/`t0370`–`t0372` 与 `t0377` 的 `main` 提交 `b967bf54`；待用户批准后经 `task.py integrate t0378` 合入 `main`）
- 交出时基线 `head_commit`：`b967bf54`（`t0378` 正式收尾 commit 由 `task.py finish t0378` 生成并随分支待合）

## 本轮已完成工作摘要

1. **全链架构精简与控制面收口已合入 `main`（`84d6b488`、`409c537b`）**：
    - `t0376`（macOS 桌面应用退役与文档迁移）、`t0370`（旧多服务资产清理与 `requirements.{core,zygote}.txt` 最小化统一）、`t0371`（前端并行原型与 `SettingsPage` 裁剪，共享 `fontSetDisplayName.ts`）、`t0372`（`next_core` 模块拆解、Guest 零重依赖隔离与 `cbrowser-agent` / `chrome-import` 统一 CLI 收口）已完整合并回 `main`。
    - `t0377`（`RollingNumber` 在真实浏览器下由 `relative inline-block` 同步渲染 `.sr-only` 轻 DOM 文本并对 `<number-flow-react>` 设 `aria-hidden="true"`）已在 `main` 直修落地，修复真实 Chromium 诊断计数 `innerText` 为空问题。
2. **最终冷备完整性核对、新双镜像切换上线与本机残留清理（`t0378`）**：
    - **升级前冷备与可回退基线**：旧双镜像不可变 ID 记录为 `cbrowser-core:2.0.0`=`sha256:f93cfc21fecfe0c500b5464e29aa63438937d3ab3a980ed6cd1d70253d1f57f0`、`cbrowser-zygote:2.0.0`=`sha256:69873f5e1c11d679e74f9774063c307e40615707c61dfa09abf7a39d7fa4d4f0`；全部 6 个业务命名卷离线归档位于 `<repo>/config/deploy/backups/pre_t0373_20261213/`（目录 `0700`、归档 `0600`：`state` 25K、`auth` 2.9K、`storage` 2.4G、`vault` 793M、`artifacts` 16K、`imports` 13M），`shasum -a 256 -c SHA256SUMS` 全数 `OK` 且已验证归档解包完整性。
    - **最新双镜像重建与数据无损接管**：基于 `t0378`（最新 `main`）重新构建前端与双镜像，`cbrowser-core:2.0.0`=`sha256:9a06eb859a5518f168b847015133545c50c3fe84fddeb40e834cd18efd711b64`、`cbrowser-zygote:2.0.0`=`sha256:29f36564c5df137e4fb21f9fb079a9f15b4c2bb60052974983e34d4687dd8e49`；经 `compose.core.yaml` 启动后 `GET /api/v1/health` 正常（`status="ok"`），存量 `11` 环境（展示编号 1–96 一致）、`0` 分组、`173` 代理、`2` 字体集、`2` 受管扩展、`0` 导入绑定与管理员会话 100% 保留，`state_checkpoint.json` 已剥离废弃桌面字段，且 `/data/storage/snapshots/` 保有 2 个在线 CoW 恢复点（含 `rp-1797100426624-4f6c2875`）。
    - **实机全链路验证与遗留清理**：在 live `cbrowser-core` + `#1` 沙箱完成 `WS /stream/{pid}/surface`（`CBSF`）、桌面截图 PNG（43470B）、`table inet cbrowser_egress` `nftables`、代理测速、`cbrowser-agent` CLI（`status` + `run` 受控 CDP）及 Zygote 零重依赖隔离验证并正常回收沙箱；宿主机 `/Applications/CBrowser.app`、`dist_native/`、`src/frontend/dist-clean-slate/`、`config/deploy/releases/` 与 `release_pointer.json` 均已清理，无关宿主机容器正常运行且外部 `cbrowser-data` 未受影响。

## 当前工作区与门禁状态

- `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`（证据清单 `<repo>/.scratch/t0378_gate_evidence_e2e_r2/manifest.json`，`all_passed: true`，`cleanup_exit_code: 0`）：
    - `protocol_drift_check`、`requirements_check`、`design_lint`、`design_check`、`frontend_build` 全部 `exit_code=0`；
    - `contract`：416 passed, 1 skipped（417 cases >= 417）；
    - `unit`：412 passed, 34 subtests passed + 1 serial（413 cases >= 400）；
    - `integration`：22 passed（22 cases >= 22）；
    - `frontend_test`：106 files, 842 passed（>= 835）；
    - `e2e`（真实 Docker 双镜像 + 真实 Chromium）：1 passed parallel（6.39s）+ 11 passed serial（24.52s），合计 **12 / 12 passed**（>= 7）。

## 下一步建议

1. 经用户确认执行 `/task-integrate t0378` 将 `t0378_container_data_cutover_and_redeploy_rebased` 合入 `main`。
2. 如需在宿主机直接执行全局 `cbrowser-agent` 命令，合入 `main` 后在仓库根目录运行 `uv tool install --reinstall --editable .`。
