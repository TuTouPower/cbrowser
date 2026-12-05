# 项目交接记录（Handoff）

- 更新时间：2026-12-06T00:06:30+08:00
- 当前分支：`main`
- 交出时 `head_commit`：`109c7054962fcfe3693c479466fbe992ff685fb9`（`109c7054`）

## 本轮已完成工作摘要

1. **任务链（`t127 -> t128 -> t129 -> t130`）、停机宽限配置（`244bd4c2`）及 `t131` 立项（`109c7054`）已合入 `main`**：
    - `t127`（`e9eb6d5`）：支持 `/api/v1/profiles/collection?status=running_exact`，工作台入口页精确展示运行中环境并保持会话画面纯净无遮挡。
    - `t128`（`a8a7f95`）：新建/编辑环境的代理选择框实时展示测速延迟与本地化错误说明。
    - `t129`（`82263de`）：沙箱防火墙采用表级 `table inet cbrowser_egress` 保留容器内 Docker `127.0.0.11:53` DNS NAT，统一解析并双通道注入非空 `effective_timezone`（`manual -> proxy -> host`）。
    - `t130`（`167232c`，链合并 `f9bb930`）：锁定根视口滚动边界与 `.sr-only` `relative` 包含块，新增常驻吸底 `CollectionPagination`（`20 / 50 / 100 / 200` 条/页）及环境/代理状态筛选与多维排序。
    - `244bd4c2`：`compose.core.yaml` 中 `core` 服务 `stop_grace_period` 设为 `60s`，保障沙箱顺序优雅停机。
    - `109c7054`：新增 `t131_static_cache_identity_model_and_atomic_restart`（`backlog`），规划单核静态缓存契约、环境身份配置模型纯净化与原子保存重启/启动闭环。
2. **全仓现行 Markdown 文档规范化修订**：
    - 按 `documentation.md` 完成根文档（`README.md`、`DOCKER_DEPLOYMENT.md`、`CHANGELOG.md`、`AGENTS.md` 项目特有区）、`assets/skills/cbrowser-agent/SKILL.md`、`docs/blueprint/*.md`、`docs/blueprint/decisions/*.md`（含新增 ADR 053 `20261205_single_core_cbsf_http_architecture.md`）、`docs/specs/*.md` 与 `docs/guides/*.md` 的现状收敛、单一权威对齐与链接核验。

## 当前工作区与门禁状态

- `docs/pending/` 待办队列为 `0` 条 `todo`；`docs/tasks/` 当前有 `1` 条 `backlog` 任务（`t131_static_cache_identity_model_and_atomic_restart`），其余任务均处于终态（`done` / `dropped`）。
- `md_kx` 格式化、`md_format.py --check`、模板契约测试（`pytest .repo_template/tests -q -m contract`）、仓库卫生门禁（`test_repo_hygiene.py`、`test_t051_generation_hygiene.py`）、`design:lint` / `design:check` 及全量链接/路径/零过时术语检查全部通过。

## 下一步建议

1. 按计划执行 `/task-run t131` 落地 `t131_static_cache_identity_model_and_atomic_restart` 并重建运行容器验证。
