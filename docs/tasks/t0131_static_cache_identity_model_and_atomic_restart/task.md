# Task spec

## 背景

单核架构切入生产运行后暴露出三类同源的顶层设计妥协问题：

1. **静态前端托管缺失 HTTP 缓存契约**：`asgi_app.py` 托管构建产物时仅支持裸 `GET` 且不返回任何 `Cache-Control` 与 `ETag` 响应头，`HEAD /` 误落入鉴权返回 `401`，浏览器对 `index.html` 与 SPA 路由触发本地磁盘启发式缓存，导致容器镜像更新后客户端仍长期执行旧版前端脚本。
2. **环境身份领域模型残留伪兼容死字段与错误耦合**：`Profile` 实体与公开 API 仍保留后端不消费的 `geoip` 布尔字段、完全可由 `locale == "zh-CN"` 唯一决定的 `include_cjk_fonts` 字段及旧式四元耦合 `identity_guard` / `align-identity`；前端重复维护代理时区正则表，在切换代理或时区时静默篡改用户选定的浏览器语言（`locale`），并在网络卡片内叠加「已按代理默认对齐 / 已偏离 / 恢复默认对齐」横条与生效时区小字等多重冗余解释文本。
3. **生命周期重启缺乏后端原子原语且编辑弹窗动作隐匿跳变**：当前「保存并重启」由前端串行编排多步停启轮询与复杂状态补偿，且编辑弹窗仅在 `running` 态改了特定字段后才动态闪现第二按钮，`stopped` / `sleeping` 环境改完配置无法一步保存并启动，与新建弹窗的固定双动作不对称。

遵循「架构至上、数据安全、简洁实现、优先复用、拒绝妥协、零兼容性负担」六大开发铁律，从静态托管契约、领域模型与存储归一化迁移、前后端单一真源时区联动及单核原子生命周期原语一次性彻底根治。

## 契约区

### 范围

- **单核静态前端规范化托管与 HTTP 缓存契约**（`src/backend/cbrowser/next_core/asgi_app.py`）：
    - 静态托管同时支持 `GET` 与 `HEAD` 请求（`HEAD` 仅返回响应头与状态码，不进入后续 API `401` 分支）；
    - 对带内容哈希的 `/assets/*` 静态产物返回 `Cache-Control: public, max-age=31536000, immutable`；
    - 对 `/`、`index.html` 及所有 SPA 前端路由回退（如 `/environments`、`/proxies`、`/session/...`）及其他非哈希根静态文件返回 `Cache-Control: no-cache, must-revalidate` 与强验证 `ETag`，当请求头 `If-None-Match` 命中时直接返回 `304 Not Modified`（零响应体）。
- **环境身份领域模型纯净化与状态存储安全迁移**：
    - 从 `ProfileRecord`（`state_store.py`）、`domain/models.py`、`domain/profile_locale.py`、`identity_guard.py`、`control_server.py`、`migration_pipeline.py`、`fingerprint_verification/probe_collector.py`、`schemas/openapi/cbrowser_v1.json`、`scripts/export_profile_field_classification.py` 生成产物及前端类型/客户端中彻底移除死字段 `geoip`、冗余配置字段 `include_cjk_fonts`、`identity_guard` 响应对象及 `POST /api/v1/profiles/{id}/align-identity` 端点；
    - 沙箱字体配置（`linux_sandbox_driver.py`、`docker_backend.py`）唯一由 `prof.locale == "zh-CN"` 内部派生决定是否启用中文字体；
    - 在 `AuthoritativeStateStore`（`state_store.py`）实现历史 `state_checkpoint.json` 与 `state_wal.jsonl` 归一化加载：读取含历史 `geoip` / `include_cjk_fonts` 键的检查点或增量 WAL 帧时自动无损剥离已退役字段，完整保留全部存量环境、代理、分组、扩展绑定与自动化令牌，写出新检查点时不再携带已退役字段；部署升级前须支持对状态目录备份并可完整恢复。
- **代理权威推导时区与去冗余网络表单交互**（`control_server.py`、`ProfileNetworkSection.tsx`、`ProfileForm.tsx`、`profile_locale.ts`、`i18n.tsx`）：
    - 后端在代理序列化结果（`GET /api/v1/proxies`、`GET /api/v1/proxies/collection`、单条代理详情/创建/更新/测速响应）中直接输出后端唯一权威计算的 `inferred_timezone: string | null`；彻底删除前端重复维护的国家/城市正则映射 `timezoneForProxy` 及跨字段语言映射 `localeForTimezone` / `timezoneForLocale`；
    - 语言（`locale`）与代理、时区完全解耦：切换代理、勾选或取消「跟随代理时区」、手动选择时区均绝不改动 `locale`；切换 `locale` 也绝不改动 `timezone`；
    - 极简「跟随代理时区」闭环：环境绑定代理且处于自动跟随状态（`timezone: null`）时，「跟随代理时区」复选框勾选，后面的时区选择框直接展示该代理对应的时区（`inferred_timezone`，代理尚未测出时区时保持空值与自动占位提示）；用户在时区框手动选择其他 IANA 时区或取消勾选复选框时取消勾选状态并保存显式时区值，重新勾选则切回显示代理对应时区并以 `timezone: null` 提交；
    - 彻底删除 `profile-form-alignment-summary`（「已按代理默认对齐…」「已偏离代理…」「恢复默认对齐」）与 `profile-form-effective-timezone` 两处全部解释性文本及对应废弃多语言词条。
- **后端单核原子重启原语与「编辑环境」常驻对称双按钮**（`control_server.py`、`sandbox_zygote.py`、`schemas/openapi/cbrowser_v1.json`、`useProfilesQuery.ts`、`ProfileEditDialog.tsx`、`ProfileForm.tsx`）：
    - 新增后端原子重启端点 `POST /api/v1/profiles/{id}/restart`（强制会话鉴权、CSRF 与 Origin 校验），服务端协调器单次原子执行「若存在活跃沙箱则停止旧实例 -> 按最新配置版本启动新实例」并返回最新 `ProfileRuntimeResponse`，前端移除串行停启轮询拼接逻辑；
    - `ProfileEditDialog` 右下角操作栏改为与新建环境对称的常驻双按钮（单视图严格唯一 `primary` 主按钮）：当环境 `observed_state` 为 `running` 或 `starting` 时固定并排显示次按钮「保存修改 / Save」与主按钮「保存并重启 / Save & Restart」；当环境处于 `stopped`、`sleeping` 或 `error` 时固定并排显示次按钮「保存修改 / Save」与主按钮「保存并启动 / Save & Start」；点击主按钮时若存在表单字段变更先执行增量 `PATCH`，仅保存成功后（无字段变更则直接）调用原子重启或启动并关闭弹窗，若保存失败则保留弹窗提示错误且绝不触发重启/启动，在途请求期间双按钮同步禁用。

### 非范围

- 不移除代理测速子系统用于解析代理出口 IP 所属国家与城市的本地 GeoLite2 数据库查询能力（`CBROWSER_GEOIP_DB` / `GeoIpLookup`）。
- 不修改沙箱容器内部 `nftables` 出站防火墙规则及 `CBSF/CBAU` 远程画面音频流协议。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：单核静态前端托管同时支持 `GET` 与 `HEAD` 请求（`HEAD /` 返回 `200` 而非 `401`）；对 `/assets/*` 构建产物返回 `Cache-Control: public, max-age=31536000, immutable`；对 `/`、`index.html` 及 SPA 前端路由回退（如 `/environments`、`/proxies`、`/session/...`）返回 `Cache-Control: no-cache, must-revalidate` 与 `ETag`，且携带匹配 `If-None-Match` 时返回 `304 Not Modified`。
- [x] AC-0002：公开 Profile API 请求/响应契约、生成字段分类与新写出的状态检查点彻底不含 `geoip`、`include_cjk_fonts`、`identity_guard` 字段，且 `POST /api/v1/profiles/{id}/align-identity` 已移除；状态存储加载含历史 `geoip` / `include_cjk_fonts` 字段的检查点与 WAL 帧时零报错无损恢复全部环境、代理、分组、扩展绑定与令牌数据；沙箱启动配置仅当环境 `locale` 为 `"zh-CN"` 时启用中文字体、为 `"en-US"` 时禁用中文字体。
- [x] AC-0003：代理列表、分页集合与详情响应均返回后端权威推导的 `inferred_timezone: string | null`；在新建与编辑环境表单中，切换代理、勾选或取消「跟随代理时区」、手动选择时区均绝不改变「语言（`locale`）」的值，切换语言也绝不改变时区配置。
- [x] AC-0004：在新建与编辑环境表单中，绑定代理且勾选「跟随代理时区」时，时区选择框直接显示该代理的对应时区且提交载荷将 `timezone` 设为 `null`；手动选择其他 IANA 时区或取消勾选后提交显式时区字符串，重新勾选后恢复显示代理对应时区并提交 `null`；表单不再渲染任何底部「已按代理默认对齐 / 已偏离 / 恢复默认对齐」汇总横条或时区下方附加解释小字。
- [x] AC-0005：后端 `POST /api/v1/profiles/{id}/restart`（含会话、CSRF 与 Origin 校验）单次调用即可将运行中环境停止旧实例并按最新配置重启为新运行实例（未运行环境直接按最新配置启动）；「编辑环境」弹窗右下角常驻双按钮：`running` / `starting` 状态固定展示次按钮「保存修改」与主按钮「保存并重启」，`stopped` / `sleeping` / `error` 状态固定展示次按钮「保存修改」与主按钮「保存并启动」；点击主按钮在有改动时先 `PATCH` 成功后才执行重启/启动并关窗，无改动时直接执行重启/启动，保存失败阻断重启/启动并展示错误，在途期间双按钮禁用。
- [x] AC-0006：OpenAPI 契约、前端生成类型与字段分类文件同步校验通过，前后端单元与集成测试、设计系统门禁（零违规）、前端严格类型检查、仓库卫生检查与生产构建校验全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。静态托管 `GET`/`HEAD`/`Cache-Control`/`ETag`/`304` 行为、历史检查点与 WAL 无损迁移加载、沙箱按 `locale` 派生中文字体、代理 `inferred_timezone` 输出、表单时区跟随与语言零篡改、去冗余 UI 断言、后端原子 `restart` 端点及编辑弹窗全状态常驻双按钮时序均可通过 pytest 与 Vitest 自动验证。

## 上下文区

- 关联 spec：docs/specs/profile_management.md
- 来源：无（2026-12-05 用户界面走查反馈与六大开发铁律根因重构立项）

### 有意不测

- 外部真实代理链路公网抖动：由受控探测桩与既有代理探测单测覆盖。

### 测试策略

- **后端测试（TDD 先红后绿）**：
    - 在 `tests/integration/test_next_core_asgi_lifecycle.py` / `tests/unit/test_next_core.py` 新增静态前端托管测试：覆盖 `GET /`、`HEAD /`、SPA 路由回退（`/session/abc`、`/environments`）的 `Cache-Control: no-cache, must-revalidate` + `ETag` + `If-None-Match -> 304`，以及 `/assets/index-hash.js` 的 `Cache-Control: public, max-age=31536000, immutable`；
    - 新增状态存储迁移回归测试：构造含历史 `geoip` 与 `include_cjk_fonts` 字段的 `state_checkpoint.json` + `state_wal.jsonl`（含 `create_profile` 与 `update_profile` 历史帧），断言 `AuthoritativeStateStore` 零异常无损恢复全部记录，且 `export_checkpoint_bytes()` 不再包含已退役字段；
    - 新增后端 `locale -> CJK fontconfig` 派生单测、代理响应 `inferred_timezone` 断言及 `POST /api/v1/profiles/{id}/restart`（鉴权/CSRF 拦截、运行中实例切换新 `runtime_instance_id` 并绑定最新 `config_version`、停止态直接拉起）集成测试。
- **前端测试（TDD 先红后绿）**：
    - 严格遵守 `AGENTS.md` 测试铁律：对验证旧版 `include_cjk_fonts`、`geoip`、`localeForTimezone` 反向改语言、`profile-form-alignment-summary` 与编辑弹窗隐藏第二按钮的失效旧测试，整体删除旧用例并写明模型重构理由，绝不就地篡改旧测试断言；
    - 新增覆盖新契约的组件与状态机测试：验证代理 `inferred_timezone` 在「跟随代理时区」勾选下直接回显于时区框、手改时区自动取消勾选、全路径 `locale` 零被篡改、表单零底部对齐横条与零附加小字，以及 `ProfileEditDialog` 在 `running`/`starting`（「保存修改 + 保存并重启」）与 `stopped`/`sleeping`/`error`（「保存修改 + 保存并启动」）常驻双按钮、先保存后原子重启/启动、保存失败阻断与双语标签。
- **契约与门禁**：执行 `scripts/export_profile_field_classification.py`、`npm --prefix src/frontend run generate:api`、`npm --prefix src/frontend run check:api`、`design:lint`、`design:check`、`test:types`、`verify:dist` 及 pytest 套件。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：生产容器命名卷 `/data/state` 中的存量 `state_checkpoint.json` 与 `state_wal.jsonl` 含有历史 `geoip` 和 `include_cjk_fonts` 字段，若反序列化未做字段过滤会在启动时抛 `TypeError`。
- 回退：升级容器前先将生产命名卷 `/data/state` 完整导出备份并校验可读取恢复；`AuthoritativeStateStore` 加载器对未知/已退役字段白名单过滤归一化，若升级异常可立即回退镜像并恢复备份的 `/data/state` 快照。

### 依赖与约束

- 严格遵循 `AGENTS.md` 六大开发铁律与 `DESIGN.md` 设计系统规范（每视图最多一个 `primary` 按钮，零硬编码颜色或像素尺寸）。
- 修改 `domain/models.py` 与 `schemas/openapi/cbrowser_v1.json` 后，必须同步更新 `src/frontend/src/shared/api/generated/profile_field_classification.ts` 与 `cbrowser_v1.d.ts`。

### Finalization 时更新的 blueprint

- `docs/specs/profile_management.md`：更新环境配置模型纯净化（移除 `geoip`、`include_cjk_fonts` 与底部对齐汇总横条）、语言与代理时区彻底解耦、后端原子 `restart` 端点及编辑弹窗常驻「保存修改 + 保存并重启/启动」双按钮规范，并在 front matter `tasks` 登记 `t131`。
- `docs/specs/fingerprint_platform.md`：更新沙箱中文字体由环境 `locale == "zh-CN"` 内部唯一派生、公开配置不再暴露 `include_cjk_fonts` 的说明，并在 front matter `tasks` 登记 `t131`。
- `docs/specs/release_deployment.md`：补充单核静态前端托管入口 `no-cache` + `ETag` 与哈希资产 `immutable` 缓存契约说明，并在 front matter `tasks` 登记 `t131`。
