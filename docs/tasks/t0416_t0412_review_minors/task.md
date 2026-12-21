# Task spec

## 背景

- 现象：t0412 Round 3 评审通过后遗留 3 条非阻断 minor：CLI `_ack_pending_download` 在 ack 409 重领成功后未更新局部 `token`，后续瞬时失败会用旧凭据重试并悬挂新领取；后台巡检回收过期领取的 SSE 帧缺少 `change`/`download_id`，`renew` 不发 SSE，与蓝图/spec 中“续期、超时回收均通过 SSE 通知”的表述不一致；续期测试直接改写 `PendingDownloadManager._clock` 并读取 `_claims` 私有字段，缺少公开时钟注入或响应时间戳断言。
- 影响：CLI 拉取待投递下载在极窄的 409+瞬时失败组合下可能误报失败并延迟清理；管理页面依赖轮询刷新后台过期回收状态；测试对私有实现字段耦合。
- 根因：CLI 重领分支未回写新 claim token；调度器 SSE 发射未根据 `claims_released`/`added_ids`/`removed_ids` 填充细粒度变化字段，且 `renew` 路由与文档契约未统一；测试缺少公开 clock 注入。
- 测试缺口：需补充 CLI 409 重领后再遇瞬时失败仍用新 token 确认的用例；统一 SSE 字段或收窄文档契约；测试改用响应 `claim_expires_at` 或公开 clock 注入。
- 线索：t0412 `progress.md` Round 3 处置表及 `review_code.md` / `review_test.md` 中的 f0012/f0013 描述。
