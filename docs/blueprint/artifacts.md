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

- `GET /api/v1/profiles/{profileId}/artifacts`：需有效管理员会话；读取前自动触发一次该环境下载目录对账，返回按时间排序的 `Artifact` 列表（含 `id`、`name`、`size`、`kind`、`content_type`、`sha256`、`container_path`、`created_at`）。
- `POST /api/v1/profiles/{profileId}/artifacts?filename={name}`：需有效会话与 `X-CSRF-Token` / `Origin` 校验；支持原始二进制流上传或 Base64 JSON 载荷，原子写入文件并校验单文件大小、单环境文件总数与总字节配额，超限返回 `409` / `422` `ErrorResponse` 且不残留半截文件。
- `GET /api/v1/profiles/{profileId}/artifacts/{artifactId}`（兼容 `/download` 后缀）：需有效会话；固定以 `Content-Type: application/octet-stream` 与 `Content-Disposition: attachment` 附件方式返回原始字节。
- `DELETE /api/v1/profiles/{profileId}/artifacts/{artifactId}`：需有效会话与 CSRF/Origin 校验；移除受管文件与索引记录，不存在时返回 `404`。

## 3. 浏览器下载自动对账与空闲休眠联动

- `cbrowser-core` 后台巡检循环（`_supervisor_loop`）与列表读取路径定期调用 `artifacts.reconcile_profile_downloads(profile_id)` 扫描 `/data/artifacts/{profileId}/downloads`：
    - 对 `.crdownload`、`.part`、`.partial`、`.tmp` 等未完成临时后缀文件不予入库，但将其标记为 `active_downloads=True` 注入 `ZygoteSandboxCoordinator.activities`，防止环境在大文件下载途中触发空闲自动休眠。
    - 对已完成且满足写入静默的新下载文件计算字节大小与 SHA-256 摘要，自动登记为 `direction="download"` 条目并经 SSE 推送 `artifacts_changed` 事件通知前端刷新文件列表。

## 4. 前端与测试覆盖

- 前端 `/profiles/:profileId/files` 标签页支持列表与卡片视图切换、多文件顺序上传（首个失败即停止并明确汇报已成功数、失败文件名与未处理数）、附件下载与确认删除。
- 自动化覆盖见 `tests/unit/test_next_core_subsystems.py`、`tests/unit/test_p194_download_auto_sync.py` 与 `tests/integration/test_next_core_asgi_lifecycle.py`。
