# Task spec

## 背景

单核沙箱网络驱动 `render_nftables_atomic_ruleset`（`linux_sandbox_driver.py:140`）首行执行全局 `flush ruleset`，会将沙箱容器网络命名空间内 Docker 嵌入式 DNS（`127.0.0.11:53`）依赖的 `table ip nat`（`DOCKER_OUTPUT` / `DOCKER_POSTROUTING` DNAT/SNAT 规则）一并清空，导致所有直连（`proxy_id=null`）环境域名解析失败、无法打开任何网站。同时，环境时区为空（`timezone=null`）时虽在表单标为“自动”，但启动链路 `build_cloakbrowser_launch_argv` 未解析并注入生效时区，浏览器实际继承容器 `Etc/UTC` 与语言指纹穿帮，且表单切换语言会静默覆盖时区、列表对 `null` 时区留白，造成同批直连环境显示与实际生效时区不一致。

## 契约区

### 范围

- 沙箱 `nftables` 规则仅原子替换自有表，保留 Docker 嵌入式 DNS NAT 表：
    - 修改 `src/backend/cbrowser/next_core/linux_sandbox_driver.py`（`render_nftables_atomic_ruleset`）：移除全局 `flush ruleset`；改为先确保并清空/重建自有 `table inet cbrowser_egress`（例如 `table inet cbrowser_egress` + `flush table inet cbrowser_egress` 幂等两步原子事务，首次加载与重复刷新在 `nft -f -` 下均零报错生效），严禁触碰内核中的 `table ip nat` 等 Docker 原生表。
    - 保持直连与代理出口安全边界不变：直连模式允许本地回环 DNS（`127.0.0.11:53` 经保留的 `table ip nat` 正常解析）与公网直连；代理模式维持 `policy drop`，阻断一切非代理公网直连与本地/外部明文 DNS 泄露。
- 统一运行时「生效时区（`effective_timezone`）+ 来源（`timezone_source`）」解析、注入与展示：
    - 在后端（`state_store.py` / `sandbox_zygote.py` / `control_server.py`）建立单一纯函数解析环境的生效 IANA 时区及来源：
        1. `manual`：若 `prof.timezone` 显式设置了非空 IANA 时区，直接使用该值。
        2. `proxy`：若 `prof.timezone` 为空（自动模式）且绑定了代理，优先按代理观测 `country_code`（无观测时回退代理区域标签映射）推导目标国家代表性 IANA 时区；若代理尚无可用国家信息则回退宿主机本机 IANA 时区（最终兜底 `Asia/Shanghai` / 系统解析值，绝不裸落 `Etc/UTC` 除非宿主机本身显式配置为 UTC 且无其他线索）。
        3. `host`：若 `prof.timezone` 为空且为直连模式，自动解析宿主机当前系统 IANA 时区（支持读取 `CBROWSER_HOST_TIMEZONE`、`/etc/localtime` 符号链接或系统 tz 名称，容器内可通过环境变量向单核注入或确定性回退）。
    - 在沙箱启动链路（`sandbox_zygote.py` / `linux_sandbox_driver.py`）始终将解析出的 `effective_timezone` 同时注入浏览器启动参数 `--timezone=<effective_timezone>` 与子进程环境变量 `TZ=<effective_timezone>`。
    - 在 Profile API 序列化（`_serialize_profile_detail`）与 OpenAPI / 前端类型中补充只读字段 `effective_timezone: string` 与 `timezone_source: "manual" | "proxy" | "host"`（保留原 `timezone: string | null` 表示存储配置值，`null` 即自动模式）。
- 收敛前端表单与列表的时区交互及展示（`ProfileNetworkSection.tsx`、`ProfileForm.tsx`、`EnvironmentTable.tsx`、`SessionDetailsPanel.tsx`）：
    - 解耦语言与时区的隐式改写：切换浏览器语言（如切到 `zh-CN`）仅联动中文字体开关，不再静默将自动时区（`timezone: null`）改写为手动固定字符串，避免不同操作顺序产生隐式持久态分叉。
    - 环境列表指纹列与详情栏展示真实的 `effective_timezone`（自动模式附带简洁「自动」标识或来源提示），不再因 `timezone=null` 留白；表单在自动模式下清晰预览当前将生效的时区及来源（跟随代理地区 / 跟随本机时区）。

### 非范围

- 不强制批量篡改用户已有持久化 Profile 的 `timezone` 字段（存量 `null` 自然按自动模式解析生效时区，存量非空值保持 `manual`）。
- 不引入启动阻塞式外部公网 GeoIP 请求来获取宿主机时区。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`render_nftables_atomic_ruleset` 生成的脚本不再包含全局 `flush ruleset`，而是仅幂等清空并重建 `table inet cbrowser_egress`（首次应用与重复刷新均合法且保留宿主/容器已有的 `table ip nat` Docker DNS 规则）；代理模式仍维持 `policy drop` 仅放行目标代理端点并阻断本地/外部 DNS 旁路。
- [x] AC-0002：当环境 `timezone` 为 `null`（自动模式）时，后端与沙箱启动器按「代理地区 IANA 时区 -> 本机系统 IANA 时区」确定性解析出非空 `effective_timezone` 与 `timezone_source`（`"proxy"` / `"host"`），并在启动沙箱时始终向浏览器传入 `--timezone=<effective_timezone>` 与 `TZ=<effective_timezone>`；显式配置 `timezone` 时 `timezone_source` 为 `"manual"` 并原样使用该值。
- [x] AC-0003：新建/编辑环境表单切换界面或浏览器语言时不再静默把自动时区（`timezone=null`）改写为手动固定时区；表单在自动模式下展示预计生效时区与来源，环境列表对自动模式环境同样展示 `effective_timezone` 而非空白。
- [x] AC-0004：OpenAPI 契约与前端生成类型同步（`npm run check:api` 通过），前后端单元/集成测试、`design:lint`、`design:check`、`test:types` 与生产构建全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。`nftables` 规则文本与表级作用域契约（及容器 E2E 下保留 `table ip nat` 与代理 DROP 阻断）、生效时区三分支解析与启动参数/环境变量注入、表单语言切换不污染 `timezone=null`、以及列表生效时区展示均可通过 pytest 与 Vitest 自动验证。

## 上下文区

- 关联 spec：docs/specs/browser_isolation.md
- 来源：p202（2026-12-05 实测复现：直连环境 DNS 被 `nft flush ruleset` 清空导致无法上网，且空时区语义与展示不一致）

### 有意不测

- 宿主机运行时动态修改操作系统时区后的已启动浏览器热切换：时区属于浏览器进程启动级参数，修改后随下次启动生效。

### 测试策略

- 后端测试（先红后绿）：新增单元与集成测试验证 `render_nftables_atomic_ruleset` 不含 `flush ruleset`、具备 `table inet cbrowser_egress` 幂等清理重建结构、直连与代理规则完备；验证 `manual` / `proxy` / `host` 三态生效时区解析、Zygote 启动命令 `--timezone` 与 `TZ` 注入及 API 返回字段；同步更新 `tests/e2e/test_clean_slate_container_e2e.py` 增加直连模式保留 `table ip nat` DNS 可解析断言。
- 前端测试（先红后绿）：更新/新增 `ProfileForm` 与 `EnvironmentListPage` 测试（对失效的“null 时区隐藏不显示”旧测试整体替换并注明 p202/t129 语义升级），验证切语言不篡改 `timezone: null` 且列表/表单准确展示生效时区。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无（`table inet cbrowser_egress` 局部清空重建保留 Docker `table ip nat` 已在 `.scratch/repro_direct_dns_flush/` 真实容器内实测通过）。

### 风险与回退

- 风险：`nft delete table inet cbrowser_egress` 在表尚未存在（首次应用）时单独执行会报 `No such file or directory`；因此在同一个 `nft -f` 原子批次中必须先声明空表 `table inet cbrowser_egress` 再 `delete table inet cbrowser_egress`（或 `table inet cbrowser_egress` + `flush table inet cbrowser_egress`），确保首次与后续重放均 100% 幂等成功！
- 回退：回滚 `t129` 合并提交即可恢复变更前规则与字段。

### 依赖与约束

- 依赖 `t128`（共享 `ProfileNetworkSection.tsx` 与 `i18n.tsx`）。
- 若扩展 `schemas/openapi/cbrowser_v1.json`，必须同步运行 `npm run generate:api --prefix src/frontend` 并通过 `npm run check:api --prefix src/frontend`。

### Finalization 时更新的 blueprint

- `docs/blueprint/security.md`：更新沙箱 `nftables` 仅管理自有 `inet cbrowser_egress` 表以保留 Docker 嵌入式 DNS NAT 的隔离说明。
