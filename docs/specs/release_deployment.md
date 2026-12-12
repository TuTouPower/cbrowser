---
slug: release_deployment
status: active
tasks: [t0134, t0131, t0126, t0119, t0118, baseline, t0075, t0080, t0097, t0100, t0102, t0103, t0104, t0348, t0365, t0376, t0370, t0378]
---
# 需求规范：容器栈编排、默认 HTTP 发布与恢复点契约 (release_deployment)

本规约定义单核双镜像容器栈（`compose.core.yaml` 与 `config/docker/single_core/`）的构建上下文边界、默认明文 HTTP 与可选 TLS 部署、优雅停机、实例参数化隔离及写时复制恢复点契约。具体运维执行步骤以 [容器化部署与运维手册](../../DOCKER_DEPLOYMENT.md) 为权威。

## 1. 双镜像容器栈与构建上下文白名单

- **双镜像架构**：生产运行栈由两个基于固定 `python:3.15-slim-trixie` digest 的镜像与单一受管网桥 `cbrowser-core-net` 组成：
    1. `cbrowser-core:2.0.0`（`config/docker/single_core/Dockerfile.core`）：从 `config/docker/single_core/requirements.core.txt`（`uv.lock` 导出）安装锁定依赖，打包 `src/backend/cbrowser` 与离线构建好的 `src/frontend/dist`（托管于 `/app/static`），以 `UID/GID 1000`、只读根文件系统运行单核 ASGI 服务。
    2. `cbrowser-zygote:2.0.0`（`config/docker/single_core/Dockerfile.zygote`）：从 `config/docker/single_core/requirements.zygote.txt` 安装锁定依赖，打包 `cbrowser/next_core` 及 Xvfb、Openbox、PulseAudio、`nftables`、`fontconfig`、GTK3 运行时依赖，以 `UID/GID 1000`、`/usr/bin/tini` 作为预热沙箱母体镜像。
- **构建上下文隔离**：每个运行镜像均配备同名 `.dockerignore` 白名单控制，`data/`、`config/deploy/secrets/`、`.scratch/` 与本地 `.env` 永不进入镜像构建上下文。
- **优雅停机宽限期**：`compose.core.yaml` 为 `core` 服务显式声明 `stop_grace_period: 60s`，确保收到 `SIGTERM` 时有充足时间顺序停止全部运行中沙箱容器并落盘 `state_checkpoint.json`，防止被默认 10 秒超时中途强杀留下孤儿容器。

## 2. 默认明文 HTTP 入口、可选 TLS 与凭据注入

- **默认局域网明文 HTTP**：`Dockerfile.core` 默认暴露并监听容器内明文 HTTP `8080` 端口，`compose.core.yaml` 默认绑定宿主机 `0.0.0.0` 并映射至 `56661` 端口（`${CBROWSER_BIND_ADDR:-0.0.0.0}:${CBROWSER_HTTPS_PORT:-56661}:8080`），局域网设备可直接访问；设 `CBROWSER_BIND_ADDR=127.0.0.1` 可收回本机。`CBROWSER_ALLOWED_ORIGIN` 默认仍为本机回环双源，开放局域网时须显式加入实际访问源。
- **内置 TLS 与反向代理扩展**：当需要内置 HTTPS 时，挂载证书目录并传入 `--tls-dir` 即可自动生成或加载 `0600` 回环证书；置于外层反向代理之后时，按 `X-Forwarded-Proto` 动态适配安全 Cookie。
- **管理员口令只读挂载**：管理员口令仅经 `${CBROWSER_SECRETS_DIR}/admin_password:/run/secrets/admin_password:ro` 只读挂载注入，日志、状态检查点与恢复点均不记录口令真值。
- **前端静态资源 HTTP 缓存协商**：`next_core/asgi_app.py` 静态托管层同时支持 `GET` 与 `HEAD` 方法：带构建哈希指纹的 `/assets/*` 返回 `Cache-Control: public, max-age=31536000, immutable`；入口文档 `/`、`index.html` 与所有 SPA 前端路由回退响应返回 `Cache-Control: no-cache, must-revalidate` 及基于文件字节计算的强 `ETag`（命中 `If-None-Match` 直接返回 `304 Not Modified`），确保容器镜像升级后普通刷新立即加载最新前端构建而不复用陈旧入口壳。
- **空闲自动休眠控制面收口**：全局空闲自动休眠开关与等待分钟数统一持久化于控制面系统设置（`/api/v1/settings`）。

## 3. 命名卷持久化、实例隔离与恢复点

- **Linux 原生命名卷**：运行数据按前缀 `${CBROWSER_PREFIX:-cbrowser-core}` 存放于独立 Linux named volumes（`state`、`auth`、`storage`、`vault`、`artifacts`、`runtime`）及外部只读 `engine_cache`（默认 `cbrowser-data` 卷的 `engine-cache` 子路径）。
- **同机多实例参数化**：通过独立指定 `CBROWSER_COMPOSE_PROJECT`、`CBROWSER_CONTAINER_NAME`、`CBROWSER_PREFIX`、`CBROWSER_HTTPS_PORT`、`CBROWSER_ALLOWED_ORIGIN` 与 `CBROWSER_SECRETS_DIR`，支持在同一宿主机并行运行隔离实例。
- **写时复制恢复点**：在线恢复点（`POST/GET /api/v1/restore-points` 与 `POST .../restore`）成套保存业务状态检查点与环境用户目录快照，恢复前校验磁盘余量与完整性，且与管理员会话及外部口令物理隔离。

## 4. 验收判据摘要

- [x] AC-001：`Dockerfile.core` 与 `Dockerfile.zygote` 构建上下文严格排除凭据与运行数据目录，非 root 只读根文件系统启动正常。
- [x] AC-002：`compose.core.yaml` 默认在宿主 `0.0.0.0:56661` 暴露明文 HTTP 服务（可用 `CBROWSER_BIND_ADDR=127.0.0.1` 收回本机），传入 `--tls-dir` 可启用 HTTPS；静态托管对 `/assets/*` 下发 `immutable` 缓存头，对 `index.html` 与 SPA 回退路由下发 `no-cache, must-revalidate` + `ETag`（支持 `HEAD` 与 `304` 协商）。
- [x] AC-003：`stop_grace_period: 60s` 保障停机期间活跃沙箱顺序回收并完整写入检查点。
- [x] AC-004：在线写时复制恢复点在磁盘空间不足或校验失配时失败封闭，不破坏现有数据。
