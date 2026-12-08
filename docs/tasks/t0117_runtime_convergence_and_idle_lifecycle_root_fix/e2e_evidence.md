# t117 E2E 证据与排除范围

## 最终门禁

- 命令：`PYTEST_ADDOPTS="--deselect tests/e2e/test_supervisor_retry_e2e.py::test_supervisor_real_container_retry_e2e" CBROWSER_GATE_WORKERS=1 CBROWSER_RUN_E2E=1 scripts/run_gates.sh`
- evidence：`.scratch/gate_e2e_final16/manifest.json`
- run_id：`07437c2bf44549139ac9bd5a95de5d95`
- `all_passed=true`；E2E `67 passed, 48 deselected`，gate 114 cases。
- 唯一排除项：`test_supervisor_real_container_retry_e2e`，见 `docs/tasks/t0322_retry_backoff_e2e_host_timing/task.md`；主仓 main 旧镜像单跑同样失败（Strike 1 8.270s，容差 7s），不是 t117 回归。

## t117 专项真实栈

- 命令目标：`tests/e2e/test_t117_media_topology_recovery_e2e.py`
- 结果：2 passed（187.47s）
- 覆盖：Gateway 脱离、媒体网缺失、配置漂移；固定 IPAM/IPRange/Gateway IP；每个故障修复后 Viewer 请求到首帧 ≤20s；3 个健康 Viewer 中位数 ≤5s；每需求单 Stream；Browser PID 不变；IPC/X11/Pulse 挂载；3 次 idle_sleep→Viewer 唤醒中位数 ≤20s（用户 2026-12-01 确认，p189）。
