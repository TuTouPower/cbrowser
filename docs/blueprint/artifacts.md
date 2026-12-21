> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# Artifact 文件交换管理

本文定义单核架构下浏览器环境与宿主机之间的文件上传、下载自动对账与存储隔离实现（`src/backend/cbrowser/next_core/artifacts_and_extensions.py:ProfileArtifactCatalog`）。完整需求契约见 [数据持久化与文件交换规约](../specs/storage_and_artifacts.md)。

## 1. 存储布局与隔离边界

Artifact 文件与浏览器 `user_data_dir` 物理分离，存放在 `<data_root>/artifacts`（容器内 `/data/artifacts`，对应命名卷 `<prefix>-artifacts`）下按 `profile_id` 隔离的子目录中：

```text
/data/artifacts/{profileId}/
├── uploads/                 # 用户上传文件，沙箱内挂载为 /exchange/uploads
└── downloads/               # 浏览器下载目录，沙箱内挂载为 /exchange/downloads
```

- 文件名统一经单路径组件清洗（剥离目录分隔符、控制字符与非法前缀，限制长度），禁止 `..` 路径穿越或跨 Profile 访问；环境删除时同步清理所属 Artifact 目录与索引。
- API 响应仅暴露容器内逻辑路径 `container_path`（`/exchange/uploads/<filename>` 或 `/exchange/downloads/<filename>`），不向前端返回宿主机物理路径。
- 沙箱启动时自动在 GTK3 配置中写入指向 `/exchange/uploads` 的 `Uploads` 侧栏书签，方便网页文件选择框直接选取已上传文件。

## 2. HTTP 接口契约

- `GET /api/v1/profiles/{profileId}/artifacts`：需有效管理员会话；仅从内存/持久化索引读取并返回按时间排序的 `Artifact` 列表（含 `id`、`name`、`size`、`kind`、`content_type`、`sha256`、`container_path`、`created_at`），不扫描交换目录也不等待文件校验。
- `POST /api/v1/profiles/{profileId}/artifacts?filename={name}`：需有效会话与 `X-CSRF-Token` / `Origin` 校验；支持原始二进制流上传或 Base64 JSON 载荷，原子写入文件并校验单文件大小、单环境文件总数与总字节配额，超限返回 `409` / `422` `ErrorResponse` 且不残留半截文件。
- `GET /api/v1/profiles/{profileId}/artifacts/{artifactId}`（兼容 `/download` 后缀）：需有效会话；固定以 `Content-Type: application/octet-stream` 与 `Content-Disposition: attachment` 附件方式返回原始字节；文件名同时声明 ASCII 安全回退 `filename` 与 UTF-8 百分号编码 `filename*`，下载保存时保留原始中文文件名。
- `DELETE /api/v1/profiles/{profileId}/artifacts/{artifactId}`：需有效会话与 CSRF/Origin 校验；移除受管文件与索引记录，不存在时返回 `404`。
- `GET /api/v1/artifacts/collection`：需有效管理员会话；只读内存/持久化索引聚合全部环境的 Artifact（含所属环境名称与编号），支持按环境、上传/下载来源与文件名不区分大小写搜索过滤，以及稳定分页（`page_size` 上限 `200`），不扫描交换目录。
- `POST /api/v1/artifacts/batch-delete`、`/batch-copy`、`/batch-move`：需有效会话与 CSRF/Origin 校验，支持跨一个或多个源环境选中项与单个目标环境；返回逐项结果（`succeeded` / `failed` / `skipped`）、总数与统一 `ErrorResponse` 详情，单个不存在或失败项不阻断其它有效项；支持持久化的 `Idempotency-Key` 重放，不重复复制、移动或删除；批量操作按目标配额检查，上传与下载方向同步写入目标交换目录且不因下载对账重复登记，源与目标相同的项标记 `same_profile` 跳过；复制/移动遇同名（含同批次重名）自动追加 `_1`、`_2` 序号保留双方且不覆盖；移动仅在目标完整落盘登记后删除源项，源删除失败时若源仍完整则回滚目标并返回失败，若源已移除则保留目标并尽力修复索引，回滚失败时保留双份并报告明确错误，不出现源与目标同时丢失；成功批量变更按受影响环境推送 `artifacts_changed` SSE，删除来源下载项保持防复活保护并触发配额释放补登。
- `POST /api/v1/artifacts/batch-download`：需有效会话与 CSRF/Origin 校验；将选中项打包为单个 `application/zip` 附件流式返回，单环境归档直接使用原文件名，多环境按 `<环境编号>_<清洗后的环境名>` 目录分组，同名条目自动唯一命名，标准 UTF-8 文件名可还原；任一选中项不存在或不可读时返回 4xx 错误且不产生半截归档；下载不修改源文件，完成、失败或客户端断开均清理临时归档。

## 3. 浏览器下载自动对账与空闲休眠联动

- `cbrowser-core` 通过文件变更监听（`watchfiles`）+ 低频元数据补偿巡检（`1.0s`）、受控 CDP 自动化断开、环境停止后钩子与配额释放唤醒，在后台工作线程增量执行 `artifacts.reconcile_profile_downloads(profile_id)`：
    - 基于持久化源文件元数据缓存（`download_sync_state.json`，记录 `(size, mtime_ns, ctime_ns, dev, ino)` 与 SHA-256）跳过未变文件，巡检、重启、重复列表查询及自动化断开时对历史已登记文件零内容读取、零重复摘要计算；同名同大小但内容不同的覆盖或原子替换因元数据变化触发重算并独立入库。
    - 对 `.crdownload`、`.part`、`.partial`、`.download`、`.tmp`、CDP GUID 临时文件、符号链接及未过写入静默窗口（`0.2s`）的活跃写入文件不予入库，并将进行中/静默期下载计入 `active_downloads` 注入 `ZygoteSandboxCoordinator.activities`，防止环境在大文件下载途中触发空闲自动休眠；下载完成或取消后自动清零。
    - 对已完成且校验期未被并发改写/删除的新下载文件计算字节大小与 SHA-256 摘要，原子暂存并登记为 `direction="download"` 条目，经 SSE 推送 `artifacts_changed` 事件通知前端刷新列表；超配额文件暂缓登记并在删除释放空间后自动补登。

## 4. 前端与测试覆盖

- 前端 `/profiles/:profileId/files` 标签页（及会话详情侧边栏复用场景）支持列表与卡片视图切换、多文件顺序上传（首个失败即停止并明确汇报已成功数、失败文件名与未处理数）、附件下载与确认删除；新增列表/卡片勾选、当前列表全选、已选计数与四项批量操作（单个 ZIP 下载、复制、移动、带数量确认的删除），目标环境选择排除当前环境，批量操作逐项展示成功/失败/跳过与重命名结果，成功后移除已选、失败项保留可重试；视图切换与文件变更刷新保留仍存在的已选项，切换环境清空选择。
- 主导航新增受认证保护的 `/files` 全局文件页，展示跨环境文件的环境名称与编号、文件名、大小、上传/下载来源与创建时间，支持文件名搜索、环境筛选、来源筛选与服务端分页；支持跨分页与筛选保留的多选及四项批量操作，操作后与 SSE `artifacts_changed` 同步刷新全局与单环境文件列表。
- 自动化覆盖见 `tests/unit/test_next_core_subsystems.py`、`tests/unit/test_p194_download_auto_sync.py`、`tests/unit/test_t0395_incremental_download_sync.py`、`tests/unit/test_t0395_download_watch_and_sleep_guard.py`、`tests/unit/test_t0395_download_concurrency_and_disconnect.py`、`tests/unit/test_t0408_artifact_download_filename.py`、`tests/unit/test_t0410_artifact_batch_ops.py`、`src/frontend/src/features/artifacts/ProfileFilesTab.batch.test.tsx`、`src/frontend/src/features/artifacts/GlobalFilesPage.test.tsx`、`tests/e2e/test_t0411_artifact_bulk_management_e2e.py`、`tests/integration/test_t0395_download_lifecycle_integration.py` 与 `tests/integration/test_next_core_asgi_lifecycle.py`。
