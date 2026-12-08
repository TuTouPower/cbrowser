# Task spec

## 背景

当前空闲自动休眠能力（t113 / t117）虽然已支持无消费者超时自动停止容器并按需唤醒，但其总开关和等待时长（固定 15 分钟）完全绑定在部署级配置中，用户在界面里无法直接开启或关闭自动休眠，也无法调整等待时间；同时，对于希望长期保持后台开启、不因无人观看或未连接自动化就被停机的单个环境，也缺乏在环境设置中配置「永远不要自动休眠」的入口。

依据架构简化与单一权威来源原则，全局空闲自动休眠开关与等待分钟数应由控制面设置页面完全接管（默认开启、默认 15 分钟）并实时同步到生命周期调度侧，彻底移除部署配置文件中会与设置界面冲突的旧开关与旧阈值变量；同时在单个环境的「高级设置」中提供即时生效、无需重启环境的「不要自动休眠」选项，并保持 30 秒无人观看自动回收画面推流与后台 CPU 降频机制继续独立工作。

## 契约区

### 范围

- 在系统设置持久化与 `GET / PATCH /api/v1/settings` 契约中新增「空闲自动休眠开关（`idle_sleep_enabled`，默认 `true`）」与「空闲休眠等待分钟数（`idle_sleep_minutes`，默认 `15`，允许范围 `1..1440`）」，经内部状态同步协议实时下发并与全量快照周期对齐，彻底移除部署配置中的 `CBROWSER_IDLE_SLEEP` 与 `CBROWSER_IDLE_SLEEP_THRESHOLD`。
- 在前端系统设置弹窗与既有设置页组件中添加共享的「空闲自动休眠」配置区块：提供开启/关闭开关与等待分钟数输入、关闭开关时禁用分钟数输入但保留已有数值、输入校验与持久回显，复用 `DESIGN.md` 语义 token 并保持中英文完整对照文案。
- 在环境配置、前向数据库迁移、`POST /api/v1/profiles` 与 `PATCH /api/v1/profiles/{profile_id}` 中新增单环境「不要自动休眠（`disable_idle_sleep`，默认 `false`）」配置项，归入即时生效字段分类并即时同步至调度侧；修改运行中或已停止环境的此项配置不创建新配置快照、不标记为待重启、不重启正在运行的容器。
- 在环境管理的新建、编辑弹窗与详情配置页共用的「高级设置」折叠区块内添加「不要自动休眠」选项及中英文说明；编辑表单仅修改此项时只增量提交该字段。
- 更新调度侧空闲休眠判定与计时逻辑：全局关闭或单环境豁免时不触发 `idle_sleep` 自动停机且不累计休眠空闲计时（重新启用受管时从当刻起重新计算），同时保持 30 秒无消费者自动回收画面推流与后台 CPU 降频独立照常生效。
- 重新导出 OpenAPI、API ↔ Supervisor 状态同步 Schema、环境字段分类及前端生成类型；更新或替换因旧环境变量退役与设置契约扩展而失效的测试，补充完整后端、前端与容器 E2E 验证。

### 非范围

- 不修改按需画面推流开关、30 秒画面推流回收宽限期、后台 CPU 降频策略及自动唤醒等待超时配置。
- 不改变用户手动启停优先级边界：用户主动手动停止的环境（`manual`）保持既不自动休眠也不被查看/自动化需求自动唤醒。
- 不保留环境变量与界面设置并存的双重开关或优先级回退机制。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：全局空闲休眠设置契约与持久化——已认证会话调用 `GET /api/v1/settings` 默认返回 `idle_sleep_enabled=true` 与 `idle_sleep_minutes=15`（历史未显式写入该键的数据库亦同）；通过携带合法认证、CSRF 与同源头的 `PATCH /api/v1/settings` 可单独或同时更新这两个字段并保留既有 `theme` / `locale` 设置，跨服务重启并重连同库后完整保留；未认证返回 401、缺失 CSRF/跨源返回 403；传入未知字段、非合法布尔字符串值、或非正整数/小数/超出 `1..1440` 边界的分钟数均返回 HTTP 422 标准 `ErrorResponse` 拒绝且不破坏原有设置。
- [x] AC-0002：系统设置界面交互与设计合规——在应用设置界面中展示中英文一致的「空闲自动休眠」开关与「休眠等待时间（分钟）」输入控制，初始值与服务端一致；关闭开关后分钟数输入立即置灰禁用且保留原输入值，重新打开后仍恢复原值；输入非法或越界分钟数时阻止提交并展示明确提示；保存合法修改后，关闭重开设置弹窗及刷新页面均回显更新后的结果；全部新增样式与文案均符合语义设计 token 与中英文完整性门禁。
- [x] AC-0003：单环境「不要自动休眠」即时生效与无重启语义——创建与读取环境接口支持 `disable_idle_sleep`（默认 `false`）并持久化；通过 `PATCH /api/v1/profiles/{profile_id}` 修改正在运行中或已停止环境的 `disable_idle_sleep` 后，不生成新的配置版本快照、不递增 `current_config_version`、不触发「需要应用并重启」状态提示、不重启或中断运行中的浏览器实例，且新策略通过实时通知与周期快照双通道同步至调度侧并在重启或短时断连恢复后一致收敛。
- [x] AC-0004：环境管理高级设置表单闭环——新建环境弹窗、编辑环境弹窗与环境详情配置页的高级设置折叠区均呈现「不要自动休眠」选项及中英文一致说明文案（明确说明仍保留 30 秒推流回收与后台降频）；新建环境提交、编辑环境仅变更该项的增量提交（仅提交变更字段）均能正确保存并在重新打开时回显；修改运行中环境的该项后界面不出现「应用并重启」提示。
- [x] AC-0005：调度侧休眠执行、计时重置与后台节流独立性——当且仅当全局 `idle_sleep_enabled` 为开启、目标环境 `disable_idle_sleep` 为关闭且环境非手动停止时，无任何活跃消费者持续满 `idle_sleep_minutes * 60` 秒才会触发 `idle_sleep` 自动停止；全局关闭或单环境勾选「不要自动休眠」时，长期无消费者永不触发容器停机，且免休眠期间不累计休眠空闲时长（当用户后续恢复开启全局休眠或取消该环境豁免时，自策略恢复生效时刻起重新计时，不会立刻误停）；在休眠有效期间调高或调低等待分钟数将在下一调度周期按新阈值立即重估；无论全局或单环境是否允许自动休眠，30 秒无人观看回收画面推流与后台 CPU 降频均独立正常触发，且容器在豁免或关闭全局休眠期间持续保持可按需重新恢复推流的运行态。
- [x] AC-0006：单源部署配置退役与全链契约同步——`CBROWSER_IDLE_SLEEP` 与 `CBROWSER_IDLE_SLEEP_THRESHOLD` 从部署编排模板、环境变量示例、发布脚本及文档契约中完全删除；历史数据库经前向迁移后自动具备默认值 `false` 的单环境字段且保留全部现有环境与配置快照可读；跨服务状态协议 Schema、OpenAPI 契约、环境字段分类导出与前端类型生成结果均最新且零漂移，全仓门禁与生产构建通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/runtime_lifecycle.md
- 受影响 spec（收尾时同步修订并登记 `t119`）：`docs/specs/runtime_lifecycle.md`、`docs/specs/profile_management.md`、`docs/specs/release_deployment.md`、`docs/specs/ui_design_system.md`（关联持久化基线：`docs/specs/runtime_persistence.md`）
- 来源：无（用户直接提出的新需求；工程上下文承接 `t074` 设置持久化与弹窗、`t083` 最小批量状态同步协议、`t106` 即时字段分类与待重启判断、`t113`/`t117` 空闲休眠与唤醒、`t118` 部署调优边界）。

### 有意不测

- 1440 分钟长周期真实等待：在真实容器 E2E 中将全局设置设为最小合法整数 `1` 分钟（60 秒）验证端到端自动停机与单环境免休眠保留容器；默认值 15 分钟、上限 1440 分钟、禁用后重置计时及阈值动态升降均在单元测试与 API 集成测试中以可控单调时钟与模拟同步路径完整覆盖。

### 测试策略

- 后端单元与集成测试：覆盖 `settings` 表键映射（含 `runtime.idle_sleep_revision` 单调推进与旧库缺省回退）、`GET/PATCH /api/v1/settings` 鉴权与 422 `ErrorResponse` 边界、Alembic 前向迁移（含既有环境及历史版本快照兼容性）、`INSTANT_FIELDS` 归类（`disable_idle_sleep` 不产生版本快照与 `config_pending`、同步推进 `ProfileRuntimeModel.state_revision` 并触发实时状态通知）、`SupervisorStateCache` epoch/revision 防回归同步及 `SupervisorCore` 全部休眠/豁免/计时重置/竞态并发用例；同时验证 `_stream_idle_since` 推流按需回收与 `sync_consumer_browser_state` 后台降频在豁免下仍独立触发。对于因主动扩展设置响应结构及退役 `CBROWSER_IDLE_SLEEP*` 环境变量而语义失效的历史精确断言（如 `tests/integration/test_t074_settings_api.py` 精确字典等值、`tests/unit/test_t118_deployment_contract.py`、`tests/unit/test_t027_release_controller.py`），严格按项目 TDD 规范整体替换或移除失效断言并注释原因，不就地篡改旧断言预期。
- 前端与门禁测试：使用 Vitest 覆盖 `SettingsDialog` 与 `SettingsPage` 共享空闲休眠设置组件、非法分钟数拦截、开关禁用联动、`SettingsSync` 持久化同步、`ProfileForm` 及 `ProfileForm.t058.test.tsx` 增量提交与创建/编辑回显、中英文词典对齐与 `design:lint` / `design:check` / `npm test` / `npm run build`。
- 契约同步与真实容器 E2E：重新导出 `schemas/runtime/state_protocol.json`、`schemas/openapi/cbrowser_v1.json`、`schemas/openapi/cbrowser_internal.json`、`src/frontend/src/shared/api/generated/profile_field_classification.ts` 与 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`；升级 `tests/e2e/test_t113_lifecycle_e2e.py` 与 `tests/e2e/test_t117_media_topology_recovery_e2e.py` 改由 `PATCH /api/v1/settings` 设 `idle_sleep_minutes=1`（对应放大休眠等待轮询截止时间以容纳 60 秒生产最小阈值）并增补单环境「不要自动休眠」跳过停机而仍回收推流与后台降频的真实容器验证（`CBROWSER_RUN_E2E=1`）。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无（`settings` 持久化契约、`ProfileForm` 高级布尔字段与 `INSTANT_FIELDS` 分类、API ↔ Supervisor `StateSnapshot` / `StateChangeNotice` 状态同步模型及独立 `_stream_idle_since` / `_idle_since` 计时边界均已在源码实核）。

### 风险与回退

- 风险：`disable_idle_sleep` 存储在环境主表，若更新时遗漏推进对应运行态行的 `state_revision`，实时下发的状态变更通知会被 Supervisor 缓存的 revision 围栏静默丢弃；此外，全局休眠从关切开或单环境从豁免切回受管时若未清理旧 `_idle_since`，已积累的空闲时间会导致环境被立即误停。设计上需在更新 `disable_idle_sleep` 时同事务递增 `state_revision` 并推送状态变更，且在禁用/豁免路径明确重置 `_idle_since`。
- 回退：通过发布控制器回退到上一 release；若已执行前向数据库迁移新增非空默认列，须按项目仅前向迁移原则配合数据目录恢复点或向前迁移处理。

### 依赖与约束

- 无前置未完成 task。须遵守跨服务隔离边界（Supervisor 严禁直连或读取 SQLite，一切策略与环境豁免只经 `StateSnapshot` / `StateChangeNotice` 从 API 同步）、`INSTANT_FIELDS` 导出门禁、`ErrorResponse` 单一错误契约及 `DESIGN.md` 纯语义 token 规范。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：记录 API ↔ Supervisor 状态协议新增全局空闲休眠策略（`idle_sleep`）与单环境免休眠标记（`disable_idle_sleep`）及 `state_revision` 同步约束。
- `docs/blueprint/domain.md`：补充系统设置领域的空闲休眠开关与等待分钟数模型，以及环境 `INSTANT_FIELDS` 中的 `disable_idle_sleep` 即时策略语义。
- `docs/blueprint/testing.md`：更新运行调优与 `t113`/`t117` 空闲休眠 E2E 描述（由设置接口驱动最小 1 分钟阈值，不再依赖已退役部署环境变量）。
