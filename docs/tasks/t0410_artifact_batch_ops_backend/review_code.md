# Task review t0410（reviewer_focus: 代码）

- task：`t0410_artifact_batch_ops_backend`
- spec：`docs/tasks/t0410_artifact_batch_ops_backend/task.md`
- diff_anchor：`af92b2953f2a98aa52442e32fdcacc1183557aee`
- target：`git diff af92b2953f2a98aa52442e32fdcacc1183557aee`
- round：1
- reviewed_at：2026-12-21T08:58:26+08:00

reviewed_scope: e686b504c0145108

## Findings

### t0410_code_f0001 - 移动时源删除失败会回滚已提交目标，造成源与目标同时丢失

- 严重度：important
- 锚点：行为缺陷；批量移动在源删除阶段遇到持久化失败时，报 `source_remove_failed` 但源与目标均被删除
- 位置：`src/backend/cbrowser/next_core/artifact_transfer.py:247`（`_remove_moved_source`）、`src/backend/cbrowser/next_core/artifact_delete.py:101`
- 问题：`delete_catalog_artifact` 在 `_begin_delete_unlocked` 中先删除受管文件、从 `_items` 移除条目、记录 pending delete，再调用 `catalog._save()` / `_save_sync_state()`。若该持久化调用抛出 `OSError`（磁盘满、fsync/replace 失败），源侧破坏性变更已经发生。新代码 `_remove_moved_source` 对任意 `(OSError, RuntimeError)` 都调用 `_rollback_target` 删除已成功登记的目标副本，并返回失败。结果：源文件已被删、目标副本又被回滚，源与目标同时丢失，且重试因两个环境都无该 artifact 而无法恢复。`_rollback_target` 还静默吞掉回滚异常，进一步掩盖状态不一致。
- 建议：区分删除前失败（可安全回滚目标）与删除已生效后的持久化失败；删除失败后先检查源条目/受管文件是否仍存在，已移除则按移动成功处理或保留目标而不回滚；回滚失败应记录日志并返回明确状态，不静默吞错。

### t0410_code_f0002 - 新接口 OpenAPI 契约漏声明实际会返回的状态码与字段

- 严重度：minor
- 锚点：契约漂移；`/api/v1/artifacts/batch-download` 实际可返回 404/409，但 schema 未声明；`GlobalArtifactResponse` 与实际响应字段集不一致
- 位置：`schemas/openapi/cbrowser_v1.json`（`/api/v1/artifacts/batch-download` responses、`components.schemas.GlobalArtifactResponse`）、`src/backend/cbrowser/next_core/asgi_artifact_batch_routes.py:142`、`src/backend/cbrowser/next_core/artifact_batch_common.py:44`
- 问题：`build_batch_zip` 会在选中项不存在时抛出 404 `artifact_not_found`、不可读或归档失败时抛出 409 `artifact_unavailable`/`artifact_zip_failed`，路由原样返回，但 OpenAPI 只声明 200/400/401/403/422/503。另 `serialize_global_artifact` 复用 `serialize_artifact_v1`，实际返回 `artifact_id`、`filename`、`size_bytes`、`direction` 别名，而 `GlobalArtifactResponse` 声明 `additionalProperties: false` 且未列出这些字段。
- 建议：为 batch-download 补齐 404/409 响应；`GlobalArtifactResponse` 要么列出实际返回的别名字段，要么让序列化只输出 schema 声明字段（与既有 `ArtifactResponse` 口径保持一致）。

## 结论

- 本轮新发现：2 条（1 important，1 minor）
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/next_core/asgi_app.py` 482 行（实现源码阈值 400，本 task 净增行数；未在 diff 说明不可拆约束），`tests/unit/test_t0410_artifact_batch_ops.py` 774 行（测试源码阈值 600，新建即超）。均未达 important 阈值，按降级规则仅在此提示。
    - 复杂度：新函数圈复杂度均未达 10，无提示。
- 总体判断：功能与 AC 主体实现完整且证据链清晰，但移动失败路径存在源与目标同时丢失的状态一致性问题（important），当前不可 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`artifact_batch.py:67` 仅从 `_items` 快照按环境/来源/大小写不敏感文件名筛选并按 `(created_at, artifact_id)` 稳定排序分页；`asgi_artifact_batch_routes.py:58` 要求管理员会话；测试 `test_global_collection_filters_paginates_and_reads_index_only` 断言语义与禁止扫描交换目录。
- AC-0002：TICK-VALID，re_verified。`artifact_batch.py:106` 逐项调用既有 `delete_artifact`（索引、受管文件、交换目录与 pending delete 防复活、配额回调均复用），`emit_artifact_changes` 按受影响环境推 SSE；测试覆盖不存在项、防复活、配额补登与并发对账。
- AC-0003：TICK-VALID，re_verified。`artifact_transfer.py:78` 在锁内做配额与唯一重命名并原子提交受管文件、交换目录文件与索引，暂存文件在 finally 清理；测试覆盖内容/方向/SHA 保留、上传与下载交换目录、同名递增、same_profile 跳过、配额失败与幂等重放。
- AC-0004：TICK-VALID，re_verified。`artifact_transfer.py:247` 先完成目标提交再删除源项与源交换目录，配额不足保留源项；测试覆盖移动结果、源下载防复活与并发移动竞争（磁盘持久化异常的失败路径问题另见 f0001）。
- AC-0005：TICK-VALID，re_verified。`artifact_zip.py:43` 单环境平铺原文件名、多环境按环境编号与清洗名分目录并唯一化重名，`asgi_artifact_batch_routes.py:116` 输出 `application/zip` 与 UTF-8 附件名并 finally 清理临时归档；测试解析 ZIP 字节/中文名/404 及断开清理。
- AC-0006：TICK-VALID，re_verified。`asgi_artifact_batch_routes.py:58` 读取接口校验管理员会话、变更接口通过 `authorize_mutation` 强制 CSRF 与 Origin，`artifact_batch.py:204` 持久化 `Idempotency-Key` 重放与冲突 409；测试覆盖畸形请求、越权拒绝、幂等重放跨重启，既有单文件路径仅复用内容处置头与路由顺序调整，行为未变。

coverage = 6 / 6

verdict: FAIL

## Round 2 (2026-12-21T09:12:45+08:00)

reviewed_scope: cc5318a123e78360

## Findings

### t0410_code_f0003 - 移动回滚失败保留目标副本时未上报目标 Artifact 标识与变更事件

- 严重度：minor
- 锚点：行为缺陷；源删除失败且目标回滚失败的双故障分支下，接口返回 `failed`/`source_remove_failed`，但目标环境实际保留新增 Artifact，结果不含 `target_artifact_id` 且不推送 `artifacts_changed`
- 位置：`src/backend/cbrowser/next_core/artifact_transfer.py:293`（`_remove_moved_source`）、`src/backend/cbrowser/next_core/artifact_transfer.py:369`（`_prepare_transfer_item`）、`src/backend/cbrowser/next_core/artifact_batch.py:230`（`emit_artifact_changes`）
- 问题：`_rollback_target` 返回 `False` 时，`failed_item` 仅带 `target_profile_id`，`_prepare_transfer_item` 返回 `affected = {}`；路由据 `affected` 决定 SSE，因而目标环境已出现新文件却无 `artifacts_changed` 推送，响应也无法给出实际保留的 `target_artifact_id`。测试 `test_batch_move_source_cleanup_failure_never_loses_both_copies` 已断言该分支目标环境保留 1 条记录，但未覆盖事件推送与目标标识。该路径为双故障异常分支，操作已明确报错且数据不丢失，按非阻断 minor 记录。
- 建议：让 `_remove_moved_source` 在回滚失败时回传目标副本元信息，失败项填写 `target_artifact_id`，并将目标环境计入 `affected`，使首次请求推送目标环境 `artifacts_changed`（幂等重放仍抑制重复事件）。

## 结论

- 前轮 finding 复核（Round 2）：
    - `t0410_code_f0001`：已消除。`artifact_transfer.py:259` 的 `_source_still_present` 在 `delete_artifact` 抛 `(OSError, RuntimeError)` 时区分源条目与受管文件是否仍存在：源已移除则保留目标并调用 `_best_effort_persist_after_cleanup` 修复索引，源完整则回滚目标并返回 `source_remove_failed`；回滚失败经 `logger.error` 记录并返回「目标副本回滚失败」明确错误。测试 `test_batch_move_source_cleanup_failure_never_loses_both_copies` 覆盖持久化失败保留目标、删除前失败回滚目标、双删除失败保留双份三条路径。残留的失败分支标识/事件缺口另见 f0003。
    - `t0410_code_f0002`：已消除。`schemas/openapi/cbrowser_v1.json` 的 `/api/v1/artifacts/batch-download` 已声明 404/409 响应；`GlobalArtifactResponse` 字段集与 `artifact_batch_common.py:44` 的白名单序列化输出一致，`additionalProperties: false` 下不再有未声明别名；`src/frontend/src/shared/api/generated/cbrowser_v1.d.ts` 同步生成。
- 本轮新发现：1 条（minor）
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/next_core/artifact_transfer.py` 419 行（实现源码阈值 400，新建即超，未说明不可拆约束）；`src/backend/cbrowser/next_core/asgi_app.py` 482 行（实现源码阈值 400，本 task 净增）；`tests/unit/test_t0410_artifact_batch_ops.py` 1148 行（测试源码阈值 600，未达 1200）。均未达 important 阈值，按降级规则仅在此提示。
    - 复杂度：新函数圈复杂度均未达 10，无提示。
    - 范围外观察：`schemas/openapi/cbrowser_v1.json` 与生成类型的大面积 diff 经语义比对仅为既有 schema 键重排与新增批量接口定义，未发现既有接口语义变化。
- 总体判断：Round 1 的 blocking finding 已真实修复，AC 实现与验证证据完整，当前无未解决 critical / important；仅余 1 条异常分支可观测性 minor，可转旁支草稿记录遗留。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`artifact_batch.py:67` 仅对 `_items` 快照做环境/来源/大小写不敏感文件名筛选并按 `(created_at, artifact_id)` 倒序稳定分页，`asgi_artifact_batch_routes.py:58` 经 `authorize_read` 校验会话；测试 `test_global_collection_filters_paginates_and_reads_index_only` 断言字段、搜索筛选、分页边界，并 monkeypatch `os.scandir` 证明不扫描交换目录。
- AC-0002：TICK-VALID，re_verified。`artifact_batch.py:106` 逐项调用既有 `delete_artifact`，复用索引/受管文件/交换目录移除、下载 pending delete 防复活与配额回调，`emit_artifact_changes` 按受影响环境推送 SSE；测试覆盖不存在项不阻断、防复活、阻塞下载配额补登、并发删除与对账无残留。
- AC-0003：TICK-VALID，re_verified。`artifact_transfer.py:81` 在 `_items_lock` 内做配额检查与 `_collect_used_names_unlocked` 驱动的 `_1` 递增重命名，`os.replace` 原子落盘受管文件与交换目录文件，保存失败内层清理，finally 清理 staging 文件；`_prepare_transfer_item` 对 same_profile 返回 `skipped`；测试覆盖元数据/SHA/方向保留、上传与下载交换目录、同名重命名、配额失败、幂等重放跨重启。
- AC-0004：TICK-VALID，re_verified。`artifact_transfer.py:362` 仅在目标完整落盘并登记且 `_save` 成功后才调用 `_remove_moved_source`；Round 1 修复区分源已移除与源仍完整两种失败语义，避免源与目标同时丢失；测试覆盖移动后源不可见且目标可读、防复活、配额/目标目录失败保留源项、并发移动竞争及源清理失败三条路径（f0003 为双故障分支可观测性 minor）。
- AC-0005：TICK-VALID，re_verified。`artifact_zip.py:43` 单环境平铺原文件名、多环境按 `<display_number>_<清洗环境名>` 分目录并 `_unique_zip_arcname` 唯一命名，归档前预检全部条目不存在/不可读并返回 404/409；`asgi_artifact_batch_routes.py:116` 声明 `application/zip` 与 `attachment_content_disposition` UTF-8 附件名，`finally` 删除临时归档；测试解析 ZIP 条目内容、中文文件名、缺失/不可读错误、无临时残留及 ASGI 断连清理。
- AC-0006：TICK-VALID，re_verified。`asgi_artifact_batch_routes.py:58` 读取接口校验会话、变更接口统一走 `authorize_mutation` 强制 Origin/CSRF，`_require_body_dict`/`parse_artifact_ids`/`validate_target_profile` 拒绝畸形与非法目标并返回统一 `ErrorResponse`；`artifact_batch.py:204` 持久化 `Idempotency-Key` 指纹重放与 409 冲突；测试覆盖未登录、缺 CSRF、坏 Origin、畸形 JSON/字段/目标、ZIP 404、符号链接目标拒绝、幂等重放抑制重复 SSE，既有单文件下载路径仅共享 `attachment_content_disposition` 行为未变。
- 复验覆盖率：6 / 6，全部独立复核代码与测试断言。

coverage = 6 / 6

verdict: PASS
