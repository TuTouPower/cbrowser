# Task review t0412（reviewer_focus: 代码）

- task：`t0412_direct_browser_download_to_host`
- spec：`docs/tasks/t0412_direct_browser_download_to_host/task.md`
- diff_anchor：`e6502ce73cd3828c405d85d37203c5806deb099e`
- target：`git diff e6502ce73cd3828c405d85d37203c5806deb099e`
- round：3
- reviewed_at：2026-12-21T10:40:31+08:00

reviewed_scope: 3f3f9fc5a06a9f6a

## Findings

### t0412_code_f0012 - CLI 确认删除 409 重领后未保留新凭据

- 严重度：minor
- 锚点：行为缺陷：CLI 拉取在 ack 返回 409 后成功重领，但重领后的 ack 遇瞬时失败时，后续重试仍使用旧凭据，最终报错并让新领取悬挂至租约到期
- 位置：`src/backend/cbrowser/agent_executor/control_client.py:761-798`（`_ack_pending_download`）
- 问题：`_ack_pending_download` 捕获 409 后执行 `claim` 并以新 `claim_token` 发起 ack（774-783 行），但内层异常被 `except Exception: pass` 吞掉（785-786 行）后，下一轮仍用函数参数旧 `token` 调 ack（768 行）。复现路径：ack 返回 409 → 重领成功获得 token2 → 携带 token2 的 ack 返回一次 500 或连接失败 → 下一轮用旧 token 得 409 `claim_invalid` → 再次重领得 409 `download_already_claimed` → 3 轮耗尽后释放旧 token 无效（790-795 行）并抛错。此时目标文件已在 715 行写入，CLI 却报告失败，且待投递项被 token2 悬挂领取 600s，到期后可被管理页面再次自动投递，产生重复宿主保存。
- 建议：重领成功后把局部 `token` 更新为 `reclaim["claim_token"]`，后续 ack 重试与最终 release 均使用最新 token；补充“409 重领成功后再遇瞬时失败”的单测。

### t0412_code_f0013 - 续期与后台超时回收的 SSE 行为与文档不一致

- 严重度：minor
- 锚点：行为缺陷/文档一致性：后台巡检回收过期领取时事件缺少 `change`/`download_id`，`renew` 完全不发 SSE，与蓝图/spec 声称“续期、超时回收均通过 SSE 通知”不符
- 位置：`src/backend/cbrowser/next_core/download_scheduler.py:278-297`、`src/backend/cbrowser/next_core/asgi_pending_download_routes.py:179-188`、`docs/blueprint/artifacts.md:45`、`docs/specs/storage_and_artifacts.md:24`
- 问题：`scan_profile` 返回的 `claims_released` 只使 `scan.changed=True`，`_apply_result` 发出的 `pending_downloads_changed` 仅含 `event/profile_id/count`，没有 `change="released"` 与 `download_id`；前端仍会触发列表刷新，因此 AC-0004 通知成立，但仅在请求路径触发的过期/不可用（`asgi_pending_download_routes.py:64-73,261-271`）带 `change="released"`，后台自然超时回收路径不具备该语义。`_handle_renew` 不发送任何 SSE，而蓝图 45 行与 spec 24 行把“续期”列为 SSE 通知项。
- 建议：二选一收敛契约：为 `renew` 补发事件并在 `_apply_result` 依据 `scan.claims_released`/`added_ids`/`removed_ids` 填充 `change` 与 `download_id`；或修改蓝图/spec，明确 SSE 仅覆盖外部可见状态变化（新增/领取/释放/移除/回收）并说明 `renew` 不推送。

## Round 3 (2026-12-21T10:40:31+08:00)

reviewed_scope: 3f3f9fc5a06a9f6a

### 前轮 finding 复核

- `t0412_code_f0007`（important）：已消除。`control_client.py:711-716` 先落盘校验后的字节再执行确认删除；`761-798` 对 404 直接收敛、对 409 重领确认、对瞬时错误退避重试；`tests/unit/test_t0412_control_client_pending.py:221-281` 覆盖“ack 500 后 404 仍保留文件”。仅余 409 重领后的重试凭据边缘问题，已记为本轮 `f0012`（minor）。
- `t0412_code_f0008`（minor）：已消除。`docs/blueprint/artifacts.md:42-45,55` 与 `docs/specs/storage_and_artifacts.md:24` 已写默认租约 600s、`renew` 接口、30s 前端续期及 CLI 先落盘后确认语义。
- `t0412_code_f0009`（minor）：基本消除，残留 minor。`pending_downloads.py:499-514` 列表按时钟实时判定 `pending`，不提前吞掉过期领取；路由层过期/不可用释放会补发 `change="released"` SSE（`asgi_pending_download_routes.py:64-73,261-271`）。后台巡检回收路径事件缺 `change` 字段的残留并入 `f0013`，不阻断。
- `t0412_code_f0010`（minor）：已消除。`usePendingDownloadDeliverer.ts:124-140,204-206` 保留未完成 cleanup 的 token 并以 `retryDeliveredAck` 继续确认；`usePendingDownloadDeliverer.test.tsx:257-295` 验证 release 也失败时用原 token 重试 ack 且只触发一次宿主保存。
- Round-2 测试项复核（测试层职责，按要求核对源码）：启动孤儿目录清理断言见 `tests/unit/test_t0395_download_concurrency_and_disconnect.py:280-288`；可注入时钟续期见 `tests/unit/test_t0412_pending_download_delivery.py:617-680`；符号链接替换拒绝见同文件 `554-615`；内容流中断释放 SSE 见 `735-825`；未登录 content 401 与敏感字段断言见 `268-360`，均已落地且断言非恒真。

### 本轮新发现

- `t0412_code_f0012`（minor）、`t0412_code_f0013`（minor），共 2 条，均不阻断。

## 结论

- 前轮 finding 复核：Round 2 两条 code finding 中 `f0007` 已消除（余 `f0012` minor 边缘）、`f0010` 已消除；`f0008` 已消除；`f0009` 主路径已修、后台巡检事件字段残留并入 `f0013` minor。Round 2 测试 minors 源码核对均落地。
- 本轮新发现：2 条（均为 minor）。
- 未进表的提示：
    - 文件过大：新建 `src/backend/cbrowser/next_core/pending_downloads.py` 722 行（≥400 minor）；`src/backend/cbrowser/agent_executor/control_client.py` 由 702 增至 805 行（≥800 阈值，净增 103 行）；新建 `tests/unit/test_t0412_pending_download_delivery.py` 898 行（≥600 minor）。按降级规则仅提示，不进 finding 表。
    - 圈复杂度：未发现 CC ≥15 的函数；`handle_pending_download_routes` 近似 CC≈14、`_scan_entry_unlocked` 近似 CC≈12，仅提示拆分。
    - 证据核查：`.scratch/e2e_t0412/e2e.log` 1 passed（14.15s），`regression_round3.log` 2 passed，`targeted_backend_round3.log` 49 passed，`frontend_targeted_round3.log` 5 files / 22 tests passed。
- 总体判断：无未解决 critical / important，仅 2 条 minor，verdict PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`pending_downloads.py:315-369` 新下载只登记待投递不写 Artifact；`asgi_pending_download_routes.py:53-109,208-224` 完整传输后 ack 删除临时文件与记录；`test_t0412_pending_download_delivery.py:130-265` 断言环境/跨环境列表为空、中文附件名与 ack 后文件删除。
- AC-0002：TICK-VALID，re_verified。`pending_downloads.py:188-214,679-722` 持久化与清理，`asgi_app.py:228-242` 双删除路径回调，`is_historical_download_file` 排除历史 Artifact；`test_t0412_pending_download_delivery.py:268-552,828-898` 覆盖重启恢复、历史不重投、环境删除清理。
- AC-0003：TICK-VALID，re_verified。`pending_downloads.py:554-652` 原子领取/租约/续期/释放与流中断释放，`usePendingDownloadDeliverer.ts:168-226` 多标签领取失败跳过、已保存项只清理不重存；`test_t0412_pending_download_delivery.py:268-490,617-825` 与前端 `usePendingDownloadDeliverer.test.tsx:160-295` 覆盖冲突、续期、中断释放与单次保存。
- AC-0004：TICK-VALID，re_verified。`asgi_pending_download_routes.py:112-147,227-272` 读鉴权与写 CSRF/Origin 校验，`pending_downloads.py:229-236,523-545` ID 白名单与安全路径，`O_NOFOLLOW`/lstat 拒绝符号链接，错误统一 `ErrorResponse` 且不含物理路径/凭据；`test_t0412_pending_download_delivery.py:268-360,554-615` 断言 401/403/404/409、路径穿越与符号链接替换拒绝、敏感字段不泄露。
- AC-0005：TICK-VALID，re_verified。`pending_downloads.py:424-487` 活跃计数含临时/静默/待投递，`asgi_app.py:211-243` 与 `asgi_pending_download_routes.py:208-224` ack 后同步清零；上传/历史 Artifact/批量链路未改语义；`test_t0395_download_watch_and_sleep_guard.py` 同源测试改名覆盖休眠保护，`test_t0410_artifact_batch_ops.py:388-418` 覆盖配额释放补登，`test_p194_download_auto_sync.py:164-300` 覆盖历史对账与批量兼容。
- AC-0006：TICK-VALID，trust_prior。真实 ASGI + 真实 Chrome E2E 断言覆盖中文名自动保存、关闭页面暂存重开投递、双标签仅保存一次、环境文件列表无新增与全页面 pageerror；只读边界内未重跑，依赖实施侧证据 `.scratch/e2e_t0412/e2e.log` PASSED（1 passed in 14.15s）与 `regression_round3.log`（2 passed），并已核对 `tests/e2e/test_t0412_pending_download_delivery_e2e.py` 断言本身。

coverage = 5 / 6

verdict: PASS
