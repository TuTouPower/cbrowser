---
did: "d0058"
slug: "chrome158_export_and_cross_version_import"
created_at: "2026-12-08T14:16:04+08:00"
---
# d0058 Chrome 158 只读快照隔离、v10/v11 密钥行为与跨版本导入 CloakBrowser 145/146 混合链路

- 来源：s0032 spike
- 结论：macOS Chrome `158.0.8127.108` 虽与 CloakBrowser `145` / `146` 共用相同的 `Cookies`(v24) / `Login Data`(v43) / `History`(v70) SQLite Schema，但直接文件拷贝会因跨 OS/Keychain 密钥不互通导致 Cookie 丢失，且跨版本离线拷贝 `IndexedDB` 在两目标端均失败（`missing_store` / `no_items`）；工程上应采用「文件级带 sidecar 暂存快照 + 显式前缀检测 (`v10`/`v11`) + 目标明文/CDP 混合注入（Cookie/Bookmarks/History 可离线或 CDP，localStorage 合并/IndexedDB 走 CDP，Password 按目标 `os_crypt` 写入）」。
- 证据：
    1. macOS 密钥与 `v11` / 32B 域摘要行为：`158.0.8127.108` 下 `Cookies` 在默认 `--user-data-dir` 以外传入自定义 `--user-data-dir`（即使配 `--use-mock-keychain`）会受 `KeychainKeyProviderUserDataDirProtection` 影响生成 `763131`（`v11`）前缀密文；禁用该特性后生成 `763130`（`v10`），经 `PBKDF2-HMAC-SHA1(b"mock_password", b"saltysalt", 1003, 16)` + AES-128-CBC（IV `b" "*16`）解密，前 32 字节为 `SHA256("127.0.0.1")`（`12ca17b4...71a0`），后接真实明文（`cb_httponly=secret158`、`cb_norm=val158`）。CloakBrowser `145` macOS（`--use-mock-keychain`）同样为 `v10` + `b"mock_password"`（1003 轮），Linux CloakBrowser `146` 则为 `v10` + `b"peanuts"`（1 轮）且同样带 32 字节 `SHA256(host_key)` 域摘要。实际导出端必须先检查密文前缀并在遇 `v11` 或未知前缀时显式报错拒绝，不可静默损坏数据。
    2. 在线 Chrome 锁定快照安全路径：Chrome `158` 运行期对 `Cookies` / `Login Data` / `History`（均含 `-journal`）持锁，直接对原库调用 `sqlite3.connect(...).backup()` 在 `Login Data` 上发生阻塞（0 B 卡死）；先将主库及 `-journal`/`-wal`/`-shm` sidecar 拷贝至 `0700` 隔离暂存目录再对副本做 `PRAGMA integrity_check`，实测三库全部立即返回 `ok`。
    3. 跨版本 Schema 与迁移对比（`158.0.8127.108` -> macOS `145.0.7632.109.2` / Linux `146.0.7680.177.3`）：三者 `Cookies` 均 `meta.version=24`（20 列）、`Login Data` 均 `meta.version=43`（32 列）、`History` 均 `meta.version=70`（7 列 `urls`）。
        - 直接拷贝（naive copy）：`Linux 146` 下 `httpCookie == ""` 失效；两目标端 `IndexedDB` 均报 `missing_store`。
        - 离线 Schema 转换写入（目标库填明文 `value` 且 `encrypted_value = X''` + `Bookmarks` JSON + `History` + `Local Storage/leveldb`）：`macOS 145` 与 `Linux 146` 的 HTTP `Cookie`（含 `HttpOnly`）、`localStorage`（`ls_v158`）、`Bookmarks`（`bookmarks_after=true`）与 `History`（`history_urls_after=1`）全部成功；但离线拷贝 `IndexedDB` 仍失败（无 `WebStorage/QuotaManager` 时 `LOG` 记录 `Creating DB ... since it was missing` 并清空为 `missing_store`，连同 `QuotaManager` 一起拷贝时亦报 `no_items`）。
        - CDP 运行时注入 + 离线 `Bookmarks`（`Network.setCookie` + 页面上下文 `localStorage.setItem` / `indexedDB.open().put()` + `Browser.close` 重启验证）：`macOS 145` 与 `Linux 146` 的 `httpCookie="cb_httponly=secret158; cb_norm=val158"`、`document.cookie="cb_norm=val158"`、`localStorage`、`IndexedDB`（`{"id": 1, "tag": "idb_v158"}`）与 `Bookmarks` 在重启后均 100% 可读。
- 影响：`t0352` 必须使用「主库 + sidecar 文件级暂存拷贝」只读抽取（严禁直接 `sqlite3.backup` 锁原库），并对 `v10`/`v11` 前缀及 32B 域摘要剥离做显式校验；`t0177` 写入策略定案为：Cookie 允许目标明文落库（新 profile/离线）或 CDP `Network.setCookie`（运行中/合并），`IndexedDB`（及合并模式 `localStorage`）须通过运行态/CDP 注入通道写入，`Bookmarks`/`History` 可直接离线 JSON/SQLite 迁移，`Login Data` 按目标端 OS `os_crypt` 规则编码。
- 现状：有效
