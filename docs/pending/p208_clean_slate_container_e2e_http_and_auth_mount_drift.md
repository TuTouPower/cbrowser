---
pid: "p208"
slug: "clean_slate_container_e2e_http_and_auth_mount_drift"
status: "closed"
resolution: "transferred"
reason: "已核实范围并转交该 task"
fix_ref: "t134"
---
# p208 test_clean_slate_container_e2e 三条旧容器用例未同步 t120 /data/auth 挂载、\_free_tcp_port 命名与 t126 默认 HTTP 协议

- 现象：开启 `CBROWSER_RUN_E2E=1` 运行 `tests/e2e/test_clean_slate_container_e2e.py` 时，3 条旧容器用例失败：(1) `test_single_core_container_loopback_proxy_probe_reaches_host_gateway` 以 `https://` 访问默认明文 HTTP 容器超时；(2) `test_single_core_container_rebuild_preserves_admin_session_and_logout_revokes` 抛出 `NameError: name '_find_free_tcp_port' is not defined`；(3) `test_single_core_https_container_serves_api_spa_and_sse` 在 `--read-only` 容器中未挂载 `/data/auth` 导致登录写入 `admin_sessions.json` 返回 `500`。
- 影响：影响 `tests/e2e/test_clean_slate_container_e2e.py` 中上述 3 条旧容器 E2E 测试夹具（其余 3 条 Zygote fontconfig / X11 CBSF、`nftables` 双栈策略及 `DockerSandboxBackend` 容器用例正常通过；生产 `compose.core.yaml` 已挂载 `auth:/data/auth` 且默认 HTTP，生产代码无缺陷）。
- 根因：`t120` 引入独立 `/data/auth/admin_sessions.json` 持久化并在同文件误写未定义辅助名 `_find_free_tcp_port`（文件内实际函数名为 `_free_tcp_port`），随后 `t126` 将 `Dockerfile.core` 默认切换为明文 HTTP `8080`，上述三次提交未在开启 `CBROWSER_RUN_E2E=1` 下回归该文件的容器启动参数与协议前缀。
- 测试缺口：非 E2E 日常门禁跳过 `tests/e2e/`，导致容器夹具层面的挂载目录遗漏、函数名拼写错误与 HTTP/HTTPS 协议漂移未被单测捕获；修复时应同步补齐 `-v {data_dir}/auth:/data/auth:rw`、统一调用 `_free_tcp_port()` 并对齐默认 HTTP（或显式传入 `--tls-dir` 测试 HTTPS 分支），在真实 `CBROWSER_RUN_E2E=1` 下跑通全集。
- 线索：`CBROWSER_RUN_E2E=1 CBROWSER_CORE_IMAGE=cbrowser-core:2.0.0 CBROWSER_ZYGOTE_IMAGE=cbrowser-zygote:2.0.0 PYTHONPATH=.:src/backend:tests/fixtures pytest tests/e2e/test_clean_slate_container_e2e.py -q`
- 处理：t134；resolution=transferred；reason=已核实范围并转交该 task
