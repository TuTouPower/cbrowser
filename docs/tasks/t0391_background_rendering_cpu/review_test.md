# Task review t0391（reviewer_focus: 测试）

- task：`t0391_background_rendering_cpu`
- spec：`docs/tasks/t0391_background_rendering_cpu/task.md`
- diff_anchor：`a03d86784fd7b39815708154dd3c98436097b29c`
- target：`git diff a03d86784fd7b39815708154dd3c98436097b29c`
- round：5
- reviewed_at：2026-12-14T21:19:19+08:00

reviewed_scope: 8728702d4b298c23

## Round 5 (2026-12-14T21:19:19+08:00)

reviewed_scope: 8728702d4b298c23

## Findings

本轮无新发现（0 条）。

## 结论

- 前轮 finding 复核：t0391_test_f0013 仍存在但不重复编号——测试代码自 Round 4 冻结后未再改动（当前 diff 中测试文件仍为新增 `tests/unit/test_t0391_background_rendering.py` 819 行、17 用例，关键断言行号与 Round 4 一致），`DockerSandboxBackend.set_capture_demand` 的 `ok→bool` 翻译（`src/backend/cbrowser/next_core/docker_backend.py:754`）失败模式仍未被断言；该 minor 已在 Round 4 处置表记「遗留」并转旁支 t0394 承接（`docs/tasks/t0394_demand_receipt_translation_tests/task.md` 背景段明示来源 f0013 及同型 `request_keyframe` 回执链），按非阻塞 minor 收敛规则不阻断本轮 PASS、不另出 f0014。前轮其余 finding 已于 Round 4 复核消除，本轮新 scope 未引入测试增量，判定不变。
- 改测方向复核：无。本轮无任何测试改动，无迁就实现的改测、无删/反转 expect；危险模式扫描确认无恒真断言、`.skip`/`.only`/`xfail`、注释掉的断言，`# type: ignore` 仍为带错误码的窄范围 fake 注入点（与 Round 4 结论一致）。新 scope 增量为 finalization 文档与登记（`docs/blueprint/architecture.md`、`docs/specs/runtime_lifecycle.md` 各新增后台遮蔽条目、spike s0035、finding d0062、旁支 draft t0394 登记），任务契约区 AC-0001~AC-0004 文本未变（`docs/tasks/t0391_background_rendering_cpu/task.md:26-29` 仅打勾状态变化），不触及被测逻辑与测试断言。
- 本轮新发现：0 条
- 未进表的提示：f0013 窄残余（backend 翻译层失败模式）与同型 `request_keyframe` 回执链失败模式均已由 t0394 承接，建议在该旁支一并补强，本轮不重复出 finding；AC-0004 仍为 trust_prior，未独立重跑部署容器（本轮按纯 scope 确认审约束不重跑全量测试、不构建），仅对留存证据独立复算。
- 总体判断：纯 scope 重渲染确认审，测试代码冻结未变，新 scope 不改变 AC-0001~AC-0004 支撑关系，全部 AC 打勾仍有真实测试或可审计实测支撑，仅余已转旁支的 f0013 minor，不阻断 PASS。
- 系统性 follow-up：无（f0013 已登记 t0394，不另设）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。上传在途经真实 ASGI 接收阻塞断言在途为 1 且门控不遮蔽、释放后归零才遮蔽（`tests/unit/test_t0391_background_rendering.py:693-701`），叠加逐个退出（`:330-341`）、未知态不派发（`:343-349`）、四信号字段级门控（`:292-306`）均成立，行号与 Round 4 一致。
- AC-0002：TICK-VALID，re_verified。遮蔽/未知态同步前后 `runtime_instance_id` 与 idle 设置断言不变（`tests/unit/test_t0391_background_rendering.py:322-357`）；留存证据复算遮蔽 60 秒心跳 59、SSE 推送 60、timer 59、token 前后同为 `tok-391v2`（`.scratch/e2e_t0391/verify2_result.json` 中 `occluded_semantics`）。
- AC-0003：TICK-VALID，re_verified。guest capture_demand 失败拒绝不启用（`tests/unit/test_t0391_background_rendering.py:788-791`）、core 不登记且重试登记（`:809-814`）；input 失败零派发（`:465-468`）、cdp_send/preview/cdp_open 三路径拒绝（`:594-613`）、成功路径恢复先行（`:174-176,434-436`）、双轮点击 0→1→2 且冻结蓝预览（`.scratch/e2e_t0391/verify2_result.json` 中 `cycle1/cycle2/preview_frozen`）；backend 翻译层残余已转 t0394（minor）。
- AC-0004：TICK-VALID，trust_prior。依赖 `.scratch/e2e_t0391/verify2_final7.log`、`verify2_result.json` 与 `evidence.md`，复算全部中位数与比值成立（cgroup 192.56%→3.17%、降 98.35%、gpu 174.09%→0.0%、renderer 5.23%→0.30%、busy 中位比 0.730、静止遮蔽 3 窗 guest 中位 1.35% 且映射侧 1 窗已标注），驱动七组硬断言对该数值全过，但未独立重跑部署容器。

coverage = 3 / 4

verdict: PASS
