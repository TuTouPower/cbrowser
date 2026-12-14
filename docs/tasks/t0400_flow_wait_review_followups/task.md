# Task spec

## 背景

- 来源：t0396 Round 2 review 遗留（`t0396_code_f0009`、`t0396_test_f0004`）
- 内容：
    1. 将 `src/backend/cbrowser/next_core/guest_daemon.py:520-627` 中 `X11FramebufferReader.set_browser_occluded` 的 `occluded=False` 恢复与 `IsViewable` 后设焦点等待循环拆为私有辅助方法（如 `_restore_and_focus_window`），把单函数圈复杂度从 17 降至 15 以下。
    2. 清理 `tests/unit/test_t0396_wait_error_recovery.py:16,113-114,139,153-154,263` 中未使用的 `_image` 导入、第 263 行占位断言与未消费记录字段 `eval_calls_after_timeout` / `generate_clicks`（或补充对应行为断言），修正 `tests/unit/test_t0396_flow_wait_client.py:441` 过期注释，并补齐 `src/backend/cbrowser/agent_executor/sites/flow_viewer_wait.py:178-189` 格式点击后预算到期触发 `transient_error` 退出等待的单测（顺带可补充完整 Flow `_image`/`_video`/`_upscale` 带 `set_render_wait` 与 `--max-cost` 回归用例）。
