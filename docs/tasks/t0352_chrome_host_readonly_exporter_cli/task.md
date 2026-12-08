# Task spec

## 背景

- 来源：t0177（原 p043）拆解切片 2（由 `t0352` 承接）。
- 现状：本机 Google Chrome（实查版本 `158.0.8127.108`）的 Cookie 与保存密码由 macOS 钥匙串派生的密钥加密，且运行中 Chrome 持有 SQLite/LevelDB 文件锁与 WAL；控制面在容器模式下无法读取宿主钥匙串，必须由运行在 macOS 宿主的只读导出 CLI 完成快照、显式凭据授权、解密并生成版本化导入包。
- 影响：安全打通 macOS 宿主 Chrome profile 到控制面 `ImportBundle` 的只读导出与提交流水线，确保不修改源 Chrome、不泄漏明文。

## 契约区

### 范围

- 提供 macOS 宿主只读导出 CLI：自动发现本地 Chrome profile 列表（`Default`、`Profile *` 等）并允许用户选择来源 profile、导出数据类型（Cookie、localStorage、IndexedDB、书签、可选历史、可选保存密码、少量安全偏好）及目标模式（`new` 或指定 `existing`）。
- 显式授权与零扰动快照：仅当用户请求导入加密类型（Cookie 或保存密码）且用户显式确认后才请求 macOS Keychain（`Chrome Safe Storage`）凭据；若只选书签等非加密类型则不请求钥匙串；源 Chrome 目录全程严格只读，对运行中的 Chrome 进行一致性临时快照（正确处理 SQLite `-wal`/`-shm` 与锁检测，无法取一致快照时中止并报 `db_locked` / `snapshot_inconsistent` 并提示关闭 Chrome）。
- 解密与包构建：解密 v10（并按实际加密版本识别 v11/v20 或不支持项，单类型或单条目失败不阻断整体并准确输出原因码 `key_denied`、`decrypt_failed`、`schema_newer`、`unsupported_type`）；生成版本化 `ImportBundle` 并经回环 API 提交至控制面（支持一次性导入令牌或管理员会话 + 幂等键）。
- 临时安全边界：临时工作目录权限 `0700`、临时文件 `0600`，作业正常结束、失败或中断取消（SIGINT/SIGTERM）均确保清理临时明文；明文 Cookie、密码与钥匙串密钥绝不出现在命令行参数、环境变量、日志、错误输出或终端回执。

### 非范围

- 控制面导入作业引擎与前端管理入口（分别由 `t0177` 与 `t0353` 交付）。
- Windows 源、Edge/Firefox 源、passkey、扩展及标签页导入。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：导出命令可列举并选定 macOS Chrome profile；对只读权限或运行中 Chrome 采用临时一致性快照（含 WAL），源 Chrome 目录内容、mtime 与锁文件全程零写入；无法取得一致性快照时中止并报 `db_locked` 或 `snapshot_inconsistent`。
- [ ] AC-0002：系统钥匙串仅在导入加密类型（Cookie/密码）且用户显式确认后读取，不静默读取或后台重试；用户拒绝或钥匙串不可用时按类型报 `key_denied` 并可继续导出非加密类型；若勾选保存密码须有独立显式确认。
- [ ] AC-0003：支持识别并按能力解密 Chrome Cookie 与保存密码，并提取 `localStorage`、`IndexedDB`、书签、可选历史与安全偏好生成带格式版本的 `ImportBundle`；遇高于可读范围的源库按类型报 `schema_newer`，遇不可解密记录按稳定原因码统计计数不崩溃或静默丢弃。
- [ ] AC-0004：明文 Cookie、密码与钥匙串密钥不进入命令行参数、环境变量、stdout/stderr 日志、错误报告或残留临时文件；临时目录严格 `0700`、临时文件 `0600`，作业完成、失败或取消中断后自动清理；支持携带幂等键与一次性令牌提交至控制面回环导入端点。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0002 的真实 macOS 钥匙串系统授权弹窗在自动化 CI 中以固定测试样本与密钥提供桩替代，真实 Keychain 交互将在 `t0353` 的真实 macOS Chrome `[deploy]` 验收中复核；其余 AC 可通过隔离只读 Chrome 目录副本与合成加密样本全自动覆盖。

## 上下文区

- 关联 spec：docs/specs/chrome_data_import.md
- 来源：t0177（原 p043）拆解切片 2

### 有意不测

- Windows DPAPI / App-Bound 加密与 Edge/Firefox 格式：本期明确不实现。

### 测试策略

- 单元：固定 AES/PBKDF2/v10 样本解密与不支持版本拒绝、原因码归类、只读快照与 WAL 复制、命令行/环境变量/日志脱敏扫描、`0700`/`0600` 权限与信号取消清理断言。
- 集成：设置源 Chrome 模拟目录为只读（`chmod -R a-w`）及模拟锁争用，执行导出到控制面全流程，验证源目录零修改、零临时文件残留。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 本机 macOS Chrome（`158.0.8127.108`）`Cookies` / `Login Data` / `IndexedDB` / `Local Storage` 当前版本表结构、加密版本分布与导出策略：已在 [s0032](docs/spikes/s0032_chrome_158_export_and_cross_version_import/report.md) 与 [d0058](docs/findings/d0058_chrome158_export_and_cross_version_import.md) 核实回填。`Cookies` 为 v24（20 列）、`Login Data` 为 v43（32 列）、`History` 为 v70；运行中直接 `sqlite3.backup()` 会阻塞在 `Login Data`，须先连同 `-journal`/`-wal`/`-shm` 复制至 `0700` 隔离暂存目录并做 `PRAGMA integrity_check` 后只读抽取。密文须检测前缀：`v10` 用 `PBKDF2-HMAC-SHA1(secret, b"saltysalt", 1003, 16)` + AES-128-CBC（IV `b" "*16`）解密，且 `Cookies` 含 32 字节 `SHA256(host_key)` 域摘要须校验剥离；若遇自定义 `--user-data-dir` 下 `KeychainKeyProviderUserDataDirProtection` 生成的 `v11` 或未知前缀，须显式报错拒绝而非静默损坏。

### 风险与回退

- 风险：运行中 Chrome 持续写入导致 SQLite/LevelDB 快照撕裂；macOS Keychain 弹窗阻塞无交互终端；大体积 IndexedDB 导致临时目录爆盘。
- 回退：导出前预检磁盘空间，快照完整性校验不过即中止；任何导出失败只删除自身临时目录，源 Chrome 保持只读零接触。

### 依赖与约束

- 依赖：`t0177`（控制面 `ImportBundle` 格式与回环提交接口）。
- 约束：绝不修改源 Chrome 目录；绝不绕过 Keychain 授权或把明文传给 CLI 参数/环境变量。

### Finalization 时更新的 blueprint

- `docs/specs/chrome_data_import.md`：补充实测确认的 macOS Chrome 版本兼容范围与导出器 CLI 契约。
- `docs/guides/chrome_import.md`：记录宿主导出器使用步骤与 Chrome 运行时快照注意事项。
