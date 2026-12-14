---
tid: "t0122"
slug: "container_proxy_loopback_rewrite"
title: "统一容器代理回环地址改写以修复容器内代理测速与 CLI 启动对称性"
kind: "entry"
created_at: "2026-12-04T22:26:53+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0122_container_proxy_loopback_rewrite"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "2844923d9545be616c20609419d704e168d9fbe1"
spec_source_sha: "2844923d9545be616c20609419d704e168d9fbe1"
depends_on: ""
conflicts_with: ""
spec: "proxy_management"
note: "来源 p196：容器内 _probe_proxy 缺失 127.0.0.1/localhost/::1 -> host.docker.internal 改写，合并 sandbox_zygote 复制块与 docker_backend CLI 路径 host-gateway 缺口"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 统一抽象：在 `proxy_url_parser.py` 新增 `HOST_GATEWAY_HOSTNAME`、`is_loopback_proxy_host`、`resolve_proxy_target_host` 与 `ParsedProxyEndpoint.for_runtime(container_mode=...)`，覆盖 `127.0.0.0/8`、大小写无关 `localhost`/`localhost.`、`::1`/`[::1]` 与 IPv4-mapped loopback `::ffff:127.x.x.x`。
- 三路径收敛：`ZygoteSandboxCoordinator._compile_egress_rules`、`ZygoteSandboxCoordinator.start_profile` 与 `SingleCoreControlHub._probe_proxy` 统一调用上述纯函数进行运行期连接层改写，保持持久化 `proxy.host`、脱敏 `proxy_url` 与 `endpoint_fingerprint` 不变。
- 容器模式判定与 CLI 对称：`ZygoteSandboxCoordinator` 支持显式 `container_mode`、`CBROWSER_CONTAINER_MODE`（已在 `Dockerfile.core` 与 `cli.py` 容器自检注入）及 `backend.is_container_backend`；`DockerSandboxBackend.build_docker_run_args` 补齐 `--add-host=host.docker.internal:host-gateway` 与 Engine API `ExtraHosts` 对称。
- 验证：TDD 先红后绿，`tests/unit/test_t122_container_proxy_loopback_rewrite.py`（4 个测试方法 + 18 个 subtests）与 `tests/e2e/test_clean_slate_container_e2e.py::CleanSlateContainerE2ETest::test_single_core_container_loopback_proxy_probe_reaches_host_gateway` 交付完毕；`docs/blueprint/architecture.md` 未涉及容器代理回环细节，无需改动，已在 `docs/specs/proxy_management.md` 同步登记 `t122`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-04T08:05:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/unit/test_t122_container_proxy_loopback_rewrite.py tests/unit/test_next_core.py tests/unit/test_next_core_subsystems.py` 全部通过；`tests/e2e/test_clean_slate_container_e2e.py` 新增容器回环代理探测 E2E 用例并通过收集校验
- 黑盒：通过 `SingleCoreControlHub` 控制面 `POST /api/v1/proxies` 与 `POST /api/v1/proxies/probe-jobs` 全链路验证容器模式下 `127.0.0.1` 代理探测自动路由至 `host.docker.internal` 且库内 `host` 与 `endpoint_fingerprint` 保持原样
- review：full 级 `review_code.md` 与 `review_test.md` Round 1 双 PASS，零 finding
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 抽取单源回环代理主机分类与容器网关改写函数，消除 `sandbox_zygote.py` 两处内联复制块并补齐 `SingleCoreControlHub._probe_proxy` 容器回环改写与 `DockerSandboxBackend` CLI `--add-host` 对称性。

### 长期文档闭环

- specs_index: `docs/specs/proxy_management.md` 已登记 `t122` 并同步容器模式回环改写与 CLI/Engine `host-gateway` 对称性契约；`docs/blueprint/architecture.md` 未列明容器代理回环访问细节，无需改动。
