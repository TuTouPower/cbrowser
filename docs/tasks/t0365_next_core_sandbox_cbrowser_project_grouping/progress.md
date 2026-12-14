---
tid: "t0365"
slug: "next_core_sandbox_cbrowser_project_grouping"
title: "next_core 浏览器沙箱容器归入 cbrowser compose 项目分组"
kind: "entry"
created_at: "2026-12-09T19:29:23+08:00"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: "release_deployment"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-09 经 `/task-auto-run` 闸门 1 确认直修：`service` 标签用 `<NNNN>-sandbox`，project 标签跟随 `CBROWSER_COMPOSE_PROJECT`。
- 复现：`tests/unit/test_t0365_sandbox_compose_grouping.py` 5 项先红（`compose_project` 参数与标签均不存在）；本机实测存量沙箱 `cbrowser-sandbox-0096-cc96dc` 标签为空。
- 修复：`DockerSandboxBackend` 新增 `_compose_labels` 单点生成分组标签，Engine API payload 写 `Labels`、宿主 CLI 路径加 `--label`；`cli.py` 新增 `--compose-project`（默认取 `CBROWSER_COMPOSE_PROJECT` 或 `cbrowser`）并传入后端；`compose.core.yaml` 的 core 服务透传该环境变量。标签仅作分组元数据，归属/清理逻辑不读取。
- 2026-12-09T19:38:16+08:00 | finished: draft -> done (delivery_mode=direct; base=58e13940a12c)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`.scratch/gate_venv/bin/python -m pytest tests/unit/test_t0365_sandbox_compose_grouping.py -q` 5 passed（先红 5 failed）；相关回归集（t122/t129/next_core_subsystems/p194/p195/agent_unified_cli）31 passed；`.scratch/gate_venv/bin/python -m pytest .repo_template/tests -q -m contract` 416 passed, 1 skipped；三改动 Python 文件 `py_compile` 通过（门禁套件无 Python Ruff 项，本机无 ruff 二进制）
- 黑盒：`.scratch/t0365_blackbox_probe.py` 用生产构建器生成的 `--label` 参数在真实 Docker 创建临时容器，daemon 侧标签为 `com.docker.compose.project=cbrowser`、`com.docker.compose.service=0001-sandbox`，探针容器已清理；未跑全量 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`（标签为纯元数据，Engine 路径由 payload 单测断言、CLI 路径由真机 daemon 核验）
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- `next_core` 沙箱容器两条创建路径现统一携带 compose 分组标签，与 `cbrowser-core` 同属 `CBROWSER_COMPOSE_PROJECT` 项目分组；存量已停止沙箱待重建后自然带标签，本条不清理存量。

### 长期文档闭环

- specs_index: 已在 `docs/specs/release_deployment.md` front matter `tasks` 登记 t0365；该规约「同机多实例参数化」条目已含 `CBROWSER_COMPOSE_PROJECT`，正文无需改动
