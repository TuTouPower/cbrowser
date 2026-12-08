# Task spec

## 背景

- 来源：t0177（原 p043）拆解切片 1；2026-12-08 用户要求正式立项，并明确两种目标模式：用导入数据创建新环境，或写入指定环境。
- 现状：cbrowser 仅有产品内克隆与恢复点能力，没有外部浏览器导入引擎；`t0348` 已使单核控制面默认绑定 `0.0.0.0:56661`（开放局域网）；`d0044` 已证实目标 Linux 引擎 `146` 无系统 keyring（OSCrypt 为默认机制），且当前 `create_profile` 缺失同平台字体集时只回退字符串 `"default_<platform>"` 而不前置拦截。
- 影响：先在控制面建立带版本校验、staging 原子切换、失败回滚、幂等、运行态围栏、来源绑定与一次性回环导入令牌的导入作业引擎，供宿主导出器（`t0352`）与前端（`t0353`）安全接入。

## 契约区

### 范围

- 定义版本化导入包格式（`ImportBundle`）与控制面导入作业模型（`ImportJob`）：支持 `new`（新建环境）与 `existing`（写入用户指定已有环境）两种目标，采用流式/分块或本地暂存上传避免大体积 `IndexedDB` 导入包整包入内存 OOM。
- 目标模式与校验不变量：
    - `new`：生成与 Chrome 数据内容无关的独立 `fingerprint_seed`（`100000..999999`）；平台默认等于源浏览器平台，平台不在当前运行模式/引擎支持范围或（在需封存字体集的容器模式下）同平台字体集缺失时直接拒绝并说明原因；必须显式选择代理或显式确认直连（未提供拒绝创建），两种情况均报告出口变化可能导致登录失效风险；默认不自动启动。
    - `existing`：保留环境 ID、名称、分组、代理、`fingerprint_seed`、平台与配置；目标处于 `running`/`starting`/`stopping` 时拒绝导入；导入前创建写时复制恢复点；平台与源不一致时允许导入但报告指纹不一致风险；按类型固定语义应用：Cookie 同 `(domain, name, path)` 以源为准，`localStorage` 与 `IndexedDB` 按 origin 覆盖，书签合并去重，历史追加，安全偏好白名单（仅安全可映射项如语言/默认搜索引擎）按配置映射，未包含类型保持原状。
- 原子性、并发围栏、幂等与报告：staging 应用并校验后成套切换；任一阶段失败回滚至导入前完整状态（`new` 无残留、`existing` 完整还原）；共享按环境粒度的运行态围栏锁防止与启停/删除/重置/重复导入并发写；支持取消清理锁与 staging；同一幂等键重试返回同一结果不重复创建/应用；输出每类型 `imported`/`skipped`/`failed`、稳定原因码与 `complete`/`partial`/`failed` 整体态；适配容器模式（Linux 146）与桌面模式（macOS 145）目标存储落盘边界（Cookie 支持离线明文/CDP、Bookmarks/History 离线写入、Password 按目标 OS `os_crypt` 编码；`IndexedDB` 及合并模式 `localStorage` 经受控无头 CDP 会话注入并干净 `Browser.close` 清理 `Singleton*` 后维持 `stopped` 终态，且明文 Cookie/密码/密钥严禁进入日志、错误/API 响应、状态库与 Artifact）。
- 来源绑定（`ImportSource` / `Binding`）：环境持久化来源信息（浏览器、profile 标识、最后导入时间、各类型计数）；同源可重复导入同一环境；默认一对一绑定，冲突时默认拒绝并给出提示，仅显式参数允许另建、改绑或路径迁移重绑；解绑保留环境与数据。
- 安全接入：支持由已登录管理员签发一次性作用域导入令牌，且导入提交端点在 `t0348` 开放局域网监听下仍显式强制回环来源/Host 校验（仅回环可达）。

### 非范围

- macOS 宿主侧 Chrome 只读快照、Keychain 提示与解密导出 CLI（由 `t0352` 交付）。
- 前端管理界面导入入口、绑定展示与解绑交互及真机 E2E（由 `t0353` 交付）。
- passkey、Chrome 扩展及存储、打开标签页/标签组、Chrome 同步、企业策略、缓存与 Service Worker。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：控制面导入作业支持 `new`（返回新环境 ID 与独立身份目录）和 `existing`（写入指定已有环境，保留其 ID、名称、分组、代理、`fingerprint_seed`、平台与配置）；目标处于 `running`、`starting` 或 `stopping` 时拒绝导入并返回明确错误；缺失或不支持的导入包格式版本拒绝执行且无副作用。
- [x] AC-0002：新建环境 `fingerprint_seed` 在 `100000..999999` 空间生成且与 Chrome 数据内容无关；默认平台等于源平台，平台不受支持或容器模式下同平台字体集缺失时拒绝创建并说明原因，不静默降级；未显式提供代理或显式确认直连时拒绝创建；返回结果均附带出口/指纹风险提示，默认不自动启动。
- [x] AC-0003：写入已有环境按类型严格应用语义：Cookie 同 `(domain, name, path)` 以源为准，`localStorage` 与 `IndexedDB` 按 origin 覆盖，书签合并去重，历史追加，可选密码与安全偏好白名单正确写入，未包含在本次包内的类型保持原状；目标环境启动后 Cookie、localStorage、IndexedDB、书签、历史与密码在目标引擎可读可用。
- [x] AC-0004：导入前为 `existing` 目标建立安全恢复点；读包、校验、staging 或切换任一阶段失败时 `new` 无残留、`existing` 回滚到导入前完整状态；同一幂等键重试不重复创建/应用并返回同一结果；与启停/删除/reset/重复导入并发时不并发写同一数据目录；取消作业不残留锁与 staging。
- [x] AC-0005：环境持久化 `ImportSource` 绑定元数据（浏览器、profile 标识、最后导入时间、各类型计数）；同源重复导入更新同一环境；已绑定冲突默认拒绝并给出可操作提示，仅显式参数允许另建或改绑；解绑保留环境与数据。
- [x] AC-0006：导入报告逐类型给出 `imported`、`skipped`、`failed` 计数与稳定原因码，单类型失败或 `schema_newer` 不阻断其他类型；整体状态准确区分 `complete`、`partial`、`failed`。
- [x] AC-0007：导入提交接口严格校验回环来源与管理员鉴权/CSRF 或一次性受限导入令牌，拒绝非回环或未认证请求；明文 Cookie、密码与密钥不出现在日志、错误响应、API 响应、状态检查点/WAL 与 Artifact；支持大体积导入包不整包阻塞或 OOM。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试（通过单元与控制面/存储集成测试及固定样本与回环引擎测试覆盖；真实 macOS Chrome 158 端到端由 `t0353` 覆盖）。

## 上下文区

- 关联 spec：docs/specs/chrome_data_import.md
- 来源：t0177（原 p043）拆解切片 1

### 有意不测

- passkey、扩展、标签页与同步数据：非范围，明确不测。

### 测试策略

- 单元：包版本校验、幂等键、原因码稳定性、绑定冲突/改绑/解绑、密码脱敏扫描、大包流式解析。
- 集成：模拟导入包驱动 `new`/`existing` 两条路径、运行态围栏冲突、失败注入（磁盘满、写入中断、损坏快照）回滚、并发锁互斥、非回环与未认证拒绝、字体集缺失拒绝。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 目标引擎（Linux 146 与 macOS 145）Cookie、密码、localStorage、IndexedDB 写入方式（离线按目标 schema 转换写库 vs CDP 注入）及跨版本可读性：已在 [s0032](docs/spikes/s0032_chrome_158_export_and_cross_version_import/report.md) 与 [d0058](docs/findings/d0058_chrome158_export_and_cross_version_import.md) 定案并回填。实测 Chrome 158 与 CloakBrowser 145/146 共享 `Cookies`(v24)/`Login Data`(v43)/`History`(v70) 结构，但直接拷贝失败；已定案混合策略：**Cookie** 离线新建 Profile 可写明文 `value` 置空 `encrypted_value`、已有/运行中 Profile 走 CDP `Network.setCookie`，**localStorage**（合并模式）与 **IndexedDB** 必须走 CDP 页面上下文注入（实测离线拷 IndexedDB 在 145/146 跨重启必丢 store），**Bookmarks/History** 离线 JSON/SQLite 写入，**Login Data** 按目标 OS `os_crypt` 编码（Linux `peanuts`/1 轮 `v10`，macOS 依赖 Keychain）。

### 风险与回退

- 风险：跨版本 Chrome 与目标引擎（146/145）数据库结构不兼容导致环境损坏；大包导入内存溢出；绕过 `t0348` 局域网暴露引入非本机导入请求。
- 回退：导入前生成恢复点并用 staging 原子切换，失败自动回滚；导入端点强制校验回环来源。

### 依赖与约束

- 依赖：现行 `next_core`（`AuthoritativeStateStore`、`CowSnapshotStore`、`SingleCoreControlHub`、`ZygoteSandboxCoordinator`、`d0044`）。
- 约束：导入操作不得绕过鉴权、CSRF、回环边界或并发围栏；与 `t0175` 互斥修改 `state_store.py`/`control_server.py`（已标 `conflicts_with: t0175`）。

### Finalization 时更新的 blueprint

- `docs/blueprint/domain.md`：新增 `ImportSource`、`ImportJob`、`ImportTarget` 与 `ProfileRecord` 绑定关系。
- `docs/blueprint/architecture.md`：记录导入作业信任边界、回环围栏与一次性令牌机制。
- `docs/specs/chrome_data_import.md`：核实写入路径、目标侧 OSCrypt 安全边界与 `tasks` 清单。
