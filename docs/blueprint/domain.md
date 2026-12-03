# 领域模型

本文档定义 cbrowser 核心领域概念与术语。开发与设计命名以此为准。

## 术语与实体对照表

|领域实体 / 术语|英文标识|含义与职责说明|
|---|---|---|
|**浏览器配置**|`Profile`|独立浏览器身份的元数据聚合，包括名称、分组引用（`group_id`）、代理引用（`proxy_id`）、指纹种子、语言、时区及存储路径。不再含业务 Tag 或内嵌 proxy 字符串（t035）。|
|**分组**|`ProfileGroup`|Profile 的命名分组库条目（名称唯一、颜色取自调色板、可排序）。删除分组后引用它的 Profile 的 `group_id` 置 null。|
|**代理**|`Proxy`|可复用的代理连接库条目。录入唯一入口是代理链接（t052，见下）；密码只存于代理库，版本号 `credential_revision` 随密码变更递增；被任一 Profile 引用时删除返回 409 `proxy_in_use`。国家码不再是可写字段，是出口观测的只读派生值。|
|**代理端点**|`ProxyEndpoint`|代理连接的值对象（t052）：`scheme` / `host` / `port` / `username` + 只写秘密 `password`。端点指纹由 scheme/host/port/username 派生（sha256，不含密码）；密码轮换不改变指纹。|
|**出口观测**|`ProxyEgressObservation`|一次出口探测的结果（t052，t074 扩展，t105 取消 TTL）：代理、端点指纹、凭据版本、视角（`browser`）、出口 IP、国家码 / 国家名 / 城市、经代理真实网络往返延迟毫秒（`latency_ms`）、来源、状态（`unknown` / `pending` / `ok` / `failed`）、脱敏错误码与观测时间。出口地理与测速结果同属一条快照元组，同生共死；观测只追加历史行，无过期时间。当前有效观测 = 最新一行且端点指纹与凭据版本匹配当前端点；`ok` 另需出口 IP 与国家码。|
|**用户设置**|`UserSettings`|控制面系统级偏好（t074，t119 扩展）：`theme: Literal["system","light","dark"]`（默认 `dark`）、`locale: Literal["en","zh"]`（默认 `zh`）、`idle_sleep_enabled: bool`（默认 `true`）、`idle_sleep_minutes: int`（默认 `15`，范围 `1..1440`）。持久化于 `settings` 表键 `ui.theme` / `ui.locale` / `runtime.idle_sleep_enabled` / `runtime.idle_sleep_minutes`（含单调修订 `runtime.idle_sleep_revision`），经 `GET /api/v1/settings` / `PATCH /api/v1/settings` 受会话鉴权与 CSRF 保护读写；清缓存或重新登录后保持。|
|**运行配置版本**|`ProfileConfigVersion`|不可变的运行参数快照。只有运行配置字段值变化才生成新版本，需重启运行时才能生效；配置版本快照只存 `proxy_id` 与 `proxy_credential_revision`，不含密码（t035）。|
|**期望状态**|`DesiredState`|用户或系统声明的目标运行态（如 `running` 或 `stopped`）。持久化于数据库。|
|**观测状态**|`ObservedState`|运行时容器与进程的真实观测状态（`stopped` / `starting` / `running` / `stopping` / `error`）。|
|**查看连接**|`ViewerConnection`|外部 Google Chrome 标签页与 BrowserRuntime 之间的实时显示与输入连接；所有连接均为 `controller` 角色，无排他锁与租约（ADR 007）。|
|**运行时沙箱**|`BrowserRuntime`|托管单个 Profile 的隔离容器实例，生命周期受 Supervisor 调度。|
|**运行时代理**|`RuntimeAgent`|运行在容器内部的 Python 守护进程，负责输入代理、下载监听、GTK 书签注入与健康汇报。|
|**容器协调器**|`RuntimeSupervisor`|宿主端容器调度器，唯一定义容器模板、分配媒体 UDP 端口池并执行生命周期操作。|
|**配置待应用**|`config_pending`|从 `Profile.current_config_version` 与运行绑定 `config_version` 派生的只读事实（t106）：runtime 存在、非停止态且当前版本更高时为真。不存储、不写 DB，随 collection 行投影、runtime 响应与 SSE 事件交付，是所有界面唯一的待应用判据。|
|**文件归档**|`Artifact`|用户上传到浏览器环境或浏览器内下载完成的文件元数据记录，包含 SHA-256、体积与配额信息。|
|**文件交换区**|`ExchangeDirectory`|宿主机与容器共享的持久化上传/下载暂存目录，按 Profile 严格隔离。|
|**指纹平台**|`ProfileConfig.fingerprint_platform`|Profile 绑定的反指纹目标平台，取值 `windows`（默认）/ `macos`；CloakBrowser 只支持这两种，无 Linux 平台。属运行配置，变更产生新 `ProfileConfigVersion`（t041）。|
|**平台字体集**|`ProfileConfig.font_set_id`|对同平台、按内容寻址的不可变字体集的引用；t075 起为后端托管绑定（创建/克隆/切平台由服务按目录默认规则解析，请求不接受该字段；字体根已配置的部署中恒有绑定，未配置字体根的进程可暂空但不可启动）。字体集只在运行时只读挂载，不进镜像与仓库；属运行配置，变更产生新 `ProfileConfigVersion`（t041 / t075）。Windows 环境从绑定字体集的原始 `SegUIVar.ttf` 公开 Text、Display、Small 光学命名实例，供网页按家族名匹配（t087）。|
|**中文字体开关**|`ProfileConfig.include_cjk_fonts`|中文字体是否对 Browser 可见的显式开关；创建未给出时按语言派生（`zh-CN` 开、其余关），运行时 fontconfig 的中文裁剪只看此开关。属运行配置，变更产生新 `ProfileConfigVersion`（t075）。|
|**配色方案**|`ProfileConfig.color_scheme`|只允许 `light` / `dark`（默认 `light`）；旧 `null` / `no-preference` 已由迁移 0013 统一映射为 `light`。属运行配置（t075 收敛）；同一值同时派生网页配色偏好与浏览器原生外壳主题（t099）。|
|**语言**|`ProfileConfig.locale`|Profile 的浏览器语言，封闭枚举 `zh-CN` / `en-US`（新建默认 `en-US`）。属运行配置，变更产生新 `ProfileConfigVersion`，重启后生效（t053）。|
|**静音启动**|`ProfileConfig.mute_audio`|Profile 的音频静音开关（默认 `False`），开启时注入 `--mute-audio`。属运行配置，变更产生新 `ProfileConfigVersion`（t103，替代 `--mute-audio` 启动参数）。|
|**不要自动休眠**|`ProfileConfig.disable_idle_sleep`|单环境免休眠开关（默认 `False`，t119）。开启后即使全局启用空闲自动休眠且当前无连接也不会自动停止该环境。属 `INSTANT_FIELDS` 即时策略，修改不生成 `ProfileConfigVersion` 或 `config_pending`，保存后通过 `state_revision` 与状态通知即时生效无需重启。|
|**时区**|`ProfileConfig.timezone`|Profile 的时区，合法 IANA 时区名或 null（null 表示自动、随出口 IP）；非法时区在写入边界 422 拒绝。时区只决定语言联动的输入，不直接决定浏览器时区以外的行为（t053）。|

## 状态转换规则

1. **Profile 生命周期状态机**：
    ```text
    stopped ──(start)──> starting ──(ready)──> running
                               │                  │
                               ▼                  ▼
                            error              stopping ──> stopped
    ```
2. **无租约并发控制（ADR 007）**：
    - 不设排他控制租约、`ControlSession` 实体、租约代次或抢占接管等待；同一 Profile 可同时接纳多个 `ViewerConnection`。
    - 连接身份由官方 `client_tab_id` 维护，页面刷新保留该身份并生成新 `resume_key`；仅连接内断线重连复用原 `resume_key`。
    - 关闭任一外部标签页不影响同一 Profile 的其他连接，也不关闭底层浏览器进程。

## 字段校验、null 与时间语义（t021，t103/t104 修订）

- **更新与持久化边界严格校验**：六个无效历史选项与通用 `launch_args` 已由 t103 退役删除，`extension_paths` 已由 t104 移除（创建/更新提交任意已退役/移除键一律 422 零写入）。扩展领域边界改由 `allow_extensions: bool = False`（`ProfileUpdateRequest` 明确拒绝显式 `null`）与有序 `extension_ids: list[str] = []`（`ProfileConfig` 归一化去重拒绝、未知/未认证资产拒绝，请求缺省时保持不变、传入列表整体替换）表达，修改任一扩展字段均生成新 `ProfileConfigVersion`。
- **受管扩展资产目录与删除保护（t104）**：新增受管资产边界 DTO（`ExtensionAssetResponse`、`ExtensionAssetListResponse`、`ExtensionUsedByResponse`），只凭 `extension_assets` 与解码后受管目录中的 `manifest.json["key"]` 保持扩展 ID 连续性；`DELETE /api/v1/extensions/{asset_id}` 同时核对当前 `profiles` 与活跃/绑定 `profile_config_versions` 引用，任一命中即 `409 extension_in_use`。
- **时间语义**：全仓唯一的当前时间实现是 `cbrowser.domain.models.utc_now_iso`；适配层模型不得再定义同名本地实现，SQLAlchemy 列默认值直接引用领域实现。
- **期望/观测状态词汇**：内部 runtime 响应与事件 DTO 的 `desired_state` / `observed_state` 使用领域枚举 `DesiredState` / `ObservedState`，OpenAPI 中呈现为封闭 enum，未知状态值在 DTO 边界即被拒绝，不再以自由文本透传。

## 分组、代理与配置版本三分（t035）

- **引用代替内嵌**：Profile 通过 `group_id` / `proxy_id` 引用分组库与代理库；引用不存在的分组或代理在写入边界被拒绝。业务 Tag 与 `ProfileConfig.proxy` 内嵌字段已移除（AC-012）。
- **引用校验是字段级 422（t056 A28）**：创建或更新 Profile 时引用不存在的分组 / 代理，返回 422 `validation_error`，`details` 列出每个缺失字段的 `loc` / `msg` / `type`（两个字段同时缺失时一次报出两个）；PATCH 只校验请求中出现的引用键，显式 null 清除引用不查库。分组重排（`POST /groups/reorder`）必须提交全集：缺失、未知或重复 id 一律 422。
- **配置版本三分**：修改分为「元数据」（`name` / `notes` / `sort_order` / `group_id`，即时生效且不生成新版本）、「即时策略」（`capture_preview`、`disable_idle_sleep`，不生成新版本也不产生 `config_pending`；其中 `disable_idle_sleep` 同步递增运行态 `state_revision` 并通知 Supervisor）、「运行配置」（其余字段；值变化才生成新版本，运行中产生待应用版本）。提交与当前值相同的运行配置也不生成。
- **代理连接变更的联动（t056 A17 修订）**：`update_proxy` 改连接字段（scheme/host/port/username/password）时，在同一事务内只为**当前配置**引用它的 Profile 生成新版本并广播 SSE；只改 name/region/notes 不生成。仅被运行中绑定版本引用（当前配置已改绑他处）的 Profile 不生成新版本，只收到运行事件。快照中的 `proxy_credential_revision` 与代理库 `credential_revision` 对齐，Runner 据此判定凭据是否变更并失败封闭 `proxy_credentials_changed`。**冻结修订取实际引用者**：绑定快照冻结的修订号取该快照实际引用的代理的当前修订，不是被改代理的修订；凭据变更后旧绑定版本重启仍按冻结修订校验、失败封闭，应用新版本后启动成功。

## 集合查询与代理引用并集（t076）

- **集合投影**：环境 / 代理 / 分组列表由服务端集合页提供（搜索、筛选、稳定排序、总数、有界分页）；`CollectionPage` 的 `total` 计全量筛选集，`page_size` 钳制 1..100。有界候选按名称检索，`limit` 钳制 1..50；国家→城市范围以后端聚合为准，键为稳定国家代码，聚合口径与集合筛选一致：每代理只取最新且身份仍有效的观测（新行覆盖旧行，无时间过滤），不聚历史行。
- **代理引用并集**：一个代理的使用环境 = 当前配置引用 ∪ 运行绑定版本引用，按环境去重，每项标 `current` / `bound` / `both`；计数、明细、导航与删除保护用同一语义。仅被运行绑定版本占用的环境仍计入并阻止删除；运行绑定解除（运行行删除）后即释放。引用聚合一次取 3 条 SELECT，不随规模增长；不通过删除运行绑定引用减少查询。
- **运行投影（t098）**：`ProfileRuntimeProjection` 是列表渲染所需的运行状态投影（含启停/预览捕获时间、协调器错误与 `state_revision`），随有界集合页按行返回（`ProfileCollectionItem.runtime`，为空表示无运行事实）；SSE 事件、集合读取与操作结果共用 `state_revision` 单调围栏，旧修订事件不得覆盖新状态。
- **集合选择范围**：批量操作目标按稳定 ID 与明确目标快照确定；表头全选只选当前页（`toggleAll` 为当前页语义），不以 DOM 行号或当前页数组下标作为身份。

## 删除意图与批量目标（t078）

- **删除意图**：`ProfileDeletion` 是持久化实体（每目标一行）：`batch_id`（一次确认的批次）、`profile_id`、名称快照、`stage`（`accepted`/`stopping`/`cleaning`/`done`/`failed`）、`failed_stage`、`error`、`detail`（分步清理结果与停止时绑定实例快照）。同一 Profile 同时至多一个未终结意图（由数据库部分唯一索引强制）；重复受理返回既有意图（幂等），失败意图被再次确认即按 retry 从失败阶段恢复并归入新批次，已终结意图保留作审计。
- **阶段规则**：stopping 只改运行意愿并等待写者消失，不动数据；cleaning 先做实例围栏复核（绑定实例与停止时快照不一致即失败），再按 Artifact→目录→预览→数据库行顺序清理，任一步失败整体失败且数据库行保留；失败只能经 retry 从失败阶段继续，不重复已完成步骤的破坏效果。
- **批量目标**：批量删除的目标是确认时冻结的明确 ID 集合，逐项独立成败；成功项与失败项分别处置，部分失败不报全部成功。目标集合不由 DOM 位置、当前页或筛选状态推导。

## 代理链接录入与出口观测（t052）

- **链接为唯一录入**：`ProxyCreateRequest` / `ProxyUpdateRequest` 只接受 `proxy_url`（`extra="forbid"`，平铺字段与 `country_code` 一律 422）。四种格式：标准 URL `scheme://user:pass@host:port`、无协议 `host:port`（默认 http）、`host:port:user:pass`、`user:pass@host:port`；scheme 白名单 http/https/socks5、IPv6 必须括号、端口 1..65535、密码 percent-decode 且非法转义报错；裸 IPv6 与三段无协议形式判 ambiguous。`ProxyResponse` 返回脱敏链接（不含密码）与派生只读字段（scheme/host/port/username），密码永不进响应。

- **名称派生**：创建时 name 省略或为空由 `host:port`（IPv6 加括号）派生；前端手动填写后不被后续解析覆盖。

- **PATCH 语义**：`proxy_url` 省略 = 端点（含密码）不变；提供 = 整端点（含密码）整体替换，`password_supplied=True`，触发新配置版本、pending 观测与自动探测。编辑端点而密码框留空时，前端拦截提交（否则会静默清除已存密码），须重填密码或显式清除。

- **国家 / 城市是观测，不是配置**：`proxies.country_code` 列由迁移 `0006` 删除（无真实用户，不做数据迁移）；`ProxyResponse.country_code` / `country_name` / `city` / `egress_ip` / `observation_status` / `latency_ms` / `observation_error_code` / `observed_at` 均由当前有效观测派生。端点指纹或凭据版本变化时旧观测立即失效，界面显示未测速；探测失败记 failed 行、不猜国家或城市。t105 起快照无 TTL：结果不会随时间消失，三类状态统一按端点身份失效。

- **探测视角**：观测结果自 t094 起由 API 进程内轻量探测产生，结果标识从 API 侧定义，不再由 Supervisor 在 Browser 同视角的短生命周期 helper 内执行；历史 `browser` 视角字面值仅作兼容保留，旧观测按端点指纹 / 凭据版本失效规则自然淘汰。出口 IP 取自 IP 回显端点（复用 cloakbrowser SDK 的 `api.ipify.org` / `checkip.amazonaws.com` / `ifconfig.me/ip`，只发一次 HTTPS GET 取自身出口 IP）；国家 / 城市主链由本机 GeoLite2（`CBROWSER_GEOIP_CACHE/GeoLite2-City.mmdb`）完整读取 `country.names` / `city.names` 判定，t074 起在线只读 HTTPS Geo 服务仅作可选城市补充（白名单、无凭据、`trust_env=False`、每请求短生命周期 client，处理 307 / 429 / TLS 失败回落，见 ADR 029 修订）。`latency_ms` 只计经代理的实际 HTTP 往返，不含容器建毁。

- **GeoIP 路径与资源类失败（t096）**：GeoIP 数据库路径是 `GeoIpLookup` 的构造期依赖，由 API 组合根解析后显式注入 runner，不靠探测期隐藏环境变量。缺库、缺 `geoip2` 包、查询异常分别记 `geoip_db_missing` / `geoip2_missing` / `geoip_lookup_failed`，属可诊断的资源类失败，与 `echo_unreachable` 等真实网络失败类别不同；二者不得在展示层合并为笼统「测速失败」。未注入路径即判资源失败，不猜测国家 / 城市，也不在探测中崩溃。

- **观测记录**：表 `proxy_egress_observations`（proxy_id FK ON DELETE CASCADE + 索引）；t074 增量迁移 `0010` 增 `country_name` / `city` / `latency_ms` 三列（revision `8c3f1d0a7b92`，`down_revision=796adb0bf159`，只进不退）；t105 迁移 `0018`（revision `b2c3d4e5f601`，只进不退）删除 `expires_at` 列。创建与端点/凭据变更后先记 pending 行再后台自动探测；t094 起手动测速提交服务端作业 `POST /api/v1/proxies/probe-jobs`（`proxy_ids` 或 `filters` 二选一，`202` + `job_id`），进度读 `GET /api/v1/proxies/probe-jobs/{job_id}` 与 SSE `probe_job_progress`。

- **运行态扩展字段**：`ProfileRuntime` 增加 `last_started_at` / `last_stopped_at`（ISO 8601 带时区）、`browser_product` / `browser_user_agent`（来自容器内 CDP `Browser.getVersion`）；未运行时两浏览器字段为 null，进入 stopped/error 时清空。

- **删除约束**：desired=running 或 observed 为 starting/running/stopping、或仍绑定实例的 Profile 删除返回 409 `profile_running`；observed=error 且无实例可删除。删除成功后 DB 行、Artifact 与全部 Profile 专属目录都不存在。

- **schema 代际**：迁移目录只有一个 baseline 修订 `b7e1c9d4a2f3`；旧代（0001-0009）DB 在 API 启动与部署时失败封闭并输出重建指引，发布回退按修订链判定下限。详见 ADR 023。

## 代理测速作业（t094，t095 重做进度语义与并发）

- **作业实体与状态**：`ProxyProbeJob` 是持久化服务端作业（`proxy_probe_jobs` / `proxy_probe_job_members`，增量迁移 `0015_proxy_probe_jobs.py`，只进不退）：`job_id`、`state`（`running` / `done`）、`total` / `completed` / `failed`、`created_at` / `updated_at`；每个成员持 `proxy_id`、`state`（`pending` / `ok` / `failed`）、脱敏 `error_code` 与观测关联 `observation_at`。作业是进度权威，观测表是逐项结果权威，二者不互为副本。
- **进度与结果正交（t095 AC-001/AC-004/AC-005）**：读模型派生只读字段 `processed = completed + failed` 表示「已处理数」，运行中进度只取 `processed / total`；`completed` / `failed` 仅作终态成功/失败汇总。失败是正常终态、必须计入进度，全部失败时进度仍推进到 `N/N`。进度只由作业读模型表达，绝不从观测表行数或状态反推。单条、批量代理测速与环境批量 start / stop / moveToGroup 共用此语义与展示。
- **受配额并发（t095 AC-003）**：作业驱动以 `asyncio.Semaphore` 在服务端并发上限内并行探测，上限由 `CBROWSER_PROBE_JOB_CONCURRENCY` 配置（默认 8、非法值拒绝回退、至少 1）；所有作业成员共享同一配额，超限成员排队等待而非丢弃；单成员超时独立，整体耗时不再随代理数线性放大。计数在锁内串行推进、写库仍经 `write_transaction` 的 `BEGIN IMMEDIATE` 串行化，避免 SQLite BUSY 与竞态。
- **冻结过滤作用域**：入参为 `proxy_ids` 或 `filters`（`search` / `country_code` / `city` / `scheme`）二选一；提交时按过滤条件解析为明确 ID 集合并冻结，后续分页、筛选变化或测速追加观测导致的归属变化都不改变在途作业目标。零匹配项返回 `total=0` 的即时终态语义。
- **终态与失败重试**：成员逐项独立，成功落 `ok` 并关联有效观测，失败落 `failed` 并记脱敏错误码；`processed` 统计已终结成员（成功+失败），`completed` / `failed` 分别单列成功数与失败数，全部成员终结后作业转 `done` 并保留终态作审计与回读。卡住的 `pending` 按声明预算收敛为终态；重复提交、自动探测与迟到结果不得让已收敛作业再次变化。失败成员可重新提交单成员作业重试，成功项不重复执行；自动探测与手动作业共用同一执行路径与结果投影。
- **观测表职责归位（t095 AC-004，t105 修订）**：`proxy_egress_observations` 只追加单次探测结果，历史行保留、无 TTL；端点指纹与凭据版本失效规则对 `ok` / `failed` / `pending` 一致生效。它不承载「当前作业进度」或「作业当前状态」语义，这些只由作业读模型表达。
- **恢复语义**：页面刷新仅由作业读模型恢复进度、作业不中断；API 进程重启按显式规则恢复未终结作业或将其终结并暴露失败，不把内存态当作权威。

## 用户设置（t074）

- **系统级设置与空闲策略**：`UserSettingsResponse` 含 `theme: Literal["system","light","dark"]`（默认 `dark`）、`locale: Literal["en","zh"]`（默认 `zh`）、`idle_sleep_enabled: bool`（默认 `true`）与 `idle_sleep_minutes: int`（默认 `15`，范围 `1..1440`）；`UserSettingsUpdateRequest` 使用 `ConfigDict(extra="forbid")` 与严格数值/布尔校验（拒绝 `true`/`false` 充当整数及越界/小数/未知键），非法输入 422 `ErrorResponse`。UI 主题/语言与 Profile 的 `color_scheme` / `ProfileConfig.locale` 互不影响；空闲休眠开关与等待分钟数作用于全局自动休眠策略，优先级低于单环境的 `disable_idle_sleep`。
- **持久化与读写**：控制面 `settings` 表键 `ui.theme` / `ui.locale` / `runtime.idle_sleep_enabled` / `runtime.idle_sleep_minutes` 与单调修订 `runtime.idle_sleep_revision`，`repository.get_settings()` / `update_settings_with_policy()` 以 `BEGIN IMMEDIATE` 单写者事务读写并推送 `StateChangeNotice(idle_sleep=...)`；`GET /api/v1/settings` 需会话鉴权、`PATCH /api/v1/settings` 还需 `require_csrf_and_origin`。清缓存或重新登录后仍保持。
- **前端同步边界**：`SettingsSync` 在 `AppProviders` 内、`I18nProvider` / `ThemeProvider` 之外，负责登录后 hydrate 与后续变更写服务端；两个 provider 不依赖 auth 与 API client，未登录页只读写本地 `localStorage` 镜像，不发 401 请求。

## 显示编号必填（t056 A21）

- `Profile.display_number: int` 为必填、无默认值；数据库列 NOT NULL（迁移 `0009`，增量回填后改约束）。读到 NULL 行时仓储抛明确错误，不静默补默认值；创建时仍由服务端分配部署内唯一编号（0001…），删除不复用。

## 环境数据保留、复制重置与 seed（t066）

- **保存即保留**：任何普通配置保存（PATCH 配置、分组/代理引用、指纹参数）只写配置与版本，永不清空或重建浏览器用户数据目录；Cookie、localStorage、IndexedDB、缓存与登录态跨配置变更与重启保留。清状态只能来自用户明确确认的独立 reset 操作。
- **reset 全清**：reset 在环境完全停止（desired/observed 均为 stopped 且无绑定 runtime 实例）后清空整个浏览器用户目录并按统一 seed 空间重新生成 seed；环境 ID、名称、代理等配置与独立 Artifact 保留；目录替换失败时旧目录与旧配置成套恢复。
- **状态改写的两档写者判定**：实际写者判定 `_runtime_has_writer`（delete 与备份取点共用）：desired=running、observed 处于 starting/running/stopping、或 `runtime_instance_id` 仍绑定，任一成立即视为有实际写者而拒绝；observed=error 且 desired=stopped、无绑定不算写者，error 态环境可删除、可取恢复点。完全停止判定 `_require_fully_stopped`（duplicate 带状态与 reset 共用，口径更严）：desired 与 observed 必须均为 stopped 且无实例绑定，error 态同样拒绝。两档都把残留实例绑定视为实际写者的持久痕迹：desired/observed 看似 stopped 但绑定残留时一律拒绝。
- **seed 单一空间**：指纹 seed 只有一个声明空间 100000..999999（`domain/models.py` 的 `FINGERPRINT_SEED_MIN/MAX`）；普通创建、普通 reset 与按 operation_id 的幂等 reset 全部由此空间取值，幂等路径用 `derive_fingerprint_seed(operation_id)` 确定性推导，同一操作 ID 重放同 seed；已保存的 seed 不被追溯改写。
- **clone 与密钥根**：引擎（Chromium 146）在 Local State 中不设按 Profile 锚定的 OSCrypt 密钥根（t066 spike 实测），include-state clone 逐字复制即保持 Cookie 可用，不删 Local State；两态 clone（仅配置 / 带状态）失败或取消不残留目录与 DB 行，源目录不受影响。

## 存储逻辑引用（t080）

领域层只持逻辑引用：Profile 以 UUID 定位其用户数据目录，Artifact 以 artifact id 定位交换文件，字体以 `font_set_id` 定位字体集，部署归属以 instance_id 定位卷集。物理位置（named volume + subpath）只在 Supervisor 的 MountPlanner 与部署/迁移工具中解析（ADR 029）；DB 中保存的 `user_data_dir` 等路径是 API 容器内逻辑路径（`/data/…`），不构成宿主路径契约，宿主目录布局变化不改变任何领域引用与身份。 字体集另有资产目录记录（`font_set_assets`，ADR 030）：`font_set_id` 的可绑定性由目录中该集的验证状态决定（verified 才可绑定/启动），目录记录携带内容身份、detection 覆盖与验证时间，是与 Profile 配置相互独立的资源状态；审计失败撤销可用性但不改动任何 Profile 与用户数据。

## 语言、时区与高级选项默认值（t053）

- **语言是封闭枚举**：`ProfileConfig.locale` / `ProfileCreateRequest.locale` / `ProfileUpdateRequest.locale` / `ProfileResponse.locale` 的类型为 `ProfileLocale = Literal["zh-CN", "en-US"]`，OpenAPI 呈现为封闭 enum，非法值在 DTO 边界即 422 拒绝（字段级错误）。数据库层迁移 `0007_profile_locale_enum_defaults.py`（revision `1a8db6b91744`）追加 `CHECK (locale IS NULL OR locale IN ('zh-CN', 'en-US'))`；存量行的 `locale` 一律不改写（历史遗留 null 照常读取，仍可通过 PATCH 改为枚举值）。
- **时区校验**：`timezone` 只接受合法 IANA 时区名或 null（null 表示自动、随出口 IP）；非法时区名在写入边界 422 拒绝。校验以 `zoneinfo` 为准（`domain/profile_locale.py` 的 `validate_timezone`）。
- **时区 → 语言规则**：中文地区时区集合 `{Asia/Shanghai, Asia/Chongqing, Asia/Urumqi, Asia/Harbin, Asia/Hong_Kong, Asia/Macau, Asia/Taipei}` → `zh-CN`，其余合法时区 → `en-US`；时区为空时语言保持当前值。规则由后端 `domain/profile_locale.py` 的 `locale_for_timezone` 定义，前端 `features/profiles/profile_locale.ts` 逐项镜像，两侧单测保证一致（同一规则来源的两种实现，不存在第三份真相）。
- **新建默认值（t103 清理修订）**：`mute_audio` 默认关闭（`False`）；`set_google_default` / `clipboard_sync` / `restore_session` / `capture_preview` 默认开启；无效字段 `humanize` / `human_preset` / `auto_launch` / `allow_3p_cookies` / `transparent_proxy` / `portable_cookies` 与通用 `launch_args` 已从模型、数据库与表单移除。三端一致：后端 `ProfileConfig` / `ProfileCreateRequest` / `ProfileResponse`、ORM（Python 默认 + `server_default`）、前端 `DEFAULT_PROFILE_CREATE_VALUES`；由后端单测与前端提交单测固定。
- **迁移处置规则与 `restore_session` 协同优先级（t103）**：前向迁移 `0016` 将存量 `--mute-audio` 映射为 `mute_audio=True`、合法单语言映射为 `zh-CN`/`en-US`（`GeoIP=True` 仅在无显式 `locale` 时提升首项 `--lang`，均无冲突时归并 `--accept-lang`）、冗余开关及 `--disable-blink-features=AutomationControlled` 按 `冗余` 折叠，未知参数或损坏快照在写入前 0 写入阻断。`restore_session=True` 注入 `--restore-last-session`（即使用户原生偏好设为新标签页亦恢复会话），`restore_session=False` 不注入该参数；若 Chrome 原生 `Preferences.session.restore_on_startup=1`（继续浏览上次打开的网页），浏览器原生偏好仍生效。
- **语言属运行配置**：`locale` 变更生成新 `ProfileConfigVersion`，重启后字体可见性与 `navigator.language` 按新语言生效。`geoip` 默认开启，但语言恒为显式值，不被出口 IP 推断覆盖（CloakBrowser 显式 `locale` 是否优先于出口 IP 推断，仍待真实引擎验证，见 t053 未知契约清单）。
- **引擎噪声策略**：Runner 关闭 Canvas、WebGL 和音频的引擎注入噪声，保留环境种子与平台字段。网站可读取更稳定的渲染和音频信号，相应的抗跨站关联能力会变化（t086）。

## 状态同步围栏与最小协调字段（t083）

- **state_revision**：`profile_runtimes.state_revision` 为每 Profile 单调修订，ORM `before_update` 事件在任意运行时行更新时统一自增（迁移 0013），是 Supervisor 状态同步的版本围栏；与 API 进程 `api_epoch`（进程启动生成、随每份快照与通知携带）共同决定一份状态是否可信：跨 epoch 不比 revision、未完整读完的快照不是权威、迟到通知按 revision 丢弃。
- **最小协调字段**：跨 API→Supervisor 的协调只允许 `SupervisorProfileState` 的字段集（意愿、绑定实例/配置版本、终态事件、重试/封锁、`display_number`、`disable_idle_sleep`、修订与更新时间）以及顶层全局策略 `idle_sleep: IdleSleepPolicy | None`（t119）；字体覆盖、transport、search-defaults、control 与 UI 投影永不进入协调协议，观测新鲜度由缓存权威窗口（40 秒）与「未确认标未知」表达，读取路径不因观测缺失改写意愿。

## 包装配置快照身份迁移与补偿（t089）

- 仓库创建、更新与代理凭据轮换在 `profile_config_versions.snapshot` 中以 `{"config": <配置字典>, "proxy_credential_revision": <修订|null>}` 包装持久化。`0013_profile_identity.py` 与追加在 `d7e3a91f4c62` 后的前向幂等补偿迁移 `0014_repair_wrapped_snapshots.py`（`e89a0014c001`）共享 `cbrowser.adapters.database.snapshot_identity` 解包校验与重写逻辑：fail-before-write 校验嵌套 `config` 内的强制 `gpu_family` / 无效字体集 / 损坏结构，按内层 `locale` / `fingerprint_platform` 转换并绑定默认集，移除内层 `gpu_family`、收敛 `color_scheme`、清除外层误写冗余字段并完整保留 `proxy_credential_revision`，确保 `ProfileConfig` 严格校验不放松且历史版本可正常用于读取、启动与恢复。
