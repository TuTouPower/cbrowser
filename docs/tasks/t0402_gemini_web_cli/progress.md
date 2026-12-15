---
tid: "t0402"
slug: "gemini_web_cli"
title: "新增 Google Gemini 网页经验站点 CLI"
kind: "entry"
created_at: "2026-12-15T07:08:19+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0402_gemini_web_cli"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "f23938780a30d26df20fdd54bf122431cd8a29d1"
spec_source_sha: "f23938780a30d26df20fdd54bf122431cd8a29d1"
depends_on: ""
conflicts_with: ""
spec: "agent_executor"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 工作流通道判定：按 `task-draft-run`（原 `task-fix`）准入规则，本次涉及新增正式对外子命令站点适配器、契约/Spec 变更及跨 9+ 文件实现，不符合低风险直修准入，故沿用 `t0385` 先例走 `standard` 全流程（`s0037` → `d0066` → `t0402`，`review_level=full`）。
- 实机调试与加固结论（均已在 `US-fae` / `#88` 真机复现并修复）：
    1. `_wait_turn_completed` 不可进入 `ctx.render_wait`：实测开启 `render_wait` 会挂起沙箱 Chrome 动画/帧调度，导致 Gemini 流式结束后 Angular `--animation-duration: 400ms` 渐隐动画停滞、`aria-busy="true"` 不清除且 `<message-actions>` 不挂载；移除后 3.04s 正常收敛完成。
    2. `_JS_HELPERS` `_clean` 克隆文本提取：脱离文档流的 `cloneNode` 读取 `innerText` 会丢失 `<ol>`/`<li>`/`<p>` 换行；改用结构化 DOM 遍历保留有序列表编号（`1.`..`N.`）及段落换行并剥离 `mat-icon` / 引用芯片 / 无障碍隐藏节点。
    3. `_collect_chats` 与 `_ensure_gemini_ready`：修正 `document.readyState !== 'loading'` 防长连接停留在 `interactive` 误超时；限定 `_JS_CHATS_PROBE` 仅扫描 `conversations-list` 同源 `/app/` 链接排除 `accounts.google.com/SignOutOptions` 污染；`_BARE_CHAT_ID_RE` 收紧为 `^[0-9a-f]{12,32}$` 使含数字标题正常走标题搜索；`_select_chat` 校验实际落地 URL `chat_id` 与空对话重定向拦截不存在会话 ID。
    4. `_download_generated_image` 与 `_create_image`：要求图像 `complete && naturalWidth > 0` 且存在 `download-generated-image-button` 才视作 `last_image_ready`，对 `create-image` 增加无图未定态短暂沉降窗口，下载前自动 `scrollIntoView` 并轮询重快照防晚挂载。
    5. `_delete_chat`：顶部菜单定位扩展至 `conversation-actions-icon button` + `_click_located` 重定位重试，并在确认框关闭后若侧边栏未展开则二次核验会话是否已下线。
    6. `tests/unit/test_t0402_gemini_site_cli.py`：新增 `autouse` `HOME`/`XDG_CACHE_HOME` 隔离与每用例独立假环境 ID，消除 `pytest -n 4` 下多 worker 对宿主机 `~/.cache/cbrowser` 单 Profile 串行锁竞争。
    7. 遗留约束诚实记录：`scripts/run_gates.sh` 中 `integration` 用例 `tests/integration/test_t0352_chrome_exporter_e2e.py:480` 因宿主机本地 Chrome 已自动升级至 `159.0.8154.59` 导致既有硬编码 `startswith("158.")` 断言失败（1 failed, 24 passed），与 `t0402` 无关，严禁越界修改。
- Round 1 双评审处置（2026-12-15）：agy 在评审后已起步拆分，本轮在 `cbrowser_t0402` worktree 续完：模块拆为 `gemini.py`（动作层）/`gemini_dom.py`（DOM 导航与定位）/`gemini_probes.py`（纯解析与 JS 探针）/`gemini_download.py`（生成图下载找回），ruff `C901` 全过；修复 f0001–f0009 与 test_f0001/f0002/f0004/f0005，test_f0003 遗留至新建草稿 `t0403`（Chrome 159 断言与 worktree 前端依赖）。
- 实机新发现（Round 1 修复后复验）：`--chat` 冷导航历史拉取可滞后数秒且侧边栏 spinner 长时间可见，4s 水合帽不足（`chat-status --chat` 误报 idle、复现于探针会话 `19a2…`）；水合等待升级为 settled 判据（`readyState=complete` 且无可见 spinner/加载动画才判空，上限 15s，无效 ID 因重定向/settled 仍快速失败），53b/53c 复验 completed+reply 正常。`download-image` 补拉首呼未在 45s 内落地、次呼同 SHA 成功，属服务端下载链路抖动（既有重击重试保留）。
- Round 2 双评审处置（2026-12-15）：测试轴 PASS（新 minor f0006–f0008）；代码轴 FAIL（f0010–f0012 important、f0013 minor），AC-0002/0003 勾选已撤回待修复。修复：`--chat` 定向统一走 `ensure_chat_target`（导航后校验落地 chat_id、`.load-turn-error` 与 settled 空对话，已在目标页亦水合，`_select_chat` 同口径 15s）；删除重开复检改走 `wait_chat_hydrated` settled 判据并在开菜单/开对话框后加 0.45s 稳定等待（实机连续 3 次删除成功，此前 Beta 会话在滞后环境下两次 verification_failed）；`--no-wait` 未确认提交抛 `submitted_outcome_unknown` 不再透传旧状态。实机复验 54/55 系列后重新勾选 AC-0002/0003。
- 门禁重跑：worktree 内 `npm ci` 补齐前端依赖后 `scripts/run_gates.sh` 8/9 套件绿（unit 776、contract、protocol、requirements、design_lint/check、frontend_test/build 全过），integration 仅 t0352 Chrome 159 一项失败（t0403 范围）；证据 `.scratch/gate_evidence_t0402/`（修复后刷新）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-15T17:40:38+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0402_code_f0001|important|已修|`new-chat`/`--new-chat` 强制重载 `/app`，临时模式与旧轮次不再残留（实机 51a–51e 复验）|`gemini.py:213`、`gemini_dom.py:490`|
|t0402_code_f0002|important|已修|提交确认不再命中上一轮 `completed`，续发须轮次推进或新 generating/error；`send-image` 补 error 上抛（实机 52b/52c 复验）|`gemini.py:55`、`gemini.py:150`|
|t0402_code_f0003|important|已修|`--chat` 导航统一等待水合；水合判据升级为 settled（readyState complete 且无可见 spinner）后才判空、上限 15s（实机冷导航 53b/53c 复验，曾复现 4s 不足）|`gemini_dom.py:200`、`gemini_dom.py:204`、`gemini_probes.py:654`|
|t0402_code_f0004|important|已修|快照匹配只用 aria-label/文本（永不返回 data-test-id），删除/确认经实时 DOM hints 桥接，下载钮限 button 角色|`gemini_dom.py:93`、`gemini_dom.py:642`、`gemini_download.py:56`|
|t0402_code_f0005|important|已修|删除前记录侧边栏可见性，消失/离 URL/重开重检三路核验，未证实删除抛 `verification_failed`（实机 53g/53h 复验）|`gemini_dom.py:662`、`gemini_dom.py:710`|
|t0402_code_f0006|important|已修|仅以 `image_create` 图标芯片判已激活，删除宽泛取消选择早退；菜单项先按 icon 后按标签选取|`gemini_dom.py:502`|
|t0402_code_f0007|minor|已修|模式探针按标题/描述块分别提取（实机 53j：name 与 description 分离）|`gemini_probes.py:377`|
|t0402_code_f0008|minor|已修|`--limit 0` 走 None 判默认并被 `<1` 校验拦截（实机 50_limit0）；`reply` 错误态透出顶层 error_code/error_message|`gemini.py:246`、`gemini.py:352`|
|t0402_code_f0009|minor|已修|单文件拆为 gemini（动作层）/gemini_dom（DOM 导航）/gemini_probes（纯解析与探针）/gemini_download（下载找回），ruff C901 全过（≤10）|`gemini_download.py:1`|
|t0402_test_f0001|important|已修|新增 Node stub DOM 直测真实 JS 探针（turns 清洗/状态信号/chats 排除外链/modes 拆分），补 query、精确 ID/URL、load-turn-error、idle/error CLI、reply 元数据与 --wait 用例|`tests/unit/test_t0402_gemini_probes_js.py:1`|
|t0402_test_f0002|important|已修|FakeSession 支持预览轮询推进、spinner 卡滞、生图实像素延迟/永不就绪、非中文标签生图、删除状态探针主路径|`tests/unit/test_t0402_gemini_site_cli.py:73`|
|t0402_test_f0003|important|遗留|修复后已在装依赖的 worktree 重跑 run_gates：8/9 套件绿，integration 唯一失败为 t0352 Chrome 159 断言，属范围外宿主机漂移，独立立项处理|t0403|
|t0402_test_f0004|minor|已修|schema 动作集合收紧为相等并断言 params_schema 必填/属性，status/models 全字段与站内未登录分支补断言|`tests/unit/test_t0402_gemini_site_cli.py:568`|
|t0402_test_f0005|minor|已修|补同步 send 成功、空/非图文件拒绝、download-image 字节+sha256 与 --turn/--image-index 越界|`tests/unit/test_t0402_gemini_site_cli.py:1390`|

### Round 2 (2026-12-15T17:40:38+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0402_code_f0010|important|已修|`--chat` 定向统一落地校验（重定向/settled 空/load-turn-error 均抛 target_not_found，已在目标页亦水合），无效 ID 不再于首页发送（实机 54a–54c）|`gemini_dom.py:236`、`gemini.py:170`|
|t0402_code_f0011|important|已修|删除重开复检走 settled 水合判据，开菜单/对话框加稳定等待（实机 epsilon/zeta/gamma 连续删除成功，见 55 系列）|`gemini_dom.py:739`|
|t0402_code_f0012|important|已修|`--no-wait` 以轮次推进或 generating+stop/busy 确认提交，未确认抛 submitted_outcome_unknown，同步路径不变；单测锁定三种过期 ack|`gemini.py:161`|
|t0402_code_f0013|minor|遗留|拆分峰值已消除，近似口径仍 9 函数 CC≥15 且仓库无可复算复杂度工具，转旁支统一处理|t0404|
|t0402_test_f0006|minor|遗留|Node 场景缺禁用/隐藏 stop、隐藏横幅过滤、source-footnote 三个边角，转旁支补场景|t0404|
|t0402_test_f0007|minor|遗留|account/upload-preview/hydration/plus-menu 探针无 Node 直测（Python 门控与实机已覆盖），转旁支补齐或记录接受决策|t0404|
|t0402_test_f0008|minor|遗留|`reply` 错误态 error_code 仅真值断言，转旁支收紧为 generation_failed|t0404|

### Round 3 (2026-12-15T18:05:00+08:00)

Round 3 零 finding（code/test 双轴 PASS，`review-status` overall=PASS、review_scope=ok；前轮 minor 遗留不变：`t0402_code_f0013`、`t0402_test_f0006`–`f0008` → `t0404`，`t0402_test_f0003` 范围外部分 → `t0403`）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh`（证据 `.scratch/gate_evidence_t0402/`，Round 2 修复后重跑刷新）：protocol_drift_check / requirements_check / contract（389 passed, 1 skipped）/ unit（778 passed, 34 subtests passed，`check_gate_count.py` 基线 778）/ design_lint / design_check / frontend_test / frontend_build 全 PASS；integration 24/25（唯一失败 `test_t0352_chrome_exporter_e2e.py:480` Chrome 159 vs `158.` 硬编码，属 `t0402` 范围外，遗留 `t0403`）。靶向：`test_t0402_gemini_site_cli.py` + `test_t0402_gemini_probes_js.py` 33 passed；ruff `C901,F401,F841` 对四个 gemini 模块全过；`md_format.py --changed --check` PASS。
- 黑盒：实机载体 `cbrowser-core` Docker 控制面（`http://127.0.0.1:56661`）+ `US-fae`（`#88`，`c9a0f33a-941a-44a6-9c62-5bbc807c275e`，Google Pro 账号）真实访问 `https://gemini.google.com/app`：首轮实测 `status`、`models`（含锁定 `upsell_MODE_CATEGORY_ULTRA`）、`new-chat`（含 `--mode` 与 `--temp`）、`chats`（含 45 条滚动分页与 `--query`）、`select-chat`（精确 ID 与标题，及不存在标题/失效 ID `target_not_found`）、`send --no-wait` → `chat-status`（`generating`）→ `reply --wait`（`completed` 与 `--turn 0 --all`）、同步 `send` 与 0.05s 超时 `submitted_outcome_unknown`（不重试）、双图 `send-image` 准确识别两张本地 PNG 内容、`create-image` 生成 2048x2048 矢量指南针（`.scratch/e2e_t0402/35_compass.jpg`，已人工视觉核验）、`download-image` 补拉一致 SHA256、`delete-chat` 实删并复检。Round 1 修复后复验（`50_`–`53_` 系列）：`--limit 0` 报 `invalid_params`（50）；`new-chat --temp` 发轮次后普通 `new-chat` 清零（51a–51e）；已有对话 `send --no-wait` 返回新轮次 generating（52b/52c）；冷导航 `chat-status/reply --chat` 水合后 completed（53b/53c）；`send-image` 准确描述测试图（53d）；`create-image` 生成 2048x2048 罗盘并落盘校验魔数/尺寸（53e，1,475,537 字节）、`download-image` 补拉同 SHA256（53f2）；`delete-chat` 删除探针会话并由 `select-chat` 复检 `target_not_found`（53g/53h）；`models` name/description 分离（53j）；探针会话已清理，环境停在干净新对话。Round 2 修复后复验（`54_`–`55_` 系列）：无效 `--chat` 的 `chat-status`/`send`/`delete-chat` 均报 `target_not_found` 且发送未提交（54a–54c）；有效对话 `--no-wait`→generating→`reply --wait` completed（54d–54f）；`delete-chat` 经 settled 复检连续删除 epsilon/gamma/zeta 探针并清理 Beta/Gamma 复活对话（54g–55g，Beta 会话滞后环境下两次未删成、手动删除链路对照后加开菜单/对话框稳定等待）。
- review：Round 1 code/test 双路 FAIL（code 6 important+3 minor、test 3 important+2 minor），处置见上表（test_f0003 遗留 t0403）；修复后派发 Round 2 双路复核
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 新增 `gemini`（别名 `google_gemini`，`overseas_proxy`）Built-in 站点适配器与 12 个子命令，同步更新 Skill 手册、长期 spec/blueprint 与 19 项单元自动化测试（含 Node 真实 JS 探针执行），全部能力在 `US-fae` 真实网页完成两轮黑盒端到端核验；`integration` 唯一失败（Chrome 159 断言）遗留 `t0403`。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
