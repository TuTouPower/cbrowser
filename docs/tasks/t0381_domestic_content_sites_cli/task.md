# Task spec

## 背景

`assets/skills/cbrowser-agent/sites/` 中已沉淀抖音（`douyin.md`）、哔哩哔哩（`bilibili.md`）与知乎（`zhihu.md`）三个国内内容平台的实战经验，涵盖同源签名复用、WBI 签名、64 位长整数防截断、SSR DOM 提取、草稿与发布流程及风控熔断规则。本 task 将这三个国内内容平台的全部文档能力固化为 `cbrowser-agent site` 下的确定性站点适配器与 CLI 命令。

## 契约区

### 范围

- 固化 `douyin` 适配器（`domestic_direct`）：
    - 只读：`status`（消费端与创作者中心登录验活）、`search`（视频/用户 SSR DOM 提取）、`detail`（含 `v.douyin.com` 短链解析与作品详情）、`user-posts`（严格校验 `MS4wLjABAAAA` `sec_uid`）、`comments`、`creator-works`（含 `max_cursor` 分页与 `status=0` 本地 `public_time > now` 定时过滤）、`creator-metrics`（26 项指标与 64 位长整数 ID 防截断）、`drafts`、`topics`、`hotspots`、`mixes`、`pois`、`dm-list`、`dm-read`。
    - 互动与发布（真实 CDP 原语）：`like`、`reply-comment`（单视频评论区或创作者后台）、`dm-send`（发送后复检消息列表末尾）、`upload`（经 `/exchange` 推送视频及可选封面并注入 `set_input_files`，处理引导弹窗与 React 受控输入，默认安全存草稿，仅显式 `--publish --confirm` 才正式发布并复检）。
- 固化 `bilibili` 适配器（`domestic_direct`，严格保持与 `yt-dlp` 分工边界，不提供音视频下载，不提供自动发评论/点赞）：
    - `status`（`/x/web-interface/nav` 验活并提取 `imgKey`/`subKey`）、`search`（视频/UP主，遇校验自动切 WBI 端点）、`popular`、`ranking`、`dynamic`（全站关注/指定 UP/单条详情）、`history`、`view`（元数据与 VIP/UGC/充电付费权益预检）、`comments`（顶层热评与楼中楼）、`subtitle`（WBI 签名 `/x/player/wbi/v2` 与字幕正文拉取，严格将 `+` 替换为 `%20`）、`ai-summary`（WBI 官方 AI 总结）、`up-info`（WBI）、`up-videos`（WBI）、`favorites`（收藏夹列表与内容）。
- 固化 `zhihu` 适配器（`domestic_direct`）：
    - 只读：`status`（`/api/v4/me`）、`search`（`search_v3` 过滤 `ai_zhida` 穿插卡）、`hot`、`recommend`、`question-answers`（走 `/feeds` 规避无签名 403，强制 64 位长整数 ID 字符串化与 `api.zhihu.com` -> `www.zhihu.com/api/v4` 跨域分页改写）、`comments`（Comment v5 根评论与楼中楼）、`answer`、`article`（专栏 DOM 提取与懒加载图片优先级）、`member`（主页/回答/文章/想法）。
    - 写操作（先预热目标页、默认草稿或显式确认提交）：`write-article`（专栏编辑器，默认存草稿，`--publish --confirm` 才发布）、`write-answer`（UI/CDP 与同源 API，需 `--confirm`）、`comment`（需 `--confirm`）、`pin`（支持配图经 `/exchange` 上传，需 `--confirm`）。
- 三站均接入统一风控熔断器（抖音账号安全拦截/`verify_check`/空体签名失效、B 站 `-101/-111/-403/-352`/HTTP 412 HTML 响应、知乎 `40362`/`40353`）与非硬编码参数化设计。

### 非范围

- 不实现 B 站视频/音频下载及自动发评论/点赞。
- 不实现其他 11 个站点（由对应同级 task 实现）。
- 不在生产代码中硬编码任何测试 Profile 名称或个人账号信息。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：`cbrowser-agent site list` 注册包含 `douyin`、`bilibili`、`zhihu` 且网络策略均为 `domestic_direct`；三个站点的全部子命令均可通过 `cbrowser-agent site schema <site>` 自省且强制要求显式 `--profile`。
- [ ] AC-0002：抖音适配器在 `user-posts` 中拒绝不匹配 `^MS4wLjABAAAA[A-Za-z0-9_-]{8,}$` 的 `sec_uid`；在 `creator-works` 定时查询中从 `status=0` 结果按 `public_time > now` 过滤；在 `creator-metrics` 中无损保留 16 位以上长整数 ID 为字符串；在 `upload` 中通过 `/exchange` 推送本地文件且未传 `--publish --confirm` 时严格停留在安全草稿态。
- [ ] AC-0003：B 站适配器正确生成 WBI 签名（按固定 64 位重排表计算 `mixinKey`，剔除 `[!'()*]`，query 空格编码为 `%20` 而非 `+`，计算 `w_rid`），在 `view` 输出中准确标注付费/VIP/充电权益字段，且不暴露任何评论/点赞写命令或音视频下载命令；遇 `-352` / `-403` / HTTP 412 非 JSON 响应时立即触发风控熔断而非抛解析异常。
- [ ] AC-0004：知乎适配器在解析所有含 16 位以上整数 ID 的响应前保持 ID 为完整字符串不截断，将 `paging.next` 的 `https://api.zhihu.com/...` 改写为同源 `https://www.zhihu.com/api/v4/...`，查询问题回答使用 `/feeds` 端点，过滤搜索结果中非 `search_result` 卡片，并在命中 `40362` 时立即熔断交人；写文章默认停在草稿态，所有正式发布/写操作未经 `--confirm` 拒绝提交。
- [ ] [deploy] AC-0005：在指定的国内直连测试环境（`173`）中执行 `douyin`、`bilibili`、`zhihu` 的只读核心命令（含登录态检查与搜索/热榜/列表读取），均返回合法结构化 JSON 且符合风控边界（若遇平台实时验证码或未登录态则准确触发标准化熔断回执而不重试硬撞），且生产代码中无任何对 `173` 的硬编码。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0005：依赖真实公网平台响应与本机沙箱测试环境 `173` 的实时登录态，无法纳入离线确定性单测；替代验证方式为实施期在 `173` 环境逐站运行只读 CLI 命令并记录脱敏执行输出与回执验证，其余 AC-0001 至 AC-0004 全部通过自动化单元测试覆盖。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 来源：无

### 有意不测

- 真实公网账号正式公开发布作品/评论/私信：自动测试仅使用 Mock 会话验证写操作参数校验、草稿停靠、确认门禁与后置校验逻辑，实机验证仅执行无破坏只读操作以保护用户真实账号。

### 测试策略

- 为抖音（SSR 解析、`sec_uid` 校验、64 位 ID、定时过滤、上传草稿/确认门禁、风控熔断）、B 站（WBI 签名向量、`%20` 编码、付费预检、字幕与 AI 总结解析、412 HTML 熔断）与知乎（19 位 ID 防截断、`paging.next` 改写、Comment v5、写操作门禁、`40362` 熔断）编写充分单元测试。
- 在 `173` 环境下执行非破坏实机只读验证，并运行 `scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：第三方站点前端 class 混淆或接口字段微调可能导致实机只读输出为空或结构偏移。
- 回退：通过实机 `173` 验证即时修正解析逻辑；若某端点已触发风控，则严格按熔断回执报告并保持代码可单提交回退。

### 依赖与约束

- 依赖 `t0380` 提供的站点适配器框架、公共执行底座与统一风控/确认/脱敏能力。
- 实机测试使用 `173` 环境时必须确认网络为国内直连，完成后若做过临时配置调整须还原原配置；生产代码零硬编码环境名。

### Finalization 时更新的 blueprint

- `docs/specs/agent_executor.md`：登记本 task 至 front matter `tasks` 清单。
