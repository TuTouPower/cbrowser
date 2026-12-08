# Task spec

## 背景

- 现象：从 Docker Linux 数据根迁移出的 `macos` 环境启动约 2 秒后 Chromium 以 SIGTRAP 退出，无 `last_coordinator_error`；把所有内容裁到只剩 `Default/Cookies` 后可运行，但登录态丢失页。后续逐项复现确认：真正的触发点是 Linux 遗留的 `Default/Sync Data` LevelDB 状态；仅删除该目录即可让包含 `Local State`、`Preferences`、`Secure Preferences`、`Sessions`、`Session Storage`、扩展与站点数据的完整 profile 在 macOS 稳定启动。
- 影响：所有依赖 Docker 内 Linux Chrome 状态的迁移环境可能启动即崩溃；`t0351` AC-0002 无法满足。跨平台 Cookie 加密差异（Linux `v10` / macOS Keychain）导致登录态丢失，属用户已接受的可接受损失，但其余 profile 数据应尽量保留。
- 根因：Docker 侧 Linux Chromium 写入的 `Default/Sync Data` LevelDB 与 macOS 端 Chromium 不兼容，启动恢复同步状态时触发 CHECK/SIGTRAP；`Local State`、`Preferences` 与 `Sessions` 本身不是触发点。`Default/Cookies` 的 `encrypted_value` 为 Linux `v10`，macOS OSCrypt 无法解密，Chromium 会丢弃这些登录 Cookie 但不会崩溃。
- 测试缺口：`t0350` 只校验文件哈希与状态迁移，没有跨平台 profile 兼容验证；`t0351` 才首次在真实 macOS Chromium 启动并访问站点。
- 线索：`docs/tasks/t0351_desktop_app_oms_gui_e2e/evidence/chromium-crash-summary.txt`、`.scratch/e2e/linux-profile-backup`（原始 Linux profile）、`.scratch/sanitize/`（删除 `Default/Sync Data` 后稳定启动的复现记录）。

## 契约区

### 范围

- 在 Docker/归档/目录迁移写入每个 profile 目录后，清理不兼容的 `Default/Sync Data`，并在 profile 目录写入包含清理项与时间的迁移清洗标记；其余文件原样保留。
- 为已由早期版本迁移的桌面数据根提供一次性修复：应用启动时读取 `state/migration_provenance.json`，对其中尚无清洗标记的迁移 profile 清理 `Default/Sync Data` 并写标记；重复启动幂等，未登记 profile 不受影响。
- 补充单元测试覆盖清理、保留、标记、幂等与 provenance 范围；补充真实 macOS Chromium 启动验证。

### 非范围

- 解密或重加密 Linux `v10` Cookie，恢复站点登录态（用户已接受丢失）。
- 让 `windows` 平台 profile 在 macOS 运行。
- 清理迁移 profile 中除 `Default/Sync Data` 之外的用户数据或 Chrome 状态。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：一次从 Docker 卷、冷备归档或目录完成迁移后，每个新迁移 profile 的 `Default/Sync Data` 不存在，profile 目录内清洗标记记录清理路径与时间；`Default/Cookies`、`Default/Bookmarks`（如有）、`Default/History`、`Default/Login Data`、`Default/Local Storage`、`Default/IndexedDB`、`Default/Preferences`、`Local State`、`Default/Sessions` 等其余文件保留且内容哈希不变。
- [ ] AC-0002：对早期迁移生成的桌面数据根，应用启动时按 `state/migration_provenance.json` 对尚无标记的迁移 profile 执行一次清理并写标记；重复启动不再改动已标记 profile，未登记在 provenance 中的 profile 完全不受影响。
- [ ] AC-0003 [deploy]：用保留 `Local State`、`Preferences`、`Sessions` 与站点数据的迁移 profile 在 macOS CloakBrowser 启动并访问测试页，浏览器进程持续存活至少 15 秒且无 SIGTRAP；Linux `v10` Cookie 无法解密时仅损失登录态，不阻断启动或页面访问。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001、AC-0002：可用临时目录与合成 profile 文件全自动测试。
- AC-0003：依赖真实 macOS Chromium 与原始 Linux profile 副本，采用 `[deploy]` 真机启动 + 进程存活与站点加载证据验收。

## 上下文区

- 关联 spec：docs/specs/standalone_desktop_app.md
- 来源：t0351 阻塞项（迁移 profile 兼容性）

### 有意不测

- Cookie 登录态跨平台恢复：用户已明确接受丢失，本期不实现 Keychain 重加密。
- 其他 Linux Chromium LevelDB/状态目录的穷举兼容矩阵：只处理已实证的 `Default/Sync Data`，由 AC-0003 真机兜底。

### 测试策略

- 单元：迁移后 profile 中 `Default/Sync Data` 被移除、标记写入、保留文件哈希不变；`repair_migrated_profiles` 对 provenance 内未标记 profile 生效、已标记与未登记 profile 不变、重复调用幂等。
- 真机：在临时数据根启动桌面后端，用原始 Linux profile 启动 macOS Chromium，访问 `example.com` 并保持 15 秒以上。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 已核实：`Default/Sync Data` 删除后完整 Linux profile 可在 macOS Chromium `145.0.7632.109.2` 稳定启动；删除前 2 秒内 SIGTRAP，删除后 12 秒探针存活。复现记录在 `.scratch/sanitize/`。

### 风险与回退

- 风险：未来 Chromium 可能对其他 Linux 状态目录敏感；清洗过宽会丢失用户数据。
- 回退：只删除已实证的 `Default/Sync Data`；标记文件记录清理项，迁移源数据与 Docker 卷保持不动，可重新迁移。

### 依赖与约束

- 依赖：`t0350`（迁移编排与 profile 目录写入）。
- 约束：不得删除或重写 Cookie、书签、历史、密码、站点存储等用户数据；不得在未登记 profile 上执行修复。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：迁移清洗与启动修复的边界与幂等语义。
- `docs/specs/standalone_desktop_app.md`：登记 `t0356`。
