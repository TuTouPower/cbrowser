# Task review t0388（reviewer_focus: 测试）

- task：`t0388_surface_clipboard_paste_leak_and_copy_sync`
- spec：`docs/tasks/t0388_surface_clipboard_paste_leak_and_copy_sync/task.md`
- diff_anchor：`361ddcd79a47e2083f58fe24b86d5c13db3be3b3`
- target：`git diff 361ddcd79a47e2083f58fe24b86d5c13db3be3b3`
- round：1
- reviewed_at：2026-12-14T02:23:39+08:00

reviewed_scope: 57dde65e7e18107f

## Findings

无。

## 结论

- 改测方向复核：无迁就实现的改测。测试文件均为新增用例或追加代码，既有断言原样保留，最少收集数同步提高。
- 危险模式复核：`tests/unit/test_p195_surface_fullscreen_and_input.py:521-537` 的类型忽略和替身限于帧源、输入设备与焦点条件，真实 socketpair、指令分发及回传有断言，真实 X11 另由 E2E 触达。`tests/e2e/test_t0388_clipboard.py:96-120` 的 DOM 赋值用于布置复制源，粘贴、复制、剪切和地址栏回读均由真实键盘或浏览器原生复制触发。未发现跳过、恒真、缩减既有覆盖或放宽原阈值。
- 本轮新发现：0 条。
- 未进表的提示：`tests/e2e/test_t0388_clipboard.py:50-82` 运行宿主 ASGI 核心、生产静态包、真实 Zygote 容器和 Chromium，未在本用例启动 core 容器。页面复制已覆盖外部选区回传，未直接点击右键菜单。可在 Ctrl+L 后增验页面失焦，避免将来快捷键失效时误读网页输入框。测试依赖 `.worktreeinclude:6` 共享的 Windows 字体集。
- 总体判断：按相对基线的测试断言、真实输入路径和门禁产物复核，五项 AC 有有效支撑。未重复运行全量门禁。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/e2e/test_t0388_clipboard.py:95-120` 逐一发送 Meta/Ctrl+V，严格比较远端输入框值，并经 Ctrl+L、重置宿主剪贴板、全选复制回读地址栏内容。
- AC-0002：TICK-VALID，re_verified。`tests/e2e/test_t0388_clipboard.py:102-110` 在复制和剪切前分别写入不同宿主哨兵，核对复制后原文和剪切后空值，以及宿主实际剪贴板。
- AC-0003：TICK-VALID，re_verified。`tests/e2e/test_t0388_clipboard.py:104-112` 检查 Ctrl+C 和页面原生复制回传，`src/frontend/src/next_workbench/p195_surface_fullscreen_and_input.test.tsx:267-350` 检查失焦、非安全上下文和拒绝写入分支。
- AC-0004：TICK-VALID，re_verified。`tests/integration/test_next_core_asgi_lifecycle.py:652-684` 在同一连接 PATCH 后验证双向阻断和无待重启标志，`tests/e2e/test_t0388_clipboard.py:123-138` 另验隔离后沙箱本地粘贴与宿主原值。
- AC-0005：TICK-VALID，re_verified。`tests/unit/test_t051_shared_redaction.py:200-227` 核查剪贴板收发日志，`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:352-410,575-590` 仅在受信手势下读取，临时复制节点用后移除，`src/backend/cbrowser/next_core/state_store.py:129,241-242` 持久化仅涉及模式，未见新增明文日志或剪贴板内容持久化。

coverage = 5 / 5

verdict: PASS

## Round 2 (2026-12-14T02:29:58+08:00)

reviewed_scope: 3333392df9b92348

### Findings

无。

### 结论

- 前轮 finding 复核：测试轴首轮零 finding。代码轴两处问题均有新增回归证据。建连中变更后，打开连接发出最新模式与焦点；宿主工具栏聚焦时不写入，写入失败前失焦时不执行兜底复制、不夺焦。见 `src/frontend/src/next_workbench/p195_surface_fullscreen_and_input.test.tsx:153-172,288-303,365-383`。
- 改测方向复核：无迁就实现的改测。新增状态切换和异步拒绝分支保留原有正常路径断言，未放宽阈值、跳过测试或用替身实现被测逻辑。
- 本轮新发现：0 条。
- 未进表的提示：首轮关于运行边界和菜单操作的说明仍适用。
- 总体判断：核对第 8 轮门禁输出，前端 844 项、后端单测 651 项、集成 23 项、端到端 13 项通过，测试轴无阻断。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/e2e/test_t0388_clipboard.py:95-120` 用实际 Meta/Ctrl 快捷键粘贴并严格核对输入框与地址栏回读结果。
- AC-0002：TICK-VALID，re_verified。`tests/e2e/test_t0388_clipboard.py:102-110` 比对宿主复制结果、远端保留值和剪切后的空值。
- AC-0003：TICK-VALID，re_verified。`tests/e2e/test_t0388_clipboard.py:104-112` 验证网页复制与 Ctrl+C 回传，`src/frontend/src/next_workbench/p195_surface_fullscreen_and_input.test.tsx:288-383` 加验焦点、非安全上下文和拒绝写入后失焦。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/next_workbench/p195_surface_fullscreen_and_input.test.tsx:153-172` 验证握手前切换，`tests/integration/test_next_core_asgi_lifecycle.py:652-684` 验证既有连接即时双向阻断，`tests/e2e/test_t0388_clipboard.py:123-138` 验证沙箱内部粘贴。
- AC-0005：TICK-VALID，re_verified。`tests/unit/test_t051_shared_redaction.py:200-227` 复核剪贴板日志断言，`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:358-409,575-592` 清理临时节点且仅在受信快捷键触发读取，状态存储未引入明文。

coverage = 5 / 5

verdict: PASS
