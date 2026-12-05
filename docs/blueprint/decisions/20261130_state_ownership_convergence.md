# ADR: 消费者与资源状态单一所有者及收敛边界（t117）

> **治理状态（2026-12-05 核定）**：`Partially Superseded`（消费者活动信号保护空闲休眠原则持续有效；Gateway/Supervisor 跨进程快照部分已由 [ADR 053](20261205_single_core_cbsf_http_architecture.md) 单核内存协调器替代）

- 状态：已采纳（2026-11-30）
- 背景：t112/t113 已把生命周期意图收敛到 Supervisor，但按需 Stream、Viewer 释放、预览投递与空闲休眠仍存在多套写入者/重试者：`ensure_stream_for_consumer` 绕过替换预算；Gateway `active=False` 不能在无 Agent/Stream 时清除 handshaking；预览策略/订阅兴趣为进程内存且无 Supervisor 侧租约；idle_sleep 可在缓存非权威时无代次写入。
- 决策：
    1. Viewer/握手是否存在由 Gateway 权威 presence 快照回答；纯浏览器无 Agent/Stream 也可零证明，未知/失败不猜测为零。
    2. 所有按需 Stream 启动/重建共享 singleflight、替换预算与退避；替换既有 Stream 的每次启动尝试扣预算，fresh 按需仅失败时扣预算；拓扑修复和空闲回收不单独扣；无需求时拓扑修复不拉起 Stream。
    3. 预览持久策略（DB + 实例文件）与有限期订阅兴趣分离；API 重启重建策略，Supervisor 独立过期兴趣，旧 epoch/旧实例不得复活。兴趣按观察者（用户会话）独立持有有限期租约；单个释放/过期不取消其他观察者，最后一个归零才释放 Profile 级兴趣。
    4. idle_sleep 必须携带当前 intent generation；状态缓存非权威或代次缺失/陈旧时不写入；同一权威代次下的正常手动启动仍可按阈值休眠。
- 后果：删除“看到释放就直接清/看到请求就直接拉”的局部路径；增加 Gateway presence 控制面与 Supervisor 租约，但所有消费者信号有单一来源；失败保持 fail-safe，不通过调大超时掩盖。
- 回退：单实现 commit，失败整体 revert；不保留双轨消费者/Stream 路径。
