---
slug: proxy_management
status: active
tasks: [t0133, t0131, t0130, t0128, t0122, t0118, baseline, t0076, t0077, t0079, t0082, t0094, t0095, t0096, t0105]
---
# 需求规范：代理库管理、并发测速与回环改写 (proxy_management)

本规约定义代理库（`/proxies`）的四格式链接录入、密码只写保护、容器回环地址统一改写、受配额并发出口测速作业、无过期观测快照以及列表/卡片筛选排序与常驻分页契约。前端架构总览见 [前端架构](../blueprint/frontend.md)。

## 1. 四格式代理链接录入与密码只写边界

1. **链接为唯一录入入口**：
    - 创建与编辑弹窗（`ProxyFormDialog`，`Dialog size="lg"`）默认展示「代理链接」「备注」与只读出口观测区（国家、城市、出口 IP、毫秒延迟、失败说明）；展开高级设置可双向同步编辑名称、协议、主机、端口、用户名、只写密码与地区标签，不提供手工国家输入框。
    - 前后端解析器（`features/proxies/parseProxyUrl.ts` 与 `next_core/proxy_url_parser.py`）严格对齐四种输入格式：`scheme://user:pass@host:port`、`host:port`（默认 `http`）、`host:port:user:pass`、`user:pass@host:port`；协议限 `http` / `https` / `socks5`（直接支持带用户名/密码认证的 `http`、`https` 与 `socks5`），IPv6 字面量须带方括号，端口范围 `1..65535`，支持百分号编码特殊字符密码。未手动填写名称时默认由 `host:port` 派生。
2. **密码只写与变更影响集**：
    - 所有代理读取响应与 SSE 事件均不含明文密码，仅返回脱敏 `proxy_url` 与布尔值 `has_password`；输入框失焦时显示脱敏链接，聚焦编辑时才显示当前输入值；编辑已有密码的代理时若未点击清除密码而留空密码，前端拦截提交防止误清空。
    - 修改代理连接字段（协议、主机、端口、用户名、密码）时递增 `credential_revision`、使旧观测立即失效，并为当前配置引用该代理的环境推进配置版本（运行中环境标记 `config_pending=true`）；仅修改代理名称、备注或地区标签不生成新环境配置版本。

## 2. 容器回环代理统一改写（`host.docker.internal`）

- `next_core/proxy_url_parser.py` 的 `resolve_proxy_target_host` / `ParsedProxyEndpoint.for_runtime(container_mode=...)` 为全栈唯一的回环地址改写入口，统一识别大小写无关的 `localhost`（含 `localhost.`）、IPv4 `127.0.0.0/8`、IPv6 `::1` 及 IPv4-mapped 回环地址（`::ffff:127.x.x.x`）。
- 当运行在容器模式（`container_mode=True`）时，控制面代理测速、沙箱 `nftables` 出站白名单规则编译与沙箱浏览器启动代理参数三处路径对称将回环主机改写为 `host.docker.internal`（配合 `DockerSandboxBackend` 对称注入 `host.docker.internal:host-gateway`），而持久化状态与前端展示的原始 `host`、`proxy_url` 及 `endpoint_fingerprint` 保持原样不变。

## 3. 异步并发测速作业与无 TTL 出口观测

1. **受配额并发作业（`POST /api/v1/proxies/probe-jobs`）**：
    - 单条测速与右上角批量闪电测速（`Zap` 按钮）统一提交服务端作业，入参为明确 `proxy_ids` 或当前工具栏全量 `filters`（含 `search`、`scheme`、`country_code`、`city`、`status`），提交时刻冻结目标 ID 集合并立即返回 `202` + `job_id`（分页仅作视图切片，不影响批量测速覆盖全量匹配项）。
    - `IntentEngine` 在共享并发信号量（默认并发上限 `8`）内并行执行进程内显式代理 HTTP 往返测量与本地 `GeoLite2-City.mmdb` 地理查询（禁止继承宿主环境代理，禁止失败回退直连）；运行中进度唯一取 `processed / total`（`processed = completed + failed`，失败项计入已处理数），通过 `GET /api/v1/proxies/probe-jobs/{jobId}` 与 SSE `probe_job_progress` 实时驱动进度汇总与行状态刷新。
2. **无过期观测快照、权威推导时区与错误分类**：
    - 观测快照（`ProxyObservation`）不设时间过期 TTL，成功测得的出口地理与延迟持续有效，仅在端点指纹或 `credential_revision` 变更或被新一次测速覆盖时更新。
    - 代理列表、集合分页、详情、创建/编辑及探测接口统一返回后端权威计算的 `inferred_timezone: string | null`（由观测 `country_code` 或 `region_label` 经后端单一映射表推导，无法推导时为 `null`），供前端表单「跟随代理时区」直接消费而无需重复维护地区时区表。
    - 资源类故障（如 `geoip_db_missing`、`geoip2_missing`、`geoip_lookup_failed`）与网络不可达故障分别映射为独立的双语可读说明（机器码保留于悬停 `title` 供排障）；HTTP 200 返回的 `observation_status === "failed"` 严格呈现红色失败态与错误提示，绝不误报测速成功。

## 4. 代理列表 8 列视图、筛选排序与引用保护

1. **工具栏筛选、多维排序与常驻分页**：
    - `/proxies` 页面采用统一 `p-lg` 留白，工具栏提供搜索（名称/主机/国家/城市/地区标签）、协议筛选、联动去重的独立「国家筛选」「城市筛选」（`SearchableSelect` 客户端搜索过滤，国家候选源自 `GET /api/v1/proxies/countries` 并以 `RegionBadge` / 自托管国旗字体一致展示彩色国旗与名称，不受宿主系统 Emoji 字库地区限制影响）、状态筛选（`all | ok | failed | pending | unknown`）及多维排序（`default` 最新添加、`latency` 可用且延迟升序优先、`name` A–Z、`name_desc` Z–A、`used_by` 引用数降序、`status` 可用优先），同时支持点击「名称」「状态」「使用环境」列表头快捷排序；全部筛选与排序状态同步持久化至 URL SearchParams。
    - 列表底部粘性停靠栏在 `total > 0` 时常驻渲染 `CollectionPagination`（支持 `20 / 50 / 100 / 200` 条/页切换并记忆于 `cbrowser.proxies.page_size`、数字页码直达及 `keepPreviousData` 零闪烁翻页）。
2. **8 列结构与引用环境并集保护**：
    - 表格与卡片统一呈现：名称（备注以感叹号 Tooltip 展示）、协议、地址（等宽 `host:port`）、国家、城市、状态（`ok` 绿色毫秒数、`failed` 红色本地化原因、`pending` 探测中、`unknown` 未测速）、使用环境、操作（无冗余认证列）。
    - 使用环境计数与明细取自后端并集 `GET /api/v1/proxies/{id}/used-by`（当前配置引用 ∪ 运行绑定引用，按环境去重）：`0 个` 不可点击，`1 个` 点击直接导航至该环境配置页，`>= 2 个` 点击打开内部可滚动的 `ProxyUsedByPopover` 选择目标环境；`used_by_count > 0` 时禁用删除按钮且后端返回 `409 proxy_in_use`（`details.used_by_count`）。

## 5. 验收判据摘要

- [x] AC-001：四格式代理链接双向解析同步，密码只写零回显，带认证 HTTP / HTTPS / SOCKS5 代理直接支持。
- [x] AC-002：容器模式下本机回环代理在测速、防火墙与沙箱启动三处统一改写为 `host.docker.internal`，界面显示与指纹不变。
- [x] AC-003：单条与批量测速走服务端并发作业（透传 `status` 等筛选条件），`processed` 准确计入失败项，观测结果无 TTL 持久保留。
- [x] AC-004：代理列表支持协议/国家/城市/状态筛选、6 种排序、表头快捷排序、`20/50/100/200` 常驻分页及引用并集删除保护。
