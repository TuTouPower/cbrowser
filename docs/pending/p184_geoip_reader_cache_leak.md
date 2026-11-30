---
pid: "p184"
slug: "geoip_reader_cache_leak"
status: "closed"
resolution: "transferred"
reason: "2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending"
fix_ref: "t118"
---
# p184 GeoIP mmap Reader 缓存替换数据库后不释放旧 Reader

- 现象：
    - `src/backend/cbrowser/shared/egress.py:43` 新增进程级 `_GEOIP_READERS` 缓存，`GeoIpLookup._reader()`（`:134-152`）以 `(st_dev, st_ino, st_mtime_ns)` 为键缓存 `geoip2.database.Reader`。
    - 数据库文件被原子替换/重建后（新 inode 或新 mtime）键变化，代码创建并保存新 Reader，但从不 `close()` 旧 Reader，也不从字典删除旧键。
    - 同一首次并发查询没有锁：`get` 与 `_GEOIP_READERS[key] = reader` 之间无互斥，多个线程可同时进入构造并各自返回一个 Reader，字典只保留最后一个，其余脱离字典管理。
    - 最小复现（`.scratch/review_10d/geoip_reader_cache_leak/repro.py`）用真实路径判断 + 假 `geoip2.database.Reader`：同一文件连续查询创建 1 个 Reader；`os.replace` 换库后缓存变 2 条、`close()` 调用 0 次；8 个线程首次并发查询时创建 8 个 Reader、字典只剩 1 条。
- 影响：
    - API 进程的 GeoIP mmap 只有增长没有回收。每次 mmdb 更新/重建都多保留一个旧文件映射；旧 Reader 持有的 mmap/文件句柄在进程整个生命周期内不释放，直接侵蚀 t113 AC-010 与 p173 要压低的 API 堆/地址空间高水位。
    - `GeoLite2-City.mmdb` 约 49 MB；多次替换后旧映射累计可达数十至数百 MB，且文件被替换后旧映射仍然有效（对应旧内容），属隐性资源泄漏。
    - 首次并发探测可能同时创建多个 Reader（并发创建瞬间成倍放大 mmap），与 t094 批量测速并发叠加时更明显。
    - 同类位点扫描结果：
        - 已确认同类（同一无界进程级缓存模式）：本文件 `_GEOIP_READERS` 自身。
        - 已扫无同类：`src/backend/cbrowser/services/font_set_catalog.py` 的 `_inflight` 以任务完成回调移出，无进程级对象缓存；字体、PDF、图标路径未发现按文件身份缓存 Reader/大对象；`src/backend/cbrowser/services/extension_catalog.py:30` 的 `_ASSET_LOCKS` 是进程级字典但只缓存轻量 `asyncio.Lock`，数量受资产数约束，未确认构成同等内存泄漏（单列，不并入本条修复范围）。
- 根因：
    - 产品缺陷 / 缓存生命周期设计不完整。t113 AC-010 只实现了「按文件身份复用」，未定义「身份变化时旧 Reader 的回收」与「并发首次访问的唯一性」。
    - 机制：`_reader()` 在缓存未命中时直接构造并覆盖式写入，没有 evict/`close` 旧条目；也没有锁或 single-flight，竞争线程各自构造 Reader。
    - 该缓存与 `GeoIpLookup` 实例解耦为模块全局，调用方（`src/backend/cbrowser/api/runtime_coordinator.py:400` 构造的 runner）无法感知或关闭旧 Reader，进程退出外没有清理入口。
- 测试缺口：
    - `tests/unit/test_t096_geoip_explicit_injection.py:182-192` 只断言同一文件身份三次查询返回同一对象且缓存大小为 1；未覆盖「数据库替换后旧键/旧 Reader 被关闭或淘汰」，因此当前泄漏全绿。
    - 没有并发首次查询测试，无法发现无锁导致的重复构造。
    - 修复后应在共享层补：①同一路径连续查询复用单 Reader；②`os.replace`/新 mtime 后旧 Reader 的 `close()` 被调用且缓存只保留当前身份（或有界 LRU）；③多线程/多协程同时首次查询只构造一个 Reader。同类位点按扫描结论覆盖到缓存字典本身的 evict/close 路径。
- 线索：
    - 复现脚本 `.scratch/review_10d/geoip_reader_cache_leak/repro.py`，输出存档 `.scratch/review_10d/geoip_reader_cache_leak/result.txt`。
    - 运行：`PYTHONPATH=src/backend .venv/bin/python .scratch/review_10d/geoip_reader_cache_leak/repro.py`。
    - 关键输出：`after atomic replace: created=2 cache_entries=2 closed=0`；`concurrent first lookup: threads=8 readers_created=8 cache_entries=1`。
- 处理：t118；resolution=transferred；reason=2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending
