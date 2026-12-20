# Task spec

## 背景

环境文件列表能正确展示中文文件名，但通过管理端下载后，中文名称全部变为下划线（如 `WorkBuddy入门与Harness_15阶段.md` 变为 `WorkBuddy___Harness_15______.md`）。

已核实根因：`GET /api/v1/profiles/{profileId}/artifacts/{artifactId}`（及 `/download` 后缀）在 `src/backend/cbrowser/next_core/asgi_media_routes.py` 构造 `Content-Disposition` 时，对包含中文 `meta.filename` 的响应头执行 `encode("latin1", "replace")`，中文被替换为 `?`；浏览器下载保存时再将 `?` 替换为 `_`。前端 `download` 属性无法覆盖该响应头中的文件名。

## 契约区

### 范围

- 修复 Artifact 下载响应的附件文件名编码，使已入库的中文文件名在下载保存时完整保留，不再变为下划线或乱码。
- 同时覆盖 `/api/v1/profiles/{profileId}/artifacts/{artifactId}` 与 `/api/v1/profiles/{profileId}/artifacts/{artifactId}/download` 两个入口。
- 补充自动化回归测试锁定响应头合法性、文件名解码结果与 ASCII 回退行为，并更新相关长期契约文档。

### 非范围

- 不改变前端文件列表展示、上传文件名清洗规则、Artifact 存储布局、哈希去重、配额、认证与 CSRF 语义。
- 不对已有 Artifact 元数据做重命名或迁移。
- 不改变响应体类型 `application/octet-stream` 与附件下载方式。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：下载文件名为中文（含空格、多字节字符与扩展名，例如 `WorkBuddy入门与Harness_15阶段.md`）的 Artifact 时，`/artifacts/{artifactId}` 与 `/artifacts/{artifactId}/download` 两个 GET 入口均返回合法可解析的 `Content-Disposition: attachment` 响应头，P1 按标准 UTF-8 编码声明文件名，解码结果与列表展示的原始文件名逐字符一致。
- [x] AC-0002：下载响应头的每个字节均为合法单字节字符，不包含裸 UTF-8 字节、`?` 替换符或换行/头注入内容；ASCII 文件名回退值非空、仅含安全 ASCII 字符且保留原扩展名；纯 ASCII 文件名的下载文件名保持原样。
- [x] AC-0003：在真实 Chrome 浏览器中从环境文件列表点击中文名文件下载并保存，落盘文件名保持中文原名（含扩展名），不再把中文替换为下划线；刷新列表或重复下载行为一致。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。AC-0003 通过真实容器拓扑与 Chrome 的下载验证或等价真实浏览器黑盒步骤核对落盘文件名。

## 上下文区

- 来源：用户 2026-12-21 反馈及截图（环境文件列表中文名正常，下载后中文变为下划线）。

### 有意不测

- 非官方支持浏览器的兼容矩阵：官方支持客户端仅 Google Chrome，响应头按标准 HTTP 文件名编码契约验证。
- 上传清洗规则目前不保留的其他 Unicode 字符（如假名、重音符、Emoji）：不在本次扩展，避免与文件名清洗规则变更混淆。

### 测试策略

- 走真实 ASGI 下载路由，对中文、空格、混合 ASCII、纯 ASCII 及含扩展名的文件名，检查两个下载入口的原始响应头字节与解析后的文件名，确认 UTF-8 声明解码等于入库文件名且 ASCII 回退与响应头安全约束成立。
- 保留前端现有下载链接断言（同源下载地址与 `download` 属性仍为原始 `artifact.name`），并补充真实 Chrome 下载落盘文件名验证覆盖用户可见链路。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。根因已由源码与响应头编码复现确认；UTF-8 附件文件名声明与 Chrome 解码属公开标准行为。

### 风险与回退

- 风险：编码值中的大小写、空格与保留字符转义不规范会导致部分场景解码不一致；直接拼接未清洗文件名可能引入响应头注入；ASCII 回退可能丢失扩展名。
- 回退：仅回退 `Content-Disposition` 构造与对应测试/文档，不变更存储索引、API 数据模型或用户文件，无数据迁移风险。

### 依赖与约束

- 保持现有附件下载路径、认证要求与 `application/octet-stream` 响应类型不变。
- 仅修复已入库文件名的 HTTP 传输编码，不改变 `sanitize_filename` 的入库清洗语义。

### Finalization 时更新的 blueprint

- `docs/blueprint/artifacts.md`：第 2 节下载接口契约补充附件文件名保留中文的编码与 ASCII 回退规则。
- `docs/specs/storage_and_artifacts.md`：第 2 节环境文件交换下载契约同步说明下载保留原始文件名。
