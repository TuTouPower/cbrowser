# Task spec

## 背景

- 现象：t0355 已将索引校验补严，但 `verify_vault_and_artifacts` 内两份索引的逐字段校验重复且函数复杂度过高；CLI 级畸形索引退出码/原因仍只有间接证据。
- 影响：迁移校验维护成本上升，后续修改易漏一处；CLI 若吞掉 `MigrationError` 不会被现有测试发现。
- 根因：校验逻辑内联在主函数，sealed/artifacts 两段近似重复；CLI 覆盖停在库层。
- 测试缺口：t0355 单测覆盖库层异常，未覆盖 CLI 进程退出码与 stderr；重构后需要合法/畸形双态回归。
- 线索：t0355 review_code f0002 / review_test f0003。

补充（t0355 遗留）：新增 `scripts/migrate_docker_to_desktop.py migrate --source-archive` 吃畸形索引的 CLI 级用例，断言退出码 1、stderr 含 `unknown fields` / `invalid field types` 且桌面数据根未创建。

## 契约区

### 范围

- 将 `verify_vault_and_artifacts` 中 `sealed_index.json` 与 `artifacts_index.json` 的校验拆成独立 helper，降低主函数复杂度与重复。
- 新增 CLI 级畸形索引验收：`scripts/migrate_docker_to_desktop.py migrate --source-archive` 吃未知键/类型错误归档时退出码 1、stderr 含稳定原因、桌面数据根未创建。
- 保持既有未知键/类型错误拒绝与合法迁移行为不变。

### 非范围

- 不改变索引字段集合、迁移卷布局或恢复点语义。
- 不新增兼容旧畸形索引的路径。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：CLI `migrate --source-archive` 遇到未知键或字段类型错误的索引时以退出码 1 失败，stderr 含 `unknown fields` / `invalid field types` 稳定原因，且桌面数据根未被创建。
- [x] AC-0002：拆分校验 helper 后，`sealed_index.json` 与 `artifacts_index.json` 的未知键、类型错误、合法归档行为与 t0355 完全一致（既有 49 条迁移单测全通过）。
- [x] AC-0003：迁移主校验入口 `verify_vault_and_artifacts` 不再包含两份索引的逐字段校验细节（委托 helper），新增代码通过全量门禁。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/standalone_desktop_app.md
- 来源：t0355 code review f0002 / test f0003

### 有意不测

- 真实 Docker 卷迁移：由 t0350 覆盖；本 task 使用归档 fixture 与 CLI 入口。

### 测试策略

- 集成层新增 CLI 畸形索引用例（subprocess 或脚本 main）；单测保持 t0350 迁移套件；运行 `scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。

### 风险与回退

- 风险：拆分 helper 时改变错误消息或校验顺序导致回归。
- 回退：保留原异常类型与消息前缀，单测覆盖未知键/类型错误/合法三态。

### 依赖与约束

- 依赖：`t0355`（已合入 main）。
- 约束：只在临时归档上验证，不触碰真实 Docker 卷。

### Finalization 时更新的 blueprint

- `docs/blueprint/testing.md`：登记 CLI 畸形索引验收。
