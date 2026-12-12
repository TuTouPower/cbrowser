# Chrome 数据只读导出与迁移指南（macOS Host Exporter）

本文档说明如何在 macOS 宿主机上安全地发现本地 Google Chrome 配置并导出迁移至 `cbrowser` 隔离环境，确保对源 Chrome 目录绝对只读、按最小权限申请 macOS 钥匙串（Keychain），且所有数据仅通过本机回环接口（Loopback）投递。

## 1. CLI 入口

统一控制面 CLI（推荐）与独立模块入口等价：

```bash
# 发现本地 Google Chrome Profile（严格只读，不触碰 Keychain）
cbrowser-agent chrome-import discover --json
# 或：
PYTHONPATH=src/backend python3 -m cbrowser.chrome_exporter discover --json
```

默认读取 `~/Library/Application Support/Google/Chrome`；如需测试隔离目录，可传 `--chrome-user-data-dir <path>`。

## 2. 最小授权与 Keychain 读取契约

|请求导出数据类型|是否读取 Keychain|所需显式确认|说明|
|---|---|---|---|
|`local_storage`、`indexed_db`、`bookmarks`、`history`、`preferences`|否|无需|默认全不读取 `Chrome Safe Storage`|
|`cookies`|是（仅读 1 次）|`--confirm-keychain` 或 `--interactive` 交互确认|未获确认或系统拒绝时 `cookies` 记为 `key_denied`，其余未加密类型仍继续导出|
|`passwords`（默认关闭）|是（与 cookies 共用 1 次读取）|需同时显式传入 `--include-passwords --confirm-passwords`（或二次交互确认）|未二次确认时 `passwords` 记为 `key_denied`，不静默导出|

Keychain 密钥仅在当前进程内存中通过 PBKDF2-HMAC-SHA1（`saltysalt`、1003 次迭代）派生 16 字节 AES-128-CBC 密钥并在派生后立即清零原缓冲；加解密全程在进程内完成，**严禁也不可能**将明文 Cookie、密码、钥匙串密钥写入命令行参数、环境变量、stdout/stderr 日志或错误报告。

## 3. 安全投递至 `cbrowser` 回环导入服务

导出前先从 `cbrowser` 控制面签发一次性 `cimp_` 导入令牌并保存为 `0600` 文件（或在本机交互/凭据文件登录）：

```bash
# 1) 导出默认数据类型并新建环境（必须选代理或确认直连）
cbrowser-agent chrome-import export \
  --profile "Default" \
  --target new \
  --name "Chrome-Work" \
  --platform macos \
  --direct-egress-confirmed \
  --confirm-keychain

# 2) 导入已存在的 stopped 环境（支持 prf_ id、#N 或唯一名称；默认自动预检并等待作业终态）
cbrowser-agent chrome-import export \
  --profile "Default" \
  --env "Chrome-Work" \
  --confirm-keychain

# 3) 使用一次性导入令牌投递（--import-token-file 配合 prf_ id 跳过口令登录）
cbrowser-agent chrome-import export \
  --profile "Default" \
  --target existing \
  --profile-id prf_xxx \
  --confirm-keychain \
  --import-token-file ~/.config/cbrowser/import_token
```

安全与临时文件约束：

- `--import-url`（默认 `http://127.0.0.1:56662/api/v1/import-jobs`）与 `--control-url`（默认 `http://127.0.0.1:56661`）强校验仅允许本机回环地址，拒绝任意非回环目标。
- 快照目录权限固定 `0700`，所有中间文件与 `ImportBundle` NDJSON 固定 `0600`，退出及 `SIGINT` / `SIGTERM` 时自动清理。

### 3.1 一次性令牌、来源绑定查看与解绑

1. 如需一次性无口令作用域令牌，可通过同源控制面端点 `POST /api/v1/import-tokens` 签发（仅返回一次 `cimp_` 令牌），并以 `0600` 权限保存至 `~/.config/cbrowser/import_token` 后配合 `--import-token-file` 使用；日常本机操作推荐直接通过 `--password-file` / 默认口令文件由 `cbrowser-agent chrome-import` 自动完成登录与作业等待。
2. 导入完成后，可在控制面环境详情页「Chrome 导入来源」区块查看来源 Chrome 标识、版本、最后导入时间与各类型 `imported/skipped/failed` 计数。
3. 「解绑来源」只移除绑定记录，不会删除环境与已导入数据。同一 Chrome 配置默认只绑定一个环境，改绑需显式传入 `--binding-policy rebind` 或先在详情页解绑。

运维提示：Docker 部署下 `/data/imports` 是独立可写卷（`<prefix>-imports`）；只读根文件系统未挂载该卷时，导入提交会在上传暂存阶段返回 500，请按 `DOCKER_DEPLOYMENT.md` 的命名卷清单补齐。

## 4. Chrome 158 兼容性与故障排查

已在 macOS Google Chrome `158.0.8127.108` 验证：

- **SQLite Schema 版本**：支持 `Cookies`（v24，含 32 字节 `SHA256(host_key)` 域摘要校验，低于 v24 自动兼容无摘要旧库）、`Login Data`（v43）与 `History`（v70）。若遇到更高未知版本，返回明确的 `schema_newer` 失败原因而不猜测读取。
- **LevelDB & IndexedDB**：纯 Python 解析 `Local Storage/leveldb` 与 `IndexedDB/*.indexeddb.leveldb`（含 Snappy 压缩 `.ldb`、`.log` WAL 事务与墓碑合并，以及 Chromium 110+ Blink/V8 `0xFE` 尾部偏移头），对无单字段 `key_path` / 复合数组键等不兼容对象显式记录 `unsupported_type`。
- **v11 / v20 加密**：macOS Chrome 默认配置使用 `v10` + Keychain。若使用自定义 `--user-data-dir` 且触发 Chrome 158 `KeychainKeyProviderUserDataDirProtection` 生成 `v11`（测试/自动化需配合 `--disable-features=KeychainKeyProviderUserDataDirProtection` 回落到 `v10`），或导入 Windows App-Bound `v20` 密文，导出器明确标记 `unsupported_type`；密钥错误或密文损坏标记 `decrypt_failed`。
- **库锁与并发写入（`db_locked` / `snapshot_inconsistent`）**：当 Chrome 正在运行并持有 `Cookies` / `Login Data` / LevelDB `LOCK` 写锁，或快照拷贝期间源文件持续变化时，导出器严格只读并安全中止，返回 `db_locked` / `snapshot_inconsistent` 与 **请关闭 Google Chrome 后重试** 提示，绝不修改或修复源目录。
