# Task spec

## 背景

- 来源：用户 2026-11-05 提出（原 p043）并由 t0177 记录；2026-12-08 用户要求正式立项，并明确两种目标模式：用导入数据创建新环境，或写入指定环境。
- 现状：cbrowser 只有产品内部的复制与恢复能力，没有从外部浏览器导入登录态的路径；用户本机 Chrome 已登录大量站点，逐站重建会遇到 2FA、SSO 与验证码。
- 参考：ego (lite) 提供一键从 Chrome 迁移，官方文档明确迁移过程会多次请求 macOS 钥匙串密码，changelog 说明用自身密钥重新加密；但它是 Chromium 桌面浏览器，宿主进程直接持有钥匙串访问。cbrowser 控制面在容器内，不能直接读取宿主钥匙串，必须由宿主侧只读导出。
- 关键事实：macOS Chrome 的 Cookie 与保存密码由系统钥匙串派生密钥加密；源 Chrome 与目标内核存在版本差；d0044 已证明目标 Linux 引擎没有可复制的 OSCrypt 密钥根，内部状态可逐字复制，但不等于能直接接收 Chrome 密文库。
- 迁移来源：原 p043。

## 契约区

### 范围

- 宿主侧 macOS 导出器：选择 Chrome profile、显式请求系统凭据授权、只读快照、解密、生成带格式版本的导入包。
- 控制面导入作业：支持新建环境与写入指定环境两种目标；包校验、staging、原子应用、幂等、运行态围栏与按类型报告。
- 导入数据：Cookie、localStorage、IndexedDB、书签；历史与保存密码为可选；少量可安全映射的偏好。
- 绑定与重复导入：环境记录来源，重复导入更新同一环境，冲突可判定。
- 管理界面入口：生成一次性导入命令或令牌、展示导入来源与计数、解绑；完整图形化导入向导不在本 task。
- 安全与失败语义：源只读、明文不落盘、失败回滚、取消与并发边界。

### 非范围

- passkey、Chrome 扩展及扩展存储、打开的标签页与标签组、Chrome 同步数据、企业策略、缓存与 Service Worker。
- Windows 源、Edge/Firefox 源；首发只做 macOS 宿主与 macOS Chrome。
- 账号风控规避、验证码或 2FA 绕过、自动登录验证、后台持续同步。
- 完整图形化导入向导；宿主钥匙串授权必须由宿主进程完成，界面只做入口与结果展示。
- 修改源 Chrome、导入数据跨环境共享。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：导入命令支持两种目标：新建环境，或写入用户指定的已有环境。新建返回新环境 ID；写入已有环境保留其 ID、名称、分组、代理、fingerprint seed、平台与配置；目标环境处于运行或启动中时拒绝导入并给出明确错误。
- [ ] AC-0002：新建环境为独立身份：独立数据目录、独立 fingerprint seed（与 Chrome 数据内容无关）、独立出口；与源 Chrome 及其他环境不共享 Cookie、localStorage、IndexedDB；删除该环境不影响源与其他环境。
- [ ] AC-0003：导入后目标引擎可读取登录态：启动环境访问回环测试站点，请求携带导入的 Cookie 且值正确，Domain、Path 与过期语义保持；对应 origin 的 localStorage 与 IndexedDB 可读；导入书签出现在环境中。
- [ ] AC-0004：导入报告按类型给出 imported、skipped、failed 计数与稳定原因码；单类型失败不阻断其他类型；整体状态区分 complete、partial、failed；请求的每个类型都有结果，不静默丢弃。
- [ ] AC-0005：系统凭据只在用户显式确认后读取；解密后的 Cookie、密码与密钥不出现在命令行参数、环境变量、日志、错误响应、API 响应、Artifact、数据库与前端；临时文件 0600、目录 0700，作业结束删除；源 Chrome 数据目录全程只读。
- [ ] AC-0006：任一阶段失败（读源、解密、包校验、传输、暂存、应用）不留下半成品：新建失败无环境残留；写入已有环境失败回滚到导入前完整状态；同一幂等键重试只产生一个环境或只应用一次，并返回同一结果。
- [ ] AC-0007：导入与启动、停止、删除、reset、重复导入并发时不并发写同一数据目录；运行态检查与数据应用在同一围栏内完成；取消的作业不残留锁或 staging。
- [ ] AC-0008：环境记录导入来源（浏览器、profile 标识、最后导入时间、各类型计数）；同一来源可重复导入同一环境；默认一个来源只绑定一个环境，已绑定时拒绝并给出可操作提示，仅显式参数允许另建或改绑；解绑保留环境与数据。
- [ ] AC-0009：新建环境的指纹平台默认等于源浏览器平台；平台不在宿主与引擎支持范围或同平台字体集缺失时拒绝导入并说明原因，不静默降级；新建 seed 不取自 Chrome 数据；写入已有环境不修改其平台与 seed，平台不一致时报告指纹不一致风险。
- [ ] AC-0010：新建环境必须显式选择代理或显式确认直连，未提供时拒绝创建；两种模式都报告源会话出口与新出口不一致可能导致登录失效的风险；不得自动继承或猜测出口。
- [ ] AC-0011：导入包带格式版本；控制面拒绝缺失或不支持的版本且不产生副作用；源库 schema 高于可读范围时按类型报 `schema_newer` 并继续其他类型，不因单一类型导致整体失败。
- [ ] AC-0012：写入已有环境按类型采用固定语义：Cookie 同 domain、name、path 以源为准；localStorage 与 IndexedDB 按 origin 覆盖；书签合并去重；历史追加；未包含在本次导入包中的类型保持原状。
- [ ] AC-0013 [deploy]：真实 macOS Chrome 测试 profile 分别走新建与指定环境两条路径；启动后用回环站点断言 Cookie 实际发送且 localStorage、IndexedDB 可读；源 Chrome 未被修改；导入环境与另一环境互不可见；宿主机、容器日志、临时目录与 Artifact 中无明文凭据；重复导入与解绑按契约工作。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0005 的系统凭据真实授权与 AC-0013 的真实 Chrome、真实引擎链路需在真实 macOS 环境验收；其余 AC 可自动化。
- 解密与格式转换可用固定样本覆盖；真实 Chrome 版本差异用只读数据副本补充验证。

## 上下文区

- 关联 spec：docs/specs/chrome_data_import.md
- 来源：t0177（原 p043）；用户 2026-12-08 明确新建环境与写入指定环境两种目标

### 有意不测

- passkey、扩展、标签页与同步：不可导出或不属于登录态本质，明确不测。
- 第三方站点会话长期有效性：只能真实观察，作为风险告知，不设为门禁。
- Windows 与 Edge/Firefox 源：本期不实现，不设验收。

### 测试策略

- 单元：固定样本的 Cookie 解密与重加密、加密版本拒绝分支、包格式校验、按类型报告聚合、幂等、原子切换、原因码稳定性、脱敏扫描。
- 集成：模拟 Chrome profile 与控制面 API，覆盖两种目标模式、运行态拒绝、并发与取消、失败注入（损坏库、磁盘满、写入中断）、绑定冲突与改绑、解绑。
- 真实引擎：启动环境后访问回环服务，断言 Cookie 请求头、localStorage 与 IndexedDB 读取；另一环境与源不可见；日志与临时目录全量扫描。
- 安全：源目录只读后导入；检查命令行参数、环境变量、日志、响应、数据库与 Artifact 无明文。
- 前端：入口、一次性命令或令牌展示、来源与计数展示、解绑交互。
- 门禁命令按 `docs/blueprint/testing.md` 执行。

### 参考实现与外部证据

|参考|价值|
|---|---|
|ego (lite)（lite.ego.app、egolite.ai）|产品行为参考：一键从 Chrome 迁移 Cookie、密码、扩展、书签与 profile；官方文档明确迁移过程会多次请求 macOS 钥匙串密码；changelog 说明用自身密钥重新加密。浏览器本体闭源，`citrolabs/ego-lite` 仅 runtime/skill 为 MIT|
|Chromium `chrome/browser/importer/`、`components/user_data_importer/`|官方导入管线与可导入类型判定|
|`brave/brave-core` 的 `browser/importer/`、`common/importer/`（MPL）|成熟的 Chromium 系 Chrome 导入实现；测试注释说明 macOS/Linux 共用系统钥匙串条目，Windows 受 app-bound 加密限制|
|`rviach/chrome-offline-to-brave`（MIT）|全链路模板：解密 Cookie 与密码、CDP 逐条注入 Cookie、批量导入密码、合并书签|
|`lexmount/moli` 的 `moli-cookie-import`（Rust）|Cookie、localStorage 与 IndexedDB 导入，含加密密钥抽象|
|`trycua/cua` teleport `chrome.rs`|使用目标浏览器自身密钥重加密，含 profile 映射|
|`lobehub/lobehub` 的 `importChromeLoginData.ts`|临时目录加远程调试加 CDP 读取，最省事的解密路径|
|`manaflow-ai/cmux` PR #1919|macOS Keychain 与 v10 解密并注入目标 Cookie 存储|
|`rxwx/chlonium`|state key 解密与重加密模型|
|`browser_cookie3`、`moonD4rk/HackBrowserData`|快速提取与 spike 工具|
|`Brubbish/Chromigrate`|书签、历史、密码与扩展的 Chromium 互迁；不含 Cookie|

本仓约束决定了方向：控制面运行在容器内，无法访问宿主钥匙串，因此采用宿主侧只读导出加控制面应用的双段链路。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 目标引擎 Cookie 数据的写入方式（重加密写库或 CDP 注入）：UNVERIFIED-SPIKE，两条路径各做最小实验并留证据。
- Chrome 156 macOS 到引擎 146 的 Cookie、IndexedDB、localStorage 跨版本可读性：UNVERIFIED-SPIKE，用真实 Chrome 数据只读副本验证。
- 当前 Chrome macOS 的 Cookie 与密码加密版本（v10、v11、v20）与可解密比例：UNVERIFIED-SPIKE，用本机 Chrome 实测。
- IndexedDB 与 LevelDB 的 origin 目录映射及跨版本迁移：UNVERIFIED-SPIKE。
- 源会话在新 IP 与新指纹下的失效比例：UNVERIFIED-SPIKE，用测试账号观察，作为风险告知而非门禁。
- 网页端一次性导入命令或令牌与宿主命令行工具的配对方式：UNVERIFIED-SPIKE，先做最小闭环。

### 风险与回退

- 风险：跨版本数据损坏导致环境不可用；系统凭据授权失败；明文泄漏；会话失效；误绑定或误改指定环境。
- 回退：新建失败删除目录与记录；写入已有环境前取得恢复点并保留旧状态，失败自动回滚；解绑可恢复；导入默认不自动启动；源 Chrome 始终只读。

### 依赖与约束

- 依赖：单核控制面的环境创建与克隆、恢复点、引擎平台与字体集、管理员会话；宿主 macOS 与 Python 运行环境。
- 约束：首发只支持 macOS 源；不得改变源 Chrome；不得把明文 Cookie、密码或密钥落库、落日志或写入 Artifact；不得绕过鉴权、CSRF、运行态围栏与并发边界。

### Finalization 时更新的 blueprint

- `docs/blueprint/domain.md`：ImportSource、ImportJob、ImportTarget 与绑定关系。
- `docs/blueprint/architecture.md`：宿主导出器到控制面导入作业再到目标环境的信任边界。
- `docs/blueprint/testing.md`：密钥、脱敏、跨版本与隔离回归门禁。
- `docs/guides/chrome_import.md`：导入、重复导入、绑定、解绑与风险说明。
- `docs/specs/chrome_data_import.md`：本需求规约。
