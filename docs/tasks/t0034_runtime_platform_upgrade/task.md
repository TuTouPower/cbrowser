# Task spec

## 背景

`docs/plan_20261105_ui_redesign.md`（D7、D10，用户 2026-11-05 确认）要求运行时、基础镜像、依赖锁定与 Caddy 升到当前最新稳定版本，只保留有事实依据的例外。Selkies 升级在 t043 单独交付（2026-11-05 按审阅拆出，使 Selkies 的兼容风险有独立的回退边界）。2026-11-05 于 main@3101540 核实现状：

- 全部 Python 镜像基于 `python:3.12-slim-bookworm`（digest 固定），Browser 镜像的辅助阶段基于 `debian:bookworm-slim`；`pyproject.toml` 为 `requires-python = ">=3.12"`；`scripts/run_gates.sh` 固定 Python 3.12，依赖取自 `scripts/gate-requirements.txt`。
- 没有 `uv.lock`。各镜像依赖分散在 `config/docker/*/requirements.{in,txt}`；`src/backend/requirements.txt` 无任何引用（遗留原生打包）。
- SQLAlchemy 2.0.43、Alembic 1.16.5、aiosqlite 0.21.0。
- Caddy 镜像 2.8-alpine。
- 本机 Node 与 Python 由 mise 管理（`~/.local/share/mise`）。用户 2026-11-05 授权执行时用 mise 安装所需版本。
- cloakbrowser 封装库按 D7 锁定 0.6.4：0.6.4 无 key 模式使用免费 Chromium 146 内核，不校验 license、无并发上限；0.7.0 删除了无 key 路径（无 key 时自动申领免费 key，免费 key 只允许 1 个并发会话，见 0.7.0 `download.py` 的 `ensure_binary`）。

## 契约区

### 范围

- Python 升到最新稳定版本（plan 基线 3.15）：全部镜像、本地门禁与 `requires-python` 一致；仓库固定本地工具版本，执行时用 mise 安装。
- 全部基础镜像升到 Debian 最新稳定版（trixie），digest 固定；适配 apt 包名变化。
- Python 依赖以 `pyproject.toml` + `uv.lock` 为唯一锁定来源：各镜像 requirements 与门禁依赖由 `uv export` 按依赖组生成，门禁校验生成物与锁文件一致；删除 `src/backend/requirements.txt` 与手写的重复依赖清单。
- SQLAlchemy、Alembic、aiosqlite 升到最新版本，移除已弃用用法。
- Caddy 升到最新 2.x，适配 Caddyfile。
- 新增 ADR：cloakbrowser 锁定 0.6.4（D7），写明原因与复查条件（上游恢复无 key 路径）。
- 记录各组件目标版本。

### 非范围

- Selkies 升级（t043）。
- 业务行为与 schema 变化（t035）。
- 局域网访问（t042）。
- 前端工具链（t033）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：每个运行镜像（API、Gateway、Supervisor、Browser、Stream、Caddy）的基础镜像都以 digest 固定；同一源码两次干净构建得到的 Python 与系统包集合一致。
- [x] AC-0002：Python 依赖只有 `uv.lock` 一处锁定来源。各镜像内安装的 Python 包与 `uv.lock` 导出结果一致；生成的 requirements 被手改或与锁文件不一致时门禁失败；仓库不存在其他手写的 Python 依赖锁定清单。
- [x] AC-0003：`scripts/run_gates.sh` 用与镜像相同的 Python 主次版本运行全部 suite 并通过；本地解释器版本不符时门禁失败并输出所需版本。
- [x] AC-0004：`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 全量真实栈 E2E 无头通过。
- [x] AC-0005：经 Caddy 的 HTTPS 访问、静态资源、`/api/v1` 与 `/stream/*/signal` 转发行为与升级前一致，由 E2E 覆盖。
- [x] AC-0006：部署脚本在隔离实例（独立 project、prefix、端口、数据目录）上完成一次新 release 发布，再回退到上一 release，两次均通过健康检查；其他实例不受影响。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 来源：`docs/plan_20261105_ui_redesign.md` WP02、WP04 与第 7 节（2026-11-05 于 main@3101540 核实，结论见背景）。plan 已核对 19 个原生依赖均有 cp315 aarch64 wheel 或 abi3/纯 Python 兜底，实施时以 `uv lock` 解析结果为准。

### 有意不测

- 无。

### 测试策略

- 依赖一致性：门禁对比镜像内已安装包清单与 `uv export` 结果。
- SQLAlchemy 升级以全量 unit / integration 覆盖异步路径；以把 `DeprecationWarning` 视为错误的方式检查弃用用法残留。
- 所有浏览器测试无头运行。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- Debian trixie 下 Browser / Stream 镜像所需 apt 包名与可用性：**已验证结论（全部可用）**。以 `python:3.15-slim-trixie` 容器实跑 `apt-cache show`，逐项核对 build-essential、libx11/xext/xfixes/xtst/pulse/glib/gstreamer 的 `-dev` 与运行时库、gstreamer1.0-plugins-{base,good,bad,ugly}/tools、pulseaudio-utils、x11-utils、x11-xkb-utils、procps、curl、tini、iptables、xautomation、xvfb、openbox、fonts-wqy-{microhei,zenhei} 共 34 项，全部返回 OK，无包名变化。
- Caddy 最新版对现有 Caddyfile 语法与 `tls internal` 的行为：**已验证结论（保持）**。Caddy 2.11.8（`caddy:2-alpine` digest `sha256:70b3180...`）对现有 Caddyfile 执行 `caddy validate`，返回 `Valid configuration`；`auto_https disable_redirects`、`default_sni 127.0.0.1`、`tls internal` 与 `handle` 三段转发均被接受，仅提示格式未 `caddy fmt`（非错误）。E2E 的 AC-0005 覆盖转发行为。

### 风险与回退

- 风险：trixie 缺包导致 Browser 镜像无法构建；SQLAlchemy 2.1 改变异步会话行为。
- 回退：发布层按 ADR 017 回退到上一 release；源码层回退本 task commit。

### 依赖与约束

- 依赖 t032：t032 正在 main 工作区针对当前镜像做真实环境验收，本 task 会替换这些镜像，须在 t032 合入后开始。
- 用户已授权执行时用 mise 写 `~/.local/share/mise` 安装 Python（2026-11-05）。
- 只动本 task 的隔离实例，不碰其他会话或 task 的部署实例（如 `cbrowser-t032*`）。
- 所有浏览器测试无头运行。

### Finalization 时更新的 blueprint

- `docs/blueprint/decisions.md`：cloakbrowser 锁定 0.6.4 ADR；Python、Debian、依赖单一来源与各组件目标版本。
- `docs/blueprint/conventions.md`：技术栈版本、依赖管理与本地工具版本约定。
- `docs/blueprint/testing.md`：Python 版本与依赖一致性门禁。
- `docs/specs/release_deployment.md`：版本相关条目。
