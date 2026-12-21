# Task review t0412（reviewer_focus: 测试）

- task：`t0412_direct_browser_download_to_host`
- spec：`docs/tasks/t0412_direct_browser_download_to_host/task.md`
- diff_anchor：`e6502ce73cd3828c405d85d37203c5806deb099e`
- target：`git diff e6502ce73cd3828c405d85d37203c5806deb099e`
- round：3
- reviewed_at：2026-12-21T10:42:00+08:00

reviewed_scope: 3f3f9fc5a06a9f6a

## Round 3 (2026-12-21T10:42:00+08:00)

reviewed_scope: 3f3f9fc5a06a9f6a

### Findings

### t0412_test_f0012 - 续期测试直接读写私有租约字段与时钟属性

- 严重度：minor
- 锚点：行为缺陷（测试可维护性；不违反 AC，现有可观察断言仍成立）
- 位置：`tests/unit/test_t0412_pending_download_delivery.py:635-657`（测试 `test_claim_renew_extends_lease_across_original_expiry`）
- 问题：测试在 app 构造后直接改写 `app.pending_downloads._clock`，并断言 `app.pending_downloads._claims[did].expires_at`。虽同时通过 HTTP 在 1012（原租约 1010 已过期、续期到 1015 内）验证 content 200 与 ack 200，但内部字段改名即误红，且 `create_asgi_app` 未暴露 `PendingDownloadManager` 的 `clock` 注入参数，测试只能依赖私有属性。
- 建议：为 `create_asgi_app` 增加可选 clock 注入，或至少改为解析 claim/renew 响应中的 `claim_expires_at` 做断言，移除对 `_claims`/`_clock` 的直接读写。

## 结论

- 前轮 finding 复核（Round 3）：
    - 启动孤儿清理断言（`t0412_test_f0007`）：已消除。`tests/unit/test_t0395_download_concurrency_and_disconnect.py:279-283` 在启动前写入 `stray_dl/stray_secret.txt`，`_running_asgi_app` 完成后断言 `not exists`；`download_scheduler.py:318` 在 `sync_all_startup` 首行调用 `purge_unknown_profiles`，`asgi_app.py:274` 在 `lifespan.startup.complete` 前 await，确定性成立。
    - 可注入时钟续期（`t0412_test_f0008`）：已消除（另有 minor 可维护性注记 f0012）。`tests/unit/test_t0412_pending_download_delivery.py:617-675` 以 1000/1005/1012 固定时钟验证租约 1010→1015，并在原到期点后通过 HTTP 读取与确认；对应生产 `pending_downloads.py:581-587` 使用 `_clock` 重算，非弱化替代。
    - 符号链接替换拒绝（`t0412_test_f0009`）：已消除。`tests/unit/test_t0412_pending_download_delivery.py:554-613` 先以 `probe.txt` 进入 pending 且列表恰为 `["probe.txt"]`，证明扫描已执行并跳过初始符号链接；领取后将已登记文件替换为指向外部文件的符号链接，content 返回 409 `download_unavailable`，外部文件仍为 `SECRET`，状态释放回 pending；对应生产 `pending_downloads.py:641-651` 的 `open_regular_nofollow` 失败释放。
    - ASGI 内容流中断释放（`t0412_test_f0010`）：已消除。`tests/unit/test_t0412_pending_download_delivery.py:735-824` 在 `more_body=True` 分块发送时让 send 抛 `ConnectionError`，断言异常透传、源文件保留、收到 `released` SSE、状态回 pending、旧凭据 409、可重新领取；对应生产 `asgi_pending_download_routes.py:97-109`。
    - 未登录 content 401 / 敏感字段（`t0412_test_f0011`）：已消除。`tests/unit/test_t0412_pending_download_delivery.py:304-312` 无 cookie 请求 content 返回 401 且响应不含 `claim_token` 与 `/data`；`:168-171` 列表响应不含 `claim_token`/`sandbox_path`/`container_path`/`/data`。
    - CLI ack 响应丢失文件保留（Round 2 `t0412_code_f0007` 测试侧）：已消除。`tests/unit/test_t0412_control_client_pending.py:221-281` 首次 ack 返回 500、二次 404，断言 `ack_calls == 2`、目标文件内容为 `DATA`、结果 `bytes == 4`；生产 `control_client.py:710-717` 先落盘再确认，`:744-783` 对 404 收敛重试。
    - 前端 cleanup token 重试（Round 2 `t0412_code_f0010` 测试侧）：已消除。`src/frontend/src/features/artifacts/usePendingDownloadDeliverer.test.tsx:255-296` ack 与 release 均失败后，使用原 `stored-token` 重试 ack，断言 claim/content 各 1 次、clicked 1 次、ack 两次同 token；测试直接运行真实 hook，仅 mock ApiClient/SSE 边界。
- 改测方向复核：无「迁就实现」改测。既有测试变更均由 spec 语义切换驱动：下载不再登记 Artifact 而进入待投递、`active_downloads` 保持到 ack、SSE 改为 `pending_downloads_changed`、p192 从文件页下载改为宿主自动保存、t0410 配额暂缓改用待投递探针；断言改为接口/存储可观察行为，未见删 expect、反转断言、条件跳过或弱化阈值。
- 本轮新发现：1 条（minor，不阻断）。
- 未进表的提示：
    - `tests/integration/test_t0396_wait_lifecycle_integration.py:215-246` 测试夹具 `_AppCtl.pull_artifact` 用 `PendingDownloadManager` 内部流程复刻 CLI 拉取；生产 `ControlPlaneClient` 路径已由 `tests/unit/test_t0412_control_client_pending.py` 独立覆盖，属测试夹具重复逻辑，可后续统一。
    - `tests/unit/test_t0395_download_concurrency_and_disconnect.py:260` 测试名仍含 `ignores_stray_dirs`，实际断言已改为启动清理删除孤儿文件，命名与语义不一致，不影响断言有效性。
    - `.scratch/e2e_t0412/regression_round3.log` 仅记录 `2 passed` 未含用例名，无法单凭日志确认 p192/t0411 范围；AC-0006 的 t0412 E2E 证据 `.scratch/e2e_t0412/e2e.log` 明确含用例名。
- 总体判断：Round 2 全部测试侧修复均已落到真实断言，危险模式扫描无命中，全部 AC 有可信测试或真实 E2E 证据支撑；仅余 1 条 minor 可维护性发现，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_t0412_pending_download_delivery.py:130-264` 验证中文名待投递、环境/跨环境列表为空、UTF-8 disposition、ack 后临时文件与记录删除；`usePendingDownloadDeliverer.test.tsx:93-129` 验证触发宿主下载与文件名；E2E 与日志验证真实保存。
- AC-0002：TICK-VALID，re_verified。`test_t0412_pending_download_delivery.py:268-487` 验证重启后待投递项持久并可单次投递、`:491-550` 验证环境删除清理且历史 Artifact 保留、`:828-857` 验证历史同名同大小新内容区分；E2E 覆盖页面关闭暂存后重开自动投递；前端测试覆盖已投递不重复保存与 cleanup 重试。
- AC-0003：TICK-VALID，re_verified。E2E 双标签仅一次 `multi-tab.bin` 保存；`test_t0412_pending_download_delivery.py:683-824` 覆盖超时与流中断释放、源文件保留、旧凭据失效、released SSE、可重领；前端测试覆盖 409 跳过他页领取与短流释放重试。
- AC-0004：TICK-VALID，re_verified。`test_t0412_pending_download_delivery.py:284-443` 覆盖未登录 401、缺 CSRF 403、非法 Origin 403、错误凭据 409、已领取 409、已消费 404 统一 ErrorResponse、SSE added/claimed/released/removed；`:554-613` 覆盖路径穿越 404 与符号链接拒绝；`:304-312`、`:168-171` 验证无敏感路径/凭据泄露。
- AC-0005：TICK-VALID，re_verified。`test_t0395_download_watch_and_sleep_guard.py:270-368` 验证临时与待投递下载期间防空闲休眠、ack 或取消后解除；`test_t0410_artifact_batch_ops.py:388-417` 验证配额暂缓与删除释放后待投递；其余上传/历史 Artifact 列表、下载、批量与历史保留用例保持通过。
- AC-0006：TICK-VALID，trust_prior。依赖 `tests/e2e/test_t0412_pending_download_delivery_e2e.py`（真实 uvicorn ASGI + 生产前端 dist + 真实 Chrome 持久上下文）及实施侧证据 `.scratch/e2e_t0412/e2e.log`（1 passed）、`targeted_backend_round3.log`（49 passed）、`frontend_targeted_round3.log`（22 passed）、`regression_round3.log`（2 passed）；E2E 源码核查确认中文名自动保存、关闭页面暂存重开投递、双标签单次保存、环境文件列表无新增与全页面 pageerror 监听。

coverage = 5 / 6

verdict: PASS
