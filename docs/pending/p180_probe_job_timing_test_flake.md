---
pid: "p180"
slug: "probe_job_timing_test_flake"
status: "closed"
resolution: "transferred"
reason: "2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending"
fix_ref: "t118"
---
# p180 t095 批量探测并发时序测试在并行门禁下不稳定

- 来源：2026-11-30 最近 10 天 commit 合并审阅（t094–t116）
- 内容：`tests/unit/test_t095_probe_job_progress.py:150` 的 `test_members_run_within_concurrency_and_faster_than_serial` 用墙钟断言 `elapsed < delay * total * 0.6`，在 gate venv 下用 4 个 xdist worker 运行时实测失败（elapsed=0.587，阈值 0.324），单独运行 0.91s 通过。该断言把 DB 事务、SQLite 写入和并行门禁负载计入「并发收益」，属于环境敏感的假失败，会污染全量门禁结论。建议改为对峰值并发与完成总数做行为断言，或使用可控时钟/注入 member 计数；保留时序断言时必须提供足够余量并避免与其他 worker 竞争。已在 `.scratch/review_10d/gates_unit.txt` 记录失败输出，单独运行命令与结果记录在 `.scratch/review_10d/t095_single.txt`。
- 处理：t118；resolution=transferred；reason=2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending
