---
slug: profile_management
status: active
tasks: [t0131, t0130, t0129, t0128, t0127, t0124, t0119, baseline, t0075, t0076, t0077, t0078, t0079, t0090, t0094, t0095, t0098, t0099, t0101, t0103, t0104, t0106, t0107, t0108, t0111, t0368, t0376]
---
# 需求规范：Profile 环境管理、集合交互与工作台入口 (profile_management)

本规约定义浏览器环境（Profile）与分组（Group）的创建编辑、参数自动对齐、有界集合筛选/排序/常驻分页、受管扩展绑定、双模式复制重置及批量操作/删除生命周期契约。领域实体见 [领域模型](../blueprint/domain.md)，前端外壳与设计约束见 [设计系统与应用外壳规约](ui_design_system.md)。

## 1. 环境列表、多维筛选排序与常驻分页

1. **服务端有界集合与运行投影（`GET /api/v1/profiles/collection`）**：
    - 列表页、卡片视图、工作台入口页与环境切换器统一读取服务端集合分页（`page_size` 服务端支持 `1..200`，`total` 统计全量匹配项），每行直接内嵌分组名/颜色、代理名、派生生效时区 `effective_timezone`（含 `timezone_source`）及运行投影 `runtime`（含 `observed_state`、`config_pending`、`state_revision`、启停与预览时间戳），不按环境逐条发起 N+1 请求。
    - 全局运行异常横幅读取紧凑接口 `GET /api/v1/profiles/runtime-alerts`；分组与代理下拉候选读取有界接口 `GET /api/v1/{groups,proxies}/candidates`。
    - SSE `runtime_state` 事件按单调递增 `state_revision` 水位原地更新缓存并过滤迟到重复帧；`groups_changed` / `proxies_changed` 触发对应集合失效重取。
2. **工具栏筛选、快捷排序与 URL 同步**：
    - 支持关键字搜索（匹配名称、备注、代理名）、状态筛选（`all`、`running` 含启动中、`running_exact` 仅已运行供 `/session` 工作台入口页精确过滤、`stopped` 含停止中、`error`）、分组筛选（全部 / 未分组 / 指定分组）、系统平台筛选（`windows` / `macos`）与代理筛选（全部 / `direct` 直连 / 指定代理）。
    - 排序支持 `default`（默认排序，兼容 `manual` 查询别名）、`status`（`running -> starting -> stopping -> error -> stopped`）、`recent`（严格按 `max(last_started_at, last_stopped_at)` 降序，从未运行环境排后）、`name`（A–Z）、`name_desc`（Z–A）与 `created`（创建时间降序），并支持点击表格「环境」与「状态」表头快捷切换排序；全部筛选与排序参数同步至 URL SearchParams。
3. **零闪烁翻页与常驻底栏**：
    - 集合查询启用 `placeholderData: keepPreviousData`；列表底部粘性停靠栏（`env-bottom-dock`）在 `total > 0` 时常驻渲染共享 `CollectionPagination`（单页与多页均保持可见），支持 `20 / 50 / 100 / 200` 条/页容量切换并持久化于 `localStorage`（`cbrowser.environments.page_size`）、支持数字页码直达点击，筛选/排序/页容量变更自动将页码重置为 `1`。底栏在文档流中紧跟表格/卡片区排布（不以自动外边距推至视口底部），长列表滚动时仍以粘性底边保持可见（t0368）。
    - 勾选当前页行触发批量选择时，`BatchActionBar` 在同一粘性底栏内位于分页器正上方流式展开，互不遮挡；表头全选严格只作用于当前页条目。
4. **行展示与操作呈现**：
    - 界面不向用户暴露内部 `#0001` 显示编号或 UUID；备注通过环境名旁感叹号 Tooltip 呈现；平台与时区列始终展示本地化系统名（`Windows` / `macOS`）及 `effective_timezone`（自动模式附带 `（自动）` / `(Auto)` 标识）。
    - 每行仅保留 1 个文字主按钮（运行态为「打开」，非运行态为「启动」），配置详情、编辑弹窗、复制、停止与最右侧危险色删除为带 `aria-label` 与 `title` 的图标按钮；`config_pending=true` 时统一渲染 `ConfigPendingNotice` 与「应用并重启」入口。

## 2. 创建/编辑表单、代理状态展示与时区/语言独立契约

1. **容器查询多列布局、常驻对称双按钮与原子重启/启动**：
    - 新建弹窗（`ProfileCreateDialog`）与编辑弹窗（`ProfileEditDialog`）共用 `@container` 自适应多列 `ProfileForm`；新建提交加同步引用锁并将 `Idempotency-Key` 绑定至当前弹窗会话，防止双击或网络重试产生重复环境。
    - 编辑弹窗实行差分提交（仅发送变更字段），底部操作栏常驻右对齐并排渲染两个动作按钮（符合全视图唯一 `bg-accent` 主按钮规范）：次按钮「保存修改 / Save changes」与唯一主按钮——当目标运行态为 `running` 或 `starting` 时显示「保存并重启 / Save & Restart」，当目标运行态为 `stopped`、`sleeping` 或 `error` 时显示「保存并启动 / Save & Start」。
    - 「保存并重启 / 启动」与列表/会话顶栏的「应用并重启」统一调用服务端单端点原子接口 `POST /api/v1/profiles/{id}/restart`（底层由按环境粒度互斥锁保护的 `apply_config_and_restart` 一次性完成停止旧实例并以最新配置版本拉起新实例，未运行时直接拉起），取代客户端多步轮询；若存在未提交修改则先执行差分 `PATCH`，`PATCH` 失败立即阻断重启/启动并保留弹窗报错，若 `PATCH` 已成功而重启/启动失败则记录已提交快照，无进一步改动的重试直接跳过冗余 `PATCH`。
2. **代理下拉探测状态展示**：
    - 表单代理可搜索下拉框（`ProfileNetworkSection`）在选项右侧与触发器内实时展示测速后缀：「直连」无后缀，`ok` 以成功色展示 `{latency_ms}ms`（无延迟值显示「可用」），`failed` 以危险色展示本地化错误说明（`title` 保留机器码），`pending` / `unknown` 以弱化色展示「探测中」/「未测速」；搜索框仅匹配代理名称，不受状态后缀文本干扰。
3. **纯净领域字段、跟随代理时区直显与语言彻底独立**：
    - 新建默认值：`locale="en-US"`、`timezone=null`（自动模式）、`fingerprint_platform="windows"`、`color_scheme="light"`、`mute_audio=false`、`disable_idle_sleep=false`、`allow_extensions=false`，`clipboard_sync` / `set_google_default` / `restore_session` / `capture_preview` 默认开启；公开契约与领域模型不含历史废弃字段 `geoip`、`include_cjk_fonts`、`identity_guard` 及 `align-identity` 接口（状态存储加载旧检查点与 WAL 时自动无损剥离废弃键）。
    - `locale`（`zh-CN` / `en-US`）与代理及 `timezone` **彻底解耦**：选择/切换代理、勾选/取消「跟随代理时区」或手动选择任意时区，在任何情况下均不自动改写 `locale`；切换 `locale` 亦永不改写 `timezone`。
    - 当选择了代理且勾选「跟随代理时区」（`timezone === null`）时，`TimezoneCombobox` 直接在输入框内回显后端为该代理计算的权威 `inferred_timezone`（如 `Asia/Tokyo`；代理尚未测出地区时保持空值与占位提示），同时保持表单提交值为 `timezone: null`；手动选择其他 IANA 时区或取消勾选即具象化为显式时区字符串，重新勾选立即恢复回显代理时区并置回 `timezone: null`。界面不渲染任何对齐摘要横幅或预计生效副文本。
4. **受管扩展库与四态绑定**：
    - 设置弹窗提供受管扩展库（`POST/GET/DELETE /api/v1/extensions`，支持 `.crx` / `.zip` 上传、图标展示与 `409 extension_in_use` 删除保护）；环境表单勾选 `allow_extensions` 后展开有序扩展选择器（无大面积黄色横幅，隐私与本地凭据隔离提示收纳于 `FieldHelp` 与单行次级说明），支持关闭态、自由模式与受管白名单模式。

## 3. 复制、重置、批量作业与停止后删除生命周期

- **双模式复制与安全重置**：`POST /api/v1/profiles/{id}/duplicate` 支持仅配置复制（`include_browser_state=false`）与停止态带浏览器状态复制（`include_browser_state=true`）；`POST /api/v1/profiles/{id}/reset` 清空用户目录、在 `100000..999999` 空间重摇指纹种子并保留原设置与 Artifact（单核底层自动生成重置前安全快照）。普通配置保存永不清空用户目录。
- **批量异步作业**：批量启动、停止、移动分组提交 `POST /api/v1/profile-batch-jobs`（冻结选中 ID 集合，返回 `202` + `job_id`），进度按 `processed = completed + failed` 经 SSE 实时更新。
- **停止后删除状态机**：单项与批量删除共用居中确认模态框（确认前零请求，冻结目标 ID 集），提交 `POST /api/v1/profile-deletions` 按 `accepted -> stopping -> cleaning -> done/failed` 顺序先停止活跃沙箱再清理目录、快照与状态记录，支持单条目失败重试。非阻塞状态条在批次全部 `done` 后自动消失且会话不持久化恢复（已终结批次不恢复）；含 `failed` 的终态保留独立重试与关闭出口且不再显示进行中文案/刷新；提交被拒（`rejected`）同样提供关闭出口（t0368）。

## 4. 验收判据摘要

- [x] AC-001：环境集合分页支持关键字、状态（含工作台入口 `running_exact`）、分组、平台、代理筛选及 6 种排序，吸底 `CollectionPagination` 支持 `20/50/100/200` 页容量记忆且与批量栏零遮挡共存。
- [x] AC-002：表单代理下拉实时展示延迟与本地化错误原因，勾选「跟随代理时区」直接在时区框回显后端 `inferred_timezone` 且提交 `timezone: null`，`locale` 与代理/时区完全独立互不覆写，无冗余对齐或副文本提示。
- [x] AC-003：编辑弹窗常驻「保存修改」与「保存并重启 / 保存并启动」双按钮并经服务端原子 `POST /api/v1/profiles/{id}/restart` 闭环；元数据与 `capture_preview` / `disable_idle_sleep` / `clipboard_sync` 即时生效不产生 `config_pending`。
- [x] AC-004：双模式复制、安全重置、受管扩展引用保护及停止后删除状态机完整闭环。
