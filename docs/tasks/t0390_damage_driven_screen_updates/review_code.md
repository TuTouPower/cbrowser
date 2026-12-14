# Task review t0390（reviewer_focus: 代码）

- task：`t0390_damage_driven_screen_updates`
- spec：`docs/tasks/t0390_damage_driven_screen_updates/task.md`
- diff_anchor：`788fc1455580552dc55073a9cb20d296323c49b0`
- target：`git diff 788fc1455580552dc55073a9cb20d296323c49b0`
- round：2
- reviewed_at：2026-12-14T19:36:07+08:00

reviewed_scope: 4c01808078f557a0

## Round 2 (2026-12-14T19:36:07+08:00)

reviewed_scope: 4c01808078f557a0

## Findings

### t0390_code_f0005 - 基线代次检查与置位非原子，重置恰落窗口间仍可误置 valid

- 严重度：minor
- 锚点：AC-0003「静止时新增查看器…无需等待下一次页面变化即可恢复完整画面」（f0003 残余窄窗口）
- 位置：`src/backend/cbrowser/next_core/guest_daemon.py:1453-1461`、`src/backend/cbrowser/next_core/guest_daemon.py:1442-1445`
- 问题：代次门控已拦下读屏期间绝大部分重置（脚本复验：拍内调用 `_reset_baseline` 后 `valid=False`），但 `generation == self._baseline_generation` 求值（1459）到 `_damage_baseline_valid = True`（1460）非原子，含 `damage_available` 属性求值；事件循环线程的重置（1621 新连接、1842 关键帧）若恰落两步之间，结果仍为 valid=True 且 CRC 已清，静止新查看者等不到完整首帧。窗口由读屏耗时收窄至字节码间隔，仍属 f0003 同场景残余。
- 建议：同一把锁内完成代次检查与置位，`_reset_baseline` 持锁递增代次；或置位后复核代次并回清。

### t0390_code_f0006 - \_capture_tick 圈复杂度手算仍为 15，达 minor 阈值

- 严重度：minor
- 锚点：代码质量（圈复杂度）。手算 McCabe 15（基数 1 + if/for/三元 12 + 短路 `or` 2），≥15 且为本 task 新建函数。
- 位置：`src/backend/cbrowser/next_core/guest_daemon.py:1463-1507`
- 问题：`_damage_tiles`（202-215）、`_tile_run_rects`（218-239）抽取后函数降至 45 行，Round 1 约 16-19 的分支降至 15，但 poll/subtract 再 drain、回退、过半决策、区域读回、帧合成仍挤在一拍内，两处短路或（1476、1486）计入后恰达阈值，后续在时序上动刀易漏一支。
- 建议：抽「poll → Subtract → 再 drain」收集阶段为私有方法，主流程只保留回退决策与合成骨架。

## 结论

- 前轮 finding 复核（Round 2）：f0001 已消除——基线置位（1459）与节拍（1513-1515）同以 `damage_available` 为准，poll 返回 None 清基线并走全屏拍（1479-1481），脚本以不可用 reader 与运行期失效两路复验 `valid=False`、`pacing=0.04`；f0002 已消除——按行连续 tile run 多区读回（1501-1503），纯函数脚本复验分散/边缘/越界/负坐标与部分边 tile 覆盖恰为受影响集合，单测 146、235 行精确 run 断言；f0003 修不彻底——代次门控拦下读屏全程重置，残余检查-置位窄窗口见 f0005；f0004 部分消除——纯函数已抽、行数下降，残余 CC=15 见 f0006。
- 本轮新发现：2 条，均为 minor。安全/契约·Breaking/性能/健壮性视角已扫：无新输入面、协议与 CLI 未变，poll/subtract 失败降级有日志，区域读回有过半全帧界（1920×1080 最坏 67 tile），未另立项。
- 未进表的提示：文件过大：`src/backend/cbrowser/next_core/guest_daemon.py` 1999 行（≥800 阈值且本 task 净增 253 行，按降级规则只提示）；`poll_damage_rects` 40ms 收集窗为既定合并设计，motion 证据 96.3% 不另立项；XGetImage 失败异常穿透终止采集循环为既有语义，本 diff 未改变。
- 总体判断：f0001 important 已消除，本轮无未解决 critical/important，仅 2 条 minor。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。空 rects 于分块比较前返回 None（`guest_daemon.py:1488-1489`），单测 `tests/unit/test_t0390_damage_capture.py:97` 五拍断言零全屏/零区域读且 subtract 零次，e2e static 三窗读回与帧数均为 0（`.scratch/e2e_t0390/final.json`）。
- AC-0002：TICK-VALID，re_verified。tile 并集经 `_damage_tiles`/`_tile_run_rects` 按行 run 读回且仅比对受影响分块（`guest_daemon.py:1491-1503`），单测 128 行精确单 tile、146 行边缘与多矩形三 run、235 行跨块双 run 且整帧像素等于参考。
- AC-0003：TICK-VALID，re_verified。poll→Subtract→再 drain→读屏时序（`guest_daemon.py:1478-1503`）保证读中再脏次拍接续，单测 158 行收敛；三处重置入口统一走 `_reset_baseline`（1450、1621、1842），单测 238 行已启用静止显式关键帧全帧，代次门控脚本复验在途重置不误置 valid（残余窄窗口见 f0005，minor 不阻断本条判定）。
- AC-0004：TICK-VALID，trust_prior。依赖 `.scratch/e2e_t0390/baseline.json`、`final.json`、`supplementary_pixel.json`、`supplementary_freeze.json` 实测证据（部署态不重跑）：reviewer 复算 static CPU 中位数 1.94% 对基线 30.84%（降 93.7%）、small 读回中位 1.30MB/s 对 128.58MB/s（降 99.0%）、motion 中位 14.8 帧/秒对基线 15.37（96.3%）、停止冻结后整帧不一致像素 0，均达标。

coverage = 3 / 4

verdict: PASS
