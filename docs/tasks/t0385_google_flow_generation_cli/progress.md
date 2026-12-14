---
tid: "t0385"
slug: "google_flow_generation_cli"
title: "新增 Google Flow 图像与视频生成站点 CLI"
kind: "entry"
created_at: "2026-12-13T17:53:02+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0385_google_flow_generation_cli"
worktree: ""
review_level: "full"
review_limit: "10"
verify_limit: "10"
diff_anchor: "e0f3ca80979e99dd3b547b90af91d8bb1652a793"
spec_source_sha: "563591870544eee124c688c8170236caff858688"
depends_on: "t0380"
conflicts_with: "t0381,t0382,t0383,t0384"
spec: "agent_executor"
note: "budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（队列统一偏好）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-13T23:24:32+08:00 | budget: review_limit: 5->10, verify_limit: 5->10; 用户批准：review/verify 上限改 10 轮（队列统一偏好）
- 2026-12-13T23:27:25+08:00 | spike s0033 完成，结论沉淀 d0059：batchexecute RPC 不透明，改走 UI 驱动。
- 2026-12-14T00:20:00+08:00 | 部署七步实测（指定测试环境，证据脱敏）：①`status` logged_in=true；`models` 双家族枚举（图片 4 款含 1 款下线标记、视频 3 款）；`balance` 页面无余额数字，诚实返回不可用。②项目列表/新建/重命名/删除/默认项目读写全通（临时项目验证后删除，测试项目删除并恢复默认至既有项目）；未确认删除被框架拒绝。③文生图竖屏 1 张：全分辨率 JPG（1530×2720）落盘，模型回显正确（经默认项目解析）。④双参考图图生图 1 张有效（1530×2720）。⑤费用预检实测拒绝（`--max-cost 1` 于提交前拒绝、零扣费），图生视频生成成功（720×1280，ffprobe 实测 H.264+AAC、8.04s；平台无时长控件，回执回报实测值而非请求 4s）。⑥放大至 1080p 成功（1080×1920，短边 1080）。⑦故意以目录为输出触发下载失败，经 `assets-find` 找回同一资产重新下载，字节与原文件一致、`charge_status=not_charged`、资产计数前后一致。
- 2026-12-14T00:25:00+08:00 | 关键实现事实：设置面板单选组（模式/Frames·Ingredients/画幅/分辨率/数量）无时长选项；可见预估文案可作 capped 预检（不可见即拒绝）；隐藏 file input 须经选择器设文件；视频走播放器签名 CDN 直取并校验魔数，图片走查看器下载经 `/exchange/downloads` 拉取；菜单/对话框点击须以界面实际关闭为准；新瓦片乐观 token 须两次轮询稳定才认定，资产 ID 归一化剥离渲染后缀。详见 d0059 实施期补充。
- 2026-12-14T00:30:00+08:00 | 测试：新增 `tests/unit/test_t0385_google_flow_generation_cli.py` 24 例（纯函数/参数门禁/原样提示词/费用拒绝状态机/四类错误映射/Frames 图生视频/下载规范化/项目默认与删除计数/CLI 框架门禁）；全量单元 620 例通过（修复假会话匹配误吞瓦片 JS 的挂起后全绿）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-14T01:07:15+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0385_test_f0001|important|已修|补 projects list/create/rename/items 与 delete 确认成功路径 handler 测试|tests/unit/test_t0385_google_flow_generation_cli.py|
|t0385_test_f0002|important|已修|upscale 成功/门禁/未验证三分支入测；video 回执改探针实测值断言并补无音轨失败例|tests/unit/test_t0385_google_flow_generation_cli.py|
|t0385_test_f0003|important|已修|补 assets-list、次要能力成功/unsupported 分支与 find→download 找回串联测试|tests/unit/test_t0385_google_flow_generation_cli.py|
|t0385_test_f0004|minor|已修|登录态谓词真值分支入测、aspects 字段断言、models 双家族 handler 入测|tests/unit/test_t0385_google_flow_generation_cli.py|
|t0385_test_f0005|minor|已修|video happy path 补原样提示词断言|tests/unit/test_t0385_google_flow_generation_cli.py|
|t0385_code_f0001|important|已修|models 改专属项目解析：显式/默认项目优先，否则回退列表第一项，无项目才报错|src/backend/cbrowser/agent_executor/sites/flow.py:\_open_project_for_models|
|t0385_code_f0002|important|已修|projects-delete 改 draft 级由 handler 计数后把关，CLI 未确认拒绝携带 asset_count|src/backend/cbrowser/agent_executor/sites/flow.py:\_projects_delete|
|t0385_code_f0003|important|已修|upscale 短边\<1080 抛 verification_failed(charged)；不可探测回报 unknown+未验证；video 无音轨已抛错|src/backend/cbrowser/agent_executor/sites/flow.py:\_upscale|
|t0385_code_f0004|important|已修|characters 创建/删除锚定与列表后置验证；extend 清空预填提示词；refs 去上传后模式切换|src/backend/cbrowser/agent_executor/sites/flow.py:\_characters_create/\_characters_delete/\_set_prompt|
|t0385_code_f0005|important|已修|三条下载路径统一魔数校验，失败按阶段置 charge_status 并删除坏文件|src/backend/cbrowser/agent_executor/sites/flow.py:\_download_via_viewer/\_download_tile|
|t0385_code_f0006|minor|已修|未探测时长/分辨率回 null 并加 verified 标记，extend/refs 同步探针回执|src/backend/cbrowser/agent_executor/sites/flow.py:\_video/\_video_extend/\_video_refs|
|t0385_code_f0007|minor|已修|必填参数缺失错误 details 补 charge_status=not_charged|src/backend/cbrowser/agent_executor/sites/flow.py:\_param|
|t0385_code_f0008|minor|已修|模型补次要能力标记与 limits_source 平台实测来源披露|src/backend/cbrowser/agent_executor/sites/flow.py:parse_model_menu|
|t0385_code_f0009|minor|已修|删不可达分支；classify_flow_error 接入 \_wait_new_tile 统一口径；更正选择器 docstring|src/backend/cbrowser/agent_executor/sites/flow.py、session.py|
|t0385_code_f0010|minor|已修|选择器设文件要求恰一命中（querySelectorAll 计数校验）|src/backend/cbrowser/agent_executor/session.py:set_input_files_by_selector|
|t0385_code_f0011|minor|已修|主机直抓加允许名单、流式写盘与 256MiB 上限|src/backend/cbrowser/agent_executor/sites/flow.py:\_download_file|

Round 1 复验：单文件 44 例通过；全量单元 641 例通过。AC-0001 余额字面与 AC-0005「约 4 秒」字面漂移已披露（平台无余额数字/无时长控件），口径见 d0059 与 spec t0385 条目。

### Round 2 (2026-12-14T01:12:42+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0385_code_f0012|minor|撤回|列表行名为容器 innerText（含角色名外文本），精确相等会假阴性误杀已验证创建；子串匹配为有意取舍，假阳窗口限于互为子串的角色名且后置复检兜底|flow.py:\_character_listed|

Round 2 复验：代码轴 PASS（新 minor 1 条非阻断，已撤回见上）；测试轴 PASS 零新 finding；双轴独立重跑单文件均 44 例通过。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：新增 `tests/unit/test_t0385_google_flow_generation_cli.py` 44 例通过；全量单元 641 例通过（2026-12-14，gate venv）
- 黑盒：指定测试环境七步实机验收通过（模型/余额、项目 CRUD、文生图、图生图、图生视频+费用拒绝、1080p 放大、下载失败找回），脱敏证据见实施笔记，ffprobe 与尺寸核验在案
- review：Round 1 双轴 FAIL（代码 11、测试 5）已逐项修复；Round 2 双轴 PASS（代码轴新增 minor 1 条已撤回，测试轴零新 finding），指纹一致
- AC 判定：见 `task.md` 行内打勾（AC-0001~0005 全勾；余额数值与「约 4 秒」字面漂移已披露，平台无余额数字且无时长控件固定 8s）

### 结果摘要

- 新增 `flow`（别名 `google_flow`）站点适配器（22 动作）：项目 CRUD 与默认项目、文生图/图生图、首帧图生视频（UI 积分预检）、1080p 放大、下载与资产找回、三态扣费回执与四类错误码、次要能力按平台支持度落地或明确 unsupported
- 会话层新增按 CSS 选择器设文件（恰一命中校验）；隐藏 file input 上传链打通
- 测试项目已删除清理，默认项目已恢复至既有项目；无遗留 finding（t0385_code_f0012 已撤回，见处置表）

### 长期文档闭环

- specs_index：`docs/specs/agent_executor.md` front matter `tasks` 已登记 t0385 并新增 t0385 适配器条目
- spike s0033：report 现存（`docs/spikes/s0033_flow_contract_probe/report.md`），结论沉淀 `docs/findings/d0059_flow_ui_contract.md`（现存有效，含实施期补充）；采纳结论为 UI 驱动实现，已由本 task 落地，无后续 tid
