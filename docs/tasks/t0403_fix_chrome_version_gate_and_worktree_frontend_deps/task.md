# Task spec

## 背景

- 现象：`scripts/run_gates.sh` 的 integration 套件在宿主机 Chrome 升至 159.0.8154.59 后恒为 24 passed / 1 failed，整门禁无法绿；task worktree 内 `src/frontend/node_modules` 缺失时 design/frontend 五套件亦无法复验。
- 影响：全部 task 的收尾门禁可信度（无关失败掩盖真回归）；worktree 实施者须借主仓环境跑前端门禁。
- 根因：`tests/integration/test_t0352_chrome_exporter_e2e.py:480` 硬编码 `chrome_version.startswith("158.")`，把宿主机真机 Chrome 版本钉死为构建时版本（环境漂移误判，非产品缺陷）；`.worktreeinclude` 未登记 `src/frontend/node_modules`，`run-begin` 不软链/不安装前端依赖。已扫同类：仅此一处版本号前缀硬编码（t0402 Round 1 test review 与独立重跑双证）。
- 测试缺口：版本断言应改为结构化校验（格式/主版本与子进程实际版本一致性）而非前缀钉版，并加宿主机版本无关的夹具路径；前端门禁衔接需在 worktree 环境声明或 gates 前置安装中明确（`npm ci` 已验证可行，9s）。
- 线索：`.scratch/gate_evidence_t0402/logs/integration.log`（cbrowser_t0402 worktree，2026-12-15 重跑留档）。
