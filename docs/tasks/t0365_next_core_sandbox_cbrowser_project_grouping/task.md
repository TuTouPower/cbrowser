# Task spec

## 背景

- 来源：用户 2026-12-09 口述并附 OrbStack 截图；要求把浏览器环境 sandbox 归入 cbrowser 项目，核心与浏览器沙箱放在同一分组。
- 内容：`compose.core.yaml` 的 compose project 为 `cbrowser`（`CBROWSER_COMPOSE_PROJECT` 默认值），`cbrowser-core` 容器带 `com.docker.compose.project=cbrowser` 等标签，在 OrbStack 中归入 `cbrowser` 分组；`next_core` 沙箱由 `DockerSandboxBackend.spawn` 创建，命名为 `cbrowser-sandbox-<NNNN>-<runtime_instance_id 后 6 位>`，但 Engine API 路径的容器 payload（`_build_engine_container_payload`）未写任何 `Labels`、宿主 CLI 路径（`build_docker_run_args`）未加任何 `--label`，沙箱在 OrbStack/Docker Desktop 中只能散落于未分组的根列表。已实测本机 `docker ps -a`：`cbrowser-sandbox-0096-cc96dc`（Stopped，即截图中的容器）标签为空，与带 compose 项目标签的 `cbrowser-core` 不在同一分组。
- 范围线索：两条创建路径（Engine UDS API 与宿主 `docker run` CLI）须一致补齐 compose 分组标签，使沙箱与 `cbrowser-core` 同属 `cbrowser` 项目分组；分组标签的项目值来源（`CBROWSER_COMPOSE_PROJECT` 目前仅存在于 compose 文件侧、未传入 core 容器环境）与 `service` 标签取值留待立项阶段定契约。已完成的 t0050 是旧 supervisor 路径、单独 `<prefix>-profiles` 分组，与本条的 `next_core` 同核心项目分组诉求不重复。存量已停止沙箱的清理不在本条范围。
