# Task review t0392（reviewer_focus: 测试）

- task：`t0392_damage_capture_review_followups`
- spec：`docs/tasks/t0392_damage_capture_review_followups/task.md`
- diff_anchor：`e98234bd3ce5bb9f3dd8bf2c24c1bd20d8198026`
- target：`git diff e98234bd3ce5bb9f3dd8bf2c24c1bd20d8198026`
- round：1
- reviewed_at：2026-12-14T21:47:44+08:00

reviewed_scope: f8a1f2fc025e679c

## Findings

### t0392_test_f0001 - handler 用例未断言重构像素等于参考帧

- 严重度：minor
- 锚点：AC-0001 像素条款（断言完整性缺口，非假行为）
- 位置：`tests/unit/test_t0390_damage_capture.py:337-338` `test_handler_request_keyframe_while_enabled_emits_full_frame`
- 问题：该用例真实经 `_handle_client` 路径——socketpair 上起 `daemon._handle_client`（307 行）、`backend.request_keyframe` 发命令（335 行），非直调 `_reset_baseline`，且启用静止后断言下一帧 tile 面积和等于 `W*H`（338 行）；但未做 `_apply` 后与 `reader.frame` 的像素比较，面积和相等不能排除 tile 重叠/缺漏与载荷错误。像素条款由同文件未改动的直调用例（241-257 行）经同一合成路径组合覆盖，故不阻断。
- 建议：对 handler 帧 `_apply` 到 screen 并断言 `bytes(screen)==bytes(reader.frame)`，或断言 tile 坐标集合无重叠全覆盖。

### t0392_test_f0002 - 竞态用例未断言在途拍帧内容

- 严重度：minor
- 锚点：AC-0002 后半条款（完整首帧内容断言缺失）
- 位置：`tests/unit/test_t0390_damage_capture.py:278-286` `test_reset_during_full_tick_never_marks_baseline_valid`
- 问题：注入点真实命中代次窗口——`on_capture` 在 `capture_rgba` 内触发（53-56 行、271-275 行），位于代次快照 `src/backend/cbrowser/next_core/guest_daemon.py:1722-1723` 与锁内检查置位（1729-1731 行）之间，断言该拍后 `valid is False`、下一拍 `full_reads+1` 后转 `True`，非恒真（独立直调通过，探针在途帧面积 262144）；但在途 `pkt` 仅断言非空（278 行）、下一拍返回值被丢弃且注释承认不发帧（282-283 行），未断言在途帧全覆盖/像素，与上下文策略「下一拍全帧」字面不符。完整帧由在途拍发出、下一拍全读后转有效，核心恢复行为已锁住，故不阻断。
- 建议：对在途 `pkt` 断言面积等于 `W*H` 且 `_apply` 像素等于参考帧；下一拍显式断言返回值与 `valid` 的预期。

## 结论

- 改测方向复核：无。测试 diff 仅新增用例与钩子，既有断言零修改、零删除。
- 本轮新发现：2 条（均为 minor，无 critical/important）
- 未进表的提示：竞态钩子验证快照至检查窗口，检查与置位微窗口的锁原子性依上下文「有意不测」真实并发时序、由代码静态审查覆盖；`smoke.log` 本身只支撑静态零读屏与小/动场景读回量，tile 精度、读中再脏与不可用回退由未改断言的既有用例支撑。危险模式扫描未见恒真断言、删/反转 expect、`.skip`/`.only`、条件跳过、阈值掩盖。
- 总体判断：三条 AC 均有真实可信测试与实景证据支撑，两条 minor 为断言完整性建议，不阻断 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。handler 用例经真实 `_handle_client` 路径断言下一帧全覆盖，像素条款由未改动的直调用例同路径组合覆盖，独立直调该文件 10 用例全过。
- AC-0002：TICK-VALID，re_verified。`on_capture` 注入命中代次快照至锁内检查置位窗口，断言 `valid` 先为 False、下一拍全读后转 True，独立直调通过且探针在途帧全覆盖。
- AC-0003：TICK-VALID，re_verified。既有 t0390 断言在 diff 中零修改/零删除且 10 用例独立直调全过，`.scratch/e2e_t0392/smoke.log` 静态 0、小场景 0.157 次全屏读回/秒、motion 15.17 帧/秒与 progress 黑盒记录一致。

coverage = 3 / 3

verdict: PASS
