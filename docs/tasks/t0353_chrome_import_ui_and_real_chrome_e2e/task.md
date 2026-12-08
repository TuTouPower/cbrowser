# Task spec

## 背景

- 来源：t0177（原 p043）拆解切片 3（由 `t0353` 承接）。
- 现状：控制面（`t0177`）与宿主导出器（`t0352`）提供了导入内核，但管理界面尚无生成一次性导入命令/令牌、展示环境导入来源与各类型计数、改绑/解绑操作入口，且缺乏真机 Chrome 到目标引擎全链路的端到端登录态与脱敏验证。
- 影响：补齐前端可交互管理入口与 OpenAPI 类型同步，并以真实 macOS Chrome profile 走通全部端到端验收闭环。

## 契约区

### 范围

- 同步更新 `schemas/openapi/cbrowser_v1.json` 与前端生成类型（`npm --prefix src/frontend run generate:api`），遵循 `DESIGN.md` token 规范实现导入管理入口：
    - 生成一次性导入命令/令牌入口（遵循 `window.isSecureContext` 规则控制一键复制按钮，局域网 HTTP 静默隐藏复制按键但展示可读命令文本）与退出风险提示。
    - 环境详情/列表展示已绑定导入来源（浏览器、profile 标识、最后导入时间、各类型 imported/skipped/failed 计数）、跨平台/出口变化风险提醒、冲突改绑引导与解绑操作（解绑保留环境与数据）。
- `[deploy]` 真机 Chrome 端到端黑盒验收：使用真实 macOS Chrome 测试 profile 分别跑通「新建环境」与「写入已有环境」两条路径，启动导入后环境访问回环测试站点断言 Cookie 请求头、`localStorage`、`IndexedDB`、书签与可选历史/密码可用；断言源 Chrome 零修改、另一隔离环境互相不可见；对宿主机、容器日志、临时目录、数据库与 Artifact 全量扫描确认无明文凭据；覆盖重复导入、冲突拒绝、改绑与解绑。

### 非范围

- 完整图形化文件上传向导（钥匙串授权由宿主 CLI 完成，UI 只提供命令/令牌生成与来源展示/解绑）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：管理界面提供生成一次性导入命令/令牌入口（尊重安全上下文一键复制门控）并明确展示出口/指纹风险提示；不在界面或 API 中回显任何明文 Cookie、密码或钥匙串密钥。
- [ ] AC-0002：已导入环境的详情面板展示 `ImportSource` 来源信息（浏览器、profile 标识、最后导入时间、各类型计数），并提供显式解绑交互；解绑后界面更新为未绑定状态且环境与数据完整保留。
- [ ] AC-0003：前端符合 `DESIGN.md`（`design:lint` 与 `design:check` 零告警）、严格类型检查与双语字典对齐（`en`/`zh`），OpenAPI 契约与生成类型零漂移。
- [ ] AC-0004 [deploy]：真实 macOS Chrome 测试 profile 分别完成「新建环境」与「写入已有环境」导入并启动环境，访问回环测试站点断言 Cookie 请求头实际发送且值/Domain/Path/过期语义正确，`localStorage` 与 `IndexedDB` 可读，书签及选中的历史/密码存在；源 Chrome 未被修改；另一隔离环境与源不可见；宿主机、容器日志、临时目录、状态库与 Artifact 扫描无明文凭据；重复导入、绑定冲突、改绑与解绑按契约生效。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0004 依赖真实 macOS Google Chrome 与真实运行引擎执行真机端到端链路，采用真实部署验收；AC-0001 ~ AC-0003 通过前端 Vitest、设计系统门禁与 OpenAPI 漂移检查全自动验证。

## 上下文区

- 关联 spec：docs/specs/chrome_data_import.md
- 来源：t0177（原 p043）拆解切片 3

### 有意不测

- 第三方在线账号（如 Google/银行等真实网站）长期风控不触发：受风控黑盒限制，只做回环站点确权与风险提示。

### 测试策略

- 前端：Vitest 覆盖一次性导入命令生成、非安全上下文复制开关、来源与计数渲染、解绑确认与缓存刷新；运行 `design:lint`、`design:check`、`check:api`。
- 真机 E2E：独立测试 Chrome profile + 真实部署栈（Docker 版及桌面版如已就绪）运行回环断言与全量脱敏扫描。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 网页端一次性导入命令/令牌与宿主 CLI 的最终配对协议形态（含局域网 HTTP 场景交互）：已在 [s0032](docs/spikes/s0032_chrome_158_export_and_cross_version_import/report.md) 与 [d0058](docs/findings/d0058_chrome158_export_and_cross_version_import.md) 核实跨版本存储注入链路（IndexedDB 与合并模式 localStorage 需借助目标 Profile CDP 运行期注入），一次性命令与本机回环令牌消费协议按 [t0177](docs/tasks/t0177_chrome_profile_import_binding/task.md) 与 [chrome_data_import.md](docs/specs/chrome_data_import.md) 实现并由本 task E2E 实测验证；局域网非回环/非安全上下文保留降级与安全禁令提示。

### 风险与回退

- 风险：前端新增界面违反 `DESIGN.md` 严禁字面量规则或漏同步 `cbrowser_v1.d.ts`；真机测试误读用户个人 Chrome 数据。
- 回退：E2E 强制使用独立临时 Chrome profile 与独立测试环境前缀，绝不接触用户日常 Chrome profile。

### 依赖与约束

- 依赖：`t0352`（宿主导出器 CLI 已完成，前序 `t0177 -> t0352` 完整打通）。
- 约束：遵守 `DESIGN.md` 与 `ui_design_system.md` 规范；与 `t0349` 互斥修改前端（已标 `conflicts_with: t0349`）。

### Finalization 时更新的 blueprint

- `docs/blueprint/frontend.md`：记录 Chrome 导入来源展示与解绑入口。
- `docs/blueprint/testing.md`：登记 Chrome 导入与脱敏 E2E 回归验证说明。
- `docs/guides/chrome_import.md`：完整操作与故障排障指南。
- `docs/specs/chrome_data_import.md`：登记 `t0353` 并收口全需求验收状态。
