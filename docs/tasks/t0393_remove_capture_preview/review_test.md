# Task review t0393（reviewer_focus: 测试）

- task：`t0393_remove_capture_preview`
- spec：`docs/tasks/t0393_remove_capture_preview/task.md`
- diff_anchor：`5fe64b2c675c68b68500e73c90ee84a2a0dd5bde`
- target：`git diff 5fe64b2c675c68b68500e73c90ee84a2a0dd5bde`
- round：2
- reviewed_at：2026-12-14T22:27:02+08:00

reviewed_scope: d08162334337d74a

## Round 2 (2026-12-14T22:27:02+08:00)

reviewed_scope: d08162334337d74a

## Findings

### t0393_test_f0005 - 表单提交缺席循环未含 capture_preview，载荷键删除无直接断言

- 严重度：minor
- 锚点：AC-0001
- 位置：`src/frontend/src/features/profiles/ProfileForm.test.tsx:223-240`
- 问题：Round 1 建议把 `capture_preview` 加入已删字段缺席循环未落实：提交断言仍为 `toMatchObject` 子集匹配（:223-229），缺席循环（:230-240）只列 humanize 等七键。开关标签缺席已有断言（:470）、`ProfileFormValues` 生成类型亦已无该字段，故现行回归路径可被标签与类型检查捕获，仅 `Object.assign` 式静默附加键（`ProfileForm.tsx:314-315` 的既存写法）可绕过本用例；不构成 AC-0001 完全无测，按覆盖规则记 minor。
- 建议：缺席循环数组补 `"capture_preview"` 一键。

## 结论

- 前轮 finding 复核：`t0393_test_f0001` 已消除——`tests/integration/test_t131_static_cache_identity_and_restart.py:277` 恢复 profile 级 `capture_preview: True`、:300 恢复 runtime 级非空 `preview_captured_at` 时间戳，WAL 档案由该字典派生（:323-333），:349-350 断言两键 `hasattr` 为假、:359-360 断言持久化与导出文档双键 `NotIn`，旧夹具直接复现成立。`t0393_test_f0002` 主体已消除——新增 `tests/integration/test_t0393_preview_retirement.py` 以已登录会话断言 POST preview 为 404（:82-89；旧实现对停机环境走 409，具鉴别力）、详情与 collection 序列化双键缺席（:70-80），并以 coordinator 类 `hasattr` 锁定（:49-50；GET 404 单看在停机无快照下旧媒体路由亦可达，但与 POST 及 hasattr 合并后对整链恢复具鉴别力）；CLI `profiles preview` 解析拒绝（`tests/unit/test_cbrowser_agent_unified_cli.py:534-538`，argparse `SystemExit` 非零）；前端卡片运行态（默认夹具 p1 running，`EnvironmentListPage.test.tsx:615`）断言预览按钮与预览容器缺席（:940-941）、表单预览开关标签缺席（`ProfileForm.test.tsx:470`）；仅载荷缺席循环一项未补，记 f0005 minor。`t0393_test_f0003` 已消除——t120 revoked 会话样例路径改为存活 artifacts 端点（`tests/integration/test_t120_asgi_persistent_sessions.py:438`，路由见 `asgi_app.py` artifacts 分支）；SSE 测试文件更名为 `src/frontend/src/shared/api/sse.event_typed.test.ts`，未知载荷事件改 `future_event`（:16-20）；t0391 docstring 同步删除 preview 恢复表述（:3-4）、用例更名 `test_guest_cdp_open_send_restore_failure_refused`（:513）。`t0393_test_f0004` 已消除——`tests/e2e/test_clean_slate_container_e2e.py:476-478` 第二阶段断言 `request_keyframe` 回执为真，随后仍等待 CBSF 帧断言 `tiles>0`（:479-481）。
- 改测方向复核：无迁就实现的改测。相对 Round 2 版本，本轮测试改动为纯新增强化：叠加退出用例原序列断言不变、仅追加前后快照；新增上传在途门控用例以事件确定性时序（body 接收阻塞期间断言在途为 1 且不遮蔽，释放后计数归零且遮蔽，`tests/unit/test_t0391_background_rendering.py:676-698`，对应生产增量在读 body 之前 `asgi_app.py:333,343`）与三路径失败拒绝用例均为 AC 要求行为而非实现输出回填，删对应守卫即红。危险模式扫描未见恒真断言、`.skip`/`.only`、注释掉的断言或删 expect；`# type: ignore` 仍为带错误码的窄范围 fake 注入点；mock 仅置换 X11 reader、CDP ws 解析/打开与 Docker backend 记录边界，真实 daemon、socketpair、`_pump_uds` 与 ASGI 路由均被触达；上传门控与未知态两处直调私有 `_sync_background_rendering`（`:691,697`、`:343-346`）有正当性（公开 `evaluate_idle_sleep` 路径的 uploads 字段级门控另有 `:289-303` 覆盖）。
- 本轮新发现：1 条（minor）
- 未进表的提示：`tests/integration/test_t120_asci_persistent_sessions.py:2` docstring 仍含 Preview 一词，纯措辞残留，不影响样本语义；AC-0003 全量通过依赖实施侧记录（`docs/tasks/t0393_remove_capture_preview/progress.md:63-64` 的 736 passed、前端 829 passed、E2E 13 passed 与 `.scratch/e2e_t0393/e2e_summary.txt:1-4` 结论摘要，无原始日志或截图），reviewer 按只读边界未重跑，以 trust_prior 披露；`src/frontend/dist` 为 gitignored 本地构建不计。
- 总体判断：前轮 2 条 important 与 2 条 minor 均经 diff 核实消除，仅剩 f0005 minor，全部 AC 打勾成立，PASS。
- 系统性 follow-up：无（f0005 为 task 内 minor，按规则记遗留处置）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`EnvironmentListPage.test.tsx:940-941` 运行卡片预览按钮与预览容器缺席、`ProfileForm.test.tsx:470` 预览开关标签缺席，生成类型已无 `capture_preview`；载荷循环残缺见 f0005。
- AC-0002：TICK-VALID，re_verified。已登录 POST preview 404 与双键序列化缺席锁定于 `test_t0393_preview_retirement.py:70-89`，CLI 子命令解析非零退出锁定于 `test_cbrowser_agent_unified_cli.py:534-538`。
- AC-0003：TICK-VALID，trust_prior。静态复核通用断言保留且 clean_slate 第二阶段 keyframe 回执已断言（`test_clean_slate_container_e2e.py:476-481`）；全量绿依赖 `progress.md:63-64` 与 e2e_summary 的 13 passed 自述，reviewer 未重跑。
- AC-0004：TICK-VALID，re_verified。grep 确认 `src`/`tests` 中仅剩 intentional 的旧夹具与退役否定断言字符串（`test_t131...:277,300,349-360`、`test_t0393_preview_retirement.py:49-80`），`docs/specs/profile_preview.md:3` status 已 retired。
- AC-0005：TICK-VALID，re_verified。`test_t131...:277,300` 旧双键夹具经 checkpoint 与派生 WAL 载入，:349-360 断言丢弃且持久化、导出文档双键缺席。

coverage = 4 / 5

verdict: PASS
