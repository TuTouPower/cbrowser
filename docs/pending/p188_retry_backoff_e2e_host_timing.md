---
pid: "p188"
slug: "retry_backoff_e2e_host_timing"
status: "closed"
resolution: "obsolete"
reason: "用户确认关闭：属本机 Docker/Chrome 冷启动计时基线问题，不作为代码缺陷继续跟踪"
---
# p188 Supervisor retry E2E 的容器创建时延在本机超过容差

- 现象：`tests/e2e/test_supervisor_retry_e2e.py::test_supervisor_real_container_retry_e2e` 在本机稳定失败：Strike 1 容器创建相对 durable backoff 起点为 8.27–8.89s，Strike 2 为 20.6–26.8s，超过测试容差 `target + max(5.0, target*0.5)`；主仓 main 代码与既有镜像同样失败，证明不是 t117 引入。
- 影响：完整 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 无法取得 `all_passed`，阻断 t117 AC-008 的整链 E2E 证据；影响所有依赖完整 E2E 的验收，不影响生产重试/退避语义本身（DB durable deadline 未被重置）。同类位点：仅该用例的容器创建耗时断言。
- 根因：测试把「DB durable backoff deadline 到 Docker 容器 Created」的直接差值当作固定窗口，未扣除本机 Chrome/容器创建的真实冷启动开销；本机创建耗时 8s+，Strike 2 更深。主仓 main 使用旧镜像单跑同样 8.27s 失败，排除 t117 生命周期改动；分类为 E2E 宿主计时基线缺陷。
- 测试缺口：既有用例只验证 deadline 不被重置，却把重启后的容器创建耗时计入同一窗口；应在真实栈证明 durable deadline 后单独断言创建耗时，或把创建开销排除出 backoff 窗口。需在 main 与本分支各跑一次形成对照。
- 线索：`/tmp/t117_retry_main.log`（main 基线，8.270s 失败）、`/tmp/t117_retry9.log`（t117，8.890s 失败）、`.scratch/gate_e2e_final8/logs/e2e.log`（完整 E2E，20.623s 失败）；单跑命令见同一日志头部 environment。
- 处理：resolution=obsolete；reason=用户确认关闭：属本机 Docker/Chrome 冷启动计时基线问题，不作为代码缺陷继续跟踪
