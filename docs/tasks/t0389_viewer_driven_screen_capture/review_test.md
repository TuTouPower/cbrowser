# Task review t0389（reviewer_focus: 测试）

- task：`t0389_viewer_driven_screen_capture`
- spec：`docs/tasks/t0389_viewer_driven_screen_capture/task.md`
- diff_anchor：`51fb30885dbec049d66c7b23ed7d6ad86cc7229f`
- target：`git diff 51fb30885dbec049d66c7b23ed7d6ad86cc7229f`
- round：3
- reviewed_at：2026-12-14T19:04:33+08:00

reviewed_scope: 943b135bc0c6844a

## Findings

无新增 finding。

## 结论

- 前轮 finding 复核：t0389_test_f0004 已消除——观看中预览用例已在替身赋值处明示边界（`tests/unit/test_t0389_viewer_driven_capture.py:441-444`：stub reader 绕过 `X11FramebufferReader` 读锁、锁回归证据为 supp2 真实容器并发预览、本用例仅覆盖 guest 预览协议路径），且帧继续断言改为先同步排空队列再取帧（`:449-452`，`get_nowait` 循环与预览返回之间无 await，排空后取到的 CBSF 帧必为排空点之后新产生/发布，预览前排队帧不能再冒充活性）；supp2 证据独立成立（采集开启时 10 次预览全成功且像素随动画变化、预览期间 18 帧、其后 2 秒 20 帧，`.scratch/e2e_t0389/supplementary2.json` 及容器总 CPU 40.08%→2.51% `:60-61`，与 `supp2.log:3` 交叉一致）。代码轴 t0389_code_f0005 的测试侧回归已消除——新增用例 `test_surface_ws_pump_send_exception_still_detaches_and_reclaims`（`:699-737`）经真实 ASGI app 与 coordinator 生产路径：向已订阅的真实帧队列注入合成帧（`:724-726`）使 frame pump 在 `send` 上抛 `RuntimeError`（`:711-714`，在断开之前，`:727`），随后正常断开断言 `viewer_count==0`（`:731`）且宽限后停采 False 恰一次（`:732-733`）；生产 finally 对三个 pump 任务统一 `suppress(CancelledError, Exception)` 并以独立内层 finally 先行 detach 与回传计数（`src/backend/cbrowser/next_core/asgi_ws_streams.py:411-432`，抑制点 `:419`，内层 finally `:427-432`），合成帧是触发 pump 发送失败的输入而非被 mock 的被测逻辑。静态负向自证成立：若改回旧结构（await 仅抑制 `CancelledError`、detach 位于同一 finally 的 await 之后），已死亡 pump 的 `RuntimeError` 将在 `await task` 处重新抛出，使 `:730` 的 `wait_for(ws_task)` 报错且 detach/`set_viewer_count` 被跳过（`viewer_count` 残留 1、False 永不发送），本用例必失败。前轮 t0389_test_f0001~f0003 仍保持消除（receive 异常/重复断开/坏 Origin、evidence 基线等价与弃用样本说明、关键帧像素断言与双环境隔离断言均未回退）。
- 改测方向复核：无「迁就实现」的改测。本轮测试改动为新增 pump 发送异常用例、观看中预览用例增加排空断言与替身边界注释，均为加强断言；无删断言、无反转、无弱化、无恒真断言。危险模式扫描无命中：无 `.skip`/`.only`、无注释掉的断言、无条件跳过断言；既有 `# type: ignore`（`:57` stub 赋值、`:262,369,525` fake backend 参数类型）指向真实类型不匹配，新增 `# noqa: SLF001`（`:724`）仅标注测试边界的私有队列访问注释，不压制任何断言。既有 p195 改动仍仅为 arrange 增加 `request_keyframe` 显式观看需求入口，原断言全数保留。
- 本轮新发现：0 条
- 未进表的提示：pump 用例以 `sleep(0.2)`（`:727`）等待 pump 在 send 上死亡，而非轮询 `sent` 中的 bytes 消息确认已尝试发送；队列 `put` 立即唤醒 pump 且 send 在一次调度内抛错，200ms 窗口对该确定性路径充足，仅极端调度饥饿时该用例会退化为 cancel 路径。可选扩展不进表：audio/clipboard pump 发送异常与 frame pump 共用同一 suppress 循环（`asgi_ws_streams.py:415-420`），frame pump 用例已覆盖该结构。
- 总体判断：f0004 处置成立，新增 pump 用例真实触达生产 finally 路径且断言有效（改回旧结构必失败），无假绿、无弱化断言，全部 AC 打勾成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。guest 测试断言无需求时 `reads==0` 且队列为空、需求开启后出帧（`tests/unit/test_t0389_viewer_driven_capture.py:103-116`），显式预览恰一次读屏且不启动循环（`:130-149`），coordinator 常驻启动无 demand 调用、坏 Origin 不启实例且零 demand（`:270-279`、`:671-696`），控制连接本身保持可用。
- AC-0002：TICK-VALID，re_verified。宽限内重连取消、到期停采恰一次、多查看器不回收、新实例免疫（`:270-333`）、双环境隔离（`:492-508`）、停采重试成功与耗尽保留状态（`:460-478`）、WS 正常断开（`:361-426`）、receive 异常（`:569-602`）、握手发送失败（`:609-633`）、重复断开（`:640-664`）与新增 pump 发送异常（`:699-733`）均有断言；默认宽限 30.0 秒（`src/backend/cbrowser/next_core/sandbox_zygote.py:103`）。
- AC-0003：TICK-VALID，re_verified。停采期预览随变色返回新 PNG 且读屏计数 1→2 后停止（`:141-149`），停采后关键帧全屏覆盖且中心像素等于设定色（`:170-184`），观看中预览返回新鲜 PNG 且排空队列后仍可取新帧（`:445-452`），supp2 黑盒预览期间 18 帧、其后 2 秒 20 帧（`.scratch/e2e_t0389/supplementary2.json`）。
- AC-0004：TICK-VALID，re_verified。免休眠实例经 viewer 归零与两轮 idle 评估后实例标识不变（`:336-353`），既有非豁免环境休眠回归断言仍在（`tests/unit/test_next_core.py:289-300`），p195 并发输入/预览回归断言保留（diff 仅 arrange 增加 `request_keyframe`，`tests/unit/test_p195_surface_fullscreen_and_input.py:250-252`）。
- AC-0005：TICK-VALID，trust_prior。依赖 `.scratch/e2e_t0389/` 实测产物交叉复核（按只读边界未重跑容器）：需求开 3×20 秒 guest CPU 中位数 38.99%、关后连续 60 秒中位数 1.84%、降幅 95.28%、关时帧 0、Xvfb wchar 速率为 0、关键帧中心像素 (0,0,255)、guest pid 前后同为 6（`measurements.json`、`supplementary.json`），supp2 容器总 CPU 40.08%→2.51%（`supplementary2.json:60-61`），基线等价与弃用样本说明见 `evidence.md:6-8`。

coverage = 4 / 5

verdict: PASS
