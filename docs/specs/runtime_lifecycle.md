---
slug: runtime_lifecycle
status: active
---
# 需求规范：沙箱生命周期协调与空闲自动休眠 (runtime_lifecycle)

本规约定义单核控制枢纽（`SingleCoreControlHub` + `ZygoteSandboxCoordinator` + `IntentEngine`）对浏览器环境运行意愿收敛、状态修订围栏、消费者感知空闲自动休眠、单环境免休眠及停止后删除协调的行为契约。

## 1. 运行意愿协调与状态修订围栏

1. **单一收敛引擎**：
    - 用户通过 `PATCH /api/v1/profiles/{profileId}/runtime/desired-state`（`desired_state` 取 `"running"` 或 `"stopped"`）、`POST /api/v1/profiles/{profileId}/stop`、批量作业 `POST /api/v1/profile-batch-jobs` 或直接连接 `/stream/{profileId}/surface` 表面流触发沙箱生命周期迁移。
    - `ZygoteSandboxCoordinator` 在单核进程内统一驱动 `DockerSandboxBackend` 创建或停止对应环境的沙箱容器，并将真实观测状态（`stopped` / `starting` / `running` / `stopping` / `error`）、`runtime_instance_id`、绑定配置版本 `bound_config_version` 与启停时间戳写入 `AuthoritativeStateStore`。
2. **单调 `state_revision` 与集合运行投影**：
    - 环境运行状态每次变更均递增单调修订号 `state_revision`，随集合分页行（`ProfileCollectionItem.runtime`）、单环境运行详情（`GET /api/v1/profiles/{id}/runtime`）与 SSE `runtime_state` 帧同步下发。
    - 前端统一基于 `state_revision` 水位丢弃迟到或重复事件，原地更新缓存；全局运行错误摘要通过 `GET /api/v1/profiles/runtime-alerts` 提供，新启动成功或新意图收敛后自动清除旧错误。
3. **唯一下属编号与原生标签关闭保持**：
    - 每个环境在创建时分配部署内当前最小空闲正整数作为唯一 `display_number`（`1..N`，删除后可被后续新建环境复用），供沙箱标识稳定对应。
    - 停止环境仅释放运行中的沙箱容器与瞬态控制套接字，完整保留 `/data/storage/profiles/{profileId}` 下的持久化浏览器数据供下次启动续用。

## 2. 消费者感知空闲自动休眠与单环境豁免

1. **全局设置与单环境即时豁免**：
    - 空闲自动休眠全局策略唯一持久化于控制面系统设置（`GET / PATCH /api/v1/settings`）：`idle_sleep_enabled`（布尔，默认 `true`）与 `idle_sleep_minutes`（整数，默认 `15`，合法范围 `1..1440`，越界或布尔冒充整数返回 `422`）。
    - 每个环境拥有独立的即时策略开关 `disable_idle_sleep`（默认 `false`）：修改该字段立即生效并递增 `state_revision`，不生成新 `current_config_version`，不触发 `config_pending`。
2. **多源活跃消费者信号保护**：
    - 后台巡检与事件监听持续汇总每个运行中环境的四类活跃信号（`ActiveActivitySignals`）：活跃表面流查看器连接（`viewer_count > 0`）、远端可听音频输出（`audio_active`）、受控 CDP 自动化会话（`automation_sessions > 0`）以及进行中/静默期浏览器文件下载（`active_downloads`；完成、取消或沙箱停止后清零，环境停止后触发一次增量下载对账以保留停止前刚完成的文件）。
    - **后台渲染遮蔽**：观众与自动化皆离场、音频静默且无传输时，巡检可将浏览器窗口遮蔽（浏览器背景节流：rAF 停绘、interval 降至 1 秒级继续推进），进一步削减常驻环境的无效绘制；任一活动信号出现（查看器接入、自动化会话、可听音频、传输）立即恢复映射；状态不明不遮蔽。恢复先于首次交互发生。
    - 仅当全局 `idle_sleep_enabled=true`、该环境 `disable_idle_sleep=false` 且上述四类活跃信号持续为空满 `idle_sleep_minutes` 阈值（排除宿主机系统睡眠时钟跳变误差）时，`ZygoteSandboxCoordinator.evaluate_idle_sleep` 才自动停止该沙箱以释放内存与 CPU；存在任一消费者活动时记录对应 `sleep_defer_reason` 并重置空闲计时；后续打开工作台会话或发起启动即透明唤醒。

## 3. 停止后删除协调（`profile-deletions`）

- 删除环境遵循严格的「先停写者、再删数据」两阶段状态机（`POST /api/v1/profile-deletions` 受理冻结的目标 ID 列表，可通过批次/单项端点查询进度并对失败项调用 `retry`）：
    1. `stopping` 阶段：若目标环境存在活跃沙箱，先调用 `coordinator.stop_profile` 停止沙箱释放写句柄；停止失败则停留在 `failed`（`failed_stage="stopping"`），绝不强删正在写入的用户目录。
    2. `cleaning` 阶段：确认沙箱已停止后，依次移除权威状态记录与用户目录/关联快照，全部完成后标记 `done`。

## 4. 验收判据摘要

- [x] AC-001：启停环境驱动真实沙箱生命周期并同步递增 `state_revision`，停止操作完整保留浏览器用户数据。
- [x] AC-002：系统设置持久化控制 `idle_sleep_enabled` 与 `1..1440` 分钟阈值，单环境 `disable_idle_sleep=true` 即时豁免自动休眠且不产生 `config_pending`。
- [x] AC-003：存在活跃查看器、可听音频、CDP 会话或未完成下载时自动推迟空闲休眠，无消费者超时后安全回收沙箱。
- [x] AC-004：运行中环境执行删除时先安全停止沙箱再清理存储，停止阶段异常时零数据误删并支持重试。
- [x] AC-005：无查看器、无自动化、无可听音频且无传输的常驻环境进入后台渲染遮蔽（绘制近停、计时器继续、不重载页面），任一活动到达即恢复且首次交互前完成恢复；信号不明时不遮蔽。
