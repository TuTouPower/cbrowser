---
pid: "p185"
slug: "native_cdp_auth_request_set_growth"
status: "closed"
resolution: "transferred"
reason: "2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending"
fix_ref: "t118"
---
# p185 Native CDP 代理认证 requestId 集合无界增长

- 现象：
    - `src/backend/cbrowser/runtime_agent/native_cdp.py:247` 的 `NativeCdpContext._auth_attempted: set[str]` 只在首次 `Fetch.authRequired` 时加入 requestId（`:319-322`），用于重复认证时回 `CancelAuth`。
    - 认证完成后的 `Fetch.continueWithAuth` 不回删；后续 `Fetch.requestPaused`（`:335-343`）也不回删。请求生命周期结束后对应字符串永久留在集合中。
    - 同一上下文的 `_attached_sessions`（`:246`）同样只增不减：`_enable_proxy_fetch` 在 `:293` 加入 session id，`Target.targetDestroyed` 只从 `_pages` 移除页面（`:257-258`），从不移除对应 session id。
    - 最小复现（`.scratch/review_10d/native_cdp_auth_request_set_growth/repro.py`）向 `_handle_event` 依次投递 500 个 `Fetch.authRequired` + 500 个 `Fetch.requestPaused`：500 次 `continueWithAuth` 与 500 次 `continueRequest` 均正常发出，但 `_auth_attempted` 仍为 500 条，首尾 requestId 都还在。
- 影响：
    - Native CDP 上下文按浏览器实例长寿命存在（`NativeCdpContext` 持有 WebSocket 与 recv task）。每个需要代理认证的请求泄漏一个 requestId 字符串，页面持续浏览/刷新/并发下载时集合单调增长，API/浏览器 agent 内存随运行时长上升。
    - requestId 为每请求唯一字符串（长度可变），长时间运行或高频代理认证（视频分片、轮询、下载）时规模可达成千上万条；无上界、无淘汰。
    - `_attached_sessions` 同类：每次 new_page/attachedToTarget 增加 session id，页面关闭后不从集合删除；浏览器反复开关页面同样单调增长。该集合还会使已销毁 session id 永久保留，无法区分复用。
    - 已扫同类位点：同文件 `_pending` 在收到响应时 `pop`、`_background_tasks` 在任务完成时 `discard`，均有回收；`_ids` 为整数计数器，不构成同量级泄漏。`_auth_attempted` 与 `_attached_sessions` 是已确认的两个无界 set；未发现其他 runtime_agent 模块存在按请求/会话增长且无回收的集合。
- 根因：
    - 产品缺陷 / 状态生命周期缺失。认证去重只记录「已尝试」，没有在请求进入终态（`continueWithAuth` 完成、`Fetch.requestPaused` 继续、`Fetch.requestPaused` 失败/取消）时清理；也没有使用有界结构。
    - `Target.targetDestroyed` 路径只维护 `_pages`，遗漏 `_attached_sessions` 与 `_remove_page` 的联动。
    - 无界增长在功能上不可见（不影响认证正确性），因此未被现有测试捕获。
- 测试缺口：
    - `tests/unit/test_t113_native_cdp.py` 只投递一个 `Fetch.authRequired` 并断言回包凭证；没有断言 requestId 在请求完成后从 `_auth_attempted` 移除，也没有重复/大量 requestId 或页面销毁后 session 集合的断言。
    - 修复后应补：①同一 requestId 二次认证仍 `CancelAuth`；②认证/继续请求完成后集合不再包含该 id；③长序列（如 1000 个请求）后集合有界（或长度归零）；④`Target.targetDestroyed`/detach 后 `_attached_sessions` 不保留对应 session id。覆盖上述两个已确认位点。
- 线索：
    - 复现脚本 `.scratch/review_10d/native_cdp_auth_request_set_growth/repro.py`，输出存档 `.scratch/review_10d/native_cdp_auth_request_set_growth/result.txt`。
    - 运行：`PYTHONPATH=src/backend .venv/bin/python .scratch/review_10d/native_cdp_auth_request_set_growth/repro.py`。
    - 关键输出：`_auth_attempted size: 500`；`contains req-0: True`；`continueWithAuth sent: 500; continueRequest sent: 500`。
    - 现有测试基线：`tests/unit/test_t113_native_cdp.py::test_t113_native_cdp_evaluate_pages_proxy_auth_and_proc_close` 通过，说明缺口不在回归失败而在断言范围。
- 处理：t118；resolution=transferred；reason=2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending
