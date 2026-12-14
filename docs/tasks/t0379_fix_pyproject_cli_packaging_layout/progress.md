---
tid: "t0379"
slug: "fix_pyproject_cli_packaging_layout"
title: "补齐 pyproject.toml src/backend 打包映射与 CLI 运行时依赖以恢复全局 cbrowser-agent"
kind: "bug"
created_at: "2026-12-13T03:57:10+08:00"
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
spec: ""
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 先在 `tests/unit/test_agent_executor_cli.py` 增加 `test_pyproject_declares_src_backend_package_layout_and_cli_runtime_deps` 验证红灯失败（缺 `[build-system]`）。
- 在 `pyproject.toml` 补齐 `[build-system]`（`setuptools.build_meta`）、`[tool.setuptools]`（`package-dir = {"" = "src/backend"}` 与 `packages.find` `where = ["src/backend"]`）及 `[project].dependencies`（`httpx[socks]==0.28.1`、`websockets==17.4`、`cryptography==50.0.2`），随后离线运行 `uv lock --offline`（`cbrowser` 由 `virtual` 转为 `editable`）并复核 `scripts/generate_requirements.sh --check` 零漂移。
- 执行 `uv tool install --reinstall --editable .` 后直接在宿主机调用全局 `cbrowser-agent --help`、`cbrowser-agent skill`、`cbrowser-agent status`、`cbrowser-agent profiles list --limit 2` 与 `cbrowser-agent chrome-import discover --json` 全部正常返回。
- 2026-12-13T03:59:28+08:00 | finished: draft -> done (delivery_mode=direct; base=15fc74253c13)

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
- 测试：`scripts/run_gates.sh` 证据模式（`.scratch/t0379_gate_evidence/manifest.json`，`all_passed: true`）：`protocol_drift_check`、`requirements_check`（`generate_requirements.sh --check`）、`design_lint`、`design_check`、`frontend_build` 均 exit 0；`contract` 416 passed / 1 skipped（417 cases >= 417）、`unit` 413 passed + 34 subtests + 1 serial（414 cases >= 400，含新单测与 `test_t034_dependency_lock.py`）、`integration` 22 passed（22 cases >= 22）、`frontend_test` 842 cases（106 files）。
- 黑盒：宿主机执行 `uv tool install --reinstall --editable .` 重装独立工具环境后，全局命令 `~/.local/bin/cbrowser-agent` 实际执行 `--help`、`skill`、`status`（直连线上 `127.0.0.1:56661` 返回 11 环境 / 173 代理 / 2 恢复点）、`profiles list --limit 2` 与 `chrome-import discover --json` 均成功。
- review：无（`delivery_mode=direct`，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 补齐 `pyproject.toml` 的 `src/backend` 包目录映射与 `cbrowser-agent` CLI 运行时依赖并同步 `uv.lock`，恢复宿主机 `uv tool install --reinstall --editable .` 后全局 `cbrowser-agent` CLI 开箱可用，同时保持镜像依赖分组零漂移。

### 长期文档闭环

- specs_index: not_applicable: 仅修复 `pyproject.toml` 既有 CLI 入口打包布局与运行时依赖以实现已文档化的 `uv tool install` 安装指引，未改变长期架构或接口规格。
