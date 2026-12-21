---
tid: "t0412"
slug: "direct_browser_download_to_host"
title: "隐私浏览器下载直接保存到本机，不经过环境文件中转"
kind: "entry"
created_at: "2026-12-21T08:35:25+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0412_direct_browser_download_to_host"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "e6502ce73cd3828c405d85d37203c5806deb099e"
spec_source_sha: "e6502ce73cd3828c405d85d37203c5806deb099e"
depends_on: ""
conflicts_with: ""
spec: "storage_and_artifacts"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-21T10:02:14+08:00 | promoted: draft -> todo (review_level=full)
- 2026-12-21：新增 `PendingDownloadManager`（`pending_downloads.json` 持久索引、单环境配额、静默期/临时文件/待投递活跃计数、一次性领取租约与超时回收）及 `pending-downloads` 查询/领取/内容/确认/释放路由与 `pending_downloads_changed` SSE；后台 watcher 改为扫描待投递并跳过历史下载 Artifact，不再把新下载登记为 Artifact；环境批量/直接删除均清理待投递临时文件与记录。
- 2026-12-21：前端新增 `usePendingDownloadDeliverer`（挂载/SSE/聚焦/联网/轮询触发，同源流式读取、校验大小、触发宿主默认下载、确认删除、冲突跳过与失败释放重试）；`ApiClient` 与 OpenAPI/生成类型补齐待投递契约；`ControlPlaneClient` 文件桥合并待投递下载以保持 CLI/站点下载拉取能力。
- 2026-12-21：同步 `docs/blueprint/artifacts.md`、`docs/blueprint/frontend.md` 与 `docs/specs/storage_and_artifacts.md`；更新旧下载对账测试到待投递语义并新增后端/前端/真实 Chrome E2E 覆盖。
- 2026-12-21：Round 1 评审 FAIL 修复：领取租约延长至 600s 并新增 `renew` 续期接口与前端心跳；宿主保存触发后本地持久记录已投递 id，ack 失败/过期仅重领确认删除而不重复触发下载；环境删除/启动清理枚举删除全部非历史交换下载文件（含配额暂缓与静默期）；历史文件判定在歧义或指纹变化时按内容哈希校验；CLI 仅合并 `state=pending` 待投递并同步文档；前端列表失败记录日志并调度退避重试；补齐真实 SSE 分发、全页面 pageerror、确定性配额等待、ControlPlaneClient、Origin/状态 SSE 与前端重试/防重复保存测试。
- 2026-12-21：Round 2 评审 FAIL 修复：CLI 待投递拉取在完整校验字节后先落目标文件，再执行带 404/409 收敛与重试的确认删除，避免 ack 响应丢失/5xx 丢失已读字节；待投递管理器支持可注入时钟，过期/文件不可用释放领取补发 SSE `released` 且列表不提前吞掉过期状态；前端保留未完成 cleanup 的 claim token，ack 与 release 均失败时按退避直接重试确认而不重复保存；同步 600s 租约与 `renew` 文档；补齐启动清理、续期实际延长、符号链接替换、内容流中断释放、未登录 content/敏感字段、CLI ack 丢失与前端 cleanup 重试测试。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-21T10:45:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0412_code_f0001|important|已修|领取租约延长并支持续期，宿主保存后持久标记已投递 id，ack 失败/过期只做清理确认不再重复触发保存|`src/backend/cbrowser/next_core/pending_downloads.py`; `src/backend/cbrowser/next_core/asgi_pending_download_routes.py`; `src/frontend/src/features/artifacts/usePendingDownloadDeliverer.ts`|
|t0412_code_f0002|important|已修|环境删除枚举清理全部非历史交换下载文件（含配额暂缓/静默期），启动清理扫描未知环境目录|`src/backend/cbrowser/next_core/pending_downloads.py`|
|t0412_code_f0003|minor|已修|历史下载在无缓存或指纹变化时按内容 SHA-256 与历史 Artifact 摘要比对，区分触碰元数据与同名同大小新内容|`src/backend/cbrowser/next_core/artifacts_and_extensions.py`|
|t0412_code_f0004|minor|已修|修正 spec 交换目录布局与配额恢复依赖补偿巡检的描述|`docs/specs/storage_and_artifacts.md`; `docs/blueprint/artifacts.md`|
|t0412_code_f0005|minor|已修|CLI 仅合并 `state=pending` 项并同步 SKILL/agent_executor 契约说明|`src/backend/cbrowser/agent_executor/control_client.py`; `assets/skills/cbrowser-agent/SKILL.md`; `docs/specs/agent_executor.md`|
|t0412_code_f0006|minor|已修|待投递列表失败记录错误日志并调度有界退避重试|`src/frontend/src/features/artifacts/usePendingDownloadDeliverer.ts`|
|t0412_test_f0001|important|已修|以真实 `ProfileEventsClient` 流式帧替换恒真测试，断言有效事件分发与畸形帧错误上报|`src/frontend/src/shared/api/sse.pending_downloads.test.ts`|
|t0412_test_f0002|important|已修|E2E 通过 context 页面监听统一覆盖 page1/page2/page3 的 pageerror|`tests/e2e/test_t0412_pending_download_delivery_e2e.py`|
|t0412_test_f0003|minor|已修|配额用例写入配额内探针文件并等待其进入待投递，替代固定 sleep 证明扫描完成|`tests/unit/test_t0410_artifact_batch_ops.py`|
|t0412_test_f0004|minor|已修|新增 `ControlPlaneClient` 待投递合并/拉取/失败释放生产分支测试|`tests/unit/test_t0412_control_client_pending.py`|
|t0412_test_f0005|minor|已修|补充非法 Origin 拒绝、renew 接口与 claim/release/removed SSE 状态帧断言|`tests/unit/test_t0412_pending_download_delivery.py`|
|t0412_test_f0006|minor|已修|前端失败用例验证释放后重试成功，并新增 ack 失败后不重复触发宿主保存用例|`src/frontend/src/features/artifacts/usePendingDownloadDeliverer.test.tsx`|

### Round 2 (2026-12-21T10:35:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0412_code_f0007|important|已修|CLI 校验完整字节后先写目标文件，再执行带 404/409 收敛的确认删除，ack 响应丢失不丢文件|`src/backend/cbrowser/agent_executor/control_client.py`; `tests/unit/test_t0412_control_client_pending.py`|
|t0412_code_f0008|minor|已修|蓝图/spec 更新默认租约 `600s`、`renew` 接口与前端心跳/CLI 确认语义|`docs/blueprint/artifacts.md`; `docs/specs/storage_and_artifacts.md`|
|t0412_code_f0009|minor|已修|过期/文件不可用释放领取通过错误标记补发 `released` SSE，列表不提前吞掉过期领取状态|`src/backend/cbrowser/next_core/pending_downloads.py`; `src/backend/cbrowser/next_core/asgi_pending_download_routes.py`|
|t0412_code_f0010|minor|已修|前端保留未完成 cleanup 的 claim token，ack/release 失败后继续用原 token 重试确认|`src/frontend/src/features/artifacts/usePendingDownloadDeliverer.ts`; `src/frontend/src/features/artifacts/usePendingDownloadDeliverer.test.tsx`|
|t0412_test_f0007|minor|已修|启动清理测试断言未知环境目录孤儿文件已被删除|`tests/unit/test_t0395_download_concurrency_and_disconnect.py`|
|t0412_test_f0008|minor|已修|新增可注入时钟续期测试，验证原租约过期后同一凭据仍可读取并确认|`tests/unit/test_t0412_pending_download_delivery.py`|
|t0412_test_f0009|minor|已修|符号链接测试先以探针证明扫描执行，并覆盖已登记文件替换为符号链接后拒绝且不删除目标|`tests/unit/test_t0412_pending_download_delivery.py`|
|t0412_test_f0010|minor|已修|新增 ASGI 内容分块发送抛错测试，验证释放领取、源文件保留、旧凭据失效与 released SSE|`tests/unit/test_t0412_pending_download_delivery.py`|
|t0412_test_f0011|minor|已修|补充未登录 content 401 与列表/错误响应不含敏感路径/凭据字段断言|`tests/unit/test_t0412_pending_download_delivery.py`|

### Round 3 (2026-12-21T10:42:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0412_code_f0012|minor|遗留|CLI ack 409 重领后未回写新 claim token，重领后再遇瞬时失败会用旧凭据重试；非阻断|t0416|
|t0412_code_f0013|minor|遗留|后台巡检回收过期领取 SSE 缺 `change`/`download_id`，`renew` 不发 SSE，与文档通知范围表述不一致；非阻断|t0416|
|t0412_test_f0012|minor|遗留|续期测试直接读写 `_clock`/`_claims` 私有字段，建议公开 clock 注入或改用响应时间戳断言；非阻断|t0416|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`PYTHONPATH=src/backend:tests/fixtures .../gate_venv/bin/python -m pytest tests/unit/test_t0412_pending_download_delivery.py tests/unit/test_t0412_control_client_pending.py tests/unit/test_t0410_artifact_batch_ops.py tests/unit/test_cbrowser_agent_unified_cli.py tests/unit/test_p194_download_auto_sync.py tests/unit/test_t0395_download_watch_and_sleep_guard.py tests/unit/test_t0395_download_concurrency_and_disconnect.py tests/unit/test_t0395_incremental_download_sync.py tests/integration/test_t0395_download_lifecycle_integration.py tests/integration/test_t0396_wait_lifecycle_integration.py -q -n 0` 通过（49 passed，Round 3）；`npm --prefix src/frontend test` 通过（110 files / 857 tests，Round 2）；`npm --prefix src/frontend run test:types`、`design:lint`、`design:check`、`check:api`、`build` 均通过；`md_format.py --changed` 无改动。
- 黑盒：真实 ASGI 服务（`create_asgi_app` + uvicorn，生产前端 dist）与真实 Chrome 持久上下文（CDP 指定宿主默认下载目录）执行 `tests/e2e/test_t0412_pending_download_delivery_e2e.py`：在线页面自动保存中文名 `季度报告 (1).pdf`、关闭页面期间下载暂存后重开自动保存 `closed-browser.txt`、两个已登录标签页同时打开仅保存一次 `multi-tab.bin`，内容与文件名一致、环境文件列表无新增、沙箱临时文件与待投递记录删除、三个页面均挂载 pageerror 监听且全程无未捕获错误；同时回归 `tests/e2e/test_t0411_artifact_bulk_management_e2e.py` 与 `tests/e2e/test_p192_real_browser_ui_e2e.py` 均通过。证据：`.scratch/e2e_t0412/e2e.log`、`.scratch/e2e_t0412/regression_round3.log`、`.scratch/e2e_t0412/targeted_backend_round3.log`、`.scratch/e2e_t0412/frontend_targeted_round3.log`。
- review：Round 3 代码与测试双轴 PASS（仅余 3 条非阻断 minor，已新建旁支草稿 t0416 遗留）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 浏览器下载完成即进入沙箱待投递状态，不写入 Artifact 索引/文件列表；已登录管理页面通过一次性领取、同源完整字节传输、宿主默认目录保存与确认删除完成自动投递；未打开页面时暂存并在下次打开自动投递；多标签页单次领取保存；核心重启恢复未投递项、历史 Artifact 不重投、环境删除清理待投递项。评审遗留 3 条非阻断 minor 见 t0416。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
