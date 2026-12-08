# Task spec

## 背景

- 来源：t0175（原 p041）拆解切片 3（由 `t0350` 承接）。
- 现状：Docker 版单核栈（`compose.core.yaml`）将业务状态、环境目录与快照、字体/扩展资产和交换文件分散存放于 6 个独立 Linux 命名卷（`<prefix>-{state,auth,storage,vault,artifacts,runtime}`），现行 `AuthoritativeStateStore`（`src/backend/cbrowser/next_core/state_store.py`）持久化 `profiles`、`groups`、`proxies`、`settings`、`automation_tokens`（不含已随 SQLite 退役的 `audit_events`）。
- 影响：用户需要安全、无损且可回退地把现有 Docker 容器栈中的数据完整迁移到 macOS 桌面应用数据根，同时保留源数据以便随时切回 Docker 版。

## 契约区

### 范围

- 提供容器数据迁移命令，支持两种来源：从现有 Docker 命名卷（通过受控只读挂载/导出助手提取 `state`、`storage`、`vault`、`artifacts` 卷内容）或离线冷备归档包迁入桌面数据根。
- 完整保留迁移项：环境 UUID、`display_number`、名称、备注、分组、代理（含密码与观测快照）、全部运行/策略配置、`fingerprint_seed`、字体集绑定、受管扩展资产与引用（含 `SealedAssetVault` 封存目录与索引）、`ImportSource` 绑定元数据（`t0177`）、环境用户目录数据、`artifacts` 上传下载交换文件及元数据索引、业务恢复点（`snapshots/` 与 manifest）以及全局设置。
- 安全边界与归一语义：全部迁移环境运行态归一为 `stopped`（清空 `runtime_instance_id`、`bound_config_version` 等瞬态字段）；同步清理源容器中遗留的 `Singleton{Lock,Socket,Cookie}` 失效软链并拦截任何越界符号链接；不迁移管理员登录会话（`admin_sessions.json`）、自动化令牌（`cbat_`）与 Docker Linux 引擎缓存；源数据中的 `windows` 平台环境完整保留数据与配置并标记为不可在 macOS 宿主运行，不修改其 `fingerprint_seed` 或 `fingerprint_platform`。
- 原子性、幂等与回退：迁移前校验源数据（兼容 `state_checkpoint.json` + `state_wal.jsonl` 权威模式及 0B 空 `authoritative_state.sqlite3`）检查点/WAL CRC32 与磁盘剩余空间（不足时失败封闭）；支持异步流式导出与进度报告（应对 GB 级卷约数十秒级传输），写入目标 staging 目录并校验完整性后成套原子切换；任一阶段失败或中断回滚到迁移前状态且绝不改动源；默认保留源数据（清理须显式命令与确认）；重复执行或向已有桌面数据根迁入时不产生重复环境与分组/序号冲突，并提供切回 Docker 版的指引。

### 非范围

- 旧版 SQLite 架构迁移（已由 `scripts/cutover_clean_slate.py` 承担）。
- 自动将 `windows` 环境转换或模拟运行为 `macos` 环境。
- 桌面端打包与安装（`t0349`）及真实 GUI 验收（`t0351`）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：迁移命令可从离线归档或 Docker 命名卷（`<prefix>-{state,storage,vault,artifacts}`）完整迁移至桌面数据根，逐项保留环境 UUID、名称、备注、分组、代理、配置、seed、字体集绑定、受管扩展资产与引用、导入绑定元数据、用户目录数据、Artifact 交换文件、恢复点与全局设置；运行态全部归一为 `stopped`，不迁移管理员会话与 `cbat_` 自动化令牌。
- [x] AC-0002：迁移前校验源完整性（checkpoint/WAL CRC32、目录与清单校验）与目标磁盘余量；写入 staging 校验通过后成套原子切换；在读取、staging 或切换任一阶段注入失败或中断时回滚至迁移前完整状态且源数据字节零改动。
- [x] AC-0003：重复执行迁移不会产生重复环境或损坏既有桌面环境；若目标已存在相同 UUID 或同名分组/序号冲突，按确定性幂等或冲突报告策略安全收敛，不静默覆盖无关环境。
- [x] AC-0004：源数据中的 `windows` 平台环境迁移后保留全部配置与用户目录数据、不修改 `fingerprint_seed` 或平台字段，并准确标记为不可在 macOS 本机运行，报告与前端可读说明；迁移后保留源 Docker 卷/归档，不破坏 Docker 版正常重启。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001 从真实正在运行的 Docker 命名卷抽取一步在无 Docker daemon 环境需用离线导出归档与 mock 卷导出器覆盖，真实命名卷抽取将在真实 Docker/OrbStack 集成测试与 `t0351` 中实测。

## 上下文区

- 关联 spec：docs/specs/standalone_desktop_app.md
- 来源：t0175（原 p041）拆解切片 3

### 有意不测

- 跨平台自动转换 `windows` 为 `macos`：非范围。

### 测试策略

- 集成：构造含多分组、代理（含密码）、`windows` 与 `macos` 环境、Chrome 导入绑定、受管扩展、Artifact、恢复点、损坏 WAL 尾帧及管理员会话/自动化令牌的真实样本数据根或归档，校验迁移前后逐项哈希与状态；注入磁盘满、损坏 checkpoint、中断信号，验证回滚与源零改动；连续运行两次验证幂等。
- 真实 Docker 卷：在有 Docker 的本机环境用临时命名卷测试离线导出与迁移。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- Docker Linux 命名卷（含硬链接 CoW 快照树与软链检查）导出至 macOS APFS 桌面数据根的跨文件系统结构保持与性能开销：已在 `s0031` / [d0057](docs/findings/d0057_macos_desktop_engine_and_proxy_bridge.md) 实测核实。本机 `cbrowser-core-{state,auth,storage,vault,artifacts}` 5 卷共 31,483 文件（约 3.37 GB），流式 `tar` 导出至 APFS 耗时 `61,290.7 ms`（故迁移须异步执行带进度，不可短超时阻塞）；`state` 中 `authoritative_state.sqlite3` 为 0 B 而权威状态位于 `state_checkpoint.json` + 472 条 `state_wal.jsonl`；`storage` 含 21 个容器遗留 `Singleton*` 失效软链须清理，且 APFS 支持同 inode 硬链与 `cp -c` clonefile。

### 风险与回退

- 风险：直接对运行中容器读卷导致不一致状态；跨平台归档权限或硬链接树展开膨胀占用磁盘；重复迁移覆盖桌面已有新建环境。
- 回退：迁移先校验写时静默与磁盘余量，失败立即回滚 staging；保留源卷不删除；提供清晰 Docker 回退说明。

### 依赖与约束

- 依赖：`t0177`（控制面 Chrome 导入绑定元数据模型，确保迁移不丢绑定）、`t0349`（桌面数据根布局与打包入口）。
- 约束：严禁引用已退役的 `docs/specs/runtime_persistence.md`；不迁移 `admin_sessions.json` 与 `cbat_` 令牌；遵循 `docs/specs/storage_and_artifacts.md` 与 `docs/blueprint/persistence.md` 数据契约。

### Finalization 时更新的 blueprint

- `docs/blueprint/domain.md`：记录迁移来源标识与 `unrunnable_on_host` 投影规则（如适用）。
- `docs/guides/desktop_app.md`：补充容器迁移、并存隔离与回退 Docker 步骤。
- `docs/specs/standalone_desktop_app.md`：登记 `t0350` 并修正「审计事件」过时表述（现行状态图无审计表，改为迁移 `artifacts` 与绑定元数据）。
