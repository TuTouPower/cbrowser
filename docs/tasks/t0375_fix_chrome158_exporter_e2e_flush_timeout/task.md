# Task spec

## 背景

- 现象：`tests/integration/test_t0352_chrome_exporter_e2e.py::test_real_chrome158_isolated_profile_discovery_and_extraction` 在 `main` 执行到第二阶段 `flush_proc.communicate(timeout=20)` 时稳定触发 `subprocess.TimeoutExpired`（本机实测 `Chrome 158.0.8127.109` 打印 `Teardown watchdog expired; recording dump and terminating.` 后未在 20s 内关闭管道退出）。
- 影响：阻断 `tests/integration` 与 `scripts/run_gates.sh` 通过。
- 根因：原测试先对第一个 headless Chrome 实例执行 `SIGTERM`（强杀会在 SQLite `Cookies`/`History` 落盘前终止进程），随后重启第二个 `--virtual-time-budget=2000 --dump-dom` 实例试图二次刷盘，触发 macOS Chrome 158 headless `--dump-dom` teardown 挂起超时（即使 `--dump-dom about:blank` 也稳定超过 15s）；全仓已扫描确认无其他 `--dump-dom` / `--virtual-time-budget` 调用点。
- 测试缺口：真机 Chrome 158 导出集成测试改为单实例以 `--remote-debugging-port=0` 启动，待页面写入 Cookie/LocalStorage/IndexedDB 并触发 `/done` 后，经标准 CDP `Browser.close` 触发浏览器优雅刷盘退出，保持既有 `Cookies`/`LocalStorage`/`IndexedDB`/`History` 全部导出与加密解密断言不变。
- 线索：无（`pytest -q tests/integration/test_t0352_chrome_exporter_e2e.py -k test_real_chrome158_isolated_profile_discovery_and_extraction` 直接复现）
