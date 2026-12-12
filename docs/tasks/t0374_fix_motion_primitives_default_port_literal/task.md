# Task spec

## 背景

- 现象：`tests/unit/test_t054_no_default_port_literal.py::test_default_https_port_literal_appears_exactly_once` 在 `main` 稳定失败（`assert 4 == 1`）。
- 影响：阻断 `tests/unit` 与 `scripts/run_gates.sh` 通过。
- 根因：提交 `35a7eea6` 引入 `src/frontend/src/shared/ui/MotionPrimitives.test.tsx` 时，在复制反馈单测示例字符串中硬编码了 `ws://127.0.0.1:56661/cdp`（第 92、99、111 行），触犯 `t054`「源码/前端测试中 `56661` 默认端口字面量仅允许出现在 `network_config.py` 一处」的扫描守卫；全仓 `src/backend/*.py`、`src/frontend/src/*.{ts,tsx}`、`scripts/*.sh` 与 `compose.yaml` 已扫描无其他越界位点。
- 测试缺口：`test_t054_no_default_port_literal.py` 已存在全仓守卫；修复 `MotionPrimitives.test.tsx` 示例端口为非保留测试端口 `19443` 后同时运行 `test_t054` 与 `MotionPrimitives.test.tsx`。
- 线索：无（`pytest -q tests/unit/test_t054_no_default_port_literal.py` 直接复现）
