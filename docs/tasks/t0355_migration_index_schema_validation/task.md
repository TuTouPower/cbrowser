# Task spec

## 背景

- 现象：迁移校验只检查索引条目的必填键是否存在；带未知键的 `sealed_index.json` / `artifacts_index.json` 条目在 `SealedAssetRecord(**entry)` / `ArtifactMetadata(**item)` 处抛 `TypeError`；`size_bytes` 等字段类型错误仍能迁移成功。
- 影响：畸形 Docker 冷备归档在 CLI 输出 traceback（虽失败封闭、源与目标未破坏）；类型错误的 Artifact 元数据进入桌面数据根后，上传路由只捕获 `ValueError` / `RuntimeError`，会再抛 `TypeError`。
- 根因：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 的索引校验只做键存在性检查，未按 `SealedAssetRecord` / `ArtifactMetadata` 字段集合拒绝未知键，也未校验 `size_bytes`、`file_count` 等字段类型。
- 测试缺口：t0350 只覆盖缺键与非对象形状，未覆盖未知键与字段类型错误；应在 `tests/unit/test_t0350_docker_desktop_migration.py` 增加对应畸形归档用例。
- 线索：t0350 Round 5 代码复审 `t0350_code_f0022`。
