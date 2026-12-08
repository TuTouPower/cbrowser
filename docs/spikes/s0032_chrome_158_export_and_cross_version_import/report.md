---
slug: "chrome_158_export_and_cross_version_import"
created_at: "2026-12-08T13:57:27+08:00"
status: "completed"
sid: "s0032"
---

# Spike report: macOS Chrome 158 只读快照解密与跨版本导入 CloakBrowser 145/146 链路验证

## 问题

1. 本机 macOS Google Chrome `158.0.8127.108` 的 `Cookies` / `Login Data` / `History` / `Bookmarks` / `Local Storage` / `IndexedDB` 在磁盘上的 SQLite Schema、加密前缀与域摘要格式是什么？运行时（持锁 / `-journal`）如何做到安全只读快照不阻塞？
2. Chrome `158.0.8127.108` 导出数据跨大版本导入目标端 **macOS CloakBrowser `145.0.7632.109.2`** 与 **Linux CloakBrowser `146.0.7680.177.3`** 时，直接文件拷贝、离线按目标 Schema 转换写库（含明文 Cookie 兼容）与 CDP 运行时注入三种方式在 Cookie（含 `HttpOnly` HTTP 请求头与 `document.cookie`）、`localStorage`、`IndexedDB`、`Bookmarks`、`History` 上的真实兼容性如何？

## 成功判据

- 用本机真实 Chrome `158.0.8127.108` 隔离 `--user-data-dir` 生成包含常规 Cookie、`HttpOnly` Cookie、`localStorage`、`IndexedDB`、`Bookmarks` 与 `History` 的合成数据，测出精确 `meta.version` / 列清单 / 加密前缀 / 域摘要及活库快照方法。
- 将上述真实导出的 Chrome 158 数据分别通过「直接拷贝」「离线 Schema 转换写库」「CDP 运行时注入」送入 macOS `145.0.7632.109.2` 与 Linux 容器 `146.0.7680.177.3`，在重启浏览器后于同源回环测试服务验证 HTTP `Cookie` 请求头、`document.cookie`、`localStorage`、`IndexedDB`、`Bookmarks`、`History` 的真实可读性。

## 尝试

- [probe_chrome158_and_cross_import.py](docs/spikes/s0032_chrome_158_export_and_cross_version_import/code/probe_chrome158_and_cross_import.py)：启动真实 `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`（`158.0.8127.108`，隔离目录），观测默认自定义 `--user-data-dir` 与禁用 `KeychainKeyProviderUserDataDirProtection` 下密文前缀差异，执行 `PBKDF2-HMAC-SHA1` + AES-128-CBC 解密与 32B `SHA256(host_key)` 校验，收集 Chrome `158`、macOS `145`、Linux 容器 `146`（经容器内 `127.0.0.1:<port> -> host.docker.internal:<port>` 转发实现严格同源）完整 Schema，并逐一验证三种迁移链路。
- [probe_chrome_live_wal_and_history_logins.py](docs/spikes/s0032_chrome_158_export_and_cross_version_import/code/probe_chrome_live_wal_and_history_logins.py)：保持 Chrome 158 运行不退出，对比直接 `sqlite3.backup()` 活库与「先带 `-journal`/`-wal`/`-shm` sidecar 拷贝至隔离暂存目录再 `PRAGMA integrity_check`」的行为差异。
- 补充定位验证：`udd_145_qm` 验证在同时拷贝 `WebStorage/QuotaManager` 与 `IndexedDB` 时离线 `IndexedDB` 是否可读。

## 证据

- **加密前缀与 `v11` / 32B 域摘要机制**：
    - 隔离 Chrome `158` 使用自定义 `--user-data-dir` 与 `--use-mock-keychain` 时，受 `KeychainKeyProviderUserDataDirProtection` 触发生成 `763131`（`v11`）密文（51 B），非旧 `v10` 固定密码算法；附加 `--disable-features=KeychainKeyProviderUserDataDirProtection` 后回落 `763130`（`v10`），以 `PBKDF2-HMAC-SHA1(b"mock_password", b"saltysalt", 1003, 16)` + AES-128-CBC（IV `b" "*16`）解出前 32B 正好等于 `SHA256("127.0.0.1")`（`12ca17b49af2289436f303e0166030a21e525d266e209267433801a8fd4071a0`），后接明文 `secret158`（`cb_httponly`）与 `val158`（`cb_norm`）。
    - macOS CloakBrowser `145` 在 `--use-mock-keychain` 下亦采用 `v10` + `b"mock_password"`（1003 轮，真实无该标记时依赖 Keychain `"Chromium Safe Storage"`）；Linux CloakBrowser `146` 采用 `v10` + `b"peanuts"`（1 轮）且同样带 32B `SHA256(host_key)` 域摘要；本机 Keychain 存在 `"Chrome Safe Storage"`（只读元数据确认，未读取用户口令及个人数据）。
- **活库快照对比**：Chrome `158` 运行态存在 `LOCK` 与 `Cookies-journal` / `Login Data-journal` / `History-journal`；直接调用 `sqlite3.connect(...).backup()` 在 `Login Data` 上发生阻塞卡死（目标文件停留在 0 B）；改为先拷贝主库与 sidecar 至独立暂存目录后再打开校验，三库均立即返回 `PRAGMA integrity_check == "ok"`。同时观测到短命无头进程若未触发周期落盘且直接 `SIGTERM` 会丢失未提交 Cookie/History，需干净退出（`Browser.close`）或依赖用户常驻进程周期落盘后的文件级快照。
- **三端 SQLite Schema 对比**：Chrome `158.0.8127.108`、macOS `145.0.7632.109.2` 与 Linux `146.0.7680.177.3` 的三库结构完全一致：`Cookies` `meta.version=24` / `last_compatible_version=24`（20 列）、`Login Data` `meta.version=43` / `last_compatible_version=40`（32 列）、`History` `meta.version=70` / `last_compatible_version=16`（7 列 `urls`）。
- **三种迁移路径跨重启实测结果**：
    - 直接文件拷贝（naive copy）：`linux_146` `httpCookie: ""` 完全失效（Linux 无法解 macOS Keychain/`mock_password` 密文）；两目标端 `IndexedDB` 均返回 `{"err": "missing_store"}`。
    - 离线 Schema 转换写库（Cookie 写明文 `value` 置空 `encrypted_value = X''` + `Local Storage/leveldb` + `Bookmarks` JSON + `History` SQLite）：`macOS 145` 与 `Linux 146` 均实现 `httpCookie: "cb_httponly=secret158; cb_norm=val158"`、`document.cookie: "cb_norm=val158"`（`HttpOnly` 保留）、`localStorage` (`ls_v158`)、`bookmarks_after: true` 与 `history_urls_after: 1`；但 `IndexedDB` 仍报 `{"err": "missing_store"}`（`LOG` 记录 `Creating DB ... since it was missing`），连同 `WebStorage/QuotaManager` 一并拷贝后测试亦返回 `{"err": "no_items"}` 失效。
    - **CDP 运行时注入 + 离线 `Bookmarks` 并重启验证**：`macOS 145` 与 `Linux 146` 重启后再次访问 `/inspect`，`httpCookie`（`cb_httponly=secret158; cb_norm=val158`）、`document.cookie`（`cb_norm=val158`）、`localStorage`（`ls_v158`）、`IndexedDB`（`{"id": 1, "tag": "idb_v158"}`）与 `Bookmarks` 全部 100% 存活可读。

## 结论

1. 宿主抽取器（`t0352`）绝不可直接对运行中 Chrome 库执行 `sqlite3.backup()`，必须采用「文件 + `-journal`/`-wal`/`-shm` 暂存拷贝 -> `integrity_check`」路径；解密阶段必须明确识别 `v10`/`v11` 前缀及 32B `SHA256(host_key)` 域摘要，遇不可识别的 `v11` 或权限拒绝时显式告警/报错，绝不静默丢弃或写入损坏值。
2. 跨版本注入（`t0177`）不能用整目录盲拷，应采用按数据类型分流的混合链路：
    - **Cookie**：明文解密后可离线按目标 Schema 写明文 `value`（`encrypted_value=X''`，适合离线新建 Profile），亦可经 CDP `Network.setCookie` 注入（适合已有/运行中 Profile 合并）。
    - **localStorage & IndexedDB**：离线目录拷贝在两目标端均不可靠（`IndexedDB` 在 158 -> 145/146 下跨重启丢失 store，即使附带 `QuotaManager` 亦失败），必须在目标 Profile 借助 CDP 运行态页面上下文注入 `localStorage` 与 `IndexedDB`；仅新建空 Profile 且只含 `localStorage` 时可离线拷 `Local Storage/leveldb`。
    - **Bookmarks / History**：Schema 兼容，离线 JSON / SQLite 写入并在 `t0353` 合并逻辑下即可工作。
    - **Password（`Login Data`）**：Schema 兼容（`version=43`），`t0177` 写入时需按目标引擎 OS 编码规则处理（Linux 146 为 `v10` `peanuts/1`，macOS 145 原生依赖 Keychain `"Chromium Safe Storage"` 或明确标注不支持离线跨 Keychain 注入）。

限制：基于合成测试账户与隔离 `--use-mock-keychain` 验证加密字节流与跨版本读写链路，未读取用户真实个人 Chrome Cookie/密码行，亦未绕过 Keychain GUI 弹窗验证完整 Keychain `-w` 交互流程。

## 是否采纳

- 决定：是
- 理由：彻底查明 Chrome `158` 的活库加锁风险、`v11` / 32B 域摘要边界及 `IndexedDB` 必须走 CDP 注入、Cookie 可明文/CDP 双路径的跨版本兼容性结论，直接修正了 `t0177` / `t0352` 实现设计。
- 后续 task：t0177, t0352, t0353
- 无需后续理由：不适用

## 关联 findings

- [d0058](docs/findings/d0058_chrome158_export_and_cross_version_import.md)
