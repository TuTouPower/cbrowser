---
slug: storage_and_artifacts
status: active
---
# 需求规范：数据持久化、文件交换与受管扩展资产 (storage_and_artifacts)

本规约定义单核架构（`next_core`）下的状态日志与检查点持久化、Linux 命名卷隔离、环境文件交换（Artifact）以及受管扩展包解析与安全图标服务契约。底层卷映射与恢复点机制见 [持久化架构](../blueprint/persistence.md) 与 [Artifact 文件交换管理](../blueprint/artifacts.md)。

## 1. 状态持久化与 Linux 原生命名卷布局

- **权威状态与 CRC32 WAL**：所有环境、分组、代理、出口观测、系统设置与自动化令牌摘要持久化于 `<prefix>-state` 卷（`/data/state`）中的 `state_checkpoint.json` 与逐行带 CRC32 校验和的 `state_wal.jsonl`；管理员登录会话独立持久化于 `<prefix>-auth` 卷（`/data/auth/admin_sessions.json`，`0600`）。
- **用户目录、快照与封存库分离**：浏览器用户目录与写时复制恢复点位于 `<prefix>-storage` 卷（`/data/storage`），不可变平台字体集与受管扩展包位于 `<prefix>-vault` 卷（`/data/vault`），上传/下载交换文件位于 `<prefix>-artifacts` 卷（`/data/artifacts`）；宿主机本地目录不直接挂载承载运行期热数据。

## 2. 环境文件交换（Artifact）与下载自动对账

1. **按环境隔离的上传与下载**：
    - 每个环境拥有独立的 `/data/artifacts/{profileId}/{uploads,downloads}` 持久 Artifact 受管目录，以及沙箱交换目录 `/data/artifacts/{profileId}/exchange/{uploads,downloads}`；后者分别挂载为沙箱内 `/exchange/uploads`（配套注入 GTK3 文件选择器 `Uploads` 侧栏书签）与 `/exchange/downloads`，API 响应仅返回容器内逻辑路径 `container_path`。
    - `POST /api/v1/profiles/{profileId}/artifacts` 支持原始二进制流与 Base64 JSON 上传，执行单路径文件名清洗、配额检查与原子落盘，失败不留半截文件；前端多文件上传按序执行并在首个失败处停止，准确报告已成功数、失败文件名与未处理数。
    - `GET /api/v1/profiles/{profileId}/artifacts/{artifactId}` 固定以 `application/octet-stream` 附件形式下载，不按文件后缀在管理端内联渲染执行；`Content-Disposition` 同时提供 ASCII 安全回退 `filename` 与 UTF-8 编码 `filename*`，下载保存时保留原始中文文件名。
2. **浏览器下载待投递与历史下载兼容**：
    - 列表查询（`GET /api/v1/profiles/{profileId}/artifacts`）只读取持久索引，不扫描交换目录也不等待文件校验；浏览器新完成的下载不再登记为环境 Artifact，不写入 `artifacts_index.json`，不出现在单环境或跨环境文件列表。
    - 控制面通过文件变更监听、低频元数据补偿巡检（默认 1s 内）、受控 CDP 自动化断开与环境停止后钩子在后台线程调用 `PendingDownloadManager.scan_profile`：排除 `.crdownload` / `.part` / `.partial` / `.download` / `.tmp` / CDP GUID 临时文件、符号链接与未满足写入静默窗口的文件；将进行中、静默期与待投递记录计入 `active_downloads` 阻止空闲休眠，投递完成、取消或清理后解除；超配额文件待后续巡检发现空间恢复后补登；同名文件静默完成后替换旧待投递记录，不产生重复项。
    - 待投递记录持久化于 `pending_downloads.json` 并保存源文件指纹；核心重启、页面刷新或短暂断连后未投递项可继续投递，已消费项不重复投递；环境删除在沙箱停止后清理该环境全部待投递记录、沙箱临时文件与残留临时下载。
    - `GET /api/v1/pending-downloads` 与 `GET /api/v1/pending-downloads/{downloadId}/content` 强制管理员会话；`claim` / `ack` / `release` / `renew` 强制管理员会话、CSRF 与 Origin 校验；错误统一为 `ErrorResponse` 4xx。领取采用一次性凭据与超时租约（默认 `600s`，`renew` 续期），同一项仅一个页面可成功领取并触发一次宿主保存；内容流完整返回原始字节与 UTF-8 附件文件名，异常中断释放领取且不删除源文件；`ack` 成功后删除沙箱临时文件与待投递记录；待投递新增、移除、领取、释放、超时回收与文件不可用释放推送 SSE `pending_downloads_changed`（单条变化带 `change`/`download_id`）；`renew` 仅续期不改变外部可见状态，不推送 SSE。
    - 已登录管理页面自动领取并保存待投递项到宿主 Chrome 默认下载目录，不提供应用内保存路径选择或确认步骤；管理页面未打开、未登录或断连时待投递项留在沙箱暂存，下次已登录页面打开时自动投递；多标签页并发仅一个标签页保存。历史下载 Artifact（含旧 `download_sync_state.json` 指纹与持久索引条目）不会被重新当作待投递项自动保存，其文件、索引、列表/下载/删除/批量管理、增量对账去重、配额与 `artifacts_changed` 语义保持兼容。
    - 环境重置（`reset`）与克隆（`duplicate`）均不删除、不复制独立 Artifact 文件；环境删除（`delete`）在沙箱停止后同步清理所属全部 Artifact 与用户目录。
3. **跨环境查询与批量管理**：
    - `GET /api/v1/artifacts/collection` 只读索引返回跨环境 Artifact 分页集合（含环境名称与编号），支持环境、来源筛选与文件名大小写不敏感搜索；不扫描交换目录、不等待校验。
    - 批量删除、复制、移动与 ZIP 下载支持单环境与跨环境选中项（单次复制/移动指定单个目标环境）；逐项返回 `succeeded`/`failed`/`skipped` 结果与统一 `ErrorResponse` 详情，单个不存在或失败项不阻断其它有效项。
    - 复制/移动保留内容、大小、SHA-256、文件名与上传/下载方向并进入目标环境交换目录；同名（含同批次重名）自动追加序号重命名保留双方且不覆盖；遵守目标单环境配额，失败不残留半截文件或索引，源与目标相同跳过；移动仅在目标完整落盘登记后移除源项，源删除失败时按源是否仍存在安全回滚目标或保留目标，回滚失败保留双份并报错，不出现源与目标同时丢失；下载来源不被对账复活。
    - 批量 ZIP 下载返回单个 `application/zip` 附件，单环境平铺原文件名、多环境按安全化环境目录分组且同名条目唯一命名，保留 UTF-8 中文文件名；任一选中项不存在或不可读返回 4xx 且不产生半截归档，完成后不残留临时归档。
    - 批量变更强制管理员会话、CSRF 与 Origin 校验，支持持久化幂等键重放，成功变更向受影响环境推送 `artifacts_changed` SSE；并发批量操作与对账不出现重复条目、数据丢失或已删除记录复活。

## 3. 受管扩展目录、元数据回填与安全图标端点

1. **CRX2 / CRX3 / ZIP 解析与封存（`ManagedExtensionCatalog`）**：
    - `POST /api/v1/extensions`（支持 `multipart/form-data`、原始二进制流与 JSON 上传并保留文件名）在函数内惰性调用 `cbrowser.extensions.manifest`（保持 `cbrowser-zygote` 镜像零冗余顶层依赖），拦截路径穿越、符号链接与超大包，校验 `manifest.json`、解析 `_locales/*/messages.json` 的 `__MSG_*__` 本地化名称/描述、按 CRX3 `SignedHeaderData.crx_id` 选定公钥写回 `manifest.json["key"]`，封存至 `SealedAssetVault` 并固定 `chromium_extension_id`。无确定公钥身份的未签名 `.zip` 直接返回 `422`。
    - 启动加载 `extensions_catalog.json` 时，对缺少 `icon_relpath`、`description`、`package_format` 或含未展开 `__MSG_*__` 占位符的条目自动从封存目录无损回填并原子更新索引。
    - 被任一环境 `extension_ids` 引用的扩展禁止删除，返回 `409 extension_in_use`；`GET /api/v1/extensions/{assetId}/used-by` 返回引用环境明细。
2. **受鉴权与沙箱 CSP 保护的扩展图标端点**：
    - `GET /api/v1/extensions/{assetId}/icon` 强制校验管理员登录会话，逐级核实图标文件位于对应封存目录内、无符号链接、后缀属图片白名单且体积不超过 `2 MiB`；固定返回精确图片 MIME、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; sandbox` 与 `Cache-Control: private, max-age=86400, immutable`；前端共享 `ExtensionIcon` 组件在无图标或加载失败时平滑回退占位图标。

## 4. 验收判据摘要

- [x] AC-001：`AuthoritativeStateStore` WAL 追加写、检查点落盘与断电损坏尾帧截断恢复保持数据完整。
- [x] AC-002：文件上传原子写入并生成 GTK3 `Uploads` 书签；浏览器下载作为沙箱待投递临时项自动保存到宿主默认下载目录并删除沙箱副本，不进入环境 Artifact，历史下载 Artifact 保持可管理且不重复投递。
- [x] AC-003：受管扩展支持 CRX3/CRX2/ZIP 导入、国际化名称回填、引用保护（`409`）及带 `nosniff` + `sandbox` CSP 的安全图标读取。
- [x] AC-004：Artifact 支持跨环境索引查询与批量删除、复制、移动、ZIP 下载；同名自动重命名、逐项结果、配额、幂等、并发安全与 SSE 通知符合批量管理契约。
