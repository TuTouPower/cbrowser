# Task review t122（reviewer_focus: 代码）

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
- 未进表的提示：触及存量文件 `src/backend/cbrowser/next_core/control_server.py`（1461 行，净增 5 行）、`src/backend/cbrowser/next_core/asgi_app.py`（829 行，净增 12 行）、`src/backend/cbrowser/next_core/docker_backend.py`（638 行，净增 4 行）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（503 行，净增 2 行）；本任务仅抽取回环地址纯函数并消除重复内联块，未引发结构劣化，按降级规则仅提示。
- 总体判断：实现严格遵循单源纯函数抽象，覆盖三处出站路径与 Docker CLI/Engine 网关映射对称性，保持持久化代理字段与安全回显策略零变更，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/proxy_url_parser.py:33-81` 与 `src/backend/cbrowser/next_core/control_server.py:660`，容器模式下 `127.0.0.0/8`、大小写无关 `localhost`/`localhost.`、`::1` 及 `::ffff:127.x.x.x` 经 `for_runtime(container_mode=True)` 路由至 `host.docker.internal`，同时持久化 `proxy.host`、脱敏 `proxy_url` 与 `endpoint_fingerprint` 原样保留。
- AC-0002：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/proxy_url_parser.py:52-56` 与 `validate_public_egress_ip`，`container_mode=False` 下的回环主机及任意模式下的公网/私网/域名主机原样返回，且私网/回环出口回显仍严格报错 `invalid_echo_ip`。
- AC-0003：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/sandbox_zygote.py:240,295-305`、`src/backend/cbrowser/next_core/control_server.py:660` 及 `src/backend/cbrowser/next_core/docker_backend.py:174,239`，三处路径共用 `resolve_proxy_target_host` / `ParsedProxyEndpoint.for_runtime`，且 CLI 与 Engine API 对称注入 `host.docker.internal:host-gateway`。
- AC-0004：TICK-VALID，re_verified。核验 `config/docker/single_core/Dockerfile.core:12`（`CBROWSER_CONTAINER_MODE=1`）、`src/backend/cbrowser/next_core/cli.py:135-143`、`compose.clean_slate.yaml` 的 `extra_hosts` 映射以及 `POST /api/v1/proxies/probe-jobs` 控制面探测链路完整闭环。

coverage = 4 / 4

reviewed_scope: 444821c5eb18e81c

verdict: PASS
