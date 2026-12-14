# Task spec

## 背景

- 来源：t0400 Round 1 review 遗留（`t0400_gen_f0001`、`t0400_gen_f0002`、`t0400_gen_f0003`）
- 内容：
    1. 移除 `tests/unit/test_t0396_wait_error_recovery.py:14` 未使用的 `SessionError` 导入（顺带可清理 `tests/unit/test_t0396_flow_wait_client.py:13` 基线未用导入 `flow_mod`）。
    2. 将 `tests/unit/test_t0396_render_wait_arbitration.py:485` 的 `_make_fake_x11_reader` 伪锁从 `threading.RLock()` 对齐为生产同款非重入 `threading.Lock()`，避免单测掩盖潜在重入死锁。
    3. 为 `tests/unit/test_t0396_wait_error_recovery.py:274` 的 `_download_via_viewer` 超时用例（`test_download_via_viewer_format_clicked_timeout_exits_wait_and_raises_transient_error`）桩定确定性 `time.monotonic` 时钟序列或放宽本地预算至 `0.05` 并结合确定性时钟，消除 2ms 墙钟在高负载下的偶发抢跑。
