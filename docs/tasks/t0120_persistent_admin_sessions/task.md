# Task spec

## 背景

当前 `cbrowser` 单核控制面（`next_core`）将管理员登录会话仅保存在进程内存字典中，且登录响应下发的 `cbrowser_session` / `cbrowser_csrf` Cookie 未携带 `Max-Age`。每次重新部署、重建或重启 `cbrowser-core` 容器后，服务端内存会话即被清空，浏览器即使仍保留原 Cookie 也会被拒绝（401），导致用户每次部署后都必须重新输入管理员密码；完全关闭浏览器时也会因会话级 Cookie 被清理而丢失登录态。

需要为单核控制面建立安全、独立、持久化的管理员会话机制，默认保持 30 天登录态，同时确保落盘不含明文令牌、不向 SSE 广播凭据、与业务恢复点严格隔离，并将全链路鉴权统一收口。

## 契约区

### 范围

- 在单核控制面（`next_core`）持久化管理员登录会话至持久化数据目录，仅落盘会话令牌的单向摘要（绝不存储明文 `session_token`）、对应 `csrf_token`、创建时间与到期时间，采用原子写与仅属主可读写权限。
- 管理员会话默认有效期为 30 天（`2592000` 秒），支持通过服务配置显式覆盖有效期秒数（非法值拒绝启动）；登录成功时为 `cbrowser_session` 与 `cbrowser_csrf` 两个 Cookie 同步下发对应 `Max-Age`，保持 `Path=/`、`HttpOnly`（仅 `cbrowser_session`）、`SameSite=Strict` 及 HTTPS 入口下的 `Secure` 属性。
- 将 HTTP 读/写端点、SSE `/api/v1/events`、Artifacts/Extensions/Preview 路由及 WebSocket `/stream/` 的会话校验统一收口至单一会话验证入口，消除对裸内存字典的散落访问。
- 登出时同步删除持久化会话记录并返回 `Max-Age=0` 清除 Cookie；在登录与校验路径自动清理过期会话记录。
- 保持管理员会话持久化与业务状态图（`state_checkpoint.json` / `state_wal.jsonl`）、SSE 事件流及业务恢复点（Restore Point）严格隔离，确保恢复点备份不包含会话凭据，且创建或回滚恢复点不影响当前有效会话、也不复活已登出或已过期会话。
- 补充后端单元测试、ASGI 两段停启集成测试及真实 `cbrowser-core` 容器重建 E2E 验证，确认跨部署保持登录态与登出撤销闭环。

### 非范围

- 不修改管理员密码来源、密码哈希校验算法，不新增在线修改密码或多用户权限体系。
- 不实现滑动续期（sliding expiration）或登录页「记住我」开关（统一默认 30 天，后续如有需求单独拆 task）。
- 不修改自动化 Bearer Token（`cbat_...`）或各隔离浏览器 Profile 内部网页 Cookie 的存储与生命周期。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：持久化登录与跨重启保持——使用正确管理员密码调用 `POST /api/v1/auth/login` 后，响应下发 `cbrowser_session`（`Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000`，HTTPS 入口另带 `Secure`）与 `cbrowser_csrf`（`Path=/; SameSite=Strict; Max-Age=2592000`，HTTPS 入口另带 `Secure`）；关闭服务端并以同一数据目录启动新实例后，携带原 `cbrowser_session`（以及写请求对应的原 `csrf_token` 与允许 `Origin`）访问 `GET /api/v1/auth/me`、受保护 HTTP 读接口、受保护 HTTP 写接口、SSE `/api/v1/events` 与 WebSocket `/stream/` 均持续成功，无需重新输入密码；错误密码仍返回 401，缺少或错误 CSRF / 非允许 `Origin` 的写请求仍返回 403。
- [x] AC-0002：登出永久撤销与多会话隔离——已登录会话调用 `POST /api/v1/auth/logout` 后，响应下发 `Max-Age=0` 清除 `cbrowser_session` 与 `cbrowser_csrf`；该会话令牌立即失效，且在服务端重启后携带该原 `cbrowser_session` 访问全部受保护入口（HTTP 读/写、SSE、WebSocket）仍持续返回未授权拒绝，不会复活；同时不影响其他独立登录且未登出会话的持续有效。
- [x] AC-0003：30 天默认有效期、可配置校验与到期自动清理——默认会话有效期为 30 天（`2592000` 秒）；支持通过服务启动参数或环境变量覆盖会话有效期秒数，下发 Cookie 的 `Max-Age` 与服务端到期判定与该配置严格一致；传入非法有效期（非整数或 `<= 0`）在启动阶段立即失败拒绝；会话到达或超过到期时间后，全部受保护入口（HTTP 读/写、SSE、WebSocket）均拒绝访问，且过期记录从持久化存储中自动清理。
- [x] AC-0004：凭据安全、升级兼容与恢复点隔离——持久化数据目录中任何文件均不包含明文 `session_token`（仅持久化单向摘要），会话持久化文件权限为仅属主可读写；登录、登出与过期清理操作均不向 SSE 事件流推送包含 `session_token`、其摘要或 `csrf_token` 的任何消息；创建或回滚业务恢复点既不中断当前有效管理员会话，也不复活历史上已登出或过期的会话；面对不含会话文件的全新或既有旧版数据目录均可无损正常启动。
- [x] [deploy] AC-0005：真实容器重建部署保持登录态——在真实 `cbrowser-core` 容器部署环境中完成登录后，停止并销毁原 `cbrowser-core` 容器、以同一持久化数据卷启动新 `cbrowser-core` 容器，携带原 `cbrowser_session` 与 `cbrowser_csrf` Cookie 访问受保护接口（含写操作与界面入口）持续保持已登录状态，无需重新输入密码；执行登出并再次重建容器后原 Cookie 持续被拒绝。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试（`AC-0001` 至 `AC-0004` 由单元与 ASGI 集成测试配合可控时钟自动验证；`[deploy] AC-0005` 由 `CBROWSER_RUN_E2E=1` 真实容器重建重启 E2E 自动验证）。

## 上下文区

- 关联 spec：docs/specs/access_control.md
- 来源：无（用户直接提出的新需求：单核架构重部署后需频繁重输管理员密码，要求默认 30 天持久化保持登录态）。

### 有意不测

- 真实等待 30 天自然时间流逝：在单元与集成测试中注入可控时钟验证 `2592000` 秒边界前有效、边界及之后失效与自动清理；真实容器 E2E 验证默认配置下发的 `Max-Age=2592000` 及跨容器重建重启持久化与撤销行为。

### 测试策略

- 单元测试：覆盖管理员会话持久化存储的创建、摘要查找、登出删除、过期清理、原子写持久恢复、文件权限 `0o600`、磁盘零明文 `session_token` 断言、多会话独立生命周期、可控时钟 `ttl - 1s` 有效与 `>= ttl` 失效、非法 TTL 配置拒绝及无历史会话文件兼容启动。
- ASGI 集成测试：基于真实 `create_asgi_app` 在同一 `data_root` 上执行停机重建，验证登录 `Set-Cookie` 属性（`Max-Age=2592000`、`HttpOnly`、`Path=/`、`SameSite=Strict`、`Secure`）、跨重启访问 `/api/v1/auth/me`、受保护 GET/写请求（含 CSRF/Origin 校验）、`/api/v1/events` SSE 与 `/stream/` WebSocket、登出后重启仍 401、过期后全入口拒绝、SSE 零会话凭据泄漏，以及创建/回滚业务恢复点不影响现役会话且不复活已登出会话。
- 真实容器 E2E（`CBROWSER_RUN_E2E=1`）：重建并启动真实 `cbrowser-core` 容器登录后保存 Cookie，销毁并重建挂载同一持久化数据卷的新 `cbrowser-core` 容器，断言复用原 Cookie 无需重登即可完成读/写请求；随后登出并再次重建容器，断言原 Cookie 持续返回 401。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无（`control_server.py`、`asgi_app.py`、`cli.py`、`state_store.py` 及 `storage_cow.py` 的登录、Cookie 下发、鉴权入口与业务恢复点行为均已在源码实核）。

### 风险与回退

- 风险：若会话误写入业务 `state_checkpoint.json`，会导致恢复点包含会话凭据并在回滚时踢掉当前管理员或复活旧会话；若 `asgi_app.py` 存在遗漏的裸 `_sessions` 检查，会导致重启或过期后部分路由（如 SSE/WS/Artifacts）鉴权行为不一致；若落盘非原子写，异常中止可能导致会话文件损坏。设计上会话存储独立于业务恢复点、全入口统一经由单一会话验证接口，且写入走原子写与 `0o600` 权限。
- 回退：通过回退至上一 `cbrowser-core` 镜像恢复；独立会话文件不修改现有 `state_checkpoint.json` / `state_wal.jsonl` 格式，回退后仅退回内存会话（重新登录即可），无业务数据损坏风险。

### 依赖与约束

- 无前置未完成 task。须遵守 `docs/blueprint/conventions.md` 的凭证保护规范（日志与磁盘严禁明文会话令牌）、原子写原则（tmp + fsync + `os.replace`）、`ErrorResponse` 统一错误契约，以及 `next_core` 顶层不得新增对 `cbrowser.shared` 或 `cbrowser.network_config` 急切导入的 Zygote 最小镜像约束。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：记录单核控制面管理员会话独立持久化边界、默认 30 天 TTL 与全入口统一会话校验约定。
- `docs/blueprint/testing.md`：补充管理员会话跨重启持久化、过期清理与真实容器重建保持登录态的验证矩阵。
