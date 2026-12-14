---
tid: "t0393"
slug: "remove_capture_preview"
title: "移除采集预览功能（capture_preview 整套退役）"
kind: "entry"
created_at: "2026-12-14T20:28:59+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0393_remove_capture_preview"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "5fe64b2c675c68b68500e73c90ee84a2a0dd5bde"
spec_source_sha: "094b221f451e67c5a55b10b88767ba81232fa4ce"
depends_on: "t0392"
conflicts_with: "t0392"
spec: ""
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-14T21:41:19+08:00 | promoted: draft -> todo (review_level=full)
- 删除面（符号扫描圈定）：后端 state_store 字段/即时策略、serializers、profile_routes 两端点、media 图片端点、coordinator/backend/guest 调用链、storage 快照存储、agent CLI 命令与客户端；前端卡片预览图/按钮/开关/toast/API/SSE 通道/i18n；OpenAPI schema 路径与字段删除后重生成类型，field classification 重生成；spec profile_preview 置 retired。
- 共用保留：`encode_rgba_to_png`（guest capture-once CLI 仍用）、读屏器与 `_last_rgba`、`capture_once_cbsf`。
- 存量兼容：`_pick_fields` 丢弃未知字段，旧 checkpoint/WAL（含 capture_preview/preview_captured_at）可正常载入（t131 夹具去字段后全绿）。
- 附带修复既存断裂：clean_slate E2E 首帧等待在 t0389 默认停采后需先 request_keyframe（补发后通过）；p195 并发用例的 capture_preview 任务迁移为 request_keyframe。
- 门禁计数同步：删除预览专属测试后 frontend_test 实测 829（原 837），unit 实测仍高于下限；`check_gate_count` 与 testing.md 同步为 829。
- Round 1 修复：删孤儿 `PreviewInterestRequest` 组件并重生成类型；清理现行文档（profile_management/architecture/security/agent_executor/webrtc_remote_display/testing.md/skill_guide）预览表述；删 guest 未用 base64 与过期注释；t131 夹具恢复旧预览键并断言丢弃（hasattr/导出双键 NotIn）；新增退役锁定测试（integration 端点 404 + 序列化双键缺失、CLI 子命令拒绝、前端入口缺席断言）；t120 样例改存活端点、SSE 测试更名 sse.event_typed 且载荷事件改未知事件名、t0391 docstring 与用例名同步；clean_slate 第二阶段断言 keyframe 回执为真。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-14T22:14:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0393_code_f0001|important|已修|删 PreviewInterestRequest 组件并重生成类型，schema/生成文件 preview 扫描归零|schemas/openapi/cbrowser_v1.json|
|t0393_code_f0002|important|已修|清理现行 spec/blueprint/skill guide 预览表述|profile_management/architecture/security/agent_executor/webrtc/testing|
|t0393_code_f0003|minor|已修|删未用 base64 import，注释改 capture-once 语义|guest_daemon.py|
|t0393_test_f0001|important|已修|t131 夹具恢复旧键并断言丢弃（hasattr/NotIn）|test_t131|
|t0393_test_f0002|important|已修|补端点 404/序列化无字段/CLI 拒绝/前端缺席退役断言|test_t0393_preview_retirement 等|
|t0393_test_f0003|minor|已修|t120 样例改存活端点、SSE 文件更名与载荷改名、t0391 docstring 同步|多文件|
|t0393_test_f0004|minor|已修|clean_slate 第二阶段断言 keyframe 回执为真|test_clean_slate_container_e2e.py|

### Round 2 (2026-12-14T22:27:02+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0393_test_f0005|minor|遗留|表单已删字段缺席循环未含 capture_preview，双轴 PASS 后按规则旁支承接|t0398|

Round 2 代码轴零 finding（PASS）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：后端全量 `tests/unit tests/integration` 736 passed（含新增退役锁定测试）；前端 `npm test` 104 文件 829 passed（含类型检查）、`design:lint` 0/0、`design:check` 通过、`check:api` 通过、`build`+dist 校验通过；容器 E2E 13 passed（clean_slate + p192 + t0388，独立引擎缓存卷 cbrowser-e2e-engine-cache）。
- 黑盒：真实双镜像容器 E2E（clean_slate 含真实沙箱启停/CBSF/输入、p192 真实浏览器 UI）全过，覆盖预览退役后的正常打开/推流/输入路径；证据见 `.scratch/e2e_t0393/`（e2e 运行输出归档于本机 pytest 终端记录，关键结论：13 passed）。
- review：Round 1 双轴 FAIL（代码 2 important/测试 2 important）→ Round 2 双轴 PASS（代码零 finding；测试 1 minor 遗留 t0398）；全部 AC TICK-VALID。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 采集预览整套退役：字段、端点、调用链、快照、CLI、前端入口与 SSE 通道全删，共用采集/推流路径不变，存量状态兼容载入。
- 遗留 minor 1 条转旁支 t0398（见 Round 2 处置表）。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
