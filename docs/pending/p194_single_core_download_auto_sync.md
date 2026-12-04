---
pid: "p194"
slug: "single_core_download_auto_sync"
status: "closed"
resolution: "resolved"
reason: "补齐单核沙箱 /exchange/{uploads,downloads} 双向隔离挂载与 Chromium 默认下载目录配置，实现自动过滤 .crdownload/.tmp/CDP-GUID 临时文件并按哈希去重同步至 ProfileArtifactCatalog、联动 active_downloads 空闲休眠保护与 SSE artifacts_changed 前端即时刷新"
fix_ref: "05f2f7c"
---
# p194 单核架构浏览器下载文件自动同步至Artifacts缺失

- 来源：用户提出（单核架构重构后功能对账）
- 内容：单核 `guest_daemon.py` 当前仅注入了 GTK3 `/exchange/uploads` 书签，尚未补齐旧版 `download_reconciler` 能力（监听沙箱下载目录、将远程浏览器下载完成的文件自动登记并同步至前端 Artifacts 列表）；需在后续补齐沙箱下载目录挂载、落盘去重与自动登记闭环。当前优先恢复原版前端界面并完成方案 A，因此延后处理。
- 处理：05f2f7c；resolution=resolved；reason=补齐单核沙箱 /exchange/{uploads,downloads} 双向隔离挂载与 Chromium 默认下载目录配置，实现自动过滤 .crdownload/.tmp/CDP-GUID 临时文件并按哈希去重同步至 ProfileArtifactCatalog、联动 active_downloads 空闲休眠保护与 SSE artifacts_changed 前端即时刷新
