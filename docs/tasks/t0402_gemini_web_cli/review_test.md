# Task review t0402（reviewer_focus: 测试）

- task：`t0402_gemini_web_cli`
- spec：`docs/tasks/t0402_gemini_web_cli/task.md`
- diff_anchor：`f23938780a30d26df20fdd54bf122431cd8a29d1`
- target：`git diff f23938780a30d26df20fdd54bf122431cd8a29d1`
- round：1
- reviewed_at：2026-12-15T16:14:14+08:00

reviewed_scope: 7eb73f06091bb7da

## Findings

### t0402_test_f0001 - `FakeSession` 绕过全部页面 JS 探针且遗漏 `chats --query`、`select-chat` 精确 ID/URL、`reply` 去噪与图像元数据及 `chat-status` 错/空闲态测试

- 严重度：important
- 锚点：AC-0002（`chats` `--query` 过滤与返回字段、`select-chat` 精确 ID/URL 与加载失败、`chat-status` 区分四态及忽略常驻隐藏 `chat-loading-animation`、`reply` 剥离无障碍前缀与引用芯片并返回图像元数据）
- 位置：`tests/unit/test_t0402_gemini_site_cli.py:118-119, 347-414, 535-611, 682-705, 722-740, 888-893`；`src/backend/cbrowser/agent_executor/sites/gemini.py:214-270, 277-335, 420-646, 994-1001, 1646-1662`
- 问题：
    1. `FakeSession.extract`（`tests/unit/test_t0402_gemini_site_cli.py:347-414`）按 `__GEMINI_*__` 注释标记直接返回预构造的 Python 对象，致使 `gemini.py:277-700` 中约 380 行页面 JS 探针（`_JS_HELPERS`、`_JS_CHATS_PROBE`、`_JS_STATUS_PROBE`、`_JS_TURNS_PROBE` 等）在单测中**零执行**。尤其 AC-0002 明确要求的「`reply` 剥离无障碍前缀与引用芯片」完全在 `_JS_HELPERS`（`_SKIP_SEL` / `_clean` / `_extractFormattedText`）与 `_JS_TURNS_PROBE` 中实现，而 `FakeSession` 直接返回干净字符串，且 `reply` 用例（`736-740`、`888-893`）也未带入或断言 `uploaded_images` / `generated_images` 元数据及 `reply --wait` / `reply --chat`；即使 `_SKIP_SEL` 失效或 `reply` 丢失图像元数据，单测仍全绿。
    2. `test_classify_chat_status_distinguishes_all_four_states_and_ignores_hidden_anim`（`535-611`）仅向内部纯函数 `classify_chat_status` 传手造字典，且测试用例中的 `"has_hidden_loading_animation": True`（`546, 564, 588`）在 `classify_chat_status` 函数体（`gemini.py:214-270`）内**根本未被读取**，真正负责在 DOM 上忽略 `<chat-loading-animation>`、检测可见 `stop` 钮、`[aria-busy="true"]`、未就绪 `single-image.generated-image` 与 10 类报错容器的 `_JS_STATUS_PROBE` 未被任何测试触达。经 CLI `chat-status` 路径也仅测了 `generating` 与 `completed`（`722-734`），`FakeSession.error_signals`（`118`）从未被任何用例赋值，`idle` 与 `error` 分支在 handler/CLI 层零覆盖。
    3. `test_new_chat_chats_list_and_select_chat`（`682-689`）注释标明 `# Scroll pagination + query filter`，但全文件**从未传入 `--query`** 验证关键字过滤（`gemini.py:994-1001`），也未断言 `chats` 返回项的 `title` 与 `active` 字段。
    4. `select-chat` 用例（`690-705`）仅测试标题匹配（唯一/重名/未命中），**从未测试**按精确 `chat_id` 或 `/app/<id>` URL 打开对话、无效 hex ID 重定向空会话报 `target_not_found`，以及 `.load-turn-error` 报错路径（`FakeSession.load_turn_error` 定义于 `119` 行从未被任何用例使用）。
- 建议：
    - 参考 `tests/unit/test_t0387_cs_read_frame_messages.py` 与 `tests/unit/test_t0380_site_framework.py` 的 Node stub DOM 模式，补充对 `_JS_HELPERS`/`_JS_TURNS_PROBE`（含 `.cdk-visually-hidden`、`source-inline-chip`、`source-footnote`、`sup`、`<ol>`/`<li>` 换行与图像元数据）、`_JS_STATUS_PROBE`（含 `opacity:0` 的 `chat-loading-animation`、可见/禁用 `stop`、未加载完 `generated-image`、报错横幅）及 `_JS_CHATS_PROBE`（排除外部 `SignOutOptions` 链接）的真实 JS 执行单测。
    - 补全 `chats --query` 与 `title`/`active` 断言、`select-chat` 精确 ID / `/app/<id>` URL 与 `.load-turn-error` / 重定向 `target_not_found`、含数字/下划线标题不误判为 ID、`chat-status` CLI `idle`/`error` 分支，以及 `reply` 的 `uploaded_images` / `generated_images` / `--wait` / `--chat` 用例。

### t0402_test_f0002 - `send-image` 预览与进度条门禁、`create-image` 语言无关 `image_create` 与实像素等待、`delete-chat` DOM 校验主路径均在测试桩中走捷径

- 严重度：important
- 锚点：AC-0003（`send-image` 预览渲染与进度条清零再提交、`create-image` 语言无关激活 `image_create` 并等待生成图实像素加载后下载、`delete-chat` 删除校验）
- 位置：`tests/unit/test_t0402_gemini_site_cli.py:120, 123, 155, 301-303, 329-336, 403, 412, 756-853, 896-906`；`src/backend/cbrowser/agent_executor/sites/gemini.py:1234-1275, 1808-1827, 1915-1951, 2103-2141`
- 问题：
    1. **预览与进度条等待门禁未测**：`FakeSession.set_input_files_by_selector`（`329-336`）在设文件瞬间同步将 `uploaded_previews` 置为 `128x128` 就绪，而 `self.upload_spinner_count`（`123`）全文件恒为 `0` 从未修改；`test_send_image_uploads_waits_preview_and_rejects_bad_files`（`756-802`）从未验证「初始 `ready_count < expected` 或 `spinner_count > 0` 时持续轮询等待清零后才输入/发送」以及 `spinner_count > 0` 卡住报 `upload_failed` 或 `quota_error` 的失败路径。
    2. **语言无关 `image_create` 激活未独立验证**：`FakeSession` 的 `+` 菜单项在 `155` 与 `412` 行硬编码中文 `"制作图片"`（同时命中 `_IMAGE_CREATE_LABELS`），且测试未断言点击动作或 `image_tool_active` 状态；若删除 `gemini.py:1238` 的 `icon == "image_create"` 语言无关匹配，现行测试依然通过。`FakeSession.has_image_create_tool`（`120`）也从未置 `False` 覆盖 `unsupported_capability` 分支。
    3. **生成图实像素加载等待未测**：`FakeSession._submit_prompt`（`301-303`）生图时即刻产出 `ready: True` 的图像；`create-image` 用例（`805-818`）从未模拟「生成图初始 `ready: False` / `last_image_loading: True`，待加载完成后才退出等待并点击下载」，也未覆盖 `create-image` 等待超时报 `submitted_outcome_unknown` 不重试。
    4. **`delete-chat` 主校验分支未触达**：`_delete_chat`（`gemini.py:2103-2109`）执行含 `mat-dialog-container` 与 `conversations-list` 的 DOM 状态探针，但 `FakeSession.extract`（`338-414`）未处理该探针而返回 `None`，导致 `test_delete_chat_removes_conversation`（`896-906`）绕过了 `isinstance(state, dict)` 主路径（`2111-2136`）仅走 `else:` URL 兜底（`2137-2141`）。
- 建议：
    - 在 `FakeSession` 中支持按轮询次数推进 `upload_spinner_count` / `ready_count` 与 `generated_images[*].ready`（初始未就绪后转就绪），分别验证 `send-image` 等待进度条清零后再提交（以及卡滞/配额失败）和 `create-image` 等待实像素加载后才点击下载（及超时 `submitted_outcome_unknown`）。
    - 新增非中英标签（如自定义本地化文案仅带 `icon="image_create"`）的 `create-image` 用例与 `has_image_create_tool=False` 报错用例，并让 `FakeSession.extract` 响应 `_delete_chat` 的状态探针，覆盖对话框关闭 + 侧边栏移除及重开 `/app/<cid>` 核验分支。

### t0402_test_f0003 - `AC-0004` 引用的 `scripts/run_gates.sh` 未有修复后全绿门禁证据，存在过期失败记录、worktree 缺前端依赖及宿主机 Chrome 159 失配

- 严重度：important
- 锚点：AC-0004（「同步更新 …… 并通过 `tests/unit/test_t0402_gemini_site_cli.py` 与全量门禁 `scripts/run_gates.sh`」）
- 位置：`.scratch/gate_evidence_t0402/manifest.json`、`.scratch/gate_evidence_t0402/logs/unit.log`、`.scratch/gate_evidence_t0402/logs/integration.log`、`tests/integration/test_t0352_chrome_exporter_e2e.py:480`、`docs/tasks/t0402_gemini_web_cli/progress.md:57`
- 问题：
    1. 工作树内唯一留档的门禁产物 `.scratch/gate_evidence_t0402/manifest.json` 显示 `all_passed: false`（9 项 suite 中 7 项失败）：该次运行发生于 `test_t0402_gemini_site_cli.py` 最后一次修改之前，其中 `unit` 本身即在 `test_delete_chat_removes_conversation`（`logs/unit.log:16-35`）失败；实施侧虽随后修复该单测并产出 `.scratch/unit_xdist.xml`（757 passed, 34 subtests passed），但修复后未重新执行 `scripts/run_gates.sh`。
    2. `.scratch/gate_evidence_t0402/` 中 `protocol_drift_check`（127）、`design_lint`（1）、`design_check`（1）、`frontend_test`（127）、`frontend_build`（127）全部因 worktree `src/frontend/` 缺少 `node_modules` 而失败（`.scratch/gate_evidence_t0402/logs/design_lint.log` 等）；尽管 `progress.md:57` 声称前端门禁 PASS 且 `git diff` 未改动 `src/frontend/`、`schemas/` 或 `DESIGN.md`（reviewer 已独立实测 `verify_frontend_dist.py --check-freshness` 及借主仓 PATH 的 `check:api` 均通过），但工作树内缺少可复现的前端门禁通过记录且 `design:lint` / `design:check` / `npm test` / `npm run build` 无法直接在无 `node_modules` 的 worktree 内复验。
    3. `integration` 套件在 `.scratch/gate_evidence_t0402/logs/integration.log` 与 reviewer 本轮独立重跑中均呈现 `24 passed, 1 failed`：唯一失败项为存量 `tests/integration/test_t0352_chrome_exporter_e2e.py:480`（`assert summary.source["chrome_version"].startswith("158.")`，宿主机 Google Chrome 已升至 `159.0.8154.59`）。该问题属 `t0402` 范围外宿主机环境漂移，按提交边界不应由 `t0402` 越界改动，但客观上阻塞 `scripts/run_gates.sh` 整体退出 0。
- 建议：
    - 待修复 `t0402_test_f0001` 与 `t0402_test_f0002` 后，在具备 `node_modules` 的门禁环境中重跑 `scripts/run_gates.sh` 更新 `.scratch/gate_evidence_t0402/`，确保除已知范围外 Chrome 159 断言外的全部 8 项 suite 有修复后全绿门禁证据；同时先立项或通过独立单修复主干 `tests/integration/test_t0352_chrome_exporter_e2e.py:480` 的 Chrome 版本硬编码后再复跑整套 `scripts/run_gates.sh`。

### t0402_test_f0004 - `schema` 用例未验证动作参数 schema 契约且仅作集合包含校验，`status`/`models` 部分字段未断言

- 严重度：minor
- 锚点：AC-0001（`cbrowser-agent site schema gemini` 完整列出 12 动作及其参数 schema；`status`/`models` 字段契约）
- 位置：`tests/unit/test_t0402_gemini_site_cli.py:478-507, 645-666`
- 问题：
    1. `test_gemini_registered_in_registry_and_schema`（`485-507`）仅检查动作名子集包含（`expected_actions <= set(actions)`，允许未声明动作混入）与 `level`（`read`/`write`），未断言任何动作的 `params_schema`（如 `select-chat.required=["chat"]`、`send.required=["prompt"]`、`create-image.required=["prompt", "out"]`、`download-image.required=["out"]` 等关键参数属性），也未在 `test_t0402_gemini_site_cli.py` 或 `test_t0386_skill_site_contract.py:74-86` 中校验 `site list` 输出中 `gemini` 的 `aliases` 与 `network_policy`。
    2. `test_status_models_and_login_wall`（`645-666`）对 `status` 仅断言 `logged_in` 与 `plan`（未断言 `account`、`active_mode`、`url`、`chat_id`），对 `models` 未断言 `description` 与 `selected` 状态，也未覆盖站内已打开页面但 `acct.logged_in=False` 的未登录拦截分支（`gemini.py:780`）。
- 建议：
    - 将 `expected_actions <= set(actions)` 收紧为 `==`，补充各动作 `params_schema` 关键字段/必填项断言，并补齐 `status` / `models` 全字段及站内未登录拦截断言。

### t0402_test_f0005 - 缺少同步 `send` 成功路径、`download-image` 落盘字节校验与非图文件上传拒绝的单元断言

- 严重度：minor
- 锚点：AC-0003（`send` 默认等待完成、`send-image` 非法文件拒绝、`download-image` 落盘一致性）
- 位置：`tests/unit/test_t0402_gemini_site_cli.py:708-763, 820-830`
- 问题：
    1. 全部单测仅覆盖了 `send --no-wait` 与 `send` 超时（`708-754`），未覆盖同步 `send`（不带 `--no-wait`）正常等待完成并返回 `state == "completed"` 与 `reply` 的主路径。
    2. `test_send_image_uploads_waits_preview_and_rejects_bad_files`（`756-763`）仅测试缺失文件路径，未测试空文件或非图像内容（如 `.txt`/HTML 伪装 `.png`）触发 `_normalize_image_paths`（`gemini.py:1309-1321`）报错。
    3. `test_create_image_and_download_image_end_to_end_and_failures`（`820-830`）对 `download-image` 成功路径仅断言 `rescue_file.is_file()`，未核对写入字节等于 `ctl.download_payload` 与输出 `sha256`（`create-image` 行 `815` 有检查字节一致，此处漏检），亦未测 `--turn` / `--image-index` 指定历史轮次或越界报错。
- 建议：
    - 补齐同步 `send` 成功用例、空文件/非图魔数上传拒绝用例，以及 `download-image` 字节内容/`sha256` 与 `--turn` 参数校验断言。

## 结论

- 改测方向复核：唯一改动既有测试文件 `tests/unit/test_t0386_skill_site_contract.py` 的变更均有 spec 归因且方向严格正当——将内置站点数量断言由 `14` 同步更新为 `15`（`45` 行），并将本次测试环境 `US-fae` 加入 `BANNED_PATTERNS` 防硬编码黑名单（`24` 行），无「迁就实现」的改测。危险模式扫描中：`test_t0402_gemini_site_cli.py` 无 `.skip`/`.only`/`# type: ignore`/恒真断言/注释断言，但 `FakeSession` 对 `__GEMINI_*__` 探针的全量短路替换使页面 JS 关键行为逻辑与部分等待/失败门禁在单元测试中不可达（已分别列入 `t0402_test_f0001` 与 `t0402_test_f0002`）。
- 本轮新发现：5 条（3 条 `important`：`t0402_test_f0001`–`f0003`；2 条 `minor`：`t0402_test_f0004`–`f0005`）。
- 未进表的提示：
    - `.scratch/e2e_t0402/` 黑盒实机证据核查：`profile_id`（`c9a0f33a-941a-44a6-9c62-5bbc807c275e`，见 `32_artifacts_list.json`）与真实 Pro 账号输出、双图上传识别（`34_send_image_multi.json` + `upload_test.png` / `upload_test_2.png`）、`create-image` 产出 2048x2048 实图 `35_compass.jpg`（1,274,004 字节，已人工看图核实）及同 SHA256 `download-image` 补拉 `36_compass_rescue.jpg`、以及 `send --no-wait` → `chat-status`（`generating`）→ `reply --wait` → `chat-status`（`completed`）、清理验证 `40_temp_send.json` → `41_delete_chat_live.json` → `42_verify_deleted.json` 均真实有效；非阻断观察：`01_status.json` / `30_fresh_status.json` 中账号邮箱未脱敏（位于 gitignore 的 `.scratch/` 内，不入库），且 `45c`/`45e` 收尾脚本因 `chat_id` 为 `null` 曾传 `'None'` 删除失败（另已有 `40-42` 与 `44b` 证实真删闭环）。
    - `tests/unit/test_t0386_skill_site_contract.py:141-154` 的 `test_no_personal_environment_hardcoding` 扫描 `SKILL.md`、`sites/*.md` 与 `sites/*.py`，未把 `src/backend/cbrowser/agent_executor/skill_guide.py` 纳入 `BANNED_PATTERNS` 扫描（`test_repo_hygiene.py` 仅扫开发者家目录路径），可按需顺手扩展。
    - 独立复跑观察：`PYTHONPATH=src/backend` 下 `tests/unit` 实测 `757 passed, 34 subtests passed`（`scripts/check_gate_count.py --suite unit --junit .scratch/unit_xdist.xml` 757 >= 757）；`.repo_template/tests -q -m contract` 实测 `389 passed, 1 skipped`；`scripts/generate_requirements.sh --check` 与 `scripts/verify_frontend_dist.py --check-freshness` 通过；`tests/integration` 实测 `24 passed, 1 failed`（`tests/integration/test_t0352_chrome_exporter_e2e.py:480` Chrome 159 vs `158.`）。
- 总体判断：存在 3 条未解决 `important` finding（`t0402_test_f0001`、`t0402_test_f0002`、`t0402_test_f0003`）且 `AC-0002` / `AC-0003` / `AC-0004` 判 `TICK-VOID`，本轮评审判 FAIL。
- 系统性 follow-up：需新建或直修 follow-up task 处理 `tests/integration/test_t0352_chrome_exporter_e2e.py:480` 宿主机 Chrome `159` 硬编码断言及 worktree 门禁依赖衔接（`task.py list` 中暂无对应开放条目；`t0375` 已完结），建议标题：`修复 test_t0352 真机 Chrome 版本断言与 worktree 门禁前端依赖衔接`，建议 slug：`fix_chrome_version_gate_and_worktree_frontend_deps`（不阻断单测行为，但阻断整条 `scripts/run_gates.sh` 绿灯）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_gemini_registered_in_registry_and_schema` 与 `test_gates_profile_required_network_policy_and_confirm`（结合 `test_t0386_skill_site_contract.py` 的 `site list` 与 `test_t0380_site_framework.py`）已实测验证 `gemini` 注册、别名 `google_gemini`、`overseas_proxy` 策略、12 动作清单与级别及 `--profile` / JSON 信封门禁，57 项定向用例复跑全过（`params_schema` 细粒度断言欠缺记为 minor `t0402_test_f0004`）。
- AC-0002：TICK-VOID，re_verified。`FakeSession.extract` 全量拦截 `__GEMINI_*__` 探针导致 `reply` 去无障碍前缀/引用芯片（`_JS_HELPERS` / `_JS_TURNS_PROBE`）及 DOM 态 `chat-status`（`_JS_STATUS_PROBE`）零执行，且单测完全遗漏 `chats --query`、`select-chat` 精确 ID/URL 与 `.load-turn-error`、`reply` 图像元数据及 `chat-status` CLI `error`/`idle` 分支（见 `t0402_test_f0001`）。
- AC-0003：TICK-VOID，re_verified。`FakeSession` 在上传瞬间即置预览就绪且 `upload_spinner_count` 恒为 `0`，在生图提交瞬间即置 `ready: True` 且菜单项硬编码 `"制作图片"`，在 `delete-chat` 中返回 `None` 滑入 URL 兜底分支，致使预览/进度条等待、`image_create` 语言无关匹配、生成图实像素加载等待及删除主路径均未真实受测（见 `t0402_test_f0002`）。
- AC-0004：TICK-VOID，re_verified。文档与契约同步及 `tests/unit`（757 passed, 34 subtests passed）、`contract`（389 passed, 1 skipped）、`requirements_check`、`verify_frontend_dist` 与借主仓 PATH 的 `check:api` 均已独立复跑通过，但 worktree 唯一 `.scratch/gate_evidence_t0402/` 仍为修复前失败产物（`unit` 尚含失败且 worktree 无 `node_modules` 致前端 5 套件未在 worktree 跑通），且 `integration` 因范围外宿主机 Chrome `159.0.8154.59` vs `test_t0352_chrome_exporter_e2e.py:480` 硬编码 `158.` 实测 `24 passed, 1 failed`，`scripts/run_gates.sh` 尚未通过（见 `t0402_test_f0003`）。
- AC-0005：TICK-VALID，trust_prior。`[deploy]` AC 无法离线复验真实 Gemini 云端服务，依赖 `.scratch/e2e_t0402/` 留档实机 JSON 回执与图像产物佐证，reviewer 逐项核对 `30_fresh_status.json`、`30_fresh_models.json`、`08_new_chat_mode.json`、`45a`/`45b`、`17_chats_45.json`、`05_chats_query.json`、`04`/`06_select_*`、`16_reply_formatted.json`、`37a`–`37d`、`34_send_image_multi.json`（含 `upload_test.png` / `upload_test_2.png` 看图核验）、`35_create_image_e2e.json` + `35_compass.jpg`（2048x2048 实图看图核验）、`36_download_image_rescue.json` + `36_compass_rescue.jpg`（同 SHA256）、`40`–`42` 清理验证及 `38a`–`38h` / `09` 错误路径全部真实吻合。

coverage = 4/5

verdict: FAIL

## Round 2 (2026-12-15T17:47:02+08:00)

reviewed_scope: dde63ac1a0637037

## Findings

### t0402_test_f0006 - Node 状态/轮次场景未覆盖禁用 stop、隐藏报错横幅过滤与 `source-footnote` 剥离

- 严重度：minor
- 锚点：AC-0002（`generating` 含可见 stop、`error` 报错容器判定；`reply` 剥离引用芯片）
- 位置：`tests/unit/test_t0402_gemini_probes_js.py:192-239`；`src/backend/cbrowser/agent_executor/sites/gemini_probes.py:244,464-465,480-483`
- 问题：`_SKIP_SEL` 含 `source-footnote`，但 turns 场景仅放入 `source-inline-chip`；status 的 generating 场景 stop 钮仅有可见且未禁用一态，`gemini_probes.py:465` 的 `!_visible(b) || b.disabled` 过滤无禁用/隐藏形态场景；`pushErr` 的 `_visible` 过滤使隐藏报错横幅不计入 `error_signals` 一点未测（stub `getBoundingClientRect` 恒为 100x20，opacity:0 仅出现在不做可见性过滤的 loading 动画上）。上述任一过滤回归后 Node 直测仍全绿；现有可见 stop、未就绪生成图、可见配额横幅、classifier 纯函数与实机证据已覆盖 AC 主路径，故仅记 minor。
- 建议：补 disabled/hidden stop、opacity:0 报错横幅与 `source-footnote` 元素场景，断言 `has_stop_button` / `error_signals` / `reply` 纯净文本不变。

### t0402_test_f0007 - account / upload-preview / hydration / plus-menu 四个 JS 探针仍无 Node 真实执行

- 严重度：minor
- 锚点：AC-0001（`status` 登录态/套餐提取）、AC-0003（`send-image` 预览与进度条选择器）
- 位置：`tests/unit/test_t0402_gemini_probes_js.py:20-25`；`tests/unit/test_t0402_gemini_site_cli.py:400-401,460-488`；`src/backend/cbrowser/agent_executor/sites/gemini_probes.py:321-359,620-685`
- 问题：Node 直测仅导入执行 turns/status/chats/modes 四个生产探针字符串（已核实为真实 `eval` 生产常量，非复制实现）；`_JS_ACCOUNT_PROBE`（登录/plan 正则）、`_JS_UPLOAD_PREVIEW`（`img[src^="blob:"]`、spinner、配额横幅）、`_JS_HYDRATION_STATE`（readyState + spinner 可见性）、`_JS_PLUS_MENU_ITEMS`（`mat-icon` 图标名提取）仍由 `FakeSession.extract` 按标记回填 Python 对象，单元层零执行。对应 Python 门控（轮询等待、分类、status 全字段、登录拦截、spinner 卡滞）均已真实受测，且修复后实机 `50_`-`53_` 已覆盖真实 DOM，故不阻断；但选择器层回归在单测中不红。
- 建议：按同模式补四个探针的 Node 场景，或在测试文件头明确记录接受「选择器层由实机覆盖」的决策。

### t0402_test_f0008 - `reply` 错误态用例对 `error_code` 仅作真值断言

- 严重度：minor
- 锚点：AC-0002（`reply` 错误摘要）
- 位置：`tests/unit/test_t0402_gemini_site_cli.py:1231-1233`
- 问题：`assert out["data"]["error_code"]` 只验非空，该场景（"Something went wrong" 无关键词命中）应得的具体期望 `generation_failed` 未被断言，任意非空错误码均可通过。
- 建议：收紧为 `== "generation_failed"`。

## 结论

- 前轮 finding 复核：
    - `t0402_test_f0001`（important）：已消除（残余 minor 见 f0006/f0007）。Node 直测直接导入生产 `_JS_TURNS_PROBE` 等常量并在 Node 中 `eval` 执行（`tests/unit/test_t0402_gemini_probes_js.py:20-25,276-310`），turns 精确断言无障碍前缀/引用芯片/`sup`/`<ol>` 清洗结果与 uploaded/generated 图像元数据，status/chats/modes 亦有精确断言；同时补齐 `chats --query`（含按 chat_id 子串）、`select-chat` 精确 ID 与 `/app/<id>` URL、无效 hex 重定向与 `.load-turn-error` 的 `target_not_found`、含数字/下划线标题按标题解析、`chat-status` CLI `idle`/`error` 分支、`reply --wait`/`--chat` 与图像元数据（`tests/unit/test_t0402_gemini_site_cli.py:1152-1295`）。以 diff/代码为准，非采信处置表。
    - `t0402_test_f0002`（important）：已消除。新增可控延迟经生产轮询探针推进而非同步捷径——水合由 turns 探针逐次递减（`tests/unit/test_t0402_gemini_site_cli.py:452-459`）、上传预览由 preview 探针逐次递减并翻转 ready、spinner 卡滞时留在未就绪（`460-481`）、生成图 ready 由 status 探针逐次递减后翻转（`495-501`）；相应断言预览轮询次数 ≥3 且卡滞时 `turns` 为空、西语标签 + `image_create` 图标激活、工具缺失 `unsupported_capability`、永不就绪时 `submitted_outcome_unknown` 且仅一轮（`1298-1387`）；`delete-chat` 已响应状态探针 `hasItem` 并走对话框关闭 + 侧边栏移除主路径，含本地化标签、删除未生效 `verification_failed`、URL 滞留但侧边栏消失三路（`390-395,1432-1477`）。
    - `t0402_test_f0003`（important）：t0402 归属部分已消除，范围外部分同意遗留 `t0403`。`.scratch/gate_evidence_t0402/manifest.json` 已刷新为 8/9 套件通过（unit 776 达基线、contract 389 passed/1 skipped、protocol/requirements/design_lint/design_check/frontend_test/frontend_build 日志均通过，worktree 已补 `node_modules`）；`integration` 唯一失败仍为 `tests/integration/test_t0352_chrome_exporter_e2e.py:480` 硬编码 `startswith("158.")` 与宿主机 Chrome 159 不符（24 passed, 1 failed），属 t0402 范围外环境漂移，`t0403` 已在主仓立项承接，不再阻断本 task。
    - `t0402_test_f0004`（minor）：已消除。动作集合由子集包含收紧为相等断言并补 `aliases`/`network_policy` 与 4 个写动作及 `select-chat`/`send`/`create-image`/`download-image` 的 `params_schema` 必填与属性断言（`tests/unit/test_t0402_gemini_site_cli.py:568-606`）；`status` 全字段、`models` 的 `description`/`selected`/`locked` 及站内未登录拦截均已断言（`744-781`）。
    - `t0402_test_f0005`（minor）：已消除。补同步 `send` 成功返回 `completed` 与回复（`1256-1263`）、空文件与非图魔数上传拒绝（`1327-1343`）、`download-image` 落盘字节与 `sha256` 一致性及 `--turn`/`--image-index` 越界（`1390-1429`）。
- 改测方向复核：无迁就实现的改测。唯一改动的既有测试 `tests/unit/test_t0386_skill_site_contract.py` 仅将站点数 14→15 并新增 `US-fae` 硬编码黑名单，均有 spec 归因且方向严格；门禁基线 672→776 为提高门槛。危险模式扫描：两文件无 `.skip`/`.only`/恒真断言/注释断言/删除断言；`tests/unit/test_t0402_gemini_probes_js.py:278-279` 的 node 缺失跳过为仓库既有模式（`test_t0380`/`test_t0387` 同款），且本机 node v26 实测 5 passed 无跳过；`test_wait_for_submission_ack`（`tests/unit/test_t0402_gemini_site_cli.py:1067-1089`）对 `read_status` 的 monkeypatch 已调查——被测 ack 决策逻辑本身真实执行、仅页面状态协作者被打桩，并有 CLI 级用例佐证（`1098-1119`），不构成 mock 被测逻辑。定向复跑 `tests/unit/test_t0402_gemini_site_cli.py` + `test_t0402_gemini_probes_js.py` 共 31 passed。
- 本轮新发现：3 条，均为 minor（`t0402_test_f0006`–`f0008`）。
- 未进表的提示：
    - `FakeSession.wait_for` 恒返回 True（`tests/unit/test_t0402_gemini_site_cli.py:253-254`），`_ensure_gemini_ready` 的 composer 就绪表达式在单测层被短路；有 snapshot/account 探针与实机覆盖，属框架边界残余，不单独成 finding。
    - Node stub 的 `innerText` 等价于 `textContent`、矩形恒定，与真实浏览器的块间换行/零尺寸判定有保真度差；当前场景均走结构化提取或单行文本，未影响断言有效性，后续扩场景时需留意。
    - 实机证据只读核对：`50_limit0` 报 `invalid_params`、`51c`/`51e` 普通 new-chat 清零 temp 与旧轮次、`52c` 捕获 `generating`、`53b`/`53c` 冷导航水合后 `completed` + reply、`53d` 图片识别回复、`53e` 生成 2048x2048 图（1,475,537 字节）与 `53f2` 补下同 sha256、`53g` 删除成功且 `53h` 复检 `target_not_found`、`53j` models name/description 分离，均与声称一致。
- 总体判断：前轮 3 条 important 已消除（f0003 范围外部分合法遗留 t0403），本轮仅余 3 条 minor，AC-0001 至 AC-0005 打勾均成立，本轮评审判 PASS。
- 系统性 follow-up：`t0403` 已存在并承接 Chrome 159 门禁断言；本轮 3 条 minor 按处置表转旁支草稿记遗留即可，无新系统性缺口。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。定向复跑 31 passed 含注册表/schema 用例，动作集合相等断言、别名与策略、`params_schema` 必填/属性、读写级别及 `--profile`/`--confirm` 门禁均有断言（`tests/unit/test_t0402_gemini_site_cli.py:568-626`）。
- AC-0002：TICK-VALID，re_verified。Node 直测真实执行生产 turns/status/chats/modes 探针并精确断言清洗、状态信号与字段；CLI 层补齐 `--query`、精确 ID/URL、标题解析、加载错误与 `idle`/`error` 分支（`tests/unit/test_t0402_gemini_probes_js.py:294-366`；`tests/unit/test_t0402_gemini_site_cli.py:1152-1233`）。
- AC-0003：TICK-VALID，re_verified。确认门禁、同步/await 发送与超时不重试、上传预览轮询门控与卡滞失败、西语标签图标激活与实像素延迟/超时、下载字节与 sha256、删除三路核验均有可判别断言（`tests/unit/test_t0402_gemini_site_cli.py:609-626,1256-1477`）。
- AC-0004：TICK-VALID，re_verified。刷新后的门禁留档 8/9 套件通过（unit 776 达基线、contract 与前端五套件日志通过），定向 31 用例独立复跑通过；`integration` 唯一失败为范围外 Chrome 159 硬编码断言，已遗留 `t0403`。
- AC-0005：TICK-VALID，trust_prior。[deploy] 无法离线复验，依赖 `.scratch/e2e_t0402/` 修复后复验证据（`50_`–`53_` 系列），reviewer 已只读核对回执内容与图片尺寸/同 sha256，逐项与声称一致。

coverage = 4/5

verdict: PASS

## Round 3 (2026-12-15T18:13:07+08:00)

reviewed_scope: 1a2ce139a5bdc3ca

## Findings

本轮零新 finding。

## 结论

- 前轮 finding 复核：
    - `t0402_code_f0010`（important，测试侧锁定）：已锁定。`test_chat_target_invalid_id_never_falls_back_to_homepage`（`tests/unit/test_t0402_gemini_site_cli.py:1534-1548`）经真实 CLI 入口循环断言 `chat-status`/`reply`/`send`/`download-image` 带无效 `--chat` 均报 `target_not_found` 且 `sess.turns == []`（发送未落盘）；`test_chat_target_already_on_page_still_waits_hydration`（`1551-1567`）先断言历史未水合（`turns == []`）再断言续发 `turn_index == 1`，跳过水合时该断言必红。生产侧对应 `ensure_chat_target` 落地校验（`src/backend/cbrowser/agent_executor/sites/gemini_dom.py:236-265`）与同址仍走水合（`gemini_dom.py:167-200`）。实机 `.scratch/e2e_t0402/54a_status_invalid.json`、`54b_send_invalid.json`、`54c_delete_invalid.json` 三路均报 `target_not_found` 且回执含重定向落地 URL。
    - `t0402_code_f0011`（important，测试侧锁定）：已锁定。删除失败场景新增水合延迟（`tests/unit/test_t0402_gemini_site_cli.py:1464-1478`，`hydration_delay_polls=3`），经真实 CLI 断言 `verification_failed` 且侧边栏仍含目标会话；Fake 水合经 turns 探针逐次推进（`452-459`），旧版「重开后单次采样 0 轮次即判删除」在该场景下必假报 `deleted` 而红。生产侧 settled 复检在 `gemini_dom.py:739-743`。实机 `55c_eps_delete.json`、`55d_gamma_cleanup.json`、`55g_zeta_delete.json` 连续删除成功回执与声称一致。
    - `t0402_code_f0012`（important，测试侧锁定）：已锁定。既有 ack 用例新增三路过期 ack 断言（`tests/unit/test_t0402_gemini_site_cli.py:1097-1112`）：上一轮 `completed`、`idle`、无停钮/忙标记的 `generating` 经生产 `_finish_no_wait` 均须抛 `submitted_outcome_unknown`，且确认路断言 `turn_count == 2`；旧版「到期透传旧状态」对前两路必红。生产侧 `_ack_confirmed`/`_finish_no_wait` 在 `src/backend/cbrowser/agent_executor/sites/gemini.py:150-183`，两处调用点在 `321-323`、`393-396`。实机 `54e_nowait_valid.json`（`generating`、`turn_count=2`）→`54f_reply_wait.json`（`completed` 读回）闭环一致。
    - `t0402_test_f0006`（minor）：仍存在，遗留 `t0404` 处置成立。Node 场景仍缺禁用/隐藏 stop、隐藏报错横幅过滤与 `source-footnote` 剥离（`tests/unit/test_t0402_gemini_probes_js.py:192-239`），本轮未改；主仓草稿 `t0404`（`gemini_probe_coverage_and_complexity_baseline`，draft）note 逐项承接该缺口，非阻断。
    - `t0402_test_f0007`（minor）：仍存在，遗留 `t0404` 处置成立。Node 直测仍仅执行 turns/status/chats/modes 四探针（`tests/unit/test_t0402_gemini_probes_js.py:20-25`），account/upload-preview/hydration/plus-menu 仍由 Fake 回填；对应 Python 门控与实机覆盖已在 Round 2 核实，`t0404` 已承接补齐或记录接受决策。
    - `t0402_test_f0008`（minor）：仍存在，遗留 `t0404` 处置成立。`reply` 错误态仍仅真值断言 `error_code`（`tests/unit/test_t0402_gemini_site_cli.py:1249`），未收紧为 `generation_failed`；`t0404` note 已承接。
    - `t0402_test_f0001`–`f0005`：Round 2 已逐条核实消除，本轮 diff 未回退其断言（定向复跑 33 passed，见下），结论沿用。
- 改测方向复核：无迁就实现的改测。本轮测试增补全部为收紧方向且具可证伪性——无效 `--chat` 由旧行为「首页 idle/照常发送」收紧为 `target_not_found` 且零落盘、过期 ack 由「透传旧状态」收紧为 `submitted_outcome_unknown`、删除失败场景新增水合延迟后仍须 `verification_failed`；三者对修复前实现均必红，非把预期改成当前输出。危险模式扫描：两测试文件无 `.skip`/`.only`/恒真断言/注释断言/删除断言，无 timeout 放宽；`tests/unit/test_t0402_gemini_probes_js.py:279` 的 node 缺失跳过为既有模式且本机 node 实测未跳过；`test_wait_for_submission_ack_*` 对 `read_status` 的 monkeypatch 仅打桩页面状态协作者、ack 决策逻辑本身真实执行，并有 CLI 级确认路用例佐证（`1115-1136`），不构成 mock 被测逻辑。定向复跑 `tests/unit/test_t0402_gemini_site_cli.py` + `test_t0402_gemini_probes_js.py` 共 33 passed（Round 2 为 31，新增 2 个用例）。
- 本轮新发现：0 条。
- 未进表的提示：
    - ack 过期目前锁定在 `_finish_no_wait` 决策层加 CLI 确认路，未单独驱动 CLI 级 10s 等待到期路径；两处调用点同构且确认路已锁 `turn_count`，属可选覆盖扩展，不单独成 finding。
    - 无效 ID 单测走 Fake 的 settled-empty 分支，redirect 落地分支由实机 `54a`–`54c` 回执（landed `/app`）覆盖，两路合并判别充分；Fake 未建模真实重定向属保真度残余。
    - 门禁留档只读核对：`.scratch/gate_evidence_t0402/manifest.json` 为 8/9 套件通过，`logs/unit.log` 末尾 778 用例达基线，`logs/integration.log` 唯一失败仍为 `tests/integration/test_t0352_chrome_exporter_e2e.py` Chrome 159 硬编码断言（24 passed, 1 failed），已遗留 `t0403`，本轮未重跑全量门禁。
- 总体判断：新增三组断言全部真实判别、无弱化/恒真/迁就实现，前轮 minor f0006–f0008 遗留 `t0404` 成立，本轮判 PASS。
- 系统性 follow-up：`t0403` 承接 Chrome 159 门禁断言，`t0404` 承接 f0006–f0008 与复杂度基线，两者均已在主仓立项（draft），无新缺口。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。定向复跑 33 passed 含注册表/schema 与门禁用例，别名、策略、12 动作相等断言与 `params_schema` 必填断言未回退（`tests/unit/test_t0402_gemini_site_cli.py:568-626`）。
- AC-0002：TICK-VALID，re_verified。无效 `--chat` 四路 `target_not_found` 且零落盘、同址水合后 `turn_index == 1` 两组新用例经真实 CLI 入口锁定（`tests/unit/test_t0402_gemini_site_cli.py:1534-1567`），Node 四探针与四态判别断言沿用 Round 2 核实结论。
- AC-0003：TICK-VALID，re_verified。三路过期 ack 均抛 `submitted_outcome_unknown` 并锁确认路 `turn_count`（`tests/unit/test_t0402_gemini_site_cli.py:1097-1112`），删除失败在水合延迟下仍报 `verification_failed`（`1464-1478`），上传/生图/下载字节断言未回退。
- AC-0004：TICK-VALID，re_verified。门禁留档 8/9 套件通过且 unit 778 达基线（`.scratch/gate_evidence_t0402/manifest.json`、`logs/unit.log`），定向 33 用例独立复跑通过；integration 唯一失败为范围外 Chrome 159 断言，已遗留 `t0403`。
- AC-0005：TICK-VALID，trust_prior。[deploy] 无法离线复验，依赖 `.scratch/e2e_t0402/` 修复后证据，reviewer 只读核对 `54a`–`54c` 无效定向三路 `target_not_found`、`54e`/`54f` 生成中到完成闭环、`55c`/`55d`/`55g` 连续删除成功，逐项与声称一致。

coverage = 4/5

verdict: PASS
