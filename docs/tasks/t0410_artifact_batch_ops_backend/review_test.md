# Task review t0410（reviewer_focus: 测试）

- task：`t0410_artifact_batch_ops_backend`
- spec：`docs/tasks/t0410_artifact_batch_ops_backend/task.md`
- diff_anchor：`af92b2953f2a98aa52442e32fdcacc1183557aee`
- target：`git diff af92b2953f2a98aa52442e32fdcacc1183557aee`
- round：1
- reviewed_at：2026-12-21T08:55:40+08:00

reviewed_scope: e686b504c0145108

## Findings

### t0410_test_f0001 - 内容与计数断言被弱化为独立集合成员或全局子串匹配，假绿可放过内容重复与环境计数错配

- 严重度：important
- 锚点：AC-0003 / AC-0005 / AC-0002：批量复制与 ZIP 归档断言无法证明每个条目分别保留了各自源内容；SSE 计数断言无法证明计数归属正确环境
- 位置：`tests/unit/test_t0410_artifact_batch_ops.py:363-365`、`tests/unit/test_t0410_artifact_batch_ops.py:571-572`、`tests/unit/test_t0410_artifact_batch_ops.py:285-287`（`test_batch_copy_preserves_metadata_renames_skips_same_profile_and_enforces_quota`、`test_batch_download_zip_single_multi_env_missing_and_cleanup`、`test_batch_delete_partial_errors_removes_files_emits_sse_and_blocks_resurrection`）
- 问题：
    - 复制测试对 `报告_1.md` 与 `报告_2.md` 分别断言内容 `in {b"alpha", b"beta"}`；若实现把 `b"alpha"` 写入两份且丢失 `b"beta"`，两条断言同时成立，测试仍绿。
    - ZIP 测试对 `报告.md` 与 `报告_1.md` 分别断言内容 `in {b"report-up", b"report-down"}`；同上，两条条目内容重复为同一份时测试仍绿，未验证 AC-0005 要求的逐条目内容保留。黑盒脚本仅读取 `plain.txt` 内容，未补足中文条目内容核验。
    - SSE 仅断言 `joined` 同时包含两个 `profile_id` 串与 `"count": 2`、`"count": 1` 两个子串；若两环境计数互换（p1=1、p2=2）测试仍绿，未验证 AC-0002 逐环境计数一致。
- 建议：复制用例改为跨目标条目内容集合严格相等（如 `{read("报告_1.md"), read("报告_2.md")} == {b"alpha", b"beta"}`）；ZIP 用例对所有条目读取值做集合/排序相等断言；SSE 解析每条 `event: artifacts_changed` 帧为 JSON，断言 `{profile_id: count}` 字典精确等于 `{p1: 2, p2: 1}`。

### t0410_test_f0002 - 两个“并发”用例实际串行执行，未触达并发竞争路径

- 严重度：important
- 锚点：AC-0002 / AC-0004：并发删除/对账与并发移动的“不复活、不丢失、不重复”条款无真实竞争验证，去掉 `_batch_lock` 或待删除保护后相关断言仍可通过
- 位置：`tests/unit/test_t0410_artifact_batch_ops.py:515-542`（`test_batch_move_concurrent_requests_do_not_duplicate_or_lose_file`）、`tests/unit/test_t0410_artifact_batch_ops.py:636-669`（`test_batch_delete_concurrent_with_reconcile_does_not_resurrect_or_leave_residue`）
- 问题：`handle_artifact_batch_routes` 为同步函数，在 ASGI 协程内直接执行完整批量语义；测试 `_asgi_http` 的 `receive` / `send` 均无挂起点，`await` 链路不会让出事件循环。因此 `asyncio.gather` 先完整跑完第一个请求再启动第二个请求，两次移动请求实际顺序执行，第二次只是“按序发现源已不存在”。对账用例中 `asyncio.to_thread(...)` 仅在协程被任务调度时才启动线程，而排在前面的删除请求尚未让出事件循环即完成，随后对账面对的是已删除文件，未形成“对账读到候选后删除提交”的交错窗口。测试无法暴露锁、staging 或 pending-delete 保护缺失导致的竞态缺陷。
- 建议：用 `ThreadPoolExecutor` / 原生线程分别驱动两个请求或直接调用生产入口，并以 `threading.Barrier` 或可控钩子在“已取源元数据/已 staging 未提交”和“对账已收集候选未登记”处同步交错；对账与删除场景确保线程真实并行后再断言最终只存在一份且无复活或残留。

### t0410_test_f0003 - AC 边界分支覆盖缺口（非阻断扩展项）

- 严重度：minor
- 锚点：AC-0001 / AC-0002 / AC-0003 / AC-0004 / AC-0005 / AC-0006：部分 AC 子句仅靠同路径共享实现推断，缺少直接用例
- 位置：`tests/unit/test_t0410_artifact_batch_ops.py` 全文
- 问题：未覆盖的明确子句包括：AC-0001 返回项 `size` 与 `created_at` 字段断言；AC-0002 全部不存在项的无副作用删除；AC-0003 非配额写入失败路径；AC-0004 移动同名重命名与目标写入失败保留源项；AC-0005 不可读条目 4xx、多环境含需安全化字符的环境名、下载后源字节未变；AC-0006 `batch-move` / `batch-delete` 幂等重放及重放时抑制重复 SSE、统一 `ErrorResponse` 对畸形 JSON 的处理、其余批量端点 CSRF/Origin 拒绝；配额补登用例以测试回调替换 `on_quota_freed` 且手工调用对账，未验证真实调度器接线。
- 建议：按最小成本补齐上述直接用例；共享实现可各选一个代表性端点覆盖即可。

### t0410_test_f0004 - 客户端中断清理用例直接导入内部路由函数，绕过实际 ASGI 路由与鉴权边界

- 严重度：minor
- 锚点：AC-0005：客户端中断不残留临时归档的验证路径未经过真实 HTTP/ASGI 入口
- 位置：`tests/unit/test_t0410_artifact_batch_ops.py:606-631`（`test_batch_download_zip_single_multi_env_missing_and_cleanup` 内 `handle_artifact_batch_download` 直接调用）
- 问题：用例直接构造 `sess` / `csrf` / `req_origin` 调用内部处理函数并替换 `send` 触发异常，略过 `create_asgi_app` 路由分发、Cookie/CSRF 解析和上传守卫清理路径；若 ASGI 接入层未正确调用下载处理器或鉴权顺序异常，该用例无法发现。
- 建议：改为通过 `_asgi_http`/`create_asgi_app` 发送真实请求，仅在 ASGI `send` 收到首个响应体块时抛出断开错误，断言 200 start 已发送且 artifacts 根无残留。

## 结论

- 前轮 finding 复核（Round 1）：不适用。
- 改测方向复核：无；本轮仅新增 `tests/unit/test_t0410_artifact_batch_ops.py`，未修改任何既有测试文件或既有断言预期。
- 本轮新发现：4 条（2 条 important，2 条 minor）。
- 未进表的提示：黑盒证据 `.scratch/e2e_t0410/live_result.json`、`live_run.log`、`live_server.log` 与真实服务进程日志、登录、上传、对账、查询、复制/幂等重放、移动、ZIP、删除步骤吻合，且脚本含无 `.stage_` / `.batch_zip_` 残留检查，实景证据真实有效；未独立重跑全量测试套件（只读约束）。未见 `.skip`/`.only`/注释断言/静默错误抑制/删测试等模式。
- 总体判断：存在 2 条 important（弱断言可假绿、并发用例串行未验证竞争），且多条 AC 打勾缺乏可信测试支撑，FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_global_collection_filters_paginates_and_reads_index_only` 覆盖未登录 401、跨环境/环境/来源/大小写不敏感中文搜索、分页总数一致不重不漏及 `os.scandir` 禁扫交换目录；`size`/`created_at` 断言缺口仅 minor。
- AC-0002：TICK-VOID，re_verified。逐项删除、文件与交换目录移除、防对账复活、配额补登、SSE 推送有测试，但并发删除/对账用例实际串行（f0002），SSE 计数断言为无归属子串弱断言（f0001）。
- AC-0003：TICK-VOID，re_verified。保留方向/重命名/跳过同环境/配额/持久化幂等有测试，但复制后内容断言为逐条 `in {alpha, beta}` 弱断言，可放过内容重复或错配（f0001）。
- AC-0004：TICK-VOID，re_verified。移动正常路径、配额失败保留源项、源下载不复活有测试，但并发移动用例串行执行未验证并发条款（f0002）。
- AC-0005：TICK-VOID，re_verified。单环境/多环境目录分组、404、清理及真实进程黑盒证据具备，但归档条目内容断言为逐条 `in {report-up, report-down}` 弱断言，无法排除重复内容（f0001）。
- AC-0006：TICK-VALID，re_verified。鉴权/CSRF/Origin、422 统一 `ErrorResponse`、目标符号链接拒绝、复制幂等跨重启与键冲突 409、单文件下载回归均有断言；move/delete 幂等重放未单测属 minor 扩展。

coverage = 2 / 6

verdict: FAIL

## Round 2 (2026-12-21T09:10:00+08:00)

- round：2
- reviewed_at：2026-12-21T09:10:00+08:00

reviewed_scope: cc5318a123e78360

## Findings

### t0410_test_f0005 - 配额补登用例未关闭状态存储，泄漏 WAL 文件描述符

- 严重度：minor
- 锚点：测试资源清理；不影响 AC 判定
- 位置：`tests/unit/test_t0410_artifact_batch_ops.py:379-413`（`test_batch_delete_releases_quota_and_reconciles_deferred_download`）
- 问题：该用例创建 `create_asgi_app` 后直接退出，无 `try/finally`，也未调用 `app.hub.store.close()`。其余全部用例均显式关闭存储；此用例的 `AuthoritativeStateStore` 持有 WAL 文件描述符，测试结束后泄漏至进程回收。
- 建议：与其他用例一致，在 `finally` 中调用 `app.hub.store.close()` 并包裹 `_running_asgi_app` 断言流程。

### t0410_test_f0006 - 畸形 JSON 400 响应未断言统一 ErrorResponse 字段

- 严重度：minor
- 锚点：AC-0006：畸形请求返回统一 `ErrorResponse` 的字段完整性未被该用例直接验证
- 位置：`tests/unit/test_t0410_artifact_batch_ops.py:1081-1088`（`test_batch_security_validation_and_error_contract`）
- 问题：畸形 JSON 用例仅断言状态码 400 与 `error == "invalid_json"`，未断言 `message`、`retryable` 字段存在。若该 400 分支漏掉统一响应字段，此用例仍会通过。422 用例已覆盖统一字段，故仅属该分支断言不完整。
- 建议：对该 400 响应同样断言 `set(body) >= {"error", "message", "retryable"}`。

## 结论

- 前轮 finding 复核：
    - `t0410_test_f0001`：已消除。复制后内容断言改为按目标条目集合严格相等（`tests/unit/test_t0410_artifact_batch_ops.py:456-460`）；ZIP 条目内容改为排序后整体相等（`:815-817`）；SSE 改为解析事件帧后断言 `{profile_id: count}` 精确字典（`:359-361`、`:975`、`:1003-1006`）。
    - `t0410_test_f0002`：已消除。并发移动与删除/对账均改为 `ThreadPoolExecutor` + `threading.Barrier` 驱动真实线程，并用包装真实函数的对称 `time.sleep` 扩大竞争窗口（`:736-786`、`:897-946`）。静态推演可见：去掉 `_batch_lock` 时两个移动请求会同时成功触发 `sum(succeeded) == 1` 失败；删除用例中删除路径在进入 `_verify_or_stage_file` 前已登记 pending delete，若去掉待删除保护，对账会在删除完成后重新登记条目，最终列表断言可变红。真实交错成立。
    - `t0410_test_f0003`：已基本消除。补齐了 `size`/`created_at`（`:274-276`）、全不存在项删除无副作用（`:363-374`）、非配额目标失败无残留（`:521-537`）、移动同名重命名与目标失败保留源项（`:588-643`）、ZIP 不可读 409 与 `Env/Three` 目录安全化（`:840-882`）、源文件未变（`:819-820`）、delete/move 幂等重放抑制重复 SSE（`:949-1021`）、其余端点 CSRF/Origin 拒绝与畸形 JSON 400（`:1068-1088`）、真实调度器配额补登（`:379-413`）。畸形 JSON 400 统一字段断言不足另记 `t0410_test_f0006`。
    - `t0410_test_f0004`：已消除。客户端断开清理改经 `_asgi_http_disconnect_on_body` 走真实 ASGI 应用与鉴权请求路径（`:65-102`、`:884-891`），断言响应已开始且无临时归档残留。
- 改测方向复核：无；本轮仅强化 `tests/unit/test_t0410_artifact_batch_ops.py` 内断言与并发结构，未修改任何既有测试或把既有预期迁就实现。
- 本轮新发现：2 条（均为 minor）。
- 未进表的提示：AC-0004 的“并发移动与删除/对账”目前由移动对移动、删除对对账分别验证，未直接构造移动源项与对账/删除交错；两者复用 `_batch_lock` 与 `delete_artifact` 的待删除保护路径，作为可选扩展不阻断。真实进程黑盒证据 `.scratch/e2e_t0410/live_result.json`、`live_run.log`、`live_server.log` 与收尾报告描述一致，覆盖登录、跨环境查询、复制重命名、移动、ZIP、部分失败删除及无残留检查；未发现 `.skip`/`.only`/注释断言/静默抑制/删测试等危险模式；未重跑全量套件（只读约束）。
- 总体判断：前轮 2 条 important 与 2 条 minor 均已在当前交付内容中落实，全部 AC 有可信自动测试与实景证据支撑；仅余 2 条 minor，无阻断项，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_global_collection_filters_paginates_and_reads_index_only` 覆盖未登录 401、环境标识/展示名/大小/创建时间/来源字段、环境与来源筛选、大小写不敏感中文搜索、稳定分页总数一致及 `os.scandir` 禁扫交换目录；生产查询仅读 `_items` 快照。
- AC-0002：TICK-VALID，re_verified。批量删除部分失败逐项结果、索引/受管文件/交换目录移除、对账不复活、SSE 精确归属计数、全不存在项无副作用、真实调度器配额补登以及真实线程删除对账并发不复活均有断言。
- AC-0003：TICK-VALID，re_verified。复制保留内容/大小/SHA-256/方向/交换目录，同名递增重命名、同环境跳过、配额部分失败无残留、目标不可用失败无残留、跨重启幂等重放与键冲突 409、目标环境 HTTP 独立下载均覆盖。
- AC-0004：TICK-VALID，re_verified。移动重命名、目标提交后才删源与源交换目录、源下载不被对账复活、配额不足/目标不可用保留源、源清理持久化失败与回滚失败路径、双线程并发移动仅一份成功且内容哈希匹配均覆盖。
- AC-0005：TICK-VALID，re_verified。单/多环境 ZIP 条目名与逐条目内容、UTF-8 中文名、多环境 `Env/Three` 目录安全化、缺失 404、不可读 409、源文件不变、成功/失败/ASGI 断开后无临时归档残留均有断言，并有真实进程黑盒证据。
- AC-0006：TICK-VALID，re_verified。401 鉴权、各批量端点 CSRF/Origin 拒绝、畸形 JSON 400、非法载荷 422 统一 `ErrorResponse` 字段、目标符号链接拒绝、delete/copy/move 幂等重放不重复副作用且不重复推送 SSE、单文件下载回归均覆盖；畸形 JSON 分支统一字段漏标为 `t0410_test_f0006`（minor）。

coverage = 6 / 6

verdict: PASS
