---
tid: "t0175"
slug: "standalone_desktop_app"
title: "macOS 引擎制品校验与桌面本机浏览器运行时后端"
kind: "entry"
created_at: "2026-11-05T02:58:12+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0175_standalone_desktop_app"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "54c01c8846bc1d45421914bffe27d9276835fa85"
spec_source_sha: "54c01c8846bc1d45421914bffe27d9276835fa85"
depends_on: ""
conflicts_with: "t0177"
spec: "standalone_desktop_app"
note: "拆解后切片 1：macOS CloakBrowser 制品校验、本机沙箱后端（含代理认证桥与桌面休眠保活）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：不办
- 暂搁：用户指定暂搁：当前只做 Docker 版，独立应用以后再立项
- 迁移来源：原 p041
- 2026-12-08T13:44:06+08:00 | revived: parked -> draft; note=用户 2026-12-08 要求立项：桌面端打包、应用目录符号链接安装、容器数据迁移与 OMS 电脑操控端到端验收
- 2026-12-08T13:45:32+08:00 | promoted: draft -> todo (review_level=full)
- 已实现：`src/backend/cbrowser/engine_artifacts.py` 新增 `darwin-arm64` / `darwin-x64` 钉扎 `145.0.7632.109.2` 清单、Mach-O 头校验、Ed25519 签名安装（先验staging后原子切换）与 `ensure-cache`；拆出 `local_proxy_bridge.py` 提供内存回环 HTTP/HTTPS/SOCKS5 认证桥与防绕过 `NO_PROXY`/凭据脱敏；`host_macos_backend.py` 实现无 Docker、禁 `--no-sandbox`、`AppKit` 窗口激活、PNG 预览与 CDP 超 1 MiB 无代理回退、`caffeinate` 保活清理；`sandbox_zygote.py` / `control_server.py` / `asgi_app.py` / `cli.py` 与 OpenAPI 接入 `/api/v1/system/capabilities`、`/api/v1/profiles/{id}/activate`、平台拒绝与表面流关闭 `4409`。

## Review 处置

### Round 1

|finding_id|status|处理|
|---|---|---|
|t0175_code_f0001|已修|固定 CONNECT 响应顺序和头部上限。连接清理在第二轮继续复核。|
|t0175_code_f0002|已修|使用隔离代理的回环 CDP，请求异步执行，截图帧上限改为 32 MiB。|
|t0175_code_f0003|已修|限制单次 HTTP 请求和响应转发范围，保留隧道半关闭。|
|t0175_code_f0004|已修|校验覆盖环境变量时使用已批准版本与摘要。|
|t0175_code_f0005|已修|先验证暂存制品，验证通过后再安装。|
|t0175_code_f0006|已修|防休眠辅助进程退出超时后强制终止，并继续回收浏览器和代理。|
|t0175_code_f0007|已修|拆分代理桥与高复杂度函数。|
|t0175_test_f0001|已修|通过真实代理出站路径验证凭据脱敏和 SOCKS5 隧道。|
|t0175_test_f0002|已修|以真实子进程验证闲置保活、停止和预览。|
|t0175_test_f0003|已修|覆盖真实 CDP 关闭和引擎校验，辅助进程退出断言在第二轮加强。|
|t0175_test_f0004|已修|覆盖缺失和篡改、架构校验和版本探测。|
|t0175_test_f0005|已修|补齐平台拒绝、端点关闭码及命令入口测试，清理夹具。|

### Round 2

|finding_id|status|处理|
|---|---|---|
|t0175_code_f0001|已修|隧道连接建立后，客户端断开和任务取消均回收上游连接。|
|t0175_code_f0008|已修|安装前解析缓存目录路径。签名归档经目录软链接安装通过。|
|t0175_code_f0009|已修|由 CONNECT 处理者在全部出口关闭上游，测试模拟客户端断连。|
|t0175_code_f0010|已修|SOCKS5 剩余回复设超时，HTTP 只转发已声明的请求体，测试覆盖截断握手和请求边界。|
|t0175_code_f0011|已修|浏览器启动期间取消时回收浏览器、辅助进程和代理端口。|
|t0175_test_f0003|已修|macOS 上断言防休眠进程已启动且随后已退出。|
|t0175_test_f0006|已修|将辅助进程存在性纳入断言。|

### Round 3

|finding_id|status|处理|
|---|---|---|
|t0175_code_f0012|已修|保留 HTTP 临时响应后的缓冲内容，继续转发最终响应。回归测试覆盖分段和同段发送。|
|t0175_code_f0013|已修|浏览器停止时等待进程组清理完成，主进程退出后仍回收同组辅助进程。|

### Round 4

|finding_id|status|处理|
|---|---|---|
|t0175_code_f0014|已修|macOS 短暂拒绝进程组探测时在退出等待期限内重查。持续权限错误与强制终止超时仍报告失败。新增真实子进程和单次权限错误回归。组长先退出的 Darwin 压测 32 次全部完成清理。|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：macOS 运行时 AC 已复验，Docker 回归通过，独立代码与测试复审均通过。
- 测试：`bash scripts/run_gates.sh` 全部门禁通过。模板契约 408 通过、1 跳过，后端单元 631、集成 11、前端 816；19 项 t0175 专项通过，协议、依赖锁、设计、构建及镜像包检查通过。首次契约运行使用仓库内临时目录，导致「无仓库祖先」用例失效；改用仓库外的开发区临时目录后通过。
- 黑盒：Apple Silicon 实机使用 CloakBrowser `145.0.7632.109.2`，启用 Chromium 沙箱，带认证代理出站，原生窗口激活返回 200，PNG 预览 662925 B，停止后浏览器和代理退出，重启保留 Cookie 和 localStorage，并通过实际浏览器输入事件与页面值回读。Intel 官方归档验签后经符号链接安装，按固定摘要校验六项运行时文件。在 Rosetta 下通过版本探测和同一黑盒用例，验证带认证代理、窗口激活、PNG 预览以及重启数据持久化。以当前交付构建 Linux 控制面和 Zygote 镜像，`CBROWSER_RUN_E2E=1 bash scripts/run_gates.sh` 的 12 项端到端验收全部通过。
- review：第五轮独立代码与测试复审均通过，五项验收逐条复核。复审范围与最终交付一致。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成 macOS 桌面引擎（`145.0.7632.109.2` `darwin-arm64`/`darwin-x64`）制品校验与原子签验下载安装、`LocalAuthProxyBridge`（HTTP/HTTPS/SOCKS5）、`HostMacosSandboxBackend` 原生无 `--no-sandbox` 运行时、`ZygoteSandboxCoordinator` 桌面保活/退出对账，以及 `/api/v1/system/capabilities`、`/api/v1/profiles/{id}/activate` 与 OpenAPI 契约同步；遗留工作由已拆分下游 `t0177`、`t0349`、`t0350`、`t0351` 承接。

### 长期文档闭环

- 已更新 `docs/blueprint/architecture.md`、`docs/blueprint/decisions/20261101_chrome_no_sandbox.md` 与 `docs/specs/standalone_desktop_app.md`；`t0175` 已登记于 `docs/specs/standalone_desktop_app.md` front matter `tasks` 清单。
