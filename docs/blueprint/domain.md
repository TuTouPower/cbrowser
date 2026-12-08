> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# 领域模型

本文定义 cbrowser 现行单核架构（`next_core` 与 `domain`）的核心领域实体、状态机与业务不变量。各专题交互与接口细节以 `docs/specs/` 下对应规约为权威。

## 1. 核心实体与值对象对照表

|领域概念|代码类型 / 标识|职责与核心约束|
|---|---|---|
|**浏览器环境**|`ProfileRecord` (`Profile`)|独立浏览器身份聚合根，持有部署内唯一递增 `display_number`（`1..N`，删除不复用）、名称、分组引用 `group_id`、代理引用 `proxy_id`、指纹配置、扩展配置、运行配置版本号 `current_config_version` 与内嵌运行态 `ProfileRuntimeState`|
|**导入来源绑定**|`ImportSourceBinding`|环境与宿主 Chrome profile 的持久来源关系（浏览器、profile 标识、源平台、Chrome 版本、最后导入时间、各类型计数）；默认一对一，冲突需显式另建/改绑，解绑保留环境与数据|
|**导入作业**|`ImportJob` (`ChromeImportEngine`)|一次控制面导入的状态机（`accepted`/`running`/`complete`/`partial`/`failed`/`cancelled`），含目标模式 `new`/`existing`、幂等键、逐类型 `imported`/`skipped`/`failed` 报告与稳定原因码|
|**导入包**|`ImportBundle`|宿主导出器产出的版本化 NDJSON（首行 `cbrowser.chrome-import` 头 + `source`，随后逐条记录）；格式版本不支持时零副作用拒绝|
|**环境分组**|`GroupRecord` (`ProfileGroup`)|命名分组条目（名称唯一、语义调色板颜色、`sort_order` 可重排）；删除分组自动将引用环境的 `group_id` 置为 `None`|
|**代理条目**|`ProxyRecord` (`Proxy`)|可复用代理库条目；唯一录入入口为四格式 `proxy_url`，内部保存解析后的 `scheme`/`host`/`port`/`username`、只写 `password_secret`、`credential_revision` 与最新 `ProxyObservation`；被环境引用时禁止删除（`409 proxy_in_use`）|
|**代理端点值对象**|`ParsedProxyEndpoint` / `ProxyEndpoint`|不可变连接端点（`http` / `https` / `socks5`）；端点指纹仅由 `scheme/host/port/username` 派生，不含密码；容器模式下经 `.for_runtime(container_mode=True)` 将回环地址统一映射为 `host.docker.internal`|
|**出口观测快照**|`ProxyObservation`|单次代理探测快照（`status` 取 `unknown`/`pending`/`ok`/`failed`，含 `egress_ip`、`country_code`、`country_name`、`city`、`latency_ms`、`error_code`、`observed_at`）；无时间过期 TTL，仅当端点指纹或 `credential_revision` 变化时自动失效|
|**生效时区**|`effective_timezone` / `timezone_source`|只读派生属性：当持久化 `timezone` 非空时取手动值（`manual`），为 `None`（自动模式）时按「代理观测/地区推断（`proxy`）-> 宿主机时区（`host`）」确定性解析出非空 IANA 时区，绝不裸落 `Etc/UTC`|
|**系统设置**|`SystemSettings` (`UserSettings`)|全局持久化偏好：`theme`（`system`/`light`/`dark`，默认 `dark`）、`locale`（`en`/`zh`，默认 `zh`）、`idle_sleep_enabled`（默认 `true`）与 `idle_sleep_minutes`（默认 `15`，整数范围 `1..1440`）|
|**运行状态与待应用标记**|`ProfileRuntimeState` / `config_pending`|维护 `desired_state`（`running`/`stopped`）、`observed_state`（`stopped`/`starting`/`running`/`stopping`/`error`）、`bound_config_version`、`state_revision` 与启停时间；当环境处于非停止态且 `current_config_version > bound_config_version` 时派生 `config_pending=True`|
|**异步意图作业**|`IntentJob` (`IntentEngine`)|服务端统一异步编排实体，承载代理批量/单条测速（`PROXY_PROBE`）与环境批量启停/移动分组/删除；冻结提交时刻的目标 ID 集合，`processed = completed + failed` 为唯一运行进度口径|
|**不可变封存资产**|`SealedAssetRecord`|存于 `SealedAssetVault` 的内容寻址只读资产，分平台字体集（`font_set`，`windows`/`macos`）与受管扩展包（`extension`，固定 `chromium_extension_id`）两类|
|**环境交换文件**|`ArtifactMeta` (`Artifact`)|按环境隔离的上传（`upload`）与浏览器下载捕获（`download`）文件元数据，含字节大小、SHA-256 与容器内固定路径 `/exchange/{uploads,downloads}/<filename>`|
|**环境配置投影与宿主可运行性**|`unrunnable_on_host` / `unrunnable_reason`|由 `SingleCoreControlHub` 对照 `runtime_capabilities().runnable_platforms` 实时投影：`fingerprint_platform` 不在当前宿主可执行平台列表（如迁入 macOS 桌面的 `windows` 环境）时标 `unrunnable_on_host=True` 并附可读原因，保留原 `fingerprint_seed` 与配置数据|
|**容器迁入来源记录**|`migration_provenance.json`|存于桌面端 `state/`（`0600`），记录各迁入 `profile_id` 的来源类型（Docker 命名卷 / 离线冷备归档）、迁入时间、冲突收敛摘要及宿主不可运行环境清单，确保重复迁移幂等与可回溯|
|**业务恢复点**|`RestorePointManifest`|同一静默时刻的状态检查点字节与全部环境用户目录写时复制快照清单，与管理员登录会话存储物理正交|

## 2. 状态转换与并发规则

1. **环境运行生命周期状态机**：
    ```text
    stopped ──(start / 打开表面流)──> starting ──(沙箱就绪)──> running
                                         │                      │
                                         ▼                      ▼
                                       error                stopping ──> stopped
    ```
    - 运行状态变更每次递增单调 `state_revision`，供前端集合缓存与 SSE 事件去重防倒退。
    - 内部 `sleeping` 空闲休眠态对公开 API 归一化投影为 `stopped`（保留 `sleep_defer_reason` 诊断信息），再次打开会话或发起启动即唤醒。
2. **无租约多端连接与三级剪贴板模式**：
    - 不设排他控制租约（`ControlSession`）；同一环境支持多个前端标签页或分屏窗格同时接入。
    - `clipboard_mode` 支持 `isolated`（完全隔离，对应 `clipboard_sync=False`）、`paste_only`（默认，仅允许浏览器标准 `onPaste` 按需向远端粘贴，对应 `clipboard_sync=True`）与 `bidirectional`。

## 3. 配置字段三分法与联动不变量

1. **字段变更三分**：
    - **元数据字段**（`name`、`notes`、`sort_order`、`group_id`）：保存立即生效，不递增 `current_config_version`，不产生 `config_pending`。
    - **即时策略字段**（`capture_preview`、`disable_idle_sleep`、`clipboard_mode` / 公开 API `clipboard_sync`）：保存立即作用于运行中协调器与表面流会话并推进 `state_revision`，不递增 `current_config_version`，不产生 `config_pending`。
    - **运行配置字段**（`proxy_id`、`fingerprint_platform`、`fingerprint_seed`、`font_set_id`、`color_scheme`、`locale`、`timezone`、`screen_width`、`screen_height`、`mute_audio`、`allow_extensions`、`extension_ids`、`restore_session`、`set_google_default`）：实际值发生变化时递增 `current_config_version`，若环境正在运行则标记 `config_pending=True`，经原子 `POST /api/v1/profiles/{id}/restart` 重启沙箱后生效。
2. **语言、时区、字体、配色与扩展约束**：
    - `locale` 为封闭枚举 `zh-CN` / `en-US`（新建默认 `en-US`），与代理及 `timezone` 严格正交独立（互不隐式覆写）；沙箱启动时由后端按 `locale == "zh-CN"` 内部唯一派生中文字体可见性，不暴露独立的 `include_cjk_fonts` 或 `geoip` 字段。
    - `fingerprint_platform` 取 `windows`（默认）或 `macos`，字体集绑定由服务端默认关联对应平台的已封存字体集；`color_scheme` 仅取 `light`（默认）或 `dark`。
    - `allow_extensions` 默认 `False`；受管扩展资产被任一环境引用时，删除请求返回 `409 extension_in_use`。
    - 指纹种子 `fingerprint_seed` 统一取自闭区间 `100000..999999`；普通配置修改永不清空用户目录，仅显式 `reset` 重置用户目录并重摇种子（同时生成安全快照）。

## 4. 集合查询、筛选排序与代理引用并集

- **有界集合分页**：`/api/v1/{profiles,proxies,groups}/collection` 在服务端执行过滤、稳定排序、全集计数 `total` 与分页切片（`page_size` 范围 `1..200`，前端支持 `20 / 50 / 100 / 200` 容量记忆）。
- **环境筛选与排序口径**：`status` 支持 `all`、`running`（含 `running`/`starting`）、`running_exact`（仅 `running`，供工作台入口精确列出已就绪运行环境）、`stopped`（含 `stopped`/`stopping`）与 `error`；`sort` 支持 `default`（兼容 `manual`）、`status`（`running -> starting -> stopping -> error -> stopped`）、`recent`（按 `max(last_started_at, last_stopped_at)` 降序，未运行环境排后）、`name`（A–Z）、`name_desc`（Z–A）与 `created`。
- **代理筛选、排序与引用并集**：代理集合支持 `search`、`scheme`、`country_code`、`city`、`status`（`all`/`ok`/`failed`/`pending`/`unknown`）过滤及 `default` / `latency` / `name` / `name_desc` / `used_by` / `status` 排序；`proxy_used_by` 取当前配置引用与运行中绑定引用的去重并集（标注 `current` / `bound` / `both`），作为引用计数、跳转明细与 `409 proxy_in_use` 删除保护的统一口径。

详细交互与字段契约见 [环境管理规约](../specs/profile_management.md) 与 [代理库规约](../specs/proxy_management.md)。
