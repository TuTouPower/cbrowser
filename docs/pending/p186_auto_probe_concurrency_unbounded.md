---
pid: "p186"
slug: "auto_probe_concurrency_unbounded"
status: "closed"
resolution: "transferred"
reason: "2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending"
fix_ref: "t118"
---
# p186 自动代理探测绕过全局并发配额

- 现象：
    - `ProfileService._schedule_probe`（`src/backend/cbrowser/services/profile_service.py:2378-2385`）在创建/更新代理后直接 `asyncio.create_task(self._probe_safely(...))`；`_probe_safely`（`:2387-2397`）直接调用 `probe_proxy_egress`，全程没有 `async with self._probe_semaphore`。
    - 全局配额 `self._probe_semaphore = asyncio.Semaphore(...)`（`:340`，默认 `DEFAULT_PROBE_JOB_CONCURRENCY = 8`，可用 `CBROWSER_PROBE_JOB_CONCURRENCY` 覆盖）只在作业成员 `_drive_members` 内使用（`:2143`）。自动探测走 `create_proxy`（`:1917`）与端点变更的 `update_proxy`（`:1970`），完全绕过配额。
    - 生产 runner `InProcessEgressProbeRunner.probe` 用 `asyncio.to_thread(probe_egress_detail, ...)`（`src/backend/cbrowser/services/egress_probe.py:138-144`）执行阻塞 HTTP，每次探测在默认线程池占一个线程并新建独立 `httpx.Client`。
    - 最小复现（`.scratch/review_10d/auto_probe_concurrency_unbounded/repro.py`）设 `probe_concurrency=1`：8 个代理走 `_schedule_probe` 自动探测时并发峰值 8；同一批代理改走 `request_probe_jobs` 作业路径时并发峰值 1。
- 影响：
    - 快速批量创建/维护代理（前端逐条保存、脚本导入、端点批量变更）会按请求数无上限并行探测，最多同时占用与代理数相等的线程和 HTTP 连接；代理数大时耗尽默认 `ThreadPoolExecutor`，并让 SSE、普通 API 调用与其它 `to_thread` 工作排队。
    - 与 t094/t095 的「所有作业所有成员共享同一全局配额、超限排队」设计直接冲突；作业路径受控、自动路径失控，同一个 `ProfileService` 出现两套并发语义。
    - 探测高峰同时放大 GeoIP mmap 并发首次构造（与 p184 的并发问题叠加）和 API 进程文件/连接压力。
    - 已确认同类位点：`create_proxy`（`:1917`）与 `update_proxy`（`:1970`）两条自动调度入口；`_probe_safely`/`probe_proxy_egress` 是共同绕过点。`_probe_one_member`（作业成员）与 `request_probe_jobs` 已受配额约束，不在缺口内。未发现其他探测入口绕过配额。
- 根因：
    - 产品缺陷 / 并发边界遗漏。AC-006 自动重测最初以 fire-and-forget 实现，t095 引入全局配额时只把配额接入作业驱动 `_drive_members`，没有把单条自动探测纳入同一配额。
    - 自动探测没有持久化 job，也没有信号量包装，因此不受 `_probe_job_concurrency` 约束；进程内 `_probe_tasks` 仅用于保持引用，不做限流。
- 测试缺口：
    - `tests/unit/test_t095_probe_job_progress.py` 只测作业成员受配额（`_probe_one_member` 峰值），不测 `_schedule_probe` 路径。
    - `tests/unit/test_t056_idempotency.py` 直接把 `service._schedule_probe` 替换为 no-op（`:238`、`:280`），自动探测的并发行为被测试绕开；集成测试逐条创建，无法暴露批量并发峰值。
    - 修复后应补：①`probe_concurrency=N` 下同时创建/更新 >N 个代理，自动探测峰值 ≤N；②自动探测与作业成员共享同一配额（混合路径峰值 ≤N）；③排队期间请求返回且任务最终全部完成（不丢结果）。覆盖上述两个已确认自动入口。
- 线索：
    - 复现脚本 `.scratch/review_10d/auto_probe_concurrency_unbounded/repro.py`，输出存档 `.scratch/review_10d/auto_probe_concurrency_unbounded/result.txt`。
    - 运行：`PYTHONPATH=src/backend .venv/bin/python .scratch/review_10d/auto_probe_concurrency_unbounded/repro.py`。
    - 关键输出：`auto-probe path (_schedule_probe): proxies=8 probe_concurrency=1 peak_concurrent_probes=8`；`job path (request_probe_jobs/...): probe_concurrency=1 peak_concurrent_probes=1`。
- 处理：t118；resolution=transferred；reason=2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending
