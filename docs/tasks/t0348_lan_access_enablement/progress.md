---
tid: "t0348"
slug: "lan_access_enablement"
title: "开放局域网访问：可配置宿主绑定地址与允许来源"
kind: "entry"
created_at: "2026-12-08T13:19:43+08:00"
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
spec: "access_control,release_deployment"
note: "来源：t0187 parked 复活；用户 2026-12-08 要求打开局域网访问并关闭 t0187"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-08：用户明确要求打开局域网访问。`compose.core.yaml` 端口改为 `${CBROWSER_BIND_ADDR:-0.0.0.0}:${CBROWSER_HTTPS_PORT:-56661}:8080`；本地 `.env` 设 `CBROWSER_BIND_ADDR=0.0.0.0`，并把 `http://192.168.31.76:56661` 加入 `CBROWSER_ALLOWED_ORIGIN`。
- 部署：`docker compose -f compose.core.yaml up -d` 重建 `cbrowser-core`；`docker ps` 显示 `0.0.0.0:56661->8080/tcp`；`curl http://192.168.31.76:56661/api/v1/health` 返回 200；容器环境含局域网允许源。
- 测试：新增 `tests/unit/test_t0348_lan_bind.py` 断言默认绑定与允许源；与 t126/t054 相关用例共 14 passed；`tests/unit` + `tests/integration` 全量回归通过。
- 安全说明：默认明文 HTTP，口令与 session 在局域网可被嗅探；已在部署手册标注，仅建议可信内网，需要加密时走反代 HTTPS 或内置 TLS。
- 2026-12-08T13:30:22+08:00 | finished: draft -> done (delivery_mode=direct; base=7f7214158e63)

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
- 测试：定向 `tests/unit/test_t0348_lan_bind.py` 2 passed；相关 `test_t126`/`test_t054` 共 14 passed；`tests/unit` + `tests/integration` 全量通过
- 黑盒：真实部署 `docker compose -f compose.core.yaml up -d`，`docker ps` 显示 `0.0.0.0:56661->8080/tcp`，`GET http://192.168.31.76:56661/api/v1/health` 返回 200
- review：无（delivery_mode=direct，用户明确授权）
- AC 判定：草稿直修不适用

### 结果摘要

- 单核部署默认绑定 `0.0.0.0:56661`，可用 `CBROWSER_BIND_ADDR=127.0.0.1` 收回本机；实际访问源须加入 `CBROWSER_ALLOWED_ORIGIN`。
- 已在本机部署生效并验证局域网 IP 健康端点可达。

### 长期文档闭环

- specs_index: 已更新 `docs/specs/release_deployment.md` 与 `docs/specs/access_control.md`，并登记 t0348。
