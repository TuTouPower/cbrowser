---
pid: "p205"
slug: "workbench_entry_running_exact_filter_mismatch"
status: "closed"
resolution: "transferred"
reason: "已核实范围并转交该 task"
fix_ref: "t127"
---
# p205 单核后端漏实现 status=running_exact 过滤导致工作台入口页误报当前没有运行中的环境

- 现象：环境管理列表中已有多个环境处于绿色「运行中」（`observed_state == "running"`）状态，但点击左侧导航进入会话工作台入口页（`/session`）时，页面始终显示空态「当前没有运行中的环境 / 选择要打开会话的环境」，右上角窗口选择器也为空。
- 影响：所有尚未缓存上次单窗/分屏路径、或主动回到 `/session` 入口页选择运行中环境的用户；工作台入口列表与右上角 `<WindowPicker>` 完全失效，只能退回环境列表逐行点「打开」。
- 根因：产品缺陷（前后端集合过滤契约失配）叠加前端测试假绿：
    1. 前端 `src/frontend/src/features/browser-session/SessionEntryPage.tsx:16-19` 调用 `useAllProfilesCollectionQuery({ status: "running_exact", page_size: 100 })`，请求 `GET /api/v1/profiles/collection?status=running_exact&page=1&page_size=100`；该枚举值已在 `schemas/openapi/cbrowser_v1.json:413`（`^(all|running|running_exact|stopped|error)$`）与 `src/frontend/src/features/profiles/useProfilesQuery.ts:752`（`statusBucketIncludes`）中定义，语义为仅匹配 `observed_state == "running"`（排除 `"starting"`）。
    2. 单核后端 `src/backend/cbrowser/next_core/control_server.py:737-745`（`SingleCoreControlHub._filter_and_sort_profiles`）仅特判了 `status == "running"` 与 `status == "stopped"`，未处理 `status == "running_exact"`，导致其落入 `elif status not in {"running", "stopped"} and obs != status: continue`，将 `obs`（`"running"`）与字面量 `"running_exact"` 比较不等并跳过全部运行中环境，恒返回 `total: 0, items: []`。
    3. 已确认连锁/对称位点：`SessionEntryPage.tsx:36` 右上角的 `<WindowPicker selected={[]} profiles={running} onApply={onSelectWindows} />` 直接复用该查询派生出的空数组 `running`，导致入口页右上角多窗选择同样为空；已扫描后端其余 `status` 过滤位点（`schemas/openapi/cbrowser_internal.json:413` 与 `cbrowser_v1.json:413`），确认 `control_server.py:_filter_and_sort_profiles` 是单核实现中唯一漏处理 `running_exact` 的生产位点。
- 测试缺口：
    1. 前端 `src/frontend/src/features/browser-session/SessionEntryPage.test.tsx:157-160` 在手写 `makeStub` 中自行模拟了 `params.status === "running_exact"` 的过滤分支，形成典型测试假绿，未触达真实后端过滤逻辑。
    2. 后端单元/集成测试仅覆盖了 `status="running"` 与 `status="stopped"`，未针对 OpenAPI 契约声明的全部枚举值（特别是 `running_exact` 在同时存在 `running`、`starting`、`stopped`、`error` 环境时的精确过滤行为）建立后端契约测试。
    3. 应补测：在后端单元/契约测试中构造 `running`、`starting`、`stopped`、`error` 四态环境，断言 `GET /api/v1/profiles/collection?status=running_exact` 仅返回 `observed_state == "running"` 的环境（排除 `starting`），同时验证 `status=running` 包含 `running` + `starting`；并在前端入口页测试补齐窗口选择联动断言。
- 线索：`.scratch/repro_bug/repro_bugs.py`（实测创建并启动 `US-ads`、`188` 两个运行中环境后，请求 `status=running` 返回 `total=2`，请求 `status=running_exact` 返回 `total=0`）。
- 处理：t127；resolution=transferred；reason=已核实范围并转交该 task
