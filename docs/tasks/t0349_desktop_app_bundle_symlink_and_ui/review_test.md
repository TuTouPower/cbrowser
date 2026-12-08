# Task review t0349（reviewer_focus: 测试）

- task：`t0349_desktop_app_bundle_symlink_and_ui`
- spec：`docs/tasks/t0349_desktop_app_bundle_symlink_and_ui/task.md`
- diff_anchor：`1c480c909f96df546e0c523538824a1fe137451b`
- target：`git diff 1c480c909f96df546e0c523538824a1fe137451b`
- round：1
- reviewed_at：2026-12-08T20:13:32+08:00

## Findings

### t0349_test_f0001 - 卸载保留应用数据的断言与被测代码无关，恒真

- 严重度：important
- 锚点：AC-0002「移除链接不删除应用数据」
- 位置：`tests/unit/test_t0349_desktop_install.py:78-92`（`test_uninstall_removes_link_but_keeps_application_data`）
- 问题：测试自建 `data_root = tmp_path / "app-data"` 并写入 `state/state_checkpoint.json`，随后调用 `desktop_app.uninstall_link(name="cbrowser", applications_dir=applications)`。`uninstall_link`（`scripts/desktop_app.py:117-132`）不接受也不解析任何数据根，测试也未设置 `CBROWSER_DESKTOP_DATA_ROOT` 或 monkeypatch `default_data_root`。该哨兵文件在断言前从未被任何被测代码触及，断言 `(data_root / "state" / "state_checkpoint.json").is_file()` 不可能失败。若未来 `uninstall_link` 增加清理 `~/Library/Application Support/cbrowser`（或环境变量数据根）的行为，本测试仍为绿，AC-0002 该子句无任何可信证据。
- 建议：monkeypatch `CBROWSER_DESKTOP_DATA_ROOT`（或 `desktop_app.default_data_root`）指向 `tmp_path` 数据根，让被测卸载路径能解析到该根，再断言哨兵文件存活且链接消失；或改为经 `main(["uninstall", ...])` 的真实 CLI 路径验证。

### t0349_test_f0002 - 清理数据测试会删除开发者真实 `~/Library/Logs/cbrowser`

- 严重度：important
- 锚点：行为缺陷（测试非隔离、破坏性副作用，门禁每次运行都可能触发）
- 位置：`tests/unit/test_t0349_desktop_install.py:104-113`（`test_purge_requires_explicit_confirmation`）；`scripts/desktop_app.py:165-168`
- 问题：`purge_desktop_data(..., confirm=True)` 除删除传入的 `data_root` 外，还无条件执行 `shutil.rmtree(Path.home() / "Library" / "Logs" / "cbrowser")`（存在时）。测试只把 `data_root` 指到 `tmp_path`，日志路径仍指向真实 home；`tests/conftest.py` 未重定向 `HOME`，`scripts/run_gates.sh` 也不隔离 home。复现：先 `mkdir -p ~/Library/Logs/cbrowser/marker`，再跑该用例，真实目录被删。桌面版正是把日志写在该目录（`desktop_runtime.desktop_log_dir`），因此跑过一次桌面应用后每次门禁都会丢日志。该删除路径也不受 `CBROWSER_DESKTOP_LOG_DIR` 控制，测试无法用环境变量规避。
- 建议：用例内 `monkeypatch.setenv("HOME", str(tmp_path))`（或 monkeypatch `desktop_app.Path.home`）并预置临时日志目录，断言删除范围只落在 tmp；生产侧把日志路径改为可注入/复用 `desktop_runtime.desktop_log_dir`（后者属代码 review 范畴，此处仅要求测试不得触碰真实 home）。

### t0349_test_f0003 - 打包测试只测装配，不验证真实构建/签名与「可启动」

- 严重度：minor
- 锚点：AC-0001「构建命令产出可启动的 macOS `.app`…启动与运行不依赖 Docker」
- 位置：`tests/unit/test_t0349_desktop_build.py:37-73`（`_assemble` / `test_build_assembles_bundle_layout_and_version_stamp`）
- 问题：用例固定传 `compile_window_shell=False`、`install_python=False`、`codesign=False` 且用 `_fake_shell` 冒充 `Contents/MacOS/CbrowserDesktop`，因此 `swiftc` 编译、CPython 前缀复制与依赖安装、adhoc 签名三条真实构建路径均无自动化覆盖，「可启动」「不依赖 Docker」也无断言。本次复核独立确认 `.scratch/desktop_build/cbrowser.app` 存在（110M、壳为 Mach-O arm64、`codesign --verify --deep --strict` 通过、`Resources/python` 以 `Resources/backend` 为 PYTHONPATH 可导入 `cbrowser.next_core.cli`），故打勾有手工证据支撑，但无自动化回归。另有弱断言：`stamp["git_commit"] != ""` 不可能失败（`git_commit()` 失败时返回 `"unknown"`）；`test_read_version_points_at_project_version` 硬编码 `"2.0.0"`，`read_version` 即使返回常量也能通过。
- 建议：增加按 `swiftc` 可用性/环境变量开关的 smoke 构建用例（真实 `compile_window_shell=True` + `codesign=True` 到 tmp，断言 Mach-O 与签名校验）；`git_commit` 断言改为 40 位 hex 或显式接受 `"unknown"` 的分支；`read_version` 断言改为与测试内解析 `pyproject.toml` 的结果比对。

### t0349_test_f0004 - `/session` 不可达只在自建路由上验证，未触达真实 router 配置

- 严重度：minor
- 锚点：AC-0004「远程观景导航与 `/session` 入口按能力标志隐藏或不可达」
- 位置：`src/frontend/src/features/desktop/t0349_desktop_ui.test.tsx:292-311`（`redirects /session deep links back to the environment list`）
- 问题：用例在测试内自建 `<Route path="/session/:profileId?" element={<DesktopSessionGuard>…}>`，只证明 guard 组件会重定向；`src/frontend/src/app/router.tsx:43-48` 是否真的用 `DesktopSessionGuard` 包裹 `SessionPage` 未被任何测试触达。若 router 漏包 guard，本用例仍绿，AC 的「不可达」缺乏真实入口证据。
- 建议：用 `createMemoryRouter(routes, { initialEntries: ["/session/p1"] })` 渲染导出的 `routes`，断言落在环境列表且不渲染 `SessionPage`。

### t0349_test_f0005 - windows 不可运行只断言标签文本，未验证「可读原因」与能力下发链路

- 严重度：minor
- 锚点：AC-0004「对 `windows` 平台环境展示不可运行状态与可读原因」
- 位置：`src/frontend/src/features/desktop/t0349_desktop_ui.test.tsx:328-350`（`marks un-runnable platforms and disables their start action`）
- 问题：用例直接给 `EnvironmentTable` 传 `runnablePlatforms={["macos"]}`，断言 `env-platform-unrunnable-p1` 含子串 `"Not runnable"` 与 `env-action-start-p1` 被禁用；原因文案只挂在 `title={t("desktopPlatformNotRunnableReason")}`（`EnvironmentTable.tsx:448-455`），用例未断言该属性，故「可读原因」无证据。同时 `EnvironmentListPage` 把 `capabilities.runnable_platforms` 传给表格的链路未被验证，`macos` 行在桌面能力下仍可启动也没有正向用例（若 `includes` 判断反转，windows 用例仍通过）。
- 建议：断言 `title` 等于 `en.desktopPlatformNotRunnableReason`；增加一条以 desktop capabilities stub 渲染 `EnvironmentListPage` 的用例，同时断言 windows 行标记出现、macos 行启动按钮可用。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：本轮为 Round 1，无。
- 改测方向复核：diff 未修改或删除任何既有测试文件（`git diff --name-status` 无 `M`/`D` 测试项），不存在迁就实现的改测。
- 本轮新发现：5 条（2 important、3 minor）。
- 未进表的提示：
    - AC-0004「桌面模式下…编辑/复制/重置/删除、启停/重启、预览、分组、代理、设置、受管扩展与恢复点完整可用」在桌面能力态下无回归用例，现有覆盖来自 Docker 能力态的既有 823 条前端测试；能力门控目前只改动「打开」动作，风险低，建议后续补一条桌面态列表页多动作可用性用例。
    - `t0349_desktop_ui.test.tsx:374-384` 只直接测 `redactLogText`，未验证 `frontendLog`/`toMessage` 写入环形缓冲后的脱敏链路；后端 `desktop_runtime.configure_desktop_logging` 已有真实文件级脱敏用例。
    - `cli.py` 的 `serve --desktop` 分支（`ensure_loopback_host(args.host)`、`--desktop` 与 `--docker-backend` 互斥、`CBROWSER_DESKTOP_READY` 输出）无测试，回环绑定只由 `ensure_loopback_host` 单测覆盖。
    - `test_ensure_desktop_layout_creates_private_directories` 未覆盖实现新增的 `imports` 目录（`desktop_runtime.py:113`），属可选补强。
- 总体判断：AC-0001/0003/0004/0005 的桌面特有行为有真实测试支撑；AC-0002 的「卸载保留数据」证据恒真（f0001），且测试套件存在删除真实 home 日志的破坏性副作用（f0002），两条 important 未解决，本轮 FAIL。
- 系统性 follow-up：无（f0001/f0002 均为本 task 内可立即修复的测试缺陷）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_build_assembles_bundle_layout_and_version_stamp`/`test_build_does_not_bundle_the_cloakbrowser_engine`/`test_build_rejects_missing_frontend_build` 覆盖装配布局、版本戳与不内置内核；真实产物 `.scratch/desktop_build/cbrowser.app` 经独立复核为 110M 签名 Mach-O 包且内嵌 Python 可导入控制枢纽，启动路径靠手工证据（自动化缺口见 f0003）。
- AC-0002：TICK-VOID，trust_prior。安装/拒绝同名/显式替换/拒绝删真实包/`purge` 需确认均有真实用例，但「移除链接不删除应用数据」仅有恒真断言（f0001），该子句无可信证据。
- AC-0003：TICK-VALID，re_verified。`test_ensure_desktop_layout_creates_private_directories` 断言 7 个目录 `0700`，`test_missing_password_file_generates_private_credential` 断言凭据 `0600` 且内容一致，`test_runtime_descriptor_has_version_and_no_secret` 断言描述文件 `0600` 且不含凭据；`test_desktop_cold_start_without_password_file_and_capability_contract` 以真实 56661 占用场景驱动 `bootstrap_desktop` 并断言 401、`csrf_invalid`、`origin_forbidden`、`unsupported_platform`；会话文件 `0600` 由既有 `tests/unit/test_t120_persistent_admin_sessions.py:74,99` 覆盖。
- AC-0004：TICK-VALID，re_verified。`hides the remote-view navigation entry in desktop mode`、`redirects /session deep links back to the environment list`、`activates the native window instead of navigating to /session`、`locks environment creation to macOS and defaults the platform`、`marks un-runnable platforms and disables their start action` 与 `states the browser-arguments-only IP protection level and the local-only note` 均为真实渲染/点击断言；router 接线与原因文案缺口见 f0004/f0005。
- AC-0005：TICK-VALID，re_verified。`test_login_error_does_not_echo_the_submitted_password` 断言错误体不含提交口令，`test_configure_desktop_logging_writes_private_redacted_file` 断言真实日志文件 `0600` 且 `token=` 值不落盘，`test_redactor_masks_cookie_password_and_token_shapes` 与 `test_clipboard_text_is_never_logged` 覆盖 Cookie/令牌/剪贴板，前端 `masks cookies, passwords and bearer tokens` 覆盖 `redactLogText`。

coverage = 4 / 5

reviewed_scope: 52f2129b4e02e734

verdict: FAIL

## Round 2 (2026-12-08T20:37:52+08:00)

- target：`git diff 1c480c909f96df546e0c523538824a1fe137451b`
- round：2
- reviewed_at：2026-12-08T20:37:52+08:00

### 本轮 Findings

无新增 finding（Round 1 全部 5 条 finding 已消除，全量单测/集成测/前端测试/设计门禁/协议漂移与契约测试均实跑通过，未发现新的测试弱化或危险模式）。

### 结论

- 前轮 finding 复核：
    - `t0349_test_f0001`（important）：**已消除**。`scripts/desktop_app.py:167-200` 为 `uninstall_link` 增加 `data_root`/`log_root` 参数与 `UninstallReceipt`；`tests/unit/test_t0349_desktop_install.py:104-133`（`test_uninstall_removes_link_but_keeps_application_data`）将 `data_root=data_root` 传入 `uninstall_link`，同时 monkeypatch `desktop_app.shutil.rmtree` 在被调用时主动失败，并断言 `receipt.removed is True`、`receipt.data_root == data_root`、链接已删除且哨兵文件 `state/state_checkpoint.json` 仍在磁盘上，断言与被测代码已建立真实因果链路。
    - `t0349_test_f0002`（important）：**已消除**。`scripts/desktop_app.py:51-67,219-244` 新增 `log_root_for(data_root, log_root)` 使自定义 `data_root` 仅清理 `<root>/logs` 而不再无条件删除真实 `~/Library/Logs/cbrowser`；`tests/unit/test_t0349_desktop_install.py:145-162`（`test_purge_requires_explicit_confirmation`）显式传入 `tmp_path` 下的 `log_root`，并新增 `test_purge_custom_root_never_touches_real_logs`（`:165-190`）通过重定向 `HOME` 与清除 `CBROWSER_DESKTOP_LOG_DIR`/`CBROWSER_DESKTOP_DATA_ROOT` 实证清理自定义数据根不会波及用户日志目录；`tests/unit/test_t0349_desktop_runtime.py:205-220`（`test_configure_logging_custom_root_uses_root_logs`）同步覆盖日志配对路径。
    - `t0349_test_f0003`（minor）：**已消除**。`tests/unit/test_t0349_desktop_build.py:106-129` 新增 `test_build_compiles_swift_shell_and_signs_bundle`（仅在缺失 `swiftc`/`codesign` 工具链时跳过；在本机 macOS 实跑通过），以 `compile_window_shell=True`、`codesign=True` 真实编译窗口壳、校验 Mach-O 魔数并执行 `codesign --verify --deep --strict`；`:77-79` 将 `git_commit` 改为非 `"unknown"` 时严格校验 40 位十六进制 SHA；`:132-135` 改为直接读取 `pyproject.toml` 比对 `read_version()`。另独立复核 `.scratch/desktop_build/cbrowser.app`：`CbrowserDesktop` 为 `Mach-O 64-bit executable arm64`、`codesign --verify --deep --strict` 通过、`desktop_build.json` 版本与 commit 完整、内嵌 `Contents/Resources/python/bin/python3` 可导入 `cbrowser.next_core.cli`。
    - `t0349_test_f0004`（minor）：**已消除**。`src/frontend/src/features/desktop/t0349_desktop_ui.test.tsx:303-328`（`routes /session through the real router to the environment list`）改为直接使用 `src/frontend/src/app/router.tsx` 导出的 `routes` 构建 `createMemoryRouter(routes, { initialEntries: ["/session/p1"] })` 并渲染 `<RouterProvider router={router} />`，断言落回 `env-list-page` 且未渲染 `SessionPage`。
    - `t0349_test_f0005`（minor）：**已消除**。`src/frontend/src/features/desktop/t0349_desktop_ui.test.tsx:345-383` 在 `marks un-runnable platforms and disables their start action` 中补齐 `expect(badge).toHaveAttribute("title", en.desktopPlatformNotRunnableReason)`；并新增 `wires capabilities into the list: windows blocked, macOS runnable` 以桌面能力态渲染完整 `EnvironmentListPage`，同时断言 `win1` 展示不可运行标签与原因提示、禁用启动，且 `mac1` 启动按钮保持可用。
- 改测方向复核：无。`git diff --name-status` 中不存在既有测试文件的 `M`/`D` 变更（全部 7 个测试文件均为本 task 新增），未见迁就实现的改测。
- 本轮新发现：0 条。
- 未进表的提示：
    - `tests/unit/test_t0349_desktop_runtime.py:40` 已补齐对 `imports` 目录（`0700`）的校验。
    - 以下范围外/可选覆盖项沿作保留提示（不构成阻断）：`scripts/desktop_app.py` 的 CLI `main()` 子命令解析（`install`/`uninstall`/`status`/`purge-data`）与 `scripts/build_desktop_app.py` 的 `install_python=True` 路径尚无独立自动化测试；`src/backend/cbrowser/next_core/cli.py` 的 `serve --desktop` 命令行入口与 `src/desktop/shell/main.swift` 的 `redactSecrets` 暂无单测；`tests/unit/test_t0349_desktop_build.py:78-79` 在 git 仓库存在时仍允许 `"unknown"` 分支跳过正则校验；前端桌面能力态下对全量 CRUD/扩展/恢复点回归沿用容器态既有 825 条 Vitest 测试支撑。
- 总体判断：Round 1 全部 5 条 finding（含 2 条 important 与 3 条 minor）均已在代码与测试中真实消除，未引入新缺陷或弱化断言，5 条 AC 均有可信自动化或独立核验证据支撑，本轮 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/unit/test_t0349_desktop_build.py`（5/5 通过）覆盖包结构、`Info.plist` 与 `desktop_build.json` 版本标识、不内置 CloakBrowser 内核及真实 `swiftc` 编译与 `codesign --verify --deep --strict` 校验，并经独立核验 `.scratch/desktop_build/cbrowser.app` 为签名 `Mach-O 64-bit executable arm64` 且内嵌 Python 可无 Docker 导入 `cbrowser.next_core.cli`。
- AC-0002：TICK-VALID，re_verified。`tests/unit/test_t0349_desktop_install.py`（10/10 通过）覆盖软链安装、同名拒绝、显式 `--replace`/`--force` 替换与升级版本切换、卸载保留 `data_root` 并阻断 `shutil.rmtree`、显式确认才清理数据及自定义根不误删用户日志；真实 `/Applications` 与 LaunchServices 启动由「可测试性声明」豁免至人工/真机系统验证。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0349_desktop_runtime.py`（13/13 通过）与 `tests/integration/test_t0349_desktop_cold_start.py`（2/2 通过）及全量 `tests/unit/test_t120_persistent_admin_sessions.py` 共同验证 8 个 `0700` 目录、凭据/运行描述/会话文件 `0600`、无口令文件冷启动、仅回环绑定、占 `56661` 避让与未认证/CSRF/Origin 拒绝。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/features/desktop/t0349_desktop_ui.test.tsx`、`t0349_desktop_settings.test.tsx` 与全量 `npm --prefix src/frontend test`（106 文件 825/825 通过，含 `tsc`）及 `design:lint`/`design:check`/`check:api` 通过，覆盖隐藏远程观景导航、真实 `routes` 重定向 `/session`、前置激活、创建锁定 `macos`、`EnvironmentListPage` 下发 `windows` 不可运行原因与 `macOS` 可启动、IP 防护级别及本地提示，并由 `test_t0349_desktop_cold_start.py` 验证后端 `422 unsupported_platform`。
- AC-0005：TICK-VALID，re_verified。`tests/unit/test_t0349_desktop_redaction.py`（3/3 通过）、`tests/unit/test_t0349_desktop_runtime.py` 日志与 `runtime.json` 脱敏用例及 `t0349_desktop_ui.test.tsx` `redactLogText` 用例实跑通过，覆盖登录错误响应、日志、`runtime.json`、剪贴板粘贴与前端日志脱敏。

coverage = 5 / 5

reviewed_scope: ecf0c16b48cf72ac

verdict: PASS

## Round 3 (2026-12-08T21:06:39+08:00)

- target：`git diff 1c480c909f96df546e0c523538824a1fe137451b`
- round：3
- reviewed_at：2026-12-08T21:06:39+08:00

### 本轮 Findings

无新增 finding。本轮重点复核 `tests/unit/test_t0349_desktop_install.py`（新增 3 条：`test_purge_refuses_ancestor_log_root_including_symlinks`、 `test_purge_env_data_root_never_touches_real_logs`、`test_uninstall_guidance_quotes_spaces_and_includes_log_root`）与 `tests/unit/test_t0349_desktop_runtime.py`（新增 1 条：`test_env_data_root_routes_logs_inside_env_root`）及全量交付测试集；所有新增测试均隔离于 `tmp_path` 与 `monkeypatch` 环境变量、直接触达生产逻辑且断言具区分度，未检出危险模式、恒真断言或弱化改测。

### 结论

- 前轮 finding 复核：Round 1 全部 5 条 finding（`t0349_test_f0001`~`t0349_test_f0005`）仍维持已消除状态；Round 2 无新增 finding。
    - `tests/unit/test_t0349_desktop_install.py:198-217`（`test_purge_refuses_ancestor_log_root_including_symlinks`）：在真实父目录与符号链接指向父目录两种场景下验证 `purge_desktop_data(..., confirm=True, log_root=...)` 抛出含 `"ancestor"` 的 `InstallError`，并验证同级目录、哨兵文件与 `data_root` 均未受损。
    - `tests/unit/test_t0349_desktop_install.py:219-242`（`test_purge_env_data_root_never_touches_real_logs`）：通过 `monkeypatch` 重定向 `HOME`、设置 `CBROWSER_DESKTOP_DATA_ROOT` 并清理 `CBROWSER_DESKTOP_LOG_DIR`，验证无参 `purge_desktop_data(confirm=True)` 仅删除环境变量指向的数据根，不波及模拟用户 `~/Library/Logs/cbrowser/desktop.log`。
    - `tests/unit/test_t0349_desktop_install.py:244-260`（`test_uninstall_guidance_quotes_spaces_and_includes_log_root`）：以含空格路径验证 `uninstall_guidance` 输出的 `purge-data` 命令经 `shlex.split` 解析后准确还原 `--data-root`、`--log-root` 与 `--yes`。
    - `tests/unit/test_t0349_desktop_runtime.py:223-245`（`test_env_data_root_routes_logs_inside_env_root`）：通过 `monkeypatch` 重定向 `HOME` 并设置 `CBROWSER_DESKTOP_DATA_ROOT`，验证 `desktop_log_dir()`、`desktop_log_dir_for()` 与 `configure_desktop_logging()` 均将日志写入 `<env_root>/logs/desktop.log` 而不写入用户日志目录，且清理所挂 `FileHandler`。
- 改测方向复核：无。`git diff --name-status 1c480c909f96df546e0c523538824a1fe137451b` 仍无任何既有测试文件的 `M`/`D` 变更（全部 7 个测试文件均为新增），不存在迁就实现的改测。
- 本轮新发现：0 条。
- 未进表的提示：
    - `scripts/desktop_app.py` 的 CLI `main()` 子命令解析（`install`/`uninstall`/`status`/`purge-data`）、`purge_desktop_data` 对 `resolved_logs == home_dir` / `CBROWSER_DESKTOP_LOG_DIR` 祖先路径的直接单测、`scripts/build_desktop_app.py` 的 `install_python=True` 路径、`src/backend/cbrowser/next_core/cli.py` 的 `serve --desktop` 命令行入口与 `src/desktop/shell/main.swift` 的 `redactSecrets` 暂无独立单测；
    - `tests/unit/test_t0349_desktop_build.py:78-79` 在 git 仓库存在时仍保留 `"unknown"` 分支跳过 SHA 正则校验；
    - 前端桌面能力态下对全量 CRUD/扩展/恢复点回归沿用容器态既有 825 条 Vitest 测试支撑。
- 总体判断：Round 3 实跑全部新增与回归套件通过（`t0349` 相关 39/39 pytest 用例、后端全量 `tests/unit` 705/705 与 `tests/integration` 23/23、`.repo_template/tests` 408 passed / 1 skipped、前端 `tsc` + Vitest 106 文件 825/825、`design:lint`/`design:check`/`check:api`/`export_state_protocol.py --check` 均通过），无未解决 critical / important finding 且全部 5 条 AC 为 `TICK-VALID`，本轮 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/unit/test_t0349_desktop_build.py`（5/5 通过）覆盖包结构、`Info.plist` 与 `desktop_build.json` 版本标识、不内置内核及真实 `swiftc` 编译与 `codesign --verify --deep --strict` 校验，并经独立核验 `.scratch/desktop_build/cbrowser.app` 为签名 `Mach-O 64-bit executable arm64`（不含 `engine-cache`、内嵌 Python 可无 Docker 导入 `cbrowser.next_core.cli` 且内嵌 `desktop_runtime.py` 与源码一致）。
- AC-0002：TICK-VALID，re_verified。`tests/unit/test_t0349_desktop_install.py`（13/13 通过）覆盖软链安装、同名拒绝、显式 `--replace`/`--force` 替换与升级版本切换、卸载保留 `data_root` 并阻断 `shutil.rmtree`、显式确认清理、祖先/符号链接日志根拒绝、环境变量与自定义根清理不波及用户日志及含空格引导命令引号转义；真实 `/Applications` 与 LaunchServices 启动由「可测试性声明」豁免至人工/真机系统验证。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t0349_desktop_runtime.py`（14/14 通过）、`tests/integration/test_t0349_desktop_cold_start.py`（2/2 通过）与 `tests/unit/test_t120_persistent_admin_sessions.py`（2/2 通过，16 subtests）共同验证 8 个 `0700` 目录、凭据/运行描述/会话文件 `0600`、无口令文件冷启动、仅回环绑定、占 `56661` 避让与未认证/CSRF/Origin 拒绝。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/features/desktop/t0349_desktop_ui.test.tsx` 与 `t0349_desktop_settings.test.tsx`（9/9 通过）及全量 `npm --prefix src/frontend test`（106 文件 825/825 通过，含 `tsc`）与 `design:lint`/`design:check`/`check:api` 通过，覆盖隐藏远程观景导航、真实 `routes` 重定向 `/session`、前置激活、创建锁定 `macos`、`EnvironmentListPage` 下发 `windows` 不可运行原因与 `macOS` 可启动、IP 防护级别及本地提示，并由 `test_t0349_desktop_cold_start.py` 验证后端 `422 unsupported_platform`。
- AC-0005：TICK-VALID，re_verified。`tests/unit/test_t0349_desktop_redaction.py`（3/3 通过）、`tests/unit/test_t0349_desktop_runtime.py` 日志脱敏与环境变量日志隔离用例及 `t0349_desktop_ui.test.tsx` `redactLogText` 用例实跑通过，覆盖登录错误响应、日志、`runtime.json`、剪贴板粘贴与前端日志脱敏。

coverage = 5 / 5

reviewed_scope: 48e5e7c2bcdbb07d

verdict: PASS
