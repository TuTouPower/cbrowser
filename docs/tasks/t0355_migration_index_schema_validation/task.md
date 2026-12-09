# Task spec

## 背景

- 现象：迁移校验只检查索引条目的必填键是否存在；带未知键的 `sealed_index.json` / `artifacts_index.json` 条目在 `SealedAssetRecord(**entry)` / `ArtifactMetadata(**item)` 处抛 `TypeError`；`size_bytes` 等字段类型错误仍能迁移成功。
- 影响：畸形 Docker 冷备归档在 CLI 输出 traceback（虽失败封闭、源与目标未破坏）；类型错误的 Artifact 元数据进入桌面数据根后，上传路由只捕获 `ValueError` / `RuntimeError`，会再抛 `TypeError`。
- 根因：`src/backend/cbrowser/next_core/docker_desktop_staging.py` 的索引校验只做键存在性检查，未按 `SealedAssetRecord` / `ArtifactMetadata` 字段集合拒绝未知键，也未校验 `size_bytes`、`file_count` 等字段类型。
- 测试缺口：t0350 只覆盖缺键与非对象形状，未覆盖未知键与字段类型错误；应在 `tests/unit/test_t0350_docker_desktop_migration.py` 增加对应畸形归档用例。
- 线索：t0350 Round 5 代码复审 `t0350_code_f0022`。

## 契约区

### 范围

- `docker_desktop_staging.py` 的 `sealed_index.json` / `artifacts_index.json` 条目校验从“键存在”升级为字段集合 + 字段类型校验。
- 拒绝未知键、非对象条目、`size_bytes`/`file_count` 等非整数或负数类型错误，返回稳定失败原因而非 `TypeError` traceback。
- 在 `tests/unit/test_t0350_docker_desktop_migration.py` 增加未知键与类型错误归档用例，保留合法归档回归。

### 非范围

- 不改变迁移卷布局、复制策略或恢复点语义。
- 不兼容旧版畸形索引；畸形归档仍失败封闭。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`sealed_index.json` 或 `artifacts_index.json` 条目含未知键时迁移以明确校验错误失败，不抛 `TypeError` traceback，源与目标数据不被修改。
- [x] AC-0002：索引条目的字段类型错误（如 `size_bytes`/`file_count` 为字符串或负数）被拒绝，Artifact 不进入桌面数据根，CLI 以非零退出并输出稳定原因。
- [x] AC-0003：合法迁移归档仍成功完成，既有 `t0350` 迁移测试全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/standalone_desktop_app.md
- 来源：t0350 Round 5 code review `t0350_code_f0022`

### 有意不测

- 真实 Docker 卷迁移：由 t0350 黑盒覆盖；本 task 使用归档 fixture 验证校验边界。

### 测试策略

- 在 `tests/unit/test_t0350_docker_desktop_migration.py` 增加未知键、类型错误与合法归档回归；运行 `scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。

### 风险与回退

- 风险：字段集合校验过严导致旧版合法索引被拒。
- 回退：以 dataclass 字段集合为准，仅为缺失/未知键与类型错误失败；合法旧字段保持通过。

### 依赖与约束

- 依赖：`t0350`（已合入 main）。
- 约束：只在临时归档上验证，不触碰用户 Docker 卷。

### Finalization 时更新的 blueprint

- `docs/blueprint/testing.md`：登记迁移索引 schema 校验回归。
