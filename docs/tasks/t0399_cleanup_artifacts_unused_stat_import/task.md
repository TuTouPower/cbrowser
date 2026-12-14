# Task spec

## 背景

- 来源：t0395 Round 3 review 遗留（`t0395_code_f0010`）
- 内容：移除 `src/backend/cbrowser/next_core/artifacts_and_extensions.py` 顶部未使用的 `import stat`（抽取下载对账模块后遗留的死导入），并顺带清理 `tests/unit/test_t0395_incremental_download_sync.py` 中未使用的 `expected_files` 局部字典。
