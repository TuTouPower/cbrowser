---
pid: "p196"
slug: "container_proxy_probe_loopback_rewrite"
status: "closed"
resolution: "transferred"
reason: "已核实根因与范围并转交该 task"
fix_ref: "t122"
---
# p196 容器内代理测速未将回环地址改写为 host.docker.internal 导致宿主机代理全员误报不可达

- 现象：宿主机 `mihomo-proxy` 暴露于 `127.0.0.1:21000-21093`，其中可用节点（如 `127.0.0.1:21060`）在宿主机直连及容器内经 `http://host.docker.internal:21060` 均可正常返回公网出口 IP `205.198.126.113`；但在 `cbrowser-core` 容器触发代理测速后，所有 `127.0.0.1:*` 代理在界面中全部显示「代理不可达」（`proxy_unreachable`），国家/城市/延迟为空。
- 影响：所有采用 Docker 单核部署并绑定宿主机回环代理（`127.0.0.1` / `localhost` / `::1`）的环境，单条与批量代理测速（`POST /api/v1/proxies/probe-jobs`）全部失败误报；此外经 `DockerSandboxBackend.build_docker_run_args`（CLI 路径）启动的 Zygote 容器因缺少 `--add-host=host.docker.internal:host-gateway`，在 Linux Docker 下同样无法解析宿主机代理。
- 根因：产品缺陷为主因（叠加外部环境问题：`mihomo-proxy` 容器当前处于 `unhealthy` 状态，且抽检的 `21004` / `21013` / `21043` / `21083` 在宿主机直连 `api.ipify.org`、`checkip.amazonaws.com`、`ifconfig.me/ip` 也全部超时或 `SSL_ERROR_SYSCALL`，该部分属上游节点故障而非仓库缺陷）。代码机制：`SingleCoreControlHub._probe_proxy` 直接以持久化的 `proxy.host`（`127.0.0.1`）构造 `ParsedProxyEndpoint` 并调用 `execute_proxy_probe` / `httpx_proxy_transport_fetch`，未像浏览器沙箱启动链路那样在 Docker 容器模式下将回环地址改写为 `host.docker.internal`；在 `cbrowser-core` 容器内部连接 `127.0.0.1:<port>` 命中容器自身 loopback，立即触发 `Errno 111 Connection refused` 并归类为 `proxy_unreachable`。已确认同类位点：
    1. `src/backend/cbrowser/next_core/control_server.py:639-661`（主位点：`_probe_proxy` 缺少容器回环 host 改写）。
    2. `src/backend/cbrowser/next_core/sandbox_zygote.py:227`、`:284`（同类复制块：两处内联 `host in {"127.0.0.1", "localhost", "::1"}`，未与测速路径共用单一 helper，且未做大小写与完整 `is_loopback` 归一化）。
    3. `src/backend/cbrowser/next_core/docker_backend.py:163-195`（对称路径：`build_docker_run_args` 缺少 `--add-host=host.docker.internal:host-gateway`，与同文件 `_build_engine_container_payload:345` 的 `ExtraHosts` 不对称）。
    - 单列未确认观察（不纳入已确认范围）：`src/backend/cbrowser/next_core/proxy_url_parser.py:25-29` 定义了 3 个 `ECHO_ENDPOINTS`，但 `execute_proxy_probe` 默认仅请求 `ECHO_ENDPOINTS[0]` 不做自动回退；本次失效节点在 3 个端点均超时，未构成主因。
- 测试缺口：现有 `tests/unit/test_next_core_subsystems.py:107-126` 仅用 stub `ok_fetch` 直接测 `execute_proxy_probe`，绕过了 `SingleCoreControlHub._probe_proxy` 且未覆盖 Docker 模式下回环地址改写；`tests/e2e/test_clean_slate_container_e2e.py` 亦未覆盖容器内回环代理测速与 `build_docker_run_args` 的 `host-gateway` 参数。应补测：
    1. 单元测试（`tests/unit/`）：覆盖统一回环改写 helper（Docker 模式下 `127.0.0.1` / `localhost` / `LOCALHOST` / `::1` / `127.0.0.2` 改写为 `host.docker.internal`，非容器模式及非回环 host 保持原样）；验证 `SingleCoreControlHub._probe_proxy` 在 Docker 后端模式下向 `transport_fetch` 传入 `host.docker.internal` 且不改写持久化 `proxy.host` 与 `endpoint_fingerprint`；验证 `DockerSandboxBackend.build_docker_run_args` 与 `_build_engine_container_payload` 均包含 `host.docker.internal:host-gateway`。
    2. 容器 E2E（`tests/e2e/test_clean_slate_container_e2e.py`）：在真实 `cbrowser-core` 容器中验证回环代理探测实际访问宿主机网关而非容器 `127.0.0.1`。
- 线索：`.scratch/repro_proxy_probe_loopback.py`（复现输出：`ControlHub._probe_proxy` 发送 `'http://127.0.0.1:21060'`；`cli_has_add_host=False, engine_has_extra_hosts=True`；实时 `cbrowser-core` 容器内 `http://127.0.0.1:21060` 报 `ERR ConnectionError: proxy_unreachable`，而 `http://host.docker.internal:21060` 返回 `OK 200 205.198.126.113`）。
- 处理：t122；resolution=transferred；reason=已核实根因与范围并转交该 task
