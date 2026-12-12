---
slug: chrome_data_import
status: active
tasks: [t0177, t0352, t0353, t0354, t0368, t0376, t0371, t0372]
---
# 需求规范：Chrome 数据导入为隔离环境 (chrome_data_import)

## 1. 目标与边界

用户把本机 Chrome 某个 profile 的登录态与常用数据搬运进 cbrowser 的隔离身份：可以新建环境，也可以写入用户指定的已有环境。导入后的环境拥有独立指纹、独立数据目录与出口，与源 Chrome 及其他环境互不影响。源 Chrome 只读、不修改。

导入不保证账号可用：第三方站点可能因 IP、指纹或设备历史变化要求重新验证。产品必须报告风险，不承诺会话继续有效，也不做验证码、2FA 或风控绕过。

## 2. 术语

- ImportSource：宿主 Chrome 中的目标 profile，含浏览器、profile 目录与 Chrome 版本。
- ImportBundle：宿主导出器产出的版本化数据包。
- ImportJob：控制面一次导入作业，含目标模式、数据范围、状态与报告。
- ImportTarget：new（新建环境）或 existing（指定环境）。
- Binding：环境记录的导入来源，用于重复导入与冲突判定。

## 3. 数据矩阵

|类型|默认|说明|
|---|---|---|
|Cookie|导入|按 domain/name/path 去重；host-only 保持 host-only，不因导入扩展为域 Cookie；持久 Cookie 支持目标明文离线写入或 CDP 注入；无过期的会话 Cookie 在当前会话内可用，但 Chrome 进程重启后按引擎语义丢弃，报告按导入计数，不承诺跨重启保留|
|localStorage|导入|按 origin 与键覆盖；新建空环境可离线拷贝 LevelDB，合并模式经受控 CDP 注入|
|IndexedDB|导入|按 origin 覆盖；跨版本（158 -> 145/146）离线拷贝不可靠，须经目标受控 CDP 注入写入；格式不支持时按类型报错|
|书签|导入|合并去重|
|历史|可选，默认关闭|追加|
|保存的密码|可选，默认关闭|需独立确认，目标侧重加密保存|
|少量偏好|可选|仅可安全映射的字段，如语言；不迁移窗口与设备相关设置|

不支持：passkey（平台认证器/iCloud 钥匙串不可导出）、扩展及扩展存储、打开的标签页/标签组、Chrome 同步数据、企业策略、缓存、Service Worker/CacheStorage。

稳定失败原因码至少包含：`key_denied`、`decrypt_failed`、`db_locked`、`snapshot_inconsistent`、`schema_newer`、`unsupported_type`、`invalid_source`、`disk_full`、`cancelled`。

## 4. 导入流程

1. 宿主命令行选择 Chrome profile、数据类型与目标模式（新建或指定环境），显式请求系统凭据授权。
2. 先将原库及 `-journal`/`-wal`/`-shm` sidecar 文件级拷贝至 `0700` 独立暂存目录做完整性校验后只读解析（严禁对在线 Chrome 持锁原库直接阻塞式 `sqlite3.backup()`）；按能力识别 `v10`/`v11` 前缀与 `SHA256(host_key)` 32B 域摘要并解密，遇未知或受保护密钥前缀按类型报错拒绝，构造并自校验版本化导入包。
3. 宿主侧导出器（`t0352`）向仅发布在宿主回环的导入提交端点上传包：端点校验专用导入端口、回环 `Host`，并接受已登录管理员会话 + CSRF 或管理员签发的一次性导入令牌；控制面校验鉴权、幂等键与包格式，创建导入作业。浏览器前端从不直接 POST 导入包（见 4.1）。
4. 校验目标状态（必须 `stopped`，拒绝运行中环境并用导入锁隔离外部启动）、磁盘余量、平台与字体；在 staging 应用可离线数据类型（新库明文 Cookie、书签、历史、重加密密码）；若含 `IndexedDB` 或合并模式 `localStorage`，在受控无头 CDP 会话下完成页面上下文注入并经 `Browser.close` 干净退回 `stopped`（清理 `Singleton*` 锁），校验通过后与目标记录成套切换。
5. 返回按类型计数与原因码的导入报告；新建模式返回新环境，指定环境模式返回更新后的环境。
6. 可选：启动环境并运行回环验证。

### 4.1 接入面与调用方

- **导入提交端点**（`POST /api/v1/import-jobs` 的包上传）只接受专用导入监听端口（默认 `56662`）与回环 `Host`，鉴权为管理员会话 + CSRF 或一次性导入令牌。该端点由宿主侧原生导出器（`t0352`）调用，Docker 部署只把该端口发布到宿主 `127.0.0.1`，可达性由发布端口与回环 `Host` 保证，不使用容器观测到的客户端 IP（网桥对端恒为网关）。
- **管理员控制面**（令牌签发 `POST /api/v1/import-tokens`、作业列表/详情、绑定列表/详情与解绑）位于主管理 API（同源 `56661` 或反代 `8080`），只需管理员会话与写操作 CSRF/Origin，不经导入端口。浏览器前端仅在环境详情页展示作业与 `ImportSource` 绑定/解绑，不直接上传导入包或签发导入命令；宿主 CLI 按需经 `POST /api/v1/import-tokens` 或管理员会话通过 `cbrowser-agent chrome-import` 提交导入。
- 浏览器直接 POST 导入包不在范围内：页面与导入端口跨源且导入端点绑定回环，HTTPS 页面直连 `http://127.0.0.1:56662` 属混合内容，经反代转发又会丢失本地端口语义。前端接入依赖 `t0353` 完成，`t0353` 必须消费本节的令牌签发与绑定展示契约。

## 5. 目标模式语义

- **新建环境**：生成新 fingerprint seed，且与 Chrome 数据内容无关；指纹平台默认等于源浏览器平台；必须绑定同平台字体集；必须显式选择代理或确认直连；默认不自动启动。
- **指定环境**：保留环境 ID、名称、分组、代理、seed、平台与配置；环境必须 stopped；导入前取得恢复点；按类型覆盖或合并：Cookie 同 domain+name+path 以源为准，localStorage/IndexedDB 按 origin 覆盖，书签合并去重，历史追加；本次未包含的类型保持原状。
- 指定环境的平台与源平台不一致时允许导入，但必须报告指纹不一致风险，不修改原平台与 seed。

## 6. 绑定与重复导入

环境记录导入来源（浏览器、profile 标识、最后导入时间、各类型计数）。同一来源可重复导入同一环境；一个来源默认只绑定一个环境；冲突默认拒绝并给出可操作提示，仅显式参数允许另建或改绑。来源 profile 路径变化时可显式重新绑定。解绑保留环境与数据。

## 7. 安全与隐私

- 系统凭据只在用户显式确认后读取；不静默读取、不在后台重试。
- 明文 Cookie、密码与密钥不得进入命令行参数、环境变量、日志、错误响应、API 响应、Artifact、数据库与前端；临时文件 0600、目录 0700，作业结束删除。
- 源 Chrome 只读，不得写入其目录；Chrome 运行时使用一致性快照，无法取得时中止并提示关闭 Chrome。
- 导入提交端点仅经宿主回环可达（回环发布端口 + 回环 `Host`），并要求管理员会话 + CSRF 或一次性导入令牌；令牌签发、作业与绑定查询在带管理员鉴权的主同源 API。导入作业不得绕过运行态围栏、配额与并发边界。
- 导入数据不得跨环境共享，也不得用于未授权的其他环境。

## 8. 失败与报告

每类型给出 imported/skipped/failed 计数与稳定原因码；单类型失败不阻断其他类型；整体状态区分 complete/partial/failed。新建失败不得残留环境；指定环境失败回滚到导入前完整状态；同一幂等键重试返回同一结果。

## 9. 兼容性

导入包格式版本显式校验，不支持则拒绝且无副作用。Chrome 版本或数据库 schema 高于可读范围时按类型报 `schema_newer` 并继续其他类型。加密版本按实际能力支持，不支持的按类型跳过并报告。

## 10. 验证

回环测试站点断言 Cookie 被实际发送、localStorage 与 IndexedDB 可读；隔离断言证明另一环境与源 Chrome 不可见；源目录只读断言；日志、临时目录与 Artifact 明文扫描；真实 macOS Chrome 与真实引擎链路验收。

## 11. 非目标

passkey、Chrome 扩展及存储、打开的标签页与标签组、Chrome 同步、企业策略、缓存与 Service Worker、Windows/Edge/Firefox 源（首期不做）、账号风控规避、自动登录验证、后台持续同步。

## 12. 参考实现与外部证据

|参考|价值|
|---|---|
|ego (lite)（lite.ego.app、egolite.ai）|产品行为参考：一键从 Chrome 迁移 Cookie、密码、扩展、书签与 profile；官方文档明确迁移过程会多次请求 macOS 钥匙串密码；changelog 说明用自身密钥重新加密。浏览器本体闭源，`citrolabs/ego-lite` 仅 runtime/skill 为 MIT|
|Chromium `chrome/browser/importer/`、`components/user_data_importer/`|官方导入管线与可导入类型判定|
|`brave/brave-core` 的 `browser/importer/`、`common/importer/`（MPL）|成熟的 Chromium 系 Chrome 导入实现；测试注释说明 macOS/Linux 共用系统钥匙串条目，Windows 受 app-bound 加密限制|
|`rviach/chrome-offline-to-brave`（MIT）|全链路模板：解密 Cookie/密码、CDP 逐条注入 Cookie、批量导入密码、合并书签|
|`lexmount/moli` 的 `moli-cookie-import`（Rust）|Cookie + localStorage + IndexedDB 导入与加密密钥抽象|
|`trycua/cua` teleport `chrome.rs`|使用目标浏览器自身密钥重加密，含 profile 映射|
|`lobehub/lobehub` 的 `importChromeLoginData.ts`|临时目录 + 远程调试 + CDP 读取，最省事的解密路径|
|`manaflow-ai/cmux` PR #1919|macOS Keychain + v10 解密并注入目标 Cookie 存储|
|`rxwx/chlonium`|state key 解密与重加密模型|
|`browser_cookie3`、`moonD4rk/HackBrowserData`|快速提取与 spike 工具|
|`Brubbish/Chromigrate`|书签、历史、密码、扩展的 Chromium 互迁；不含 Cookie|

本仓约束决定了方向：控制面运行在容器内，无法访问宿主钥匙串，因此必须采用「宿主侧只读导出 + 控制面应用」的双段链路。

## 主机只读导出器契约（t0352）

- **CLI 入口**：`cbrowser-agent chrome-import {discover,export}`（底层共享 `chrome_import_ops.py` 编排，支持 `--env <prf_|#N|name>`、stopped 预检、组合校验前置与作业终态等待）为主入口，`scripts/import_chrome_to_container.py` 与 `python3 -m cbrowser.chrome_exporter` 共用同一导出与投递契约。
- **只读快照一致性**：
    - `discover_chrome_profiles` / `resolve_chrome_profile` 仅只读读取 `Local State`、`Last Version` 与 Profile 子目录，保持源目录零修改（已在 `chmod a-w` 场景验证）。
    - `snapshot_sqlite_with_sidecars` 与 `snapshot_leveldb_dir` 探测跨进程 `flock(LOCK_EX)` 与 POSIX `fcntl(F_WRLCK)` 写锁，同步拷贝 `-wal` / `-shm` / `-journal` 后于隔离 `0700` 工作区执行 `PRAGMA integrity_check`，锁争用或并发漂移分别返回明确 `db_locked` / `snapshot_inconsistent` 与关闭 Chrome 重试提示。
- **Keychain 与隐私边界**：
    - 仅选择非加密类型时绝不触碰 macOS Keychain；导出 `cookies` 需显式 `--confirm-keychain` 或交互确认；导出 `passwords` 需额外 `--confirm-passwords` 二次确认。
    - PBKDF2-HMAC-SHA1 派生与 AES-128-CBC 解密严格在进程内执行（`cryptography.hazmat` / macOS `libSystem.dylib` `CCCrypt`），Keychain 原密钥缓冲读取后立即置零；`v11` / `v20` 返回 `unsupported_type`，域摘要不匹配或解密失败返回 `decrypt_failed`，远高于已验证 schema 的库返回 `schema_newer`。
- **回环投递与无残留**：
    - 仅允许向回环 `127.0.0.1` / `localhost` / `::1` 地址发送 `ImportBundle` v1 NDJSON（`X-Import-Token` 文件或管理员口令文件登录），工作区 `0700`/`0600` 在退出及 `SIGINT` / `SIGTERM` 时彻底清理。

## 13. t0353 落地闭环（管理界面与真机验收）

- 管理界面（`t0353` / `t0368` / `t0376` / `t0371`）：容器部署下仅保留环境详情页的 `ImportSource` 来源展示与解绑交互（`ProfileImportBindingSection`），桌面入口移除后已无可达触发途径的 `ChromeImportDialog` 孤儿弹窗随 `t0371` 清理；后端回环导入端口、一次性 `cimp_` 令牌签发（`POST /api/v1/import-tokens`）、导入作业引擎与宿主机 exporter CLI 保留完整可用。
- `import_bindings_changed` SSE 事件驱动绑定详情与列表刷新；OpenAPI 中 `ImportBindingResponse.type_counts` 明确为 `ImportJobTypeOutcome` 映射，前后端类型零漂移。
- 真实 macOS Chrome `158.0.8127.108` 测试 profile 对 Docker 单核栈完成新建环境与写入已有环境导入，回环站点断言 Cookie 请求头、Domain/Path/过期语义、`localStorage`、`IndexedDB`、书签、历史与密码，源 Chrome 零修改、另一环境不可见，重复导入/冲突拒绝/改绑/解绑按契约生效；证据见 `docs/tasks/t0353_chrome_import_ui_and_real_chrome_e2e/evidence/verification.txt`。
- Docker 部署补 `<prefix>-imports`（`/data/imports`）可写卷，修复只读根文件系统下导入上传暂存创建失败。
