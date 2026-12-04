# 项目交接记录（Handoff）

- 更新时间：2026-12-05T06:42:00+08:00
- 当前分支：`main`
- 交出时 `head_commit`：`f9bb9307577b17141d65ee27ce126e719c09ffac`（`f9bb930`）

## 本轮已完成工作摘要

全部积压待办（`p202`–`p206`）已转入线性正式任务链（`t127 -> t128 -> t129 -> t130`），严格遵循 `.repo_template`、`AGENTS.md` 与 `DESIGN.md` 完成 TDD 先红后绿、独立评审闭环并合入 `main`：

1. **`t127`（`e9eb6d5`，承接 `p205` + `p206`）**：修复单核控制面 `/api/v1/profiles/collection` 与 `AuthoritativeStateStore.query_profiles` 对 `status=running_exact` 的支持，消除工作台入口页（`/session`）将全部运行中环境过滤为空并误报「当前没有运行中的环境」的故障；同时彻底移除历史 Selkies WebRTC 时代遗留的左下角 `ClipboardPermissionHint` 常驻浮层与 `clipboard_bridge.ts`，核查确认全量会话覆层均为按需交互控件。
2. **`t128`（`a8a7f95`，承接 `p203`）**：扩展 `SelectOption` 富文本 `description` 插槽与 `ProfileNetworkSection` 代理候选展示，在新建/编辑环境的代理下拉框中直接显示可用延迟（绿色 `{latency_ms}ms` 或「可用」）、本地化失败原因（红色语义字）及测速中/未测速提示，避免误绑故障或高延迟代理。
3. **`t129`（`82263de`，承接 `p202`）**：将 `linux_sandbox_driver.py` 的全局 `flush ruleset` 重构为仅幂等替换自有 `table inet cbrowser_egress`（`table` + `delete table` + 重建），完整保留容器网络命名空间内 Docker 原生 `table ip nat`（`127.0.0.11:53` 嵌入式 DNS 规则），直连模式显式放行 `127.0.0.11` UDP/TCP DNS 转发、代理模式维持双栈 `policy drop`；同时建立 `resolve_effective_timezone`（`manual -> proxy -> host`）统一解析并双通道注入 `--timezone=` 与 `TZ=`，解耦切换语言对自动时区的静默覆写，并在表单、表格、卡片、会话详情统一展示生效时区及自动标识。
4. **`t130`（`167232c`，承接 `p204`，链合并 `f9bb930`）**：在 `globals.css` 锁定 `html, body, #root`（`overflow: hidden; overscroll-behavior: none;`）并为 `AppLayout` 外壳、`<main>` 及全仓生产组件 `.sr-only` 父容器补齐 `relative` 包含块、统一 `ProxyListPage` `p-lg` 留白，根除列表下滑时半屏黑底错位腰斩；为集合查询接入 `keepPreviousData` 并新增常驻吸底 `CollectionPagination`（`total > 0` 单页/多页常驻，支持 `20 / 50 / 100 / 200` 页容量切换记忆、页码直达点击，与 `BatchActionBar` 同栈无遮挡共存，后端/OpenAPI 分页上限提升至 `200`）；补齐代理管理四态 `status` 筛选（含批量测速透传）与多维排序（最新添加 / 延迟升序 / 名称正倒序 / 引用数 / 可用状态 + 表头快捷排序），并将环境管理「手动排序」收敛为「默认排序」、新增运行状态与名称倒序排序及表头快捷排序、修正 `sort=recent` 严格按真实启停时间降序排列。

## 当前工作区与门禁状态

- `docs/pending/` 待办队列为 `0` 条 `todo`，`docs/tasks/` 全部任务（至 `t130`）均处于终态（`done` / `dropped`）。
- OpenAPI 类型同步（`npm run check:api`）、`DESIGN.md` 门禁（`design:lint` 0 error / 0 warning、`design:check`）、前端严格类型检查（`test:types`）、前后端单元/集成测试、仓库卫生检查（`test_repo_hygiene.py`）及离线生产构建（`verify:dist`）全部通过。

## 下一步建议

1. 如需更新运行中的单核容器镜像，可在宿主终端重新构建 `cbrowser-core:2.0.0` 并重启 `compose.core.yaml` 服务，即可在真实环境中直接验证直连环境正常解析上网、工作台精准展示运行环境、常驻分页容量切换及环境/代理筛选排序。
2. 如在非沙箱宿主终端执行包含本地监听套接字与真实 Docker 容器的全量门禁，可运行 `scripts/run_gates.sh`（或附带 `CBROWSER_RUN_E2E=1`）产出完整门禁证据。
