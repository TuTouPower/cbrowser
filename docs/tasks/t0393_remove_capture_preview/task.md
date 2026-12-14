# Task spec

## 背景

- 来源：用户 2026-12-14 决定整套移除「采集预览」功能（环境卡片相机按钮），仅要求保留草稿，实施另行立项执行。
- 内容：
    - 动机：采集预览在默认列表视图无展示位（点击仅右下角弹「预览已采集」toast）；卡片视图预览图还依赖二次实时抓取，失败时静默隐藏，用户无法确认预览是否存在，功能价值不成立。
    - 删除范围（预览专属链路）：前端环境卡片/列表行的采集预览按钮与 toast、环境表单 `capture_preview` 开关、卡片预览图区域、`capturePreview` API 客户端与变更逻辑、相关 i18n 与生成类型；后端 `capture_preview` 配置字段与即时策略分类、`POST /preview` 采集端点、`GET /preview` 图片端点、协调器与沙箱的 `capture_preview` 调用链、`guest_daemon` 的 `capture_preview` 动作分支、预览 PNG 快照存储与 `preview_captured_at` 运行时投影、SSE `profile_preview` 事件、agent CLI 的 `profiles preview` 命令；配套删除或迁移预览专属测试与夹具（含大量测试夹具中的 `capture_preview` 字段），`profile_preview` spec 置为 retired，并同步 blueprint 中预览相关表述。
    - 不动范围（正常浏览器画面采集与推流）：CBSF/CBAU 表面流、按需远程画面传输、会话内浏览器画面采集与截图能力，包括 `guest_daemon` 的读屏器、`_last_rgba` 帧缓存与 `capture_once_cbsf` 路径，以及 t0389/t0390 的查看器驱动 / 损伤驱动抓屏路径，均不得修改。`encode_rgba_to_png` 与读屏器为预览和正常采集共用，实施时逐个核对调用方，仅删确认无其他调用的预览专属代码，共用工具保留。
    - 验收方向：环境列表与卡片不再出现采集预览按钮、开关与预览图区域；正常打开环境、远程画面与推流行为不变；全仓无预览专属死代码残留（死代码以符号引用扫描为准，不以字符串出现次数为准）。

## 契约区

### 范围

- 删除预览专属链路全栈：前端环境卡片/列表行采集预览按钮与 toast、环境表单 `capture_preview` 开关、卡片预览图区域、`capturePreview` API 客户端与变更逻辑、相关 i18n 与生成类型；后端 `capture_preview` 配置字段与即时策略分类、`POST /preview` 采集端点、`GET /preview` 图片端点、协调器与沙箱的 `capture_preview` 调用链、guest `capture_preview` 动作分支、预览 PNG 快照存储与 `preview_captured_at` 运行时投影、SSE 预览事件、agent CLI `profiles preview` 命令；配套删除/迁移预览专属测试与夹具，`profile_preview` spec 置 retired，同步 blueprint 预览表述。

### 非范围

- 不动正常浏览器画面采集与推流：CBSF/CBAU 表面流、按需远程画面、会话内截图能力、`guest_daemon` 读屏器与 `_last_rgba` 帧缓存、`capture_once_cbsf` 及检查/损伤驱动路径；共用的 `encode_rgba_to_png` 与读屏器逐个核对调用方，仅删确认无其他调用的预览专属代码。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：环境列表与卡片视图不再出现采集预览按钮、预览开关、预览图区域与「预览已采集」提示；创建/编辑环境请求不再携带 `capture_preview` 字段。
- [ ] AC-0002：预览端点退役：`POST`/`GET /api/v1/profiles/{id}/preview` 不再可用（404）；环境序列化不再含 `capture_preview` 与 `preview_captured_at`；agent CLI 无 `profiles preview` 子命令。
- [ ] AC-0003：正常路径不变：环境启停、远程画面推流首帧、截图/预览图以外的会话画面行为与 t0389~t0391 契约一致，既有采集/推流测试套件除预览专属用例删除外全绿。
- [ ] AC-0004：全仓以符号引用扫描无预览专属死代码残留（`capture_preview`、`preview_captured_at`、预览快照存储/端点/CLI 符号零引用；允许历史任务文档与本 task 自身记录保留字符串）；`profile_preview` spec 状态为 retired。
- [ ] AC-0005：存量兼容：含 `capture_preview`/`preview_captured_at` 字段的历史 checkpoint/WAL 状态可正常载入（未知字段丢弃），既有环境列表与启停不受影响（以旧格式存量夹具复现验证）。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。AC-0001 前端以组件测试断言入口消失，并以真实服务页面人工复核一次（黑盒记录在 progress）。

## 上下文区

- 来源：用户 2026-12-14 决定（见背景）；关联 spec `profile_preview` 将 retired

### 有意不测

- 已删除端点不做兼容保留测试（404 即预期）。
- 历史任务目录中的预览字样不清理（历史记录）。

### 测试策略

- 符号扫描先行圈定删除面（`capture_preview`/`preview_captured_at`/预览端点/CLI/快照存储引用图），区分预览专属与共用工具（`encode_rgba_to_png`/`capture_once_cbsf`/`_last_rgba` 保留）。
- TDD：先更新/删除预览专属测试并补退役断言（端点 404、序列化无预览字段、CLI 无子命令），前端组件测试断言入口消失；再删实现至全仓扫描归零。
- 存量兼容用例：以含旧字段的 checkpoint JSON 夹具载入 AuthoritativeStateStore 断言成功且字段丢弃。
- 全量回归：unit+integration+frontend_test 通过；门禁最小数基线若因删测试用例跌破，同步调整 `check_gate_count` 与 testing.md（用户已裁定删除下限的先例从严：仅同步真实收集数）。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。存量状态兼容已核实：`_deserialize_profile_record` 经 `_pick_fields` 只保留现行字段，删除字段后含旧字段的 checkpoint/WAL 可正常载入（未知键丢弃，runtime 投影同理）。

### 风险与回退

- 风险：误删共用采集路径（`_last_rgba`/`encode_rgba_to_png`/`capture_once_cbsf` 仍被正常链路使用）；前端生成类型与手写客户端不一致；删测试导致门禁计数基线跌破。
- 回退：撤回本 task 全部改动，预览链路恢复原状（无数据迁移，存量状态双向兼容）。

### 依赖与约束

- 排在 t0392 之后（同改 guest 采集区，互斥）；不引入新依赖；存量环境数据目录中的预览 PNG 快照文件随功能退役自然失效，不做批量删除（不触碰用户数据）。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：移除预览相关职责表述（如有）。
- `docs/specs/profile_preview.md`：置 `status: retired`（任务内完成）。
