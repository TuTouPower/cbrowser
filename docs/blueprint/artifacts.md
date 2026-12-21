> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# Artifact 文件交换管理与浏览器下载待投递

本文定义单核架构下浏览器环境与宿主机之间的文件上传、历史 Artifact 管理、浏览器下载待投递与存储隔离实现（`ProfileArtifactCatalog` 与 `PendingDownloadManager`）。完整需求契约见 [数据持久化与文件交换规约](../specs/storage_and_artifacts.md)。

## 1. 存储布局与隔离边界

Artifact 文件与浏览器 `user_data_dir` 物理分离，存放在 `<data_root>/artifacts`（容器内 `/data/artifacts`，对应命名卷 `<prefix>-artifacts`）下按 `profile_id` 隔离的子目录中：

```text
/data/artifacts/{profileId}/
├── uploads/                 # 用户上传文件与历史上传 Artifact 受管副本
├── downloads/               # 历史下载 Artifact 受管副本
└── exchange/
    ├── uploads/             # 沙箱内 /exchange/uploads
    └── downloads/           # 沙箱内 /exchange/downloads（浏览器下载暂存）
```

- 持久 Artifact 索引为 `<data_root>/artifacts/artifacts_index.json`，历史下载源文件指纹为 `download_sync_state.json`；浏览器下载待投递索引为 `<data_root>/artifacts/pending_downloads.json`。
- 文件名统一清洗（剥离目录分隔符、控制字符与非法前缀，限制长度），禁止 `..` 路径穿越或跨 Profile 访问；读取与删除待投递文件均以受管记录定位并使用 `O_NOFOLLOW`/`lstat` 拒绝符号链接。
- API 响应仅暴露待投递记录的逻辑元数据（`id`、`profile_id`、`name`、`size`、`state`、`created_at`），不返回宿主机物理路径；Artifact API 继续仅暴露容器内逻辑路径 `container_path`。
- 沙箱启动时自动在 GTK3 配置中写入指向 `/exchange/uploads` 的 `Uploads` 侧栏书签，方便网页文件选择框直接选取已上传文件。

## 2. HTTP 接口契约

### 2.1 持久 Artifact（上传与历史下载）

- `GET /api/v1/profiles/{profileId}/artifacts`：需有效管理员会话；仅从内存/持久化索引读取并返回按时间排序的 `Artifact` 列表（含 `id`、`name`、`size`、`kind`、`content_type`、`sha256`、`container_path`、`created_at`），不扫描交换目录也不等待文件校验。
- `POST /api/v1/profiles/{profileId}/artifacts?filename={name}`：需有效会话与 `X-CSRF-Token` / `Origin` 校验；支持原始二进制流上传或 Base64 JSON 载荷，原子写入文件并校验单文件大小、单环境文件总数与总字节配额，超限返回 `409` / `422` `ErrorResponse` 且不残留半截文件。
- `GET /api/v1/profiles/{profileId}/artifacts/{artifactId}`（兼容 `/download` 后缀）：需有效会话；固定以 `Content-Type: application/octet-stream` 与 `Content-Disposition: attachment` 附件方式返回原始字节；文件名同时声明 ASCII 安全回退 `filename` 与 UTF-8 百分号编码 `filename*`，下载保存时保留原始中文文件名。
- `DELETE /api/v1/profiles/{profileId}/artifacts/{artifactId}`：需有效会话与 CSRF/Origin 校验；移除受管文件与索引记录，不存在时返回 `404`。
- `GET /api/v1/artifacts/collection`：需有效管理员会话；只读内存/持久化索引聚合全部环境的 Artifact（含所属环境名称与编号），支持按环境、上传/下载来源与文件名不区分大小写搜索过滤，以及稳定分页（`page_size` 上限 `200`），不扫描交换目录。
- `POST /api/v1/artifacts/batch-delete`、`/batch-copy`、`/batch-move`：需有效会话与 CSRF/Origin 校验，支持跨一个或多个源环境选中项与单个目标环境；返回逐项结果（`succeeded` / `failed` / `skipped`）、总数与统一 `ErrorResponse` 详情，单个不存在或失败项不阻断其它有效项；支持持久化的 `Idempotency-Key` 重放，不重复复制、移动或删除；批量操作按目标配额检查，上传与下载方向同步写入目标交换目录且不因下载对账重复登记，源与目标相同的项标记 `same_profile` 跳过；复制/移动遇同名（含同批次重名）自动追加 `_1`、`_2` 序号保留双方且不覆盖；移动仅在目标完整落盘登记后删除源项，源删除失败时若源仍完整则回滚目标并返回失败，若源已移除则保留目标并尽力修复索引，回滚失败时保留双份并报告明确错误，不出现源与目标同时丢失；成功批量变更按受影响环境推送 `artifacts_changed` SSE，删除来源下载项保持防复活保护并触发配额释放补登。
- `POST /api/v1/artifacts/batch-download`：需有效会话与 CSRF/Origin 校验；将选中项打包为单个 `application/zip` 附件流式返回，单环境归档直接使用原文件名，多环境按 `<环境编号>_<清洗后的环境名>` 目录分组，同名条目自动唯一命名，标准 UTF-8 文件名可还原；任一选中项不存在或不可读时返回 4xx 错误且不产生半截归档；下载不修改源文件，完成、失败或客户端断开均清理临时归档。

### 2.2 浏览器下载待投递（不进入 Artifact）

- `GET /api/v1/pending-downloads`：需有效管理员会话；返回待投递与当前已领取记录（`state: pending | claimed`），不返回领取凭据、宿主机路径或沙箱临时文件路径。
- `POST /api/v1/pending-downloads/{downloadId}/claim`：需管理员会话、CSRF 与 Origin 校验；原子领取一个 `pending` 项，返回一次性 `claim_token` 与 `claim_expires_at`。已领取项返回 `409 download_already_claimed`，不存在或已消费返回 `404 download_not_found`，所有错误使用统一 `ErrorResponse`。
- `GET /api/v1/pending-downloads/{downloadId}/content`：需管理员会话与 `X-Download-Claim` 领取凭据；校验受管记录、安全目录、非符号链接及文件指纹后流式返回原始字节，`Content-Disposition` 使用附件头并保留 UTF-8 原始文件名；传输异常或客户端中断时释放领取，不删除源文件。
- `POST /api/v1/pending-downloads/{downloadId}/ack`：需管理员会话、CSRF、Origin 与有效领取凭据；确认宿主页面已完整接收字节并触发保存，删除沙箱临时文件与待投递记录，返回删除结果；凭据失效或已消费返回统一 4xx。
- `POST /api/v1/pending-downloads/{downloadId}/release`：需管理员会话、CSRF、Origin 与有效领取凭据；释放领取回到 `pending`，不删除源文件，供后续页面或重试继续投递。
- `POST /api/v1/pending-downloads/{downloadId}/renew`：需管理员会话、CSRF、Origin 与有效领取凭据；延长当前领取租约并返回新的 `claim_expires_at`，供长传输前端心跳续期；凭据过期或无效返回统一 4xx。
- 待投递新增、移除、领取、释放、超时回收与文件不可用释放均通过 SSE `pending_downloads_changed` 通知已登录页面；单条新增/移除/超时回收帧携带 `change` 与 `download_id`，多变更合并帧至少携带 `profile_id`/`count`。`renew` 仅延长领取租约、不改变外部可见状态，不推送 SSE。

## 3. 浏览器下载待投递状态机与空闲休眠联动

- `cbrowser-core` 通过 `watchfiles` 监听 `<artifacts_root>/*/exchange/downloads`，结合低频元数据补偿巡检（默认 1s 内）、受控 CDP 自动化断开与环境停止后钩子，在后台工作线程调用 `PendingDownloadManager.scan_profile`：
    - 排除 `.crdownload` / `.part` / `.partial` / `.download` / `.tmp` / CDP GUID 临时文件与符号链接，对未过写入静默窗口（`0.2s`）的活跃写入文件延迟登记；进行中、静默期与待投递记录数量均计入 `active_downloads` 注入 `ZygoteSandboxCoordinator.activities`，在投递确认、取消或环境清理前阻止空闲自动休眠。
    - 已完成文件默认登记为待投递记录而非 Artifact，不计算持久 SHA-256、不写入 `artifacts_index.json`、不出现在环境或跨环境文件列表；同名文件在静默后更新会替换旧待投递记录，不产生重复项。
    - 通过 `ProfileArtifactCatalog.is_historical_download_file` 跳过已登记的历史下载 Artifact（含旧 `download_sync_state.json` 指纹与索引匹配项），历史文件与索引不迁移、不删除、不会被自动重新投递；显式 `reconcile_profile_downloads` 仍保留用于历史兼容与单测，但后台下载链路不再自动登记新 Artifact。
    - 待投递临时文件受单环境配额约束：Artifact 已用字节与待投递字节之和超过配额时暂缓登记，空间释放后由后续补偿巡检补登；待投递记录与索引原子持久化，核心重启后恢复，已消费项不重复投递。
    - 环境删除在沙箱停止后清理该环境全部待投递记录、沙箱临时文件与残留临时下载；待投递临时文件不写入持久 Artifact 索引。
- 领取状态机：每项同一时刻最多一个有效领取（默认租约 `600s`，内容传输期间前端每 `30s` 调用 `renew` 续期），领取凭据不持久化；核心重启清空租约并将未消费项恢复为 `pending`；领取超时后任一页面可重新领取，旧凭据不能读取或确认；`ack` 仅接受当前有效凭据并在删除文件成功后移除记录；`release` 或内容流异常立即释放领取且保留源文件；CLI `artifacts pull` 在完整校验字节后先落目标文件，再执行带 404/409 收敛的确认删除。

## 4. 前端与测试覆盖

- 前端 `/profiles/:profileId/files` 标签页（及会话详情侧边栏复用场景）支持列表与卡片视图切换、多文件顺序上传（首个失败即停止并明确汇报已成功数、失败文件名与未处理数）、附件下载与确认删除；新增列表/卡片勾选、当前列表全选、已选计数与四项批量操作（单个 ZIP 下载、复制、移动、带数量确认的删除），目标环境选择排除当前环境，批量操作逐项展示成功/失败/跳过与重命名结果，成功后移除已选、失败项保留可重试；视图切换与文件变更刷新保留仍存在的已选项，切换环境清空选择。
- 主导航新增受认证保护的 `/files` 全局文件页，展示跨环境文件的环境名称与编号、文件名、大小、上传/下载来源与创建时间，支持文件名搜索、环境筛选、来源筛选与服务端分页；支持跨分页与筛选保留的多选及四项批量操作，操作后与 SSE `artifacts_changed` 同步刷新全局与单环境文件列表。
- 已登录管理页面挂载 `usePendingDownloadDeliverer`：首次挂载、SSE `pending_downloads_changed`、页面重新可见/聚焦/联网与低频轮询时拉取待投递列表；逐项领取、以同源鉴权流式读取完整字节并校验大小、触发宿主浏览器默认目录保存、确认后删除沙箱副本；领取冲突或已消费跳过，流失败或大小不符释放领取并延迟重试，不触发半截宿主保存；多标签页通过后端原子领取保证单次保存。
- 自动化覆盖见 `tests/unit/test_t0412_pending_download_delivery.py`、`tests/unit/test_next_core_subsystems.py`、`tests/unit/test_p194_download_auto_sync.py`、`tests/unit/test_t0395_incremental_download_sync.py`、`tests/unit/test_t0395_download_watch_and_sleep_guard.py`、`tests/unit/test_t0395_download_concurrency_and_disconnect.py`、`tests/unit/test_t0408_artifact_download_filename.py`、`tests/unit/test_t0410_artifact_batch_ops.py`、`src/frontend/src/features/artifacts/usePendingDownloadDeliverer.test.tsx`、`src/frontend/src/features/artifacts/ProfileFilesTab.batch.test.tsx`、`src/frontend/src/features/artifacts/GlobalFilesPage.test.tsx`、`tests/e2e/test_t0412_pending_download_delivery_e2e.py`、`tests/e2e/test_t0411_artifact_bulk_management_e2e.py`、`tests/integration/test_t0395_download_lifecycle_integration.py` 与 `tests/integration/test_next_core_asgi_lifecycle.py`。
