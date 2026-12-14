# Task review t0390（reviewer_focus: 测试）

- task：`t0390_damage_driven_screen_updates`
- spec：`docs/tasks/t0390_damage_driven_screen_updates/task.md`
- diff_anchor：`788fc1455580552dc55073a9cb20d296323c49b0`
- target：`git diff 788fc1455580552dc55073a9cb20d296323c49b0`
- round：2
- reviewed_at：2026-12-14T19:33:03+08:00

reviewed_scope: 4c01808078f557a0

## Round 1 (2026-12-14T19:25:39+08:00)

reviewed_scope: 7f68a298f8f2d97a

## Findings

### t0390_test_f0001 - 已启用状态下显式关键帧无直接测试

- 严重度：minor
- 锚点：AC-0003「静止时新增查看器或显式请求完整刷新，无需等待下一次页面变化」中已启用状态子路径
- 位置：`tests/unit/test_t0390_damage_capture.py:169-183`；`src/backend/cbrowser/next_core/guest_daemon.py:1798-1802`
- 问题：`test_keyframe_after_off_period_full_frame` 只覆盖 `set_capture_demand(False→True)` 跳变重置；已启用且静止时显式关键帧依赖 handler 第二行 `_reset_baseline()`（`guest_daemon.py:1802`），该行无测试触达（既有 t0389 关键帧用例同样走 off→keyframe 跳变，`.scratch/e2e_t0390/supp_pixel.py:72` 的 `request_keyframe` 也发生在初始禁用状态）。删去该行现有测试仍全绿，静止已启用关键帧将只发差量或不发帧；当前代码经核查正确，故 minor。
- 建议：补一例：poll 型 fake 已建立基线且保持 enabled、画面静止时经 handler 路径请求关键帧，断言下一拍全覆盖且像素等于参考。

### t0390_test_f0002 - 多矩形读回范围与跨块边界在单测层断言不足

- 严重度：minor
- 锚点：AC-0002「仅处理相交区域或覆盖它的分块。跨块边界、屏幕边缘及同一批多处变化后最终像素一致」
- 位置：`tests/unit/test_t0390_damage_capture.py:109-123`、`tests/unit/test_t0390_damage_capture.py:126-142`
- 问题：小区域用例的 64×64 画在 (130,130) 单分块内部，只有该例断言了精确读回范围 `[(128,128,128,128)]`；无单测画布跨 128 分块边界（如 100,100 起 64×64）。边缘/多矩形用例仅断言最终像素，其三矩形包围盒为整个 512×512、`diff_region_rgba` 扫全部 16 分块，读回范围未断言，包围盒膨胀对测试不可见。跨界已有黑盒补偿：E2E small 读回 1.30MB/s ≈ 256×256 包围盒 ×5 次/秒，像素一致另有整帧字节相等断言，故 minor。
- 建议：补跨界单测并断言精确 `region_reads`；多矩形用 explored例断言期望包围盒读回，把当前包围盒语义钉住。

### t0390_test_f0003 - fake 的 subtract 为空操作，Subtract 时序在单测不可观测

- 严重度：minor
- 锚点：AC-0001 / AC-0003（变化通知清除后静止零读屏、读中再脏不丢）
- 位置：`tests/unit/test_t0390_damage_capture.py:42-49`；`src/backend/cbrowser/next_core/guest_daemon.py:1430-1438`
- 问题：fake 由 `poll_damage_rects` 原子排空队列、`subtract_damage` 为 `pass`，与真实 reader「poll 只收事件、Subtract 才清服务端 damage」的契约不同在可观测层面等价，但生产 `_capture_tick` 中 subtract 调用与「先 Subtract 后读屏」次序在单测中不可观测：删去 tick 里的 subtract 调用 6 例仍全绿（真实 reader 会重复上报同一矩形而每拍重读区域）。已有补偿：spike 以真实 libXdamage 验证该时序、E2E static 读回 0 字节/秒验证生产 reader，故 minor。
- 建议：fake 记录 subtract 调用次数并在非空拍断言恰一次，或让 poll 不排空、由 subtract 清除，使时序回到单测射程。

### t0390_test_f0004 - AC-0004 基线仅 1 窗且 CPU 口径为 guest 进程而非沙箱 cgroup

- 严重度：minor
- 锚点：AC-0004（沙箱 CPU 中位数降低 ≥50%）及 spec 测试策略「各采 3 个 20 秒窗口取中位数；测 cgroup CPU」
- 位置：`.scratch/e2e_t0390/baseline.json:3-26`；`.scratch/e2e_t0390/sampler2.py:42-45`；`.scratch/e2e_t0390/measure.py:91`；`.scratch/e2e_t0390/evidence.md:3-5`
- 问题：基线三场景各仅 1 个 20 秒窗（最终为 3 窗），基线中位数无定义；CPU 仅取 guest python 进程 ticks（`sampler2.py` 按 cmdline 找 pid、measure.py:91 只算该 pid），不含 Xvfb 与动画窗进程，与策略的 cgroup 口径不符。证据已透明披露该口径且余量巨大，reviewer 复算：static CPU 中位数 1.94% vs 基线 30.84%（降 93.7%）、small 读回降 99.0%、motion 帧率比 96.3%，方向与达标结论稳健，故 minor。
- 建议：补采基线另两窗或在证据中把口径明确改述为 guest 进程 CPU；部署复验改用 cgroup `cpu.stat`。

### t0390_test_f0005 - 连续运动停止后最终像素一致无直接黑盒证据，像素采样未同步冻结

- 严重度：minor
- 锚点：AC-0004 末句「连续运动场景有效画面更新率至少为基线的 90%，停止后最终画面一致」
- 位置：`.scratch/e2e_t0390/final.json:43-62`；`.scratch/e2e_t0390/supp_pixel.py:54-95`；`.scratch/e2e_t0390/supplementary_pixel.json:3-91`
- 问题：motion 三窗均在横扫中计量，无停止后最终画面比对；`supplementary_pixel.json` 为 small 模式 5 采样点（其中 4 点为静态底色），且 `supp_pixel.py:86` 取预览前未冻结仍以 5 次/秒翻转的动画窗（`animator.py:52-55`），最后差量帧与预览存在相位翻转窗口，当前全等仅为单次实例。机制层已有单测整帧字节相等与读中再脏收敛覆盖，故 minor。
- 建议：motion 模式待画面停稳后冻结，再做客户端重构与独立预览的整帧像素差计数。

### t0390_test_f0006 - spike 证据引用行号错位与「CRC 兜底」表述无据

- 严重度：minor
- 锚点：未知契约核实结论（s0034/d0061）与实现假设对应关系
- 位置：`docs/spikes/s0034_xdamage_region_capture/report.md:26`、`docs/spikes/s0034_xdamage_region_capture/report.md:31`；`docs/findings/d0061_xdamage_root_region_capture.md:10`；`.scratch/e2e_t0390/spike_probe2.log:1-6`
- 问题：report 与 d0061 引 probe2 日志含扩展版本 [1,1]，但 `spike_probe2.log` 无版本行（版本仅见第一轮 `spike_probe.log` 的 `query_extension` 行）；report:31「遮挡恢复由根 damage + 分块 CRC 兜底」中 damage 模式并无周期 CRC 扫描兜底，实际覆盖来自第一轮日志的 unmap/remap 事件本身。实质假设对应成立：probe2 子窗口 [10,10,50,40]→根坐标 [11,11,50,40]、读中再脏 [31,31,20,20]、子矩形 `bytes_per_line=800` 蓝色 BGRA 一致，与生产「根 RawRectangles、先 Subtract 后读屏、子矩形 XGetImage」逐项对应，故仅文档追溯层 minor。
- 建议：版本与 unmap/remap 引用改指第一轮日志；删除或改写「CRC 兜底」表述为事件覆盖。

## 结论

- 改测方向复核：无。diff 仅新增 `tests/unit/test_t0390_damage_capture.py`，无既有测试修改、删除或预期反转，不存在迁就实现的改测。
- 本轮新发现：6 条，均为 minor
- 未进表的提示：生产触达已核查——fake 仅替换 X11 reader 系统边界（`tests/unit/test_t0390_damage_capture.py:70-74`），被测的 `_capture_tick`、`TileDiffTracker.diff_region_rgba`、`SurfaceSessionController` 编码与 `decode_surface_packet` 解码均为生产实现，像素断言为独立维护的参考帧逐字节相等（`:77-93`），无 mock 被测逻辑、恒真断言、条件跳过、注释掉断言或阈值掩盖；`:72` 的 `# type: ignore[assignment]` 与 `:89` 起 `# noqa: SLF001` 经调查仅分别对应 fake reader 注入与直接调用私有 tick，不掩盖任何断言。progress 黑盒声明与 `.scratch/e2e_t0390/` 三份 JSON、两份 log 及 evidence.md 数字复算一致对应。
- 总体判断：测试真实触达生产逻辑且像素重构断言独立可信，E2E 证据支撑全部 AC 打勾，余下 6 条均为不阻断的覆盖与口径 minor。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_static_screen_zero_reads` 5 拍断言零新增帧且读屏计数不变，生产代码在 rects 为空时于分块比较前返回，E2E static 三窗读回与帧数均为 0 佐证。
- AC-0002：TICK-VALID，re_verified。小区域精确读回单分块且整帧字节相等、边缘与多矩形整帧字节相等，E2E small 跨界包围盒读回量与之互证。
- AC-0003：TICK-VALID，re_verified。读中再脏次拍收敛并静止归零、off→on 全帧、spike probe1/probe2 的 unmap/remap 与读中再脏事件、handler 重置调用点经代码核查（已启用关键帧子路径缺口见 t0390_test_f0001）。
- AC-0004：TICK-VALID，trust_prior。deploy 项依赖 `.scratch/e2e_t0390/baseline.json`、`final.json`、`supplementary_pixel.json` 及日志，reviewer 复算三项均达阈值（CPU 降 93.7%、读回降 99.0%、motion 帧率比 96.3%），容器内原始采样未重跑，口径偏差见 t0390_test_f0004 与 t0390_test_f0005。

coverage = 3 / 4

verdict: PASS

## Round 2 (2026-12-14T19:33:03+08:00)

reviewed_scope: 4c01808078f557a0

## Findings

### t0390_test_f0007 - 已启用关键帧用例直调重置方法，未经请求关键帧处理路径

- 严重度：minor
- 锚点：AC-0003「静止时新增查看器或显式请求完整刷新，无需等待下一次页面变化即可恢复完整画面」中已启用显式刷新子路径
- 位置：`tests/unit/test_t0390_damage_capture.py:238-254`；`src/backend/cbrowser/next_core/guest_daemon.py:1838-1843`；`tests/unit/test_t0389_viewer_driven_capture.py:156-174`
- 问题：`test_keyframe_while_enabled_static_emits_full_frame` 在基线有效且静止时直调生产方法 `_reset_baseline()`（`:247`），断言下一拍全帧覆盖、`full_reads` 加一且像素逐字节相等，核心重置逻辑已可观测：删去该直调则下一拍返回 `None` 而 `:249` 失败，破坏 `_reset_baseline()` 本体（`guest_daemon.py:1442-1445` 清基线与代次）亦失败。但用例未经处理路径：注释 `:245-246` 自承直调的是处理行执行的 `_reset_baseline`，删除处理行 `guest_daemon.py:1842` 后本用例仍绿，既有 t0389 用例在停采期请求关键帧（`:163` 关、` :170` 请求），经 `set_capture_demand(True)` 的关到开跳变自重置（`guest_daemon.py:1449-1450`）亦仍绿；两份黑盒脚本的关键帧请求同样发生在初始未启用状态。已启用静止时处理层只启用不重置的回归无测试拦截，当前生产代码经核查正确，故 minor。
- 建议：经处理路径补一例：已启用且基线有效、画面静止时发送请求关键帧命令，断言下一拍全覆盖且像素等于参考。

### t0390_test_f0008 - 运动冻结证据经全窗填充全帧收敛，对运动期区域帧丢失不敏感

- 严重度：minor
- 锚点：AC-0004 末句「连续运动场景有效画面更新率至少为基线的 90%，停止后最终画面一致」
- 位置：`.scratch/e2e_t0390/supp_freeze.py:80-87`；`.scratch/e2e_t0390/animator.py:40-49`；`.scratch/e2e_t0390/supplementary_freeze.json:1-5`；`src/backend/cbrowser/next_core/guest_daemon.py:1494-1496`
- 问题：冻结脚本切 `static` 后静置 2.5 秒再取独立预览整帧计数（不一致 0），冻结前预览的相位窗口已消除。但动画窗模式切换时先全窗填充再停绘（`animator.py:44-46`），全窗 damage 覆盖全部 tile、触发生产过半全帧分支（`guest_daemon.py:1495-1496`），重构屏被该全帧覆盖后必然与预览全等，故该证据对运动期最后一块区域差量帧丢失或未收敛不敏感；运动模式本身每拍亦先全窗填充再绘白块（`animator.py:57-60`），88 个运动帧主要走全帧路径，区域路径最终像素实际由单测逐字节相等、读中再脏收敛与 small 黑盒互证。机制与实现正确，仅黑盒证据敏感度不足，故 minor。
- 建议：动画窗增加无填充冻结模式，停在当前画面不再绘制，随后整帧比对；或明示该证据仅证明停稳后全帧收敛一致。

## 结论

- 前轮 finding 复核：t0390_test_f0001 修不彻底——已启用静止下 `_reset_baseline()` 核心逻辑已有直接用例（`tests/unit/test_t0390_damage_capture.py:242-254`，删直调即红），但处理路径接线残余未覆盖，见本轮 t0390_test_f0007。t0390_test_f0002 已消除——跨块用例精确断言两行连续 run `[(0,0,256,128),(0,128,256,128)]`（`:222-235`），多矩形与边缘用例精确断言三处分离 run `[(256,0,128,128),(0,256,128,128),(384,384,128,128)]`（`:145-150`），期望可由 tile 几何独立推出，退回单包围盒读回即红，且均保持整帧字节相等。t0390_test_f0003 已消除（计数口径）——fake 记录 `subtract_calls`（`:34,49-50`），静止 5 拍断言零次（`:103-111`）、非空拍断言恰一次（`:122-130`），删调用、空拍调用或重复调用均红；计数不观测与读屏的先后次序，先后由读中再脏用例（`:158-179`）、spike 探针与 E2E 静止零读回互证，与 Round 1 建议口径一致。t0390_test_f0004 已消除（口径订正）——`evidence.md:4` 明示基线每场景仅 1 窗无中位数、CPU 为 guest 进程口径不含 Xvfb 与动画进程、部署复验改用 cgroup `cpu.stat`，与 `measure.py:91` 仅取 guest ticks 的实现一致，基线与最终同口径复算仍达阈值。t0390_test_f0005 修不彻底——冻结后整帧比对已补（`supp_freeze.py:80-87`，不一致像素 0），但冻结经全窗填充全帧收敛，敏感度残余见本轮 t0390_test_f0008。t0390_test_f0006 已消除——版本引用改指第一轮日志查询行（`report.md:26` 与 `spike_probe.log:1` 的 `[1,1]` 对应）、unmap/remap 改指第一轮日志对应行（`report.md:31` 与 `spike_probe.log:5`），「CRC 兜底」已改写为无周期 CRC 扫描、覆盖来自事件本身，与 damage 模式实现一致，`d0061` 证据行同步订正。
- 改测方向复核：无迁就实现的改测。相对锚点测试文件为全新文件，无既有断言删除或反转；Round 1 至 Round 2 新增断言均为精确相等（读回列表、Subtract 次数、`1.0/25.0` 节拍），跨块与多矩形 run 期望由 128 tile 几何独立推出并对应规格「仅处理相交分块」，回退节拍与基线未置位期望对应规格「扩展不可用时回退整屏差量且保持原节拍」，像素逐字节断言未改动，非把旧预期就地改成当前实现输出。回退用例真实触达生产路径：`damage_available=False` 时断言全屏读计数增长、基线永不置位且节拍保持 `1/25` 秒（`tests/unit/test_t0390_damage_capture.py:199-219` 对应 `guest_daemon.py:1459-1460,1513-1515`），静止用例同时断言 DAMAGE 存活时节拍为 0（`:111`）。
- 本轮新发现：2 条，均为 minor（t0390_test_f0007、t0390_test_f0008）
- 未进表的提示：运行期 poll 返回空的清基线分支（`guest_daemon.py:1479-1481`）无由有效翻转不可用的用例，但回退主路径已由从启动不可用用例覆盖且节拍由 `damage_available` 动态门控，像素走全帧，无可观测验收影响；基线代次防竞态（`guest_daemon.py:1454-1460`）无在途重置模拟用例，代码核查成立，不另立项。危险模式复扫无发现：无跳过、独占、恒真或注释掉断言，`# type: ignore[assignment]`（`tests/unit/test_t0390_damage_capture.py:73`）仅对应 fake reader 注入，`# noqa: SLF001` 仅对应被测私有生产方法调用，均不抑制断言；冻结脚本整帧计数只比 RGB 三字节（`supp_freeze.py:85-87`），alpha 一致性由单测逐字节相等覆盖。生产触达复核成立：fake 仅替换 X11 reader 系统边界，被测的 tick、tile 展开、run 分组、分块比对与编解码均为生产实现，参考帧独立维护逐字节比对。
- 总体判断：前轮 6 条 minor 中 4 条已消除、2 条收窄为接线与证据敏感度残余，本轮无 critical / important，全部 AC 打勾由单测与黑盒证据真实支撑，可 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。静止用例 5 拍断言零新增帧、零读屏且 Subtract 零次、存活节拍为 0（`tests/unit/test_t0390_damage_capture.py:97-111`），生产空事件于读屏前返回（`guest_daemon.py:1488-1489`），E2E static 三窗读回与帧数均为 0 佐证。
- AC-0002：TICK-VALID，re_verified。小区域单 tile、跨块两行 run、多矩形三分离 run 均精确断言读回范围且整帧与独立参考逐字节相等（`tests/unit/test_t0390_damage_capture.py:114-150,222-235`），E2E small 每秒 1.30MB 与两行 run 每帧 256KB、5 次每秒互证。
- AC-0003：TICK-VALID，re_verified。读中再脏次拍收敛并归零（`tests/unit/test_t0390_damage_capture.py:158-179`）、关到开全帧（`:182-196`）、已启用直调重置全帧（`:238-254`），处理路径代码经核查正确但接线残余见 t0390_test_f0007，spike 第一轮日志 unmap/remap 行与第二轮读中再脏行互证遮挡恢复与不漏最终状态。
- AC-0004：TICK-VALID，trust_prior。依赖 `baseline.json`、`final.json`、`supplementary_pixel.json`、`supplementary_freeze.json` 与 `evidence.md`，复算 guest 进程 CPU 中位降 93.7%、small 读回降 99.0%、motion 中位帧率 14.8 对基线 15.37 为 96.3% 且冻结后不一致像素 0，部署容器原始采样未重跑，guest 口径与基线单窗边界已在证据中明示，冻结敏感度残余见 t0390_test_f0008。

coverage = 3 / 4

verdict: PASS
