# cbrowser 容器化部署与运维手册

本手册面向单机运维与开发人员，定义单核双镜像架构（`compose.core.yaml`）的部署、配置、备份恢复、升级回退与故障排查步骤。

> **证据状态说明**：本文中 `Dockerfile.core`、`Dockerfile.zygote` 与 `compose.core.yaml` 的容器参数、卷挂载及健康探针契约已对齐当前源码并通过单元/集成及容器 E2E（`tests/e2e/test_clean_slate_container_e2e.py`）核对；外部引擎缓存卷初始化与镜像升级回退步骤按当前 CLI/Compose 契约静态核对。

## 1. 系统拓扑与存储布局

系统由 1 个常驻单核控制容器、按需启动的隔离浏览器沙箱容器与 1 个受管桥接网络组成：

- **常驻服务 `cbrowser-core`**（镜像 `cbrowser-core:2.0.0`）：以 `UID/GID 1000`、只读根文件系统与 `stop_grace_period: 60s` 运行 `python3 -m cbrowser.next_core.cli serve`。容器内默认监听明文 HTTP `8080` 端口并映射至宿主回环 `56661` 端口，单进程统一提供静态前端、`/api/v1/*` 接口、SSE 事件流、`/stream/{profileId}/surface` 二进制 `CBSF/CBAU` 表面流及受控 CDP WebSocket 隧道。
- **动态沙箱 `cbrowser-zygote`**（镜像 `cbrowser-zygote:2.0.0`）：每个运行中的 Profile 由 `cbrowser-core` 通过 `/var/run/docker.sock` 在受管网桥 `cbrowser-core-net` 上拉起独立只读沙箱容器（`UID/GID 1000`、`--cap-drop=ALL`、无 Docker Socket），内置 `guest_daemon`、Xvfb/Openbox、PulseAudio 与表级 `nftables`（`table inet cbrowser_egress`，保留 Docker `127.0.0.11:53` 嵌入式 DNS NAT）。
- **命名卷职责**（默认前缀 `cbrowser-core`）：
    - `<prefix>-state`（`/data/state`）：`state_checkpoint.json` 与 CRC32 追加写日志 `state_wal.jsonl`。
    - `<prefix>-auth`（`/data/auth`）：`0600` 管理员会话存储 `admin_sessions.json`（仅存 SHA-256 摘要与防跨站令牌，默认 30 天有效期，独立于业务恢复点）。
    - `<prefix>-storage`（`/data/storage`）：各 Profile 浏览器 `user_data_dir` 与写时复制（CoW）恢复点快照。
    - `<prefix>-vault`（`/data/vault`）：不可变内容寻址字体集与受管扩展包封存库。
    - `<prefix>-artifacts`（`/data/artifacts`）：按 Profile 隔离的上传/下载交换文件。
    - `<prefix>-imports`（`/data/imports`）：宿主 Chrome 导入包的可写暂存目录（`0700`，作业结束清理；只读根文件系统下必须单独成卷）。
    - `<prefix>-runtime`（`/run/cbrowser`）：容器间 `guest.sock` 等运行期控制套接字。
    - `cbrowser-data`（外部只读卷，挂载子路径 `engine-cache` 至 `/data/engine-cache:ro`）：CloakBrowser Linux 引擎二进制与 `GeoLite2-City.mmdb` 缓存。

## 2. 首次部署

### 2.1 前置条件

- 运行中的 Linux Docker Engine（24.0+，支持 `host-gateway` 与内核 `nftables`；macOS 推荐使用 OrbStack）及 Docker Compose v2。
- 从源码构建前端时需 Node.js 26 LTS（`>=26.0.0 <27`，见 `.mise.toml`）与 `npm`。
- 访问端为运行在同一宿主机上的 Google Chrome Stable。
- 工作目录为仓库根目录（含 `compose.core.yaml` 与 `config/docker/single_core/`）。

### 2.2 准备管理员口令文件

`compose.core.yaml` 默认将 `<SECRETS_DIR>/admin_password`（默认 `./config/deploy/secrets/admin_password`）只读挂载至容器内 `/run/secrets/admin_password`。

- **输入来源与格式要求**：由运维人员在宿主机本地创建单行 UTF-8 随机强口令文本文件（`SingleCoreControlHub` 强制校验最少 8 个字符，生产建议不少于 16 位随机字符），文件权限设为 `0600`，禁止写入 Git 仓库、镜像层或 Compose 环境变量。
- **幂等与失败停止条件**：已有口令文件时保留不变，不重复覆盖；文件缺失或长度不足时 `cbrowser-core` 启动立即失败退出，不会使用默认口令。

### 2.3 准备外部引擎与 GeoIP 缓存卷

`compose.core.yaml` 将外部命名卷 `${CBROWSER_ENGINE_CACHE_VOLUME:-cbrowser-data}` 的 `engine-cache` 子目录只读挂入 `/data/engine-cache`。首次部署前确认该外部卷及 `engine-cache/geoip` 子目录已存在（已有同名卷时直接复用，幂等无损）：

```bash
docker volume create cbrowser-data
docker run --rm -v cbrowser-data:/vol debian:trixie-slim \
  mkdir -p /vol/engine-cache/geoip
```

如需初始化 CloakBrowser Linux 引擎缓存，可在临时具有网络权限的 Python 3.15 容器内向 `/vol/engine-cache` 执行 `cloakbrowser==0.6.4` 下载校验（代理环境仅对临时下载容器设置代理变量，不写入常驻容器）。

### 2.4 构建产物与启动服务

在仓库根目录依次构建前端静态包、双运行镜像并启动 `compose.core.yaml`（重复执行具有幂等性，镜像未变时复用现有容器）：

```bash
npm --prefix src/frontend run build
docker build -f config/docker/single_core/Dockerfile.core -t cbrowser-core:2.0.0 .
docker build -f config/docker/single_core/Dockerfile.zygote -t cbrowser-zygote:2.0.0 .
docker compose -f compose.core.yaml up -d
```

- **烟雾验证与成功判据**：
    1. 执行 `docker compose -f compose.core.yaml ps`，确认 `cbrowser-core` 状态为 `Up`。
    2. 请求本机 `56661` 端口的 `GET /api/v1/health`，确认返回 HTTP 200 且 JSON 含 `"status": "ok"`。
    3. 在本机 Chrome 打开回环入口 `56661` 端口页面，以 2.2 节配置的管理员口令登录，在「设置」弹窗核对平台字体包与控制面健康状态（新实例按 [字体集运维指南](docs/guides/font_set_operations.md) 导入并封存 Windows / macOS 字体目录）。

## 3. 配置参数、可选 TLS 与多实例隔离

### 3.1 核心环境变量（`compose.core.yaml`）

|变量名|默认值|作用说明|
|---|---|---|
|`CBROWSER_COMPOSE_PROJECT`|`cbrowser`|Docker Compose 项目名|
|`CBROWSER_CONTAINER_NAME`|`cbrowser-core`|常驻单核容器名称|
|`CBROWSER_PREFIX`|`cbrowser-core`|7 个命名卷（`state`/`auth`/`storage`/`vault`/`artifacts`/`imports`/`runtime`）名称前缀|
|`CBROWSER_CORE_IMAGE`|`cbrowser-core:2.0.0`|单核控制枢纽镜像引用（生产可固定为 `@sha256:...`）|
|`CBROWSER_ZYGOTE_IMAGE`|`cbrowser-zygote:2.0.0`|浏览器沙箱母体镜像引用|
|`CBROWSER_HTTPS_PORT`|`56661`|宿主机映射端口（默认承载容器 `8080` HTTP 入口）|
|`CBROWSER_BIND_ADDR`|`0.0.0.0`|宿主机主端口绑定地址；`0.0.0.0` 开放局域网，`127.0.0.1` 仅本机|
|`CBROWSER_IMPORT_PORT`|`56662`|Chrome 导入包提交专用宿主端口；始终只发布到 `127.0.0.1`，与 `CBROWSER_BIND_ADDR` 无关|
|`CBROWSER_ALLOWED_ORIGIN`|本机回环 `56661` 双源（IP 与 `localhost`）|写操作 CSRF/Origin 与表面流 WebSocket 允许源白名单（逗号分隔）|
|`CBROWSER_SECRETS_DIR`|`./config/deploy/secrets`|宿主机口令文件所在目录|
|`CBROWSER_ENGINE_CACHE_VOLUME`|`cbrowser-data`|只读引擎与 GeoIP 缓存外部卷名称|
|`CBROWSER_HOST_TIMEZONE`|空（回退容器时区）|自动时区模式在无代理地区映射时的宿主机 IANA 时区兜底（如 `Asia/Shanghai`）|

### 3.2 局域网访问

- 默认 `CBROWSER_BIND_ADDR=0.0.0.0`，同一局域网内的其他设备可访问 `http://<宿主IP>:<CBROWSER_HTTPS_PORT>`（默认 `56661`）。只想本机使用时设 `CBROWSER_BIND_ADDR=127.0.0.1`。
- 必须把实际访问源加入 `CBROWSER_ALLOWED_ORIGIN`，例如 `http://192.168.1.10:56661`；登录、写操作与表面流 WebSocket 都按该白名单校验来源。
- 明文 HTTP 会在局域网中传输管理员口令与 session；只建议在可信内网使用。需要加密时按 3.3 配置外层反代 HTTPS 或内置 TLS。
- 局域网明文 HTTP 属非安全上下文，前端一键复制入口会按既定规则静默隐藏。

### 3.3 启用内置 TLS 或外层反向代理 HTTPS

- **外层反向代理 HTTPS**：保持容器内 `8080` 明文监听，将外层反向代理转发至宿主映射端口并透传 `X-Forwarded-Proto: https`，同时将 `CBROWSER_ALLOWED_ORIGIN` 设为对应的 `https://...` 源；`asgi_app` 自动按真实请求协议为登录 Cookie 附加 `Secure` 属性。
- **内置自签名回环 TLS**：为 `cbrowser-core` 挂载持久化证书目录并在启动命令追加 `--tls-dir /data/tls`（未传 `--insecure-http` 时自动生成或复用 `0600` 私钥与 SAN 含回环地址的证书），同时将 `CBROWSER_ALLOWED_ORIGIN` 改为对应的 `https://` 允许源。

### 3.4 同机隔离第二实例

在同一 Docker daemon 启动隔离测试实例时，必须同时指定不冲突的 `CBROWSER_COMPOSE_PROJECT`、`CBROWSER_CONTAINER_NAME`、`CBROWSER_PREFIX`、`CBROWSER_HTTPS_PORT`、`CBROWSER_ALLOWED_ORIGIN` 与独立 `CBROWSER_SECRETS_DIR`（禁止两个实例共用同一 `CBROWSER_PREFIX` 读写同一组状态卷）。

### 3.5 Chrome 数据导入接入

- 导入包提交端点固定在专用端口 `CBROWSER_IMPORT_PORT`（默认 `56662`），Docker 只以 `127.0.0.1:${CBROWSER_IMPORT_PORT}` 发布，局域网在 Docker 层不可达；提交还要求回环 `Host` 以及管理员会话/一次性导入令牌。可达性不依赖 `CBROWSER_BIND_ADDR`，把主入口收回 `127.0.0.1` 不会使导入失效。
- 导入包的提交方是宿主侧 CLI（`cbrowser-agent chrome-import`）；浏览器前端仅在主管理同源 API 查看导入作业与环境详情的 `ImportSource` 绑定（含解绑），不直接跨源 POST 导入包或签发命令。
- 修改导入端口时，`CBROWSER_IMPORT_PORT` 同时改变容器监听与宿主发布端口，两端保持一致即可；无需同步 `CBROWSER_ALLOWED_ORIGIN`（导入提交不使用浏览器 Origin）。

## 4. 备份与恢复

### 4.1 在线写时复制（CoW）恢复点

已登录管理员可通过控制面接口创建或回滚业务恢复点（覆盖 `state` 权威检查点与全部 Profile 存储目录快照；`auth/admin_sessions.json` 与口令文件物理隔离，回滚不切断当前登录会话、不包含任何外部密钥）：

- 创建恢复点：在全部待备份环境停止后调用 `POST /api/v1/restore-points`（磁盘剩余空间不足时返回 `507 insufficient_disk_headroom` 失败封闭）。
- 列出与回滚：`GET /api/v1/restore-points` 查看 `snapshot_id`，确认无运行中沙箱后调用 `POST /api/v1/restore-points/{snapshot_id}/restore` 恢复状态。

### 4.2 停机全卷冷备与前向恢复

执行重大升级或宿主机迁移前，先停机生成离线卷归档：

1. **优雅停机检查点**：执行 `docker compose -f compose.core.yaml down`（`stop_grace_period: 60s` 等待 `cbrowser-core` 顺序关闭全部活跃沙箱并写入最新 `state_checkpoint.json`），并用 `docker ps --filter "ancestor=cbrowser-zygote:2.0.0"` 确认无残留沙箱容器。
2. **离线打包**：使用只读挂载容器将 `<prefix>-{state,storage,vault,artifacts}` 导出至宿主机备份目录并记录 `shasum -a 256`（备份归档不含外部口令文件与 `auth` 会话令牌；截图、日志与备份清单对外排障前须脱敏代理主机与备注）。
3. **异常中断恢复**：若 `AuthoritativeStateStore` 启动遇到断电产生的尾部半截 WAL 行，会按逐行 CRC32 校验安全截断未完成尾帧并恢复至最后一条完整提交；若底层卷损坏无法挂载，停止服务后用最近一次校验通过的离线卷归档整套替换并备齐口令文件再执行 `up -d`。

## 5. 启停、升级回退与故障定位

### 5.1 安全停止

```bash
docker compose -f compose.core.yaml down
```

- **约束**：切勿使用 `docker kill -s KILL cbrowser-core` 强杀单核容器，否则会跳过 `lifespan.shutdown` 的沙箱顺序回收钩子并留下孤儿沙箱容器。

### 5.2 镜像升级与回退

1. 升级前先记录当前运行镜像的不可变 ID（`docker image inspect --format '{{.Id}}' cbrowser-core:2.0.0 cbrowser-zygote:2.0.0`），并按第 4 节生成恢复点或冷备。
2. 重新构建新镜像后执行 `docker compose -f compose.core.yaml up -d --force-recreate` 并复验 `GET /api/v1/health`。
3. 若升级后验收未通过，将 `CBROWSER_CORE_IMAGE` 与 `CBROWSER_ZYGOTE_IMAGE` 指回升级前记录的镜像 ID 重新 `up -d`（数据结构发生破坏性变更时配合 4.2 节冷备成套恢复）。

### 5.3 故障定位清单

```bash
docker compose -f compose.core.yaml ps
docker compose -f compose.core.yaml logs --tail 200 core
docker ps -a --filter "network=cbrowser-core-net"
```

- **`cbrowser-core` 启动立即退出并报缺少口令文件**：核对 `<SECRETS_DIR>/admin_password` 是否存在、非空且对容器 UID `1000` 可读。
- **直连环境无法解析外部域名**：确认宿主机内核支持 `nftables` 且未在容器外清空容器 `table ip nat`（`127.0.0.11:53` Docker DNS）。
- **本机代理测速或连接报不可达**：容器模式下回环地址自动映射为 `host.docker.internal`，确认宿主机代理监听了 `0.0.0.0` 或宿主桥接地址。
- **局域网明文 HTTP 访问时无「一键复制」按钮**：属浏览器非安全上下文（`!window.isSecureContext`）的静默适配行为，改用本机回环入口或按 3.2 节启用 HTTPS 即可启用。
