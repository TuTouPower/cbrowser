> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# 持久化架构与数据完整性契约

本文定义单核架构（`next_core`）的状态持久化、追加写日志（WAL）校验、管理员会话物理隔离、写时复制（CoW）恢复点与不可变资产封存机制。文件交换与扩展导入规约见 [数据持久化与文件交换规约](../specs/storage_and_artifacts.md)。

## 1. 存储目录与命名卷职责划分

单核容器默认以 `/data` 作为持久化数据根目录，各子目录对应独立 Linux named volume，职责严格正交：

|容器内路径|默认命名卷|承载组件|持久化内容与隔离语义|
|---|---|---|---|
|`/data/state`|`<prefix>-state`|`AuthoritativeStateStore`|权威状态检查点 `state_checkpoint.json` 与逐帧 CRC32 追加写日志 `state_wal.jsonl`|
|`/data/auth`|`<prefix>-auth`|`AdminSessionStore`|`0600` 管理员登录会话表 `admin_sessions.json`（仅存 SHA-256 令牌摘要与 CSRF，不进入业务恢复点）|
|`/data/storage`|`<prefix>-storage`|`CowSnapshotStore`|各环境浏览器 `profiles/<profileId>/` 用户数据目录与 `snapshots/<snapshotId>/` 写时复制恢复点|
|`/data/vault`|`<prefix>-vault`|`SealedAssetVault` & `ManagedExtensionCatalog`|内容寻址只读封存的平台字体集（`font_set`）、受管扩展解压目录（`extension`）与 `extensions_catalog.json`|
|`/data/artifacts`|`<prefix>-artifacts`|`ProfileArtifactCatalog`|按环境隔离的 `uploads/` 与 `downloads/` 原始文件及元数据索引|

## 2. 权威状态存储与 CRC32 追加写日志（`AuthoritativeStateStore`）

1. **单进程单写者内存图**：`cbrowser-core` 是系统中唯一的状态写入进程，内存中维护完整的 `profiles`、`groups`、`proxies`、`settings`、`automation_tokens` 与单调递增全局序号 `seq`。
2. **先写 WAL 后改状态**：每次状态变更均生成结构化变更记录，计算 UTF-8 载荷的 `zlib.crc32` 校验和，以单行 JSON 追加写入 `state_wal.jsonl` 并刷盘，同时向订阅者发出 `ViewDeltaEvent` 增量事件。
3. **原子检查点与断电尾帧自愈**：
    - 调用 `write_checkpoint()`（含服务优雅停机时）将完整状态图经临时文件 + `fsync` + `os.replace` 原子写入 `state_checkpoint.json`，并截断已归并的 WAL。
    - 进程异常断电重启时，`AuthoritativeStateStore` 先加载 `state_checkpoint.json`，再顺序重放 `seq` 更高且 CRC32 校验通过的 WAL 记录；若末尾存在未写完的半截行或 CRC32 失配尾帧，自动在最后一条合法偏移处安全截断，不破坏已提交数据。

## 3. 管理员会话独立持久化（`AdminSessionStore`）

- 管理员会话存储在 `/data/auth/admin_sessions.json`，文件权限固定为 `0600`，每次创建、续期清理或注销均经临时文件 + `fsync` + `os.replace` 原子落盘。
- 磁盘仅保存会话令牌的 SHA-256 单向哈希、配对 `csrf_token`、`created_at` 与 `expires_at`（默认有效期 `2592000` 秒即 30 天，可通过 `--session-ttl-seconds` 或 `CBROWSER_SESSION_TTL_SECONDS` 配置，非法值启动即失败）。
- 该文件独立于 `/data/state` 与 `/data/storage/snapshots`：回滚业务恢复点不会中断管理员当前登录态，也不会恢复已注销或已过期的会话。

## 4. 写时复制（CoW）目录管理与恢复点（`CowSnapshotStore`）

1. **双模式克隆与安全重置**：
    - 仅配置克隆（`TEMPLATE_NEW_IDENTITY`）分配新 `profile_id`、`display_number` 与空用户目录；带状态克隆（`STATEFUL_MIGRATION`）在源环境停止前提下复制用户目录（自动跳过 `SingletonLock` / `SingletonCookie` / `SingletonSocket` 等运行期套接字锁）。
    - 环境重置（`reset_profile`）在清空用户目录并重摇 `fingerprint_seed` 前，先生成一份安全快照 `safety_snapshot_id`。
2. **成套恢复点与磁盘余量保护**：
    - `create_restore_point` 将当前内存状态检查点字节与全部环境用户目录打包为带 SHA-256 清单的恢复点快照；执行写时复制或创建恢复点前先校验宿主机剩余可用磁盘空间，不足安全阈值时抛出 `InsufficientDiskHeadroomError`（HTTP `507`）并在触碰现有数据前中止。
    - `restore_from_point` 先完整校验快照清单与检查点字节，再替换用户目录并热加载 `AuthoritativeStateStore` 检查点，推高全局 `seq`。

## 5. 不可变资产封存库（`SealedAssetVault`）

- 平台字体集与受管扩展在导入时计算逐文件内容哈希，封存至 `/data/vault` 下只读目录；运行期仅以只读方式挂载进绑定该资产的沙箱容器，确保运行中浏览器无法篡改共享资产。
