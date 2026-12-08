# Task spec

## 背景

- 现象：`tests/e2e/test_stream_selkies_tokens_e2e.py::test_e2e_ac010_selkies_server_token_semantics_with_emulated_injection` 在完整门禁并行阶段偶发失败（第 7 轮 `.scratch/t039_evidence_20261107_212037`）：tab collision 后旧 `ws1_reconnect` 应被服务端以 close code 4001 + reason `Superseded by a new connection.` 驱逐，实际 `assert ws1_reconnect.close_code == 4001` 得到 `WSCloseCode.ABNORMAL_CLOSURE: 1006`（`tests/e2e/test_stream_selkies_tokens_e2e.py:459`），即客户端只收到 `WSMsgType.CLOSED`、未收到 close frame。

- 影响：仅该协议探针用例（用例 docstring 自述为 server-side semantics probe，不覆盖产品 Stream Agent 转发路径）；产品会话页、令牌语义与 WebRTC 连接不受影响。已确认同类位点：`test_stream_selkies_tokens_e2e.py:293`、`:308` 两处 `assert ws.close_code == 4001` 与 `:459` 共用同一 Selkies 服务端 evict 路径；`tests/fixtures/gateway_probe/selkies_assets.py` 注入的探针不参与该用例。已扫全仓 `4001|Superseded` 无其它实现点。

- 根因：上游 Selkies 2.2.1 `CentralizedStreamServer`（由用例内 `SelkiesE2ERunner` 以 `STREAM_IMAGE` 官方容器启动，`tests/e2e/test_stream_selkies_tokens_e2e.py:45-149`）在 supersede 旧连接时先发 WebSocket close frame 再关 transport；容器/daemon 负载下 close frame 与 TCP teardown 竞态，aiohttp 客户端在 EOF 先到时把 `close_code` 记为 1006。属上游优雅关闭竞态（既有缺陷），非 t039 会话页改动引入：t039 diff 未触及 `test_stream_selkies_tokens_e2e.py` / `selkies_assets.py` / `SelkiesE2ERunner` / `stream_agent` / `selkies_web` 任一文件（`git diff HEAD --name-only` 核对）；t038 分支同用例同断言（`git show t038_proxy_library_ui:tests/e2e/test_stream_selkies_tokens_e2e.py:459`）。

- 测试缺口：用例把「服务端应发 close 4001」直接绑定到客户端一次 `receive()` 的传输层结果，未对 close frame 与 TCP teardown 竞态设置服务端侧就绪门控；`runner.get_logs()` 仅在用例第 5 步做 master token 泄漏扫描，未用于确认 supersede 已发生。缺口是协议探针的就绪条件，不是产品逻辑缺测。

- 线索：`.scratch/t039_evidence_20261107_212037/logs/e2e.log:238` 失败摘要、`:215-222` 断言 `assert <WSCloseCode.ABNORMAL_CLOSURE: 1006> == 4001`；`.scratch/t039_tokens_rep{1,2,3}` 定向连跑 3 次全 PASS；t039 第 1/2/3/5/6 轮门禁（163009 / 173110 / 180700 / 192322 / 201858）该用例 junit 全 PASS；`.scratch/t039_evidence_20261107_212037/container_deletions.jsonl` 无 `t007-stream-tokens-selkies` 删除记录（排除 p051 清理误删）。最小复现：`.scratch/t039_gate_env.sh` + `pytest tests/e2e/test_stream_selkies_tokens_e2e.py::test_e2e_ac010_selkies_server_token_semantics_with_emulated_injection -q -n 0`（低频偶发，需多轮并行门禁负载）。第 9 轮门禁（`.scratch/t039_evidence_20261107_222642`）并行阶段第 2 次复现（同一 `close_code 1006 != 4001`），serial 阶段另因跨会话 daemon 资源竞争级联失败（见 progress.md 第 8/9 轮章节），非本缺陷扩散。根因修复评估：上游 Selkies 2.2.1 服务端 close frame 与 TCP teardown 竞态属 vendor 实现，测试侧无法在不弱化 `close_code == 4001` 精确断言的前提下消除；放宽为 1006 白名单或删断言均被项目规则禁止，故按「既有缺陷 + 完整证据链」立 pending 追踪，不以波动放过。第 3 次复现：t040 第 2 轮门禁（`.scratch/t040_evidence_20261108_015845`）并行阶段同用例同一 `close_code 1006 != 4001` 失败（并行阶段 `1 failed, 49 passed, 2 skipped`）；对照 t040 第 1 轮门禁（`.scratch/t040_evidence_20261108_013227`）同用例 PASS、t039 第 10 轮门禁（`.scratch/t039_evidence_20261107_230113`）同用例 PASS。用户监督决定：t040 第 1 轮门禁（仅 t019 基线失败）已满足允许失败集合，无需为 0 failed 重跑；第 2 轮门禁作废，已 kill PID 1406 及子进程并按 label 清理容器。

- 迁移来源：原 p052
