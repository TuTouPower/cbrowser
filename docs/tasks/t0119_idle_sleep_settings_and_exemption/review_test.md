# Task review t119（reviewer_focus: 测试）

- task：`t119_idle_sleep_settings_and_exemption`
- spec：`docs/tasks/t119_idle_sleep_settings_and_exemption/task.md`
- diff_anchor：`5641ac3c3e2d1797c5481aeadfa9d7903714e0d2`
- target：`git diff 5641ac3c3e2d1797c5481aeadfa9d7903714e0d2`
- round：1
- reviewed_at：2026-12-03T16:18:33+08:00

reviewed_scope: 90fae63adbde7d91

## Findings

### t0119_test_f0001 - 真容器 E2E 未实跑且 `test_t119_idle_sleep_settings_and_profile_exemption_e2e` 存在时序假绿与覆盖缺口

- 严重度：important
- 锚点：AC-0003、AC-0005（及 AC-0002 浏览器刷新回显腿）；失败场景：即使单环境 `disable_idle_sleep` 豁免或实时状态同步失效，该 E2E 用例仍可能在豁免环境尚未满 60 秒零消费者空闲阈值时假绿通过，且当前仓库证据显示真实容器 E2E 套件从未执行。
- 位置：`tests/e2e/test_t113_lifecycle_e2e.py:620-681`、`.scratch/gate_evidence/manifest.json`、`tests/e2e/test_t117_media_topology_recovery_e2e.py:338-383`
- 问题：
    1. **时序假绿**：`tests/e2e/test_t113_lifecycle_e2e.py:620-623` 同时将 `exempt_id` 与 `normal_id` 等到 `observed="running"`（记为 `t0`）。`normal_id` 无消费者自 `t0` 起计满 60 秒；而 `exempt_id` 在 `640-643` 行打开 Viewer 并等待 WebRTC 首帧后才 `await page.close()`（耗时约 10–25 秒），随后 `644-650` 行等待 Stream 回收，其零消费者空闲起点明显晚于 `normal_id`。`666-672` 行等 `normal_id` 休眠后，`676` 行仅 `await asyncio.sleep(5.0)` 即断言 `exempt_id` 仍在运行，此时 `exempt_id` 的实际零消费者空闲时长仅约 40–55 秒（未满 60 秒最小阈值），即使 `disable_idle_sleep` 完全失效也不会在该时刻触发停机。
    2. **E2E 行为缺口**：函数 docstring 声明覆盖 `Stream/throttling independence`，但 `639-681` 行既未像 `test_t113_ac005_ac008_idle_sleep_and_automation_wake_e2e:478-503` 那样验证豁免环境在无消费者下的后台 CPU 降频，也未在 Stream 回收且跨过完整 60 秒空闲窗口后再次打开 Viewer 验证「容器在豁免期间持续保持可按需重新恢复推流的运行态」（AC-0005）。
    3. **E2E 未执行**：`task.md` 可测试性声明为「全部 AC 可自动测试」，测试策略明确要求在 `CBROWSER_RUN_E2E=1` 下执行升级后的 `tests/e2e/test_t113_lifecycle_e2e.py` 与 `tests/e2e/test_t117_media_topology_recovery_e2e.py`（`docs/blueprint/testing.md:607` 亦已记录为实测），但 `.scratch/gate_evidence/manifest.json` 仅包含 9 个非 E2E suite（`image_identity: {}`），无任何 `e2e` 执行日志或结果证据。
- 建议：调整 `test_t119_idle_sleep_settings_and_profile_exemption_e2e` 时序，自 `exempt_id` 关闭 Viewer 且 Stream 回收完成时刻起算并等待超过 65 秒（或先完成 `exempt_id` Viewer 打开/关闭与 Stream 回收后再等待 `normal_id` 休眠并确保 `exempt_id` 累积空闲 > 65 秒），在豁免满窗后重连 Viewer 校验解码首帧与后台降频，并在 `CBROWSER_RUN_E2E=1` 下实跑 `tests/e2e/test_t113_lifecycle_e2e.py` 与 `tests/e2e/test_t117_media_topology_recovery_e2e.py` 留存证据。

### t0119_test_f0002 - 调度侧单测 mock 掉待测类自身方法 `sync_consumer_browser_state` 且未验证豁免期间推流按需恢复

- 严重度：important
- 锚点：AC-0005（并命中危险模式「mock 误用：mock 自己的类方法并测 mock 存在而非真实行为」）；失败场景：若 `SupervisorCore.sync_consumer_browser_state` 在全局禁用或单环境豁免下错误跳过降频、发送 `active=True`，或 `ensure_stream_for_consumer` 在豁免期间无法恢复已被回收的 Stream，当前单测均会全部通过。
- 位置：`tests/unit/test_t119_idle_sleep_behavior_and_contracts.py:107-108,256,285-321`
- 问题：
    1. `_supervisor_core()` 在第 `108` 行直接覆盖了待测类 `SupervisorCore` 自身的生产方法 `core.sync_consumer_browser_state = AsyncMock()`，随后第 `256` 行仅断言 `core.sync_consumer_browser_state.assert_awaited()`；未像 `tests/unit/test_t113_consumer_interest.py:308` 那样仅在系统 UDS 边界注入假 `_agent_uds_client` 来让真实的 `sync_consumer_browser_state` 执行并校验下发 `{"action": "consumer_state", "params": {"active": False}}`。同时第 `107` 行的 `resource_monitor.sample` 也未断言收到的 `ProfileResourceTarget.visible_for_target` 为 `False`。
    2. 在单环境豁免用例 `test_per_profile_exemption_and_dynamic_minutes_and_race_abort`（`285-321` 行）中，完全未对豁免环境 `p1` 的后台降频调用做任何断言。
    3. 两个单测均未在 Stream 空闲回收（`stream_container_id is None`）之后，在全局关闭或单环境豁免状态下再次触发 `handle_consumer_demand` / `ensure_stream_for_consumer`，未能验证 AC-0005「在豁免或关闭全局休眠期间持续保持可按需重新恢复推流的运行态」。
- 建议：保留真实的 `SupervisorCore.sync_consumer_browser_state`，改为在 `_agent_uds_client` 边界注入记录请求的测试替身并验证全局关闭与单环境豁免下均真实发送 `consumer_state(active=False)` 及 `visible_for_target=False`；补充 Stream 回收后仍可按需重建推流的单元测试。

### t0119_test_f0003 - `IdleSleepSettings.test.tsx` 以 `open={true}` 原地 `rerender` 冒充弹窗关闭重开，且未验证 `SettingsPage` 共享渲染

- 严重度：important
- 锚点：AC-0002；失败场景：若关闭重开设置弹窗卸载重挂或页面刷新重新请求服务端后未能回显保存的 `idle_sleep_minutes`，或 `SettingsPage` 未正确挂载共享空闲休眠设置区块，前端 Vitest 仍全绿通过。
- 位置：`src/frontend/src/features/settings/IdleSleepSettings.test.tsx:519-533`、`src/frontend/src/features/settings/SettingsPage.test.tsx:27-99`
- 问题：
    1. `IdleSleepSettings.test.tsx:512-532` 注释声称验证保存后重开回显（`re-renders cleanly on reopen`），但 `rerender` 保持 `open={true}` 且复用同一个 `queryClient`。对照 `src/frontend/src/shared/ui/Dialog.tsx:35-63`，Radix Dialog 仅在 `open` 切为 `false` 时卸载弹窗内容；原 `IdleSleepSettingsSection` 实例和本地 `minutesDraft` 状态从未卸载重取。同时测试未以全新 `QueryClient` 挂载模拟页面刷新向 `settings.get()` 取值回显。
    2. `src/frontend/src/features/settings/SettingsPage.tsx:144-149` 复用了 `<IdleSleepSettingsSection />`，但 `SettingsPage.test.tsx` 仅给测试夹具补齐了 `settings` 方法以通过类型检查，从未断言 `SettingsPage` 渲染或可操作空闲休眠开关与分钟数输入。
- 建议：在 `IdleSleepSettings.test.tsx` 中先以 `open={false}` 关闭弹窗并确认 `settings-idle-sleep` 卸载后再以 `open={true}` 重开，并增加独立 `QueryClient` 重新挂载用例验证刷新回显；同时补充 `SettingsPage` 渲染与更新空闲休眠设置的组件测试。

### t0119_test_f0004 - 前端环境表单测试未验证运行中环境修改豁免后无「应用并重启」提示、重开回显与中英文 30 秒/降频说明文案

- 严重度：important
- 锚点：AC-0004；失败场景：若运行中环境修改 `disable_idle_sleep` 后界面错误展示 `profile-apply-pending`（「应用并重启」提示）、表单重开未回显 `checked` 状态、或高级设置折叠区缺失中文标签及 30 秒推流回收与后台降频的中英文说明文案，当前全部自动化测试均不会报错。
- 位置：`src/frontend/src/features/profiles/ProfileForm.test.tsx:251-267`、`src/frontend/src/features/profiles/ProfileForm.t058.test.tsx:221-237`、`src/frontend/src/features/profiles/ConfigTab.test.tsx:243-273`、`src/frontend/src/features/profiles/ProfileEditDialog.test.tsx:144-173`
- 问题：
    1. 现有新增测试仅在独立 `<ProfileForm />` 上使用英文标签验证勾选与 `onSubmit` 载荷，未覆盖 AC-0004 明确要求的三大界面场景闭环：`ProfileCreateDialog` 新建勾选提交、`ProfileEditDialog` 仅改该项增量提交并重新打开回显 `checked`、以及 `ConfigTab`/`ProfileDetailPage` 在**运行中环境**（`observed_state="running"`, `config_pending=false`）保存 `disable_idle_sleep` 后界面回显且不出现 `profile-apply-pending`（「需要应用并重启」提示）。
    2. `ConfigTab.test.tsx` 与 `ProfileEditDialog.test.tsx` 未对 `disable_idle_sleep` 做任何测试；全仓亦无测试断言中文标签「不要自动休眠」以及 `formDisableIdleSleepHelp` 中英文说明文案（明确说明仍保留 30 秒推流回收与后台降频）呈现在 `profile-form-advanced` 折叠区内。
- 建议：在 `ProfileForm.test.tsx` 补充高级设置折叠区内中英文开关与帮助文案（含 30 秒推流回收与后台降频关键词）及 `initial` 回显断言；在 `ProfileCreateDialog.test.tsx`、`ProfileEditDialog.test.tsx` 与 `ConfigTab.test.tsx` 中补齐新建提交、仅改该项增量编辑重开回显、以及运行中环境保存后 `profile-apply-pending` 保持不显示的断言。

### t0119_test_f0005 - `test_t119_idle_sleep_behavior_and_contracts.py` 部分边界断言未闭合且在生产对象挂临时属性

- 严重度：minor
- 锚点：AC-0003、AC-0005、AC-0006
- 位置：`tests/unit/test_t119_idle_sleep_behavior_and_contracts.py:109,140-197,228-231,322-343`
- 问题：
    1. `228-231` 行测试 `api_epoch` 变更时仅断言 `cache.authoritative() is False`，未断言 `cache.idle_sleep_policy is None` 及随后拉取新 epoch 快照 `sync_now()` 后恢复收敛（`SupervisorStateCache.sync_now` 中 `epoch_changed` 分支未被测试触达）。
    2. `322-333` 行仅验证了动态**调小**等待分钟数（`5 -> 2`），未验证**调大**分钟数（如 `1 -> 5`）推迟停机；且第 `335` 行注释声明 `does NOT sleep at t=369`，但代码第 `343` 行仅检查 `_idle_since["p1"] == 250.0` 就跳走，未推进时钟到 `369.0` 与 `371.0` 完整走完不误停与恢复后休眠。
    3. `109, 255, 320` 行向 `core` 动态挂载测试属性 `core._stream_cleanups = docker_calls  # type: ignore[attr-defined]`（经核对 4 处 `# type: ignore` 仅用于单测桩类型标注，未静默错误或降低覆盖），改为从 `_supervisor_core()` 直接返回 `docker_calls` 更干净；此外 `140-197` 行迁移测试未插入 `profile_config_versions` 行直接通过 `ProfileRepository` 读回历史快照（该点已有 `tests/unit/test_t089_wrapped_snapshot_migration.py` 升至 `a11900230001` 覆盖部分读取）。
- 建议：补全 `epoch` 切换后 `sync_now()` 恢复、调大 `minutes` 动态重估、取消豁免后步进时钟到阈值前后断言，并由 `_supervisor_core()` 直接返回 `docker_calls`。

### t0119_test_f0006 - Settings API 跨源 403、422 后零破坏显式读回与已停止环境修改等边缘用例可补充

- 严重度：minor
- 锚点：AC-0001、AC-0003、AC-0006
- 位置：`tests/integration/test_t119_idle_sleep_settings_api.py:71-109,193-269`、`src/frontend/src/features/settings/IdleSleepSettings.test.tsx:500-511`、`src/frontend/src/features/settings/SettingsPage.test.tsx:186-245`、`tests/unit/test_t118_deployment_contract.py:116-126`
- 问题：
    1. `test_t119_idle_sleep_settings_api.py:71-78` 仅测了缺失 CSRF 的 403，未显式发送伪造 `Origin` 请求验证跨源 403；`94-109` 行 422 循环之后未紧跟一次 `GET /api/v1/settings` 显式校验默认值未被任何畸形请求破坏；`193-269` 行仅测试了模拟运行中环境修改 `disable_idle_sleep`，未测创建时显式传 `disable_idle_sleep=True` 与修改已停止环境的 `disable_idle_sleep`。
    2. `IdleSleepSettings.test.tsx:500` 注释写了 `(0 / 1441 / decimal)` 但未传入小数 `"1.5"` 或空串 `""`，也未测在输入框改写未保存数值后关闭再开启开关仍保留新输入值及接口失败提示；`SettingsPage.test.tsx:186-245` 第三个 `describe` 块构造的 mock client 遗漏 `settings` 属性（依赖 React Query 吞错渲染错误横幅）。
    3. 环境变量退役单测未显式在 `os.environ` 设置 `CBROWSER_IDLE_SLEEP=0` / `CBROWSER_IDLE_SLEEP_THRESHOLD=5` 后验证 `SupervisorCore` 完全忽略旧环境变量。
- 建议：按上述边界补充对应细粒度断言。

## 结论

- 改测方向复核：未发现「让断言迁就当前实现」的改测。`tests/integration/test_t074_settings_api.py` 整体删除了因响应扩展为 4 键而失效的 3 条旧精确字典断言并加注迁移说明，等价与扩展断言已完整迁入 `tests/integration/test_t119_idle_sleep_settings_api.py`；`tests/unit/test_t118_deployment_contract.py` 与 `tests/unit/test_t027_release_controller.py` 删除已退役的 `CBROWSER_IDLE_SLEEP*` 断言并由 `test_t119_idle_sleep_behavior_and_contracts.py` 反向断言彻底移除；其余迁移与协议测试（`test_t056` / `test_t058` / `test_t069` / `test_t083` / `test_t089` / `test_t104` / `test_t105`）及前端类型夹具增量均对应合法契约扩展；`tests/e2e/test_t113_lifecycle_e2e.py` 与 `tests/e2e/test_t117_media_topology_recovery_e2e.py` 放大轮询 timeout 至 90 秒系因最小配置粒度的 1 分钟（60 秒）阈值合法所需，而非掩盖性能退化。
- 本轮新发现：6 条（critical 0，important 4，minor 2）
- 未进表的提示：1) `.repo_template/tests -m contract`（393 passed, 1 skipped）、关键后端单元/集成集合（179 passed）、前端 `test:types` + Vitest 93 文件 791 用例、`design:lint`（118 源文件 clean）、`design:check`、`check:api` 及 `scripts/export_state_protocol.py --check` 本轮均已独立重跑通过；2) `.scratch/images.json` 显示 7 份运行时镜像已于本地构建，但 `.scratch/gate_evidence/manifest.json` 未运行 `CBROWSER_RUN_E2E=1` 且 `docs/blueprint/testing.md:607` 已提前写入真实容器实测结论，需在补跑真容器 E2E 后统一对齐事实与收尾记录。
- 总体判断：存在 4 个 `important` 阻断项（真容器 E2E 未实跑且新增豁免 E2E 用例存在时序假绿、调度单测 mock 掉 `sync_consumer_browser_state` 本身、设置弹窗重开测试未卸载重挂、前端环境表单缺少运行中无「应用并重启」与说明文案/回显闭环测试），判定为 FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑 `tests/integration/test_t119_idle_sleep_settings_api.py`、`tests/integration/test_t074_settings_api.py` 与 `tests/unit/test_t119_idle_sleep_behavior_and_contracts.py` 均通过，真实 FastAPI + SQLite 验证了默认返回、单独/组合更新保留 `theme`/`locale`、跨重启持久化、401/403 鉴权与 422 `ErrorResponse` 拒绝及历史库缺省回退。
- AC-0002：TICK-VOID，re_verified。虽 `design:lint`/`design:check`、词典键对齐与 Vitest 已重跑通过，但 `IdleSleepSettings.test.tsx:519-532` 以 `open={true}` 原地 `rerender` 冒充弹窗关闭重开、未做 `SettingsPage` 共享渲染验证，且覆盖真实浏览器刷新回显的 E2E 未执行。
- AC-0003：TICK-VOID，re_verified。API 集成测试验证了不生成配置快照、不递增 `current_config_version`、`config_pending=false`、推进 `state_revision` 与推送 `StateChangeNotice`，但验证「不重启或中断运行中真实浏览器实例」的 `CBROWSER_RUN_E2E=1` 测试未实跑，且 `SupervisorStateCache` 跨 epoch 恢复快照测试未闭环。
- AC-0004：TICK-VOID，re_verified。`ProfileForm.test.tsx` 与 `ProfileForm.t058.test.tsx` 仅验证了独立英文表单的勾选与 `onSubmit` 载荷，缺失新建/编辑弹窗与详情配置页的保存重开回显、运行中环境修改后不出现「应用并重启」提示以及中英文 30 秒推流回收与后台降频说明文案测试。
- AC-0005：TICK-VOID，re_verified。`tests/unit/test_t119_idle_sleep_behavior_and_contracts.py` 直接 mock 掉 `SupervisorCore.sync_consumer_browser_state` 且未测豁免期间推流回收后按需恢复，同时 `test_t119_idle_sleep_settings_and_profile_exemption_e2e` 存在 40–55 秒不足 60 秒阈值的时序假绿缺陷且 E2E 未执行。
- AC-0006：TICK-VALID，re_verified。重跑 `test_deployment_and_runtime_tuning_retire_idle_sleep_env_vars`、`test_t118_deployment_contract.py`、`test_t027_release_controller.py`、迁移序列测试（`0023` 与 `test_t056`/`test_t089`）、`test_a16_protocol_drift.py`、`scripts/export_state_protocol.py --check`、`npm run check:api` 及 `.scratch/gate_evidence/manifest.json` 的 `frontend_build` 证据全部通过且无漂移。

coverage = 6 / 6

verdict: FAIL

## Round 2 (2026-12-03T17:36:30+08:00)

- round：2
- reviewed_at：2026-12-03T17:36:30+08:00
- diff_anchor：5641ac3c3e2d1797c5481aeadfa9d7903714e0d2
- target：git diff 5641ac3c3e2d1797c5481aeadfa9d7903714e0d2

reviewed_scope: 97de8a16859c0bb8

### 本轮 Findings

无新增 finding（0 条）。

### 结论

- 前轮 finding 复核：
    - `t0119_test_f0001`：**已消除**。`tests/e2e/test_t113_lifecycle_e2e.py:640-724` 已调整为先在豁免环境打开并关闭 Viewer、等待 Stream 容器空闲回收后记录 `exempt_idle_start`，等待对照组 `normal_id` 收敛休眠后再精确补足 `>= 65.0s` 零消费者空闲窗口（超过 60 秒最小生产阈值），随后实测容器未停机、后台 CPU 降频接口可用且重新打开 Viewer 可按需重建 Stream 恢复首帧；`.scratch/gate_evidence/manifest.json`、`logs/e2e.log`、`junit/e2e.xml` 与 `.scratch/images.json` 证实全量真容器 E2E 已于镜像重建后（`2026-12-03T16:34+08:00`）完整实跑通过（114 passed, 2 条件门控 skipped，其中 `test_t119_idle_sleep_settings_and_profile_exemption_e2e` 耗时 `109.916s`、`test_t113_ac005_ac008_idle_sleep_and_automation_wake_e2e` 耗时 `97.460s`、`test_t117_idle_wake_first_frame_three_samples` 耗时 `257.739s`）。
    - `t0119_test_f0002`：**已消除**。`tests/unit/test_t119_idle_sleep_behavior_and_contracts.py:108-123,176,340-355,419-445` 移除对 `SupervisorCore.sync_consumer_browser_state` 的 mock，仅在系统 UDS 边界注入 `FakeUdsClient`，实跑真实 `sync_consumer_browser_state` 并断言全局关闭与单环境豁免下均下发 `consumer_state(active=False)` 且 `has_foreground_viewers is False`；同时在全局关闭与单环境豁免下均验证了 Stream 空闲回收后再次 `handle_consumer_demand(..., viewer_handshake=True, active=True)` 可按需重建推流并恢复 `active=True`。
    - `t0119_test_f0003`：**已消除**。`src/frontend/src/features/settings/IdleSleepSettings.test.tsx:85-173` 已覆盖修改未保存分钟草稿后开关关/开保留数值、`0 / 1441 / 1.5 / ""` 阻止提交、`open={false}` 确认 `settings-idle-sleep` 真实卸载后再 `open={true}` 重开回显、全新 `QueryClient` 挂载模拟刷新重查服务端及保存错误提示；`src/frontend/src/features/settings/SettingsPage.test.tsx:298-353` 新增 `SettingsPage` 渲染共享 `IdleSleepSettingsSection` 并保存更新分钟数的真实组件测试。
    - `t0119_test_f0004`：**已消除**。`src/frontend/src/features/profiles/ProfileForm.test.tsx:251-303` 覆盖展开 `profile-form-advanced` 折叠区、校验中英文开关标签与含 30 秒推流回收及后台降频关键词的中英文 tooltip 帮助文案、`initial` 回显与提交载荷；`ProfileCreateDialog.test.tsx:410-431` 覆盖新建提交 `disable_idle_sleep=true`；`ProfileEditDialog.test.tsx:198-270` 覆盖仅切换该项增量提交 `{ disable_idle_sleep: true }` 及 `open={false}` 卸载后重开回显；`ConfigTab.test.tsx:347-384` 覆盖运行中环境保存 `disable_idle_sleep=true` 后缓存回写、表单重挂回显且不触发 `profile-apply-pending` 横幅。
    - `t0119_test_f0005`：**已消除**。`tests/unit/test_t119_idle_sleep_behavior_and_contracts.py:187,306-318,459-488` 已从 `_supervisor_core()` 直接返回 `docker_calls`（不再向 `core` 挂载临时属性），补充 `api_epoch` 变更后 `idle_sleep_policy is None` 及 `sync_now()` 恢复新策略、调大等待分钟数（`2 -> 5`）越过旧边界不误停与到达新阈值后休眠的完整时钟步进断言。
    - `t0119_test_f0006`：**已消除**。`tests/integration/test_t119_idle_sleep_settings_api.py:79-86,118-126,290-320` 已补充跨源 `Origin` 403、422 循环后显式 `GET /api/v1/settings` 未被破坏校验、`disable_idle_sleep=None` 返回 422、创建时显式 `disable_idle_sleep=True` 及修改已停止环境不升版本与 `config_pending=False`；`IdleSleepSettings.test.tsx:85-109,167-171` 补充 `"1.5"`/`""`、草稿开关保留与保存失败提示；`SettingsPage.test.tsx:245-258` 补全 `settings` mock；`test_t119_idle_sleep_behavior_and_contracts.py:208-214` 显式设置 `CBROWSER_IDLE_SLEEP=0` 与 `CBROWSER_IDLE_SLEEP_THRESHOLD=5` 确认 `SupervisorCore` 完全忽略。
- 改测方向复核：未发现「迁就实现」的改测。Round 2 新增的 `tests/integration/test_t119_idle_sleep_settings_api.py:290-409` 与 `tests/unit/test_t119_idle_sleep_behavior_and_contracts.py:500-518` 分别对应 `t0119_code_f0001`（`disable_idle_sleep=None` 返回 422）与 `t0119_code_f0002`（`source=idle_sleep` 与 `disable_idle_sleep=True`/全局关闭竞态的事务级与对账级防护）新增的契约保护；`test_t119_idle_sleep_behavior_and_contracts.py:502` 仅在 `_reconcile_stopped_intent` 取消停机早退分支用 `AsyncMock` 断言未调用 `stop_profile` 并同时验证真实 `wake` PATCH 输出，未屏蔽被测逻辑；全仓测试 `diff` 经危险模式扫描未见新增 `.skip`/`.only`、恒真断言、断言弱化或跨实现自造预期。
- 本轮新发现：0 条
- 未进表的提示：1) 本轮独立重跑了关键后端单元/集成集（`186 passed`）、协议/OpenAPI 漂移测试（`22 passed`）、`.repo_template/tests -m contract`（`393 passed, 1 skipped`）、前端 `test:types` 与全量 Vitest（`93 files, 796 passed`）、`design:lint`（118 source files clean）、`design:check`、`check:api` 及 `scripts/export_state_protocol.py --check`，均全部通过；真容器 E2E 套件（约 40 分钟）未在本审查回合重复运行，其执行结果依据最后一次代码/测试改动及镜像重建之后产出的 `.scratch/gate_evidence/manifest.json`（`run_id: 272a62658d5246d7b8f1cd46b703d93a`）、`logs/e2e.log` 与 `junit/e2e.xml` 交叉核实；2) 可选补充：`SupervisorCore._reconcile_stopped_intent` 在全局 `idle_sleep_enabled=False`（`disable_idle_sleep=False`）下的单测调用及 `SettingsSync` 独立 Vitest 单元测试（当前由端到端浏览器重载用例覆盖）。
- 总体判断：前轮全部 6 项 finding（含 4 项 `important` 与 2 项 `minor`）均已真实消除，新增与修改的后端、前端及真实容器 E2E 测试真实覆盖 AC-0001 至 AC-0006 且独立复验通过，判定为 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑 `tests/integration/test_t119_idle_sleep_settings_api.py`、`tests/integration/test_t074_settings_api.py` 与 `tests/unit/test_t119_idle_sleep_behavior_and_contracts.py` 并核对断言，真实 FastAPI + SQLite 验证默认返回、单/组合更新保留 `theme`/`locale`、跨重启持久化、401/403（无 CSRF 与跨源 `Origin`）及 422 `ErrorResponse`（含未知字段、非布尔、小数/越界）拒绝且不破坏原值。
- AC-0002：TICK-VALID，re_verified。独立重跑前端 `test:types`、全量 Vitest（含 `IdleSleepSettings.test.tsx` 与 `SettingsPage.test.tsx`）、`design:lint` 与 `design:check` 均通过，覆盖弹窗与设置页共享组件、开关禁用保留草稿、非法输入拦截、`open={false}` 卸载重开与独立 `QueryClient` 刷新回显及中英文词典对称，并有 `test_t119_idle_sleep_settings_and_profile_exemption_e2e` 真浏览器重载落盘证据支撑。
- AC-0003：TICK-VALID，re_verified。独立重跑 `test_t119_idle_sleep_settings_api.py` 与 `test_t119_idle_sleep_behavior_and_contracts.py` 均通过，验证创建/读取 `disable_idle_sleep`、运行中与已停止环境修改不生成新版本快照、不递增 `current_config_version`、`config_pending=false`、推进 `state_revision`、实时 `StateChangeNotice` 与跨 epoch/revision `StateSnapshot` 收敛，并经真实容器 E2E 门禁产物核实运行中实例无中断。
- AC-0004：TICK-VALID，re_verified。独立重跑 `ProfileForm.test.tsx`、`ProfileForm.t058.test.tsx`、`ProfileCreateDialog.test.tsx`、`ProfileEditDialog.test.tsx`、`ConfigTab.test.tsx` 与 `profile_field_diff.test.ts` 并核对断言，覆盖折叠高级设置展开、中英文标签与 30 秒推流回收/后台降频说明文案、新建提交、仅变更该项增量提交及关闭重开回显、运行中保存不显示 `profile-apply-pending`。
- AC-0005：TICK-VALID，re_verified。独立重跑 `test_t119_idle_sleep_behavior_and_contracts.py` 与 `test_t113_*` 回归套件并核对真容器 E2E 代码与门禁产物，验证了全球关闭/单环境豁免重置 `_idle_since` 且恢复受管从零计时、阈值升降重估、`maybe_idle_sleep`/DB 事务/`_reconcile_stopped_intent` 并发防误停、`>= 65s` 真空闲后保持运行、真实 UDS `consumer_state` 降频与 Stream 空闲回收后按需重建恢复推流。
- AC-0006：TICK-VALID，re_verified。独立重跑 `test_t118_deployment_contract.py`、`test_t027_release_controller.py`、`test_t056_migrations.py`、`test_t058_profile_field_classification.py`、`test_t089_wrapped_snapshot_migration.py`、`test_a16_protocol_drift.py`、`scripts/export_state_protocol.py --check`、`npm run check:api` 与 `.repo_template/tests -m contract` 均通过，确认旧环境变量彻底删除、0023 前向迁移保序且快照可读、全链契约与构建零漂移。

coverage = 6 / 6

verdict: PASS
