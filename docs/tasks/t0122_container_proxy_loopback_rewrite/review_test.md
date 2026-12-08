# Task review t122（reviewer_focus: 测试）

- task：`t122_container_proxy_loopback_rewrite`
- spec：`docs/tasks/t122_container_proxy_loopback_rewrite/task.md`
- diff_anchor：`2844923d9545be616c20609419d704e168d9fbe1`
- target：`git diff 2844923d9545be616c20609419d704e168d9fbe1`
- round：1
- reviewed_at：2026-12-05T00:18:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：触及存量容器 E2E 文件 `tests/e2e/test_clean_slate_container_e2e.py`（613 行，新增 `test_single_core_container_loopback_proxy_probe_reaches_host_gateway`），新建单测文件 `tests/unit/test_t122_container_proxy_loopback_rewrite.py`（411 行，未超阈值）；无删减或弱化任何既有测试断言。
- 总体判断：单元测试与容器 E2E 测试完整覆盖 AC-0001 至 AC-0004 的正反向矩阵、控制面 HTTP API 端到端探测、持久化不变性及安全回显边界，只在外部网络传输层注入桩，无危险模式，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。运行 `tests/unit/test_t122_container_proxy_loopback_rewrite.py` 中 `test_loopback_host_classification_and_container_rewrite_matrix` 与 `test_control_hub_probe_container_vs_local_and_persisted_host_invariance` 通过，实证容器模式下各回环变体改写为 `host.docker.internal` 且读模型 `host`、`proxy_url` 与 `endpoint_fingerprint` 未变。
- AC-0002：TICK-VALID，re_verified。运行同文件非容器回环与非回环子用例通过，实证 `container_mode=False` 保持 `127.0.0.1`/`localhost` 直连且回显 `127.0.0.1` 被拒绝为 `invalid_echo_ip`。
- AC-0003：TICK-VALID，re_verified。运行 `test_sandbox_coordinator_loopback_rewrite_and_docker_extra_hosts_symmetry` 通过，实证沙箱启动 `proxy_url`、防火墙 `allowed_endpoints`、控制面探测一致，且 `build_docker_run_args` 与 `_build_engine_container_payload` 均含 `host.docker.internal:host-gateway`。
- AC-0004：TICK-VALID，re_verified。运行 `test_dockerfile_compose_and_hub_probe_jobs_roundtrip` 通过并核验 `tests/e2e/test_clean_slate_container_e2e.py::CleanSlateContainerE2ETest::test_single_core_container_loopback_proxy_probe_reaches_host_gateway` 收集与真实宿主机监听桩代理断言逻辑完整。

coverage = 4 / 4

reviewed_scope: 444821c5eb18e81c

verdict: PASS
