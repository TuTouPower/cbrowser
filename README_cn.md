# cbrowser

[English](README.md) | 简体中文

cbrowser 是面向隐私浏览器与多身份隔离的单机 Docker 管理系统。系统采用单核控制枢纽（`next_core`）加预热容器沙箱（`cbrowser-zygote`）的双镜像架构，以 Google Chrome 作为官方管理端，通过同源二进制 `CBSF/CBAU` WebSocket 流与原生 Canvas 实现低延迟远程画面与音频传输，并为每个环境提供独立的容器网络、字体白名单与存储隔离。

## 1. 架构概览

- **`cbrowser-core`（单核控制枢纽）**：单进程 ASGI 服务，统一承载前端静态资源、`/api/v1/*` 控制接口、`/api/v1/events` 增量 SSE、`/stream/{profileId}/surface` 二进制 `CBSF/CBAU` 表面流及 `/api/v1/automation/profiles/{profileId}/cdp` 受控自动化围栏；状态由内存权威状态图与 CRC32 追加写日志（WAL）持久化。
- **`cbrowser-zygote`（隔离浏览器沙箱）**：每个运行环境独立启动非 root、只读根文件系统的容器沙箱，内置 CloakBrowser 隐私指纹引擎、Xvfb/Openbox、PulseAudio、`guest_daemon` 脏矩形采集与表级 `nftables`（`inet cbrowser_egress`）双栈出站防火墙。
- **详细设计与契约**：完整拓扑与模块边界见 [系统架构](docs/blueprint/architecture.md)，领域术语见 [领域模型](docs/blueprint/domain.md)。

## 2. 核心界面特性

- **极简导航外壳**：左侧栏固定提供「环境管理 / 代理管理 / 文件（`/files`）/ 工作台」主导航与左下角「设置」弹窗入口（支持亮暗双模式、中英文切换、空闲自动休眠、平台字体包与受管扩展库），支持 200–360px 拖宽与 72px 图标栏折叠。
- **环境管理与身份对齐**：支持按状态、分组、系统平台（Windows / macOS）、代理筛选与多维排序（默认、运行状态、最近活跃、名称正倒序、创建时间），常驻底部分页器支持 `20 / 50 / 100 / 200` 条切换；自动解析生效时区（手动 -> 代理地区 -> 宿主机时区）并在代理下拉框实时显示测速延迟与故障原因。
- **代理库与并发测速**：支持四格式代理链接一键录入、协议/国家/城市/状态四维筛选与多维排序，通过服务端异步作业并发探测真实出口 IP、地理位置与毫秒延迟。
- **1–6 窗统一工作台**：单窗（`/session/:profileId`）与多窗分屏（`/session?view=split`）共用同一原生 `NativeSurfaceCanvas` 舞台，支持拖拽换位、分隔线调比例、按需粘贴门控与零重挂载全屏专注模式。

## 3. 快速部署

前置条件：运行中的 Linux Docker Engine（macOS 推荐使用 OrbStack）、Docker Compose v2 与 Node.js 26 LTS。先按 [部署手册](DOCKER_DEPLOYMENT.md) 准备仅属主可读（`0600`）的管理员口令文件，再从仓库根目录执行构建与启动：

```bash
npm --prefix src/frontend run build
docker volume create cbrowser-data
docker build -f config/docker/single_core/Dockerfile.core -t cbrowser-core:2.0.0 .
docker build -f config/docker/single_core/Dockerfile.zygote -t cbrowser-zygote:2.0.0 .
docker compose -f compose.core.yaml up -d
```

确认 `docker compose -f compose.core.yaml ps` 中 `cbrowser-core` 处于 `Up` 状态且健康端点 `GET /api/v1/health` 返回 `"status": "ok"` 后，在同一台机器的 Google Chrome 中访问本机默认入口端口 `56661`（明文 HTTP 回环地址）登录管理界面。

## 4. 运维与研发导航

- **部署与运维**：卷布局、环境变量、可选 TLS/反向代理、多实例隔离、写时复制恢复点与故障排查见 [容器化部署与运维手册](DOCKER_DEPLOYMENT.md) 与 [单核架构交付与独立验收手册](docs/guides/clean_slate_verification_handover.md)。
- **研发与门禁**：代码与文档约定见 [项目约定](docs/blueprint/conventions.md)，全量质量门禁入口为 `scripts/run_gates.sh`（契约定义见 [测试门禁规范](docs/blueprint/testing.md)），任务记录位于 `docs/tasks/`。
