---
tid: "t0364"
slug: "chrome_import_container_script"
title: "抽出 Chrome 数据导入容器脚本并接入 cbrowser skill"
kind: "entry"
created_at: "2026-12-09T18:50:29+08:00"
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
spec: "agent_executor"
note: "scripts/import_chrome_to_container.py 一键编排已有 exporter 链路，SKILL.md 增调用章节"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 草稿先行提交（`abf080e2`），工作区干净后按 task-fix 直修准入判定：状态 draft、纯编排增量复用既有 exporter 链路、不改生产契约。
- 新增 `scripts/import_chrome_to_container.py`：discover/export 双子命令；按名称/`prf_` id 解析指定环境并 stopped 预检；cookies/passwords/新建出口组合校验前置；默认仓库口令文件回环登录（直连忽略环境代理）；提交后等待作业终态。
- 同步调用面：`assets/skills/cbrowser-agent/SKILL.md` §2.4 增一键导入章节与命令契约，`docs/specs/agent_executor.md` §1 增编排脚本条目。
- 2026-12-09T18:53:15+08:00 | finished: draft -> done (delivery_mode=direct; base=abf080e24fdf)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

无（delivery_mode=direct，跳过独立审阅）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`PYTHONPATH=src/backend uv run pytest tests/unit/test_t0364_import_chrome_script.py tests/unit/test_t0352_chrome_host_exporter.py tests/unit/test_t0177_chrome_import.py tests/unit/test_repo_hygiene.py tests/unit/test_t051_generation_hygiene.py -q` 48 passed；`uv run pytest .repo_template/tests -q -m contract` 408 passed, 1 skipped；`ruff format` 已应用，`ruff check` 余项与仓内现存 exporter 同类（盲捕获等既有风格）；真机冒烟：脚本 `discover --json` 只读列出本机 Chrome 配置成功，未确认钥匙串时 `export` 在触碰快照前以 `invalid_args` 失败
- 黑盒：未执行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`（运行时镜像 env 未配置）；编排链路由 mock 全路径单测 + 本机 discover/校验冒烟覆盖，真机解密导出仍沿用 t0353 已验收的 exporter 链路且受既有确认门约束
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 新增一键编排脚本 `scripts/import_chrome_to_container.py`（discover/export、目标解析与 stopped 预检、组合校验、作业等待），`cbrowser-agent` skill §2.4 已可直接按章节调用；新增编排单测 11 例全绿，既有 exporter/导入引擎测试全绿。

### 长期文档闭环

- specs_index: 已更新 `docs/specs/agent_executor.md` §1 编排脚本契约条目，并在其 front matter `tasks` 登记 t0364
