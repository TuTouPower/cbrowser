# Task spec

## 背景

- 现象：t045 两次完整门禁（`CBROWSER_RUN_E2E=1 scripts/run_gates.sh`）各出现 1 个「容器在用例运行中途消失」失败，用例与标识均不同：首轮 `test_stream_selkies_tokens_e2e.py::test_e2e_ac010_gateway_topology_runtime_in_secure_mode_with_chrome` 在用例末尾扫容器日志时 `containers.get("t007-stream-tokens-gw-d64d93c1-browser-...")` 报 `docker.errors.NotFound`；第二轮 `test_runtime_coordinator_e2e.py::test_runtime_coordinator_docker_e2e`（serial，单进程阶段）`inspect_container("24a9a4d04f69...")` 报 404。两轮 AC-0006 三个目标用例与 t019 均通过，但失败集合超出 t032 已登记基线。

- 影响：完整门禁 manifest `all_passed=false`；真实 Docker 拓扑用例在负载下持有旧容器引用即可能失败；E2E 失败集合超出 t019 基线。同类位点未穷尽（凡用例内跨较长时间持有容器名 / ID 的 E2E 都可能受影响）。

- 根因：**确切删除方未从现有日志确定，不得按「偶发竞态、重跑自愈」结案**。已逐一排除 t045 新增三条清理路径作为这两次失败的**直接**原因，证据：

    1. `scripts/gate_container_cleanup.py` 启动清理：唯一启动调用点在 `run_gates.sh` 的 `prepare_env` 之后、全部 suite 之前（E2E 容器尚未创建）；两轮主日志 `gate cleanup:` 仅出现 2 次（启动 + 退出），均为 `removed 0 containers, 0 networks`，E2E 运行期间无第三次调用。
    2. `EXIT` / `INT` / `TERM` trap 清理：主脚本退出才触发；实测 bash 后台子 shell（`backend_group &` / `frontend_group &`）不触发父脚本 `EXIT` trap；`gate cleanup:` 行数印证未在 E2E 中途执行。
    3. `SharedContainerStack.cleanup()`（前端 session E2E module 共享栈 teardown）：`test_frontend_session_e2e.py` 标 `serial`，在 `run_gate_suite` 串行 pytest 进程执行；首轮 ac010 在并行 pytest 进程（`-n 4 -m "not serial"`），两进程顺序执行、时间不重叠；共享栈 cleanup 走 `FrontendTopologyHarness.cleanup()` → `cleanup_prefixed_resources` 按 `com.cbrowser.prefix` label 精确匹配。
    4. `cleanup_prefixed_resources`（既有）：`gateway_probe/topology.py` 用 `filters={"label": f"com.cbrowser.prefix={prefix}"}` 加 `== prefix` 二次校验；ac010 的 prefix `t007-stream-tokens-gw-d64d93c1` 由 `secrets.token_hex(4)` 唯一生成，其它 worker 用例 prefix 各自随机，无法按 label 命中其容器。
        另：docker events 在首轮时间窗未保留（OrbStack 不持久化历史事件），首轮主日志已被第二轮覆盖，故无法直接读出删除方。**但已确认** `gate_container_cleanup.py` 原按名字前缀白名单匹配、不校验容器归属 label，若清理在 E2E 运行期间被调用会误删活动 worker 容器，属 t045 引入的确凿作用域缺陷，已加固。

- 测试缺口：原 `tests/unit/test_t045_gate_container_cleanup.py` 只覆盖名字前缀与生产容器保护，未覆盖「其它会话 / 活动 worker 容器」的归属判定；`cleanup_prefixed_resources` 删除容器时未记录调用方与 xdist worker，容器消失后无法归因。已补：① `gate_container_cleanup.py` 的 `select_cleanup_targets` 增加 `com.cbrowser.prefix` label 归属校验（名字命中但 label 属于其它会话不删），单测 `test_foreign_session_container_is_not_a_gate_leftover` / `test_gate_start_cleanup_never_targets_later_worker_containers`；② `cleanup_prefixed_resources` 增加删除诊断，按 `CBROWSER_E2E_DELETION_LOG`（由 `run_gates.sh` evidence 模式指向 `$EVIDENCE_DIR/container_deletions.jsonl`）逐条记录 `ts/action/container/label_prefix/cleanup_prefix/caller/worker`。

- 线索：首轮证据 `.scratch/t045_evidence_20261107_055516/logs/e2e.log`（ac010 traceback：用例 line 639 `containers.get`）；第二轮证据 `.scratch/t045_evidence_20261107_063228/logs/e2e.log`（runtime_coordinator traceback：`inspect_container` 404）。下轮门禁起读 `$EVIDENCE_DIR/container_deletions.jsonl`，按失败容器名 / ID 反查 `caller` 与 `label_prefix`；必要时订阅 `docker events`（destroy）并与诊断日志时间对齐。

- 第三轮门禁（`.scratch/t045_evidence_20261107_070309`）带诊断日志复核：`container_deletions.jsonl` 共 96 条删除，`label_prefix == cleanup_prefix` 全部一致（0 mismatch）、0 生产容器删除、19 个独立 prefix、worker 分布正常；`gate cleanup:` 仍仅启动 / 退出各 1 次且 `removed 0`。**未发现任何跨 worker / 跨会话误删证据，本轮未复现容器消失**。该轮 E2E 2 失败为 `test_control_handoff_e2e`（`Bind for 127.0.0.1:35001 failed: port is already allocated`）与 `t019` 首帧 3.36s（已登记基线），均非容器消失。端口冲突已由 t045 从根因修复：`GatewayTopologyHarness` 宿主端口改 OS 动态分配（`bind(0)` + 进程内唯一），脱离 `CBROWSER_E2E_HTTP_BASE` 固定段与 worker 争用；补 `tests/unit/test_t045_e2e_host_port_allocation.py` 防回归（未标 serial 的 E2E 不得固定宿主端口）。前两轮的容器消失（首轮 ac010、二轮 runtime_coordinator）无诊断日志，确切删除方仍未确定。

- 第 4 轮门禁（`.scratch/t045_evidence_20261107_075316`）：诊断日志 91 条删除归属一致、0 生产容器删除；未出现「容器在用例运行中途消失」类失败——本轮失败为 Supervisor 8005 动态宿主端口无响应 / 502 Bad Gateway、teardown `container_remove(caddy): APIError`（daemon 拒删，与「消失」相反）。容器消失确切删除方仍未确定，继续保留观察项。

- 第 5 次复现（t038 第 1 轮门禁 `.scratch/t038_evidence_20261107_111126`，2026-11-07）：`test_runtime_coordinator_docker_e2e` 再次 `docker.errors.NotFound`（容器 ID `555ce8aeb066...`），与 t037、t045 第 2 轮**同用例同类症状**，属**本缺陷复现**，不得写成环境波动。本轮首次带删除诊断日志：`container_deletions.jsonl` 共 100 条（`2026-11-07T03:11:57`–`03:30:48` 覆盖整个 E2E 运行期），逐条 `label_prefix == cleanup_prefix`、均为各用例自身 teardown；**按失败容器 ID 与用例 prefix `t007-be-coord-*` 检索均无记录** → 删除方**不是** `cleanup_prefixed_resources`（该诊断的唯一覆盖路径）。`gate cleanup:` 仍仅启动（`removed 0`）与退出（`removed 1 containers, 1 networks`，用例结束后）各 1 次，运行期未执行门禁清理脚本。docker events 在本轮时间窗未保留（OrbStack 不持久化），无法直接读出删除方。

- 缩小后的排查范围（下一步）：① `test_runtime_coordinator_e2e.py` **自建 finally 清理**（`:450-556` 用 `client.containers.list` + `c.remove(force=True, v=True)`，**不经过** `cleanup_prefixed_resources`，诊断日志天然不覆盖）——若异常路径提前进入 teardown 或按 label 误列，可能删掉仍在用的容器；② Supervisor runtime reconcile 按 `com.cbrowser.prefix` label 重建 / 替换容器（产品行为）；③ 容器 `--rm` 退出后 daemon 自动删除；④ 其它不经过 `cleanup_prefixed_resources` 的删除路径。建议在该用例自建清理与 Supervisor 删除动作上加同一套结构化诊断，或让该用例容器改走统一 harness 以纳入现有诊断；并在复现轮订阅 `docker events --filter event=destroy` 与诊断日志时间对齐。t038 的改动（前端代理库 UI + `test_proxy_library_e2e.py`）不创建 / 删除 `t007-be-coord` 容器，排除 t038 引入。

- 第 6 次复现（t039 第 1 轮完整门禁 `.scratch/t039_evidence_20261107_163009`，2026-11-07）：`test_runtime_coordinator_docker_e2e` 再次 `docker.errors.NotFound: 404 ... containers/7fd41018b438b2d2f63f3cd019f2bc92e70265f051b33880f247fe3a00576993/json: No such container`（junit `tests.e2e.test_runtime_coordinator_e2e` failure message，容器 ID `7fd41018b438...`），与 t037 / t045 第 2 轮 / t038 第 1、2 轮**同用例同类症状**。本轮带删除诊断日志 `container_deletions.jsonl` 共 103 条（覆盖整个 E2E 运行期），按失败容器 ID 与用例 prefix `t007-be-coord*` 检索均 **0 命中**，且无 `com.cbrowser.prefix` 归属异常的删除记录 → 删除方不是 `cleanup_prefixed_resources`（该诊断唯一覆盖路径）。`gate cleanup:` 仅启动 / 退出各 1 次 `removed 0`。对照：t038 第 3 轮（finish 依据）与 t045 finish 轮同用例 PASS（未复现），t038 第 1/2 轮复现；docker events 在本轮时间窗未保留（OrbStack 不持久化）。t039 改动（前端会话页重建 / E2E 选择器 / 全局颜色门禁 / 构建校验）不创建、不删除 `t007-be-coord` 容器，排除 t039 引入。缩小后的排查范围仍为：用例自建 finally 清理 / Supervisor reconcile / daemon `--rm`，需在这些路径加诊断或订阅 docker events 对齐时间。

- 迁移来源：原 p051
