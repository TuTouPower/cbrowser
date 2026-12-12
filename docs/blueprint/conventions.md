> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# 约定（项目级）

模板流程的编号与 Markdown 格式见 `.repo_template/docs/usage.md`「命名与格式」。本文定义 cbrowser 项目特有的技术栈约定、契约落点、路径隐私规范与代码标准。

## 1. 技术栈与工具链约定

- **后端**：Python 3.15+，使用 `uv` 管理虚拟环境与依赖；依赖唯一锁定来源为根 `pyproject.toml` + `uv.lock`，通过 `scripts/generate_requirements.sh` 仅导出 `core`（`config/docker/single_core/requirements.core.txt`）、`zygote`（`config/docker/single_core/requirements.zygote.txt`）与 `gate`（`scripts/gate-requirements.txt`）三份锁定清单，由门禁校验一致性并由两份单核 Dockerfile 直接消费，禁止手写并行依赖清单或无锁裸装。单核控制枢纽基于 ASGI 3.0（`uvicorn` + `cbrowser/next_core/`）、`httpx[socks]`、`websockets`、`geoip2` 与 `cryptography`（Ed25519 验签与宿主 Chrome AES-CBC 解密）实现，持久化采用内存权威状态图与 CRC32 追加写日志（`AuthoritativeStateStore`）。运行镜像统一固定 `python:3.15-slim-trixie` digest。
- **本地工具版本**：`.mise.toml` 固定 Node `26.13.0`（`engines.node=">=26.0.0 <27"`）与 Python `3.15.2`。
- **前端**：TypeScript `5.9.3` + React `19.3`，构建工具 Vite `8`（Rolldown），样式框架 Tailwind `4`（`@tailwindcss/vite`），状态管理 TanStack Query `5`，路由统一使用 `react-router` `8` 单包。因 `openapi-typescript@7.13.0` 的 peer 依赖要求 `typescript@^5.x`，TypeScript 固定为 `~5.9.3`。
- **远程画面与音频**：采用同源 WebSocket（`/stream/{profileId}/surface`）传输二进制 `CBSF` 增量脏矩形画面帧与 `CBAU` 压缩 PCM 音频帧，前端由原生 `NativeSurfaceCanvas` 解码渲染。
- **容器与部署**：生产编排入口为根 `compose.core.yaml` 与 `config/docker/single_core/{Dockerfile.core,Dockerfile.zygote}`，目标平台为 Linux Docker Engine（本地开发支持 macOS OrbStack）。

## 2. 契约与 Schema 落点

|类型|说明与示例|权威落点|
|---|---|---|
|**公开 HTTP API 契约**|供前端类型生成的 OpenAPI 3.1 JSON|`schemas/openapi/cbrowser_v1.json`（前端经 `npm run generate:api` 生成 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`，由 `npm run check:api` 门禁守护一致性）|
|**单核状态与校验权威**|内存权威状态图、值对象与校验规则（含 `DEFAULT_HTTPS_PORT`）|`src/backend/cbrowser/next_core/`|
|**跨模块中立工具**|端点归一、原子写、错误响应解析、脱敏|`src/backend/cbrowser/shared/{atomic_write,endpoints,error_response}.py`、`src/backend/cbrowser/redact.py`|
|**前端设计系统契约**|亮暗双模式颜色、字号、间距、圆角、组件与对比度声明|仓库根 `DESIGN.md`（生成 `src/frontend/src/styles/design_tokens.css`）|
|**任务与工作流元数据**|task / pending / spike / spec front matter 校验|`.repo_template/docs/task_template/` 与 `.repo_template/scripts/`|

## 3. 路径、无代际标识与隐私规范

- 当前全部 tracked 文本与未跟踪且未忽略的新文件（含 `docs/archive/`）不得出现开发者家目录绝对路径（包括 macOS、Linux、Windows 用户家目录或非白名单宿主机 root 家目录路径）；容器内固定系统账号（`cbrowser`/`appuser`/`pulse` 等）与 `/tmp` 不受限。该约束由 `tests/unit/test_repo_hygiene.py` 强制守护。
- `docs/spikes/` 中状态为 `completed` 或 `superseded` 的实验目录保持只读，不在仓库内就地运行；复现实验须先完整复制到 `.scratch/<probe_name>/` 按报告契约执行，临时探针凭据及 `probe_work/` 工作目录不得入库。
- **产品无代际自指**：默认数据根、现行文档（`README.md`、`DOCKER_DEPLOYMENT.md`、`CHANGELOG.md`、`docs/blueprint/`、`docs/specs/`、`docs/guides/`）、源码与脚本不得出现产品代际自指短语（受 `tests/unit/test_t051_generation_hygiene.py` 的 `PATTERNS` 清单守护）。库版本（如 Pydantic v2）、SemVer 发布号（`2.0.0`）与路由 `/api/v1` 不在此限。
- **容器存储挂载边界**：正式运行热数据统一存放于 `compose.core.yaml` 声明的 Linux named volumes（`state`、`auth`、`storage`、`vault`、`artifacts`、`runtime` 及只读 `engine_cache`）；宿主机路径仅用于只读口令文件挂载（`/run/secrets/admin_password`）及显式离线导入/备份。

## 4. 编码、日志与格式化规范

1. **凭据零硬编码与零回显**：严禁在源码、日志、状态检查点、SSE 事件、测试快照或 Docker 镜像中写入明文管理员口令、会话令牌、自动化 Bearer 令牌、CloakBrowser 许可证或代理密码；代理响应统一使用脱敏链接（不含密码）。
2. **沙箱最小权限**：浏览器沙箱容器必须保持非 root（`UID/GID 1000`）、只读根文件系统与 `--cap-drop=ALL`，仅对 `/tmp`、本环境专属 `/data/profile` 与 `/exchange` 目录开放写权限。
3. **结构化日志与隐私隔离**：生产代码禁止裸 `print` / `console.log`，统一使用模块级日志记录器；严禁记录剪贴板文本、输入法组合串、Cookie 或截图二进制内容。
4. **格式化标准**：
    - Python 代码采用 4 空格缩进并遵循 Ruff 规范。
    - 前端 TypeScript / CSS 代码采用 2 空格缩进。
    - Markdown 文档统一通过 `md_kx`（及 `python3 .repo_template/scripts/md_format.py --check`）格式化，表格采用无多余内侧空格的 compact 格式。

## 5. 原子写原则

写入权威状态文件（`state_checkpoint.json`、`admin_sessions.json`、封存清单、`progress.md` front matter、`docs/pending/` 条目等）必须采用「同目录独占临时文件 -> `fsync` -> `os.replace`（必要时含父目录 `fsync`）」原子替换流程，确保异常断电或并发读取不会产生半截损坏文件。模板文档工具使用 `repo_task.documents.atomic_write_text`，后端共享组件使用 `cbrowser.shared.atomic_write.atomic_write_text` 及 `next_core` 内置原子写封装。

## 6. `DESIGN.md` 权威与语义 Token 门禁

- 仓库根 `DESIGN.md` 是前端颜色、字体、间距、圆角、阴影与组件尺寸的唯一权威来源；执行 `npm --prefix src/frontend run design:tokens` 生成 `src/frontend/src/styles/design_tokens.css` 与 `public/` 品牌图标产物，禁止手改生成文件。
- 前端业务源码（`src/frontend/src/` 下除 `generated/`、`styles/` 与测试文件外）严禁使用 Tailwind 默认调色板类、`white`/`black` 类、数值型尺寸间距类或 hex/rgb/hsl/oklch 颜色字面量，由 `npm --prefix src/frontend run design:lint` 与 `design:check` 门禁零豁免拦截。
- 生产组件内凡包含 `.sr-only`（`position: absolute`）子元素的容器必须显式声明定位包含块（如 `relative`），防止绝对定位无障碍节点逃逸到外层视口撑高滚动容器。

## 7. 统一错误契约（`ErrorResponse`）

- 全部 HTTP API 的错误响应体统一采用单一结构 `ErrorResponse`（权威实现位于 `next_core/serializers.py:format_error_response`，`control_server.py` 同名重导出；跨模块解析器位于 `cbrowser/shared/error_response.py`）：包含必填字段 `error`（稳定机器码）、`message`（可读说明）、`retryable`（布尔值）及可选结构化字段 `details`。
- 429 限流固定返回 `error="rate_limited"` 并附 `Retry-After` 头，422 校验错误在 `details` 中携带字段级定位信息，409 资源占用（如 `proxy_in_use`、`extension_in_use`）在 `details` 中携带引用计数明细。

## 8. ADR 与交接记录维护

- 新增或变更架构级决策时，在 `docs/blueprint/decisions/YYYYMMDD_<slug>.md` 记录新 ADR，在受影响的 `decisions/` 条目补充 `Superseded` 状态链接，并同步更新对应的 `docs/blueprint/` 与 `docs/specs/`。
- `docs/handoff.md` 仅维护当前分支、`head_commit`、近期收口摘要与下一步建议。
