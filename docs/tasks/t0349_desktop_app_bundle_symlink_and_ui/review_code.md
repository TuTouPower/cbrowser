# Task review t0349（reviewer_focus: 代码）

- task：`t0349_desktop_app_bundle_symlink_and_ui`
- spec：`docs/specs/standalone_desktop_app.md`
- diff_anchor：`1c480c909f96df546e0c523538824a1fe137451b`
- target：`git diff 1c480c909f96df546e0c523538824a1fe137451b`
- round：1
- reviewed_at：2026-12-08T20:30:00+08:00

## Findings

### t0349_code_f0001 - `--replace` 会覆盖非本工具创建的符号链接，与文档断言不符

- 严重度：minor
- 锚点：AC-0002「目标已有同名项时默认拒绝并支持显式替换」的实现与文档一致性；行为缺陷：应用目录内他人创建的符号链接被直接替换
- 位置：`scripts/desktop_app.py:79-97`（docstring 见 `scripts/desktop_app.py:9-11`）
- 问题：`install_link` 仅在目标为真实目录/文件时拒绝，`link.is_symlink()` 且目标不同时直接走 `os.replace` 覆盖，没有任何“本工具创建”的归属标记。实测：在临时应用目录将 `foreign.app` 指向 `/System/Applications/Calculator.app`，`install --replace` 后该链接被改成构建产物链接。但 docstring（“`--replace` only replaces a link this tool manages”）、`docs/guides/desktop_app.md:32` 与 `progress.md` 均声称只替换本工具创建的链接。
- 建议：用状态文件/构建戳记录本工具写入过的链接目标并据此校验；或删除“仅替换本工具创建的链接”的断言，明确 `--replace` 会替换任意同名符号链接（真实应用包仍拒绝）。

### t0349_code_f0002 - `purge-data` 在自定义数据根下仍删除真实用户日志目录

- 严重度：minor
- 锚点：行为缺陷：`--data-root` 只覆盖数据根，日志目录被硬编码为真实用户目录，跨作用域删除
- 位置：`scripts/desktop_app.py:165-168`（重复字面量见 `scripts/desktop_app.py:137`）
- 问题：`purge_desktop_data(data_root=...)` 无条件 `shutil.rmtree(Path.home()/Library/Logs/cbrowser)`，与传入的 `data_root` 无关。`tests/unit/test_t0349_desktop_install.py:111` 以临时数据根调用 `confirm=True`，在运行过桌面版的机器上会顺带删掉真实 `~/Library/Logs/cbrowser`。日志路径在三处硬编码（上述两处 + `desktop_runtime.desktop_log_dir()`），后续一方改动即产生漂移。
- 建议：日志目录统一由 `desktop_runtime.desktop_log_dir()`（尊重 `CBROWSER_DESKTOP_LOG_DIR`）或显式参数取得，并与数据根同源；purge 打印后再删除。

### t0349_code_f0003 - 设置页 IP 防护等级写死，未消费 `ip_protection_level`

- 严重度：minor
- 锚点：AC-0004「如实标注当前仅具浏览器参数层 IP 防护」——当前实现是硬编码文案而非能力值
- 位置：`src/frontend/src/features/settings/SettingsDialog.tsx:213`
- 问题：`StatusBadge` 固定 `t("ipProtectionBrowserArgsOnly")`，`capabilities.ip_protection_level` 未参与渲染；`src/frontend/src/i18n.tsx:693` 与 `:1360` 的 `ipProtectionContainerNetns` 零引用，说明原计划的等级映射未实现。桌面运行时确实上报 `browser_args_only`，故结论正确，但同一组件其余部分均能力驱动，此字段成为例外。
- 建议：按 `capabilities.ip_protection_level` 映射到两个 i18n 键，未知值回退原等级文本。

### t0349_code_f0004 - `configure_desktop_logging(root)` 的 `root` 参数未被使用

- 严重度：minor
- 锚点：行为缺陷：调用方以为日志落在数据根，实际只由 home/env 决定
- 位置：`src/backend/cbrowser/next_core/desktop_runtime.py:300-313`（调用点 `src/backend/cbrowser/next_core/cli.py:274`）
- 问题：函数体只用 `desktop_log_path()`（`~/Library/Logs/cbrowser` 或 `CBROWSER_DESKTOP_LOG_DIR`），`root` 形参完全未读取；CLI 传入 `bootstrap.root` 造成误导，且桌面数据根与日志目录分离未在签名上体现。
- 建议：删除该参数，或改为从数据根/显式 log_dir 推导，并在 docstring 说明日志不在数据根。

### t0349_code_f0005 - 首次冷启动生成的管理员口令在应用内无任何指引

- 严重度：minor
- 锚点：AC-0003「完成管理员凭据冷启动设置」字面满足，但 task.md 范围要求的“本地口令引导”仅落在文档；行为缺陷：新用户双击首启后停在登录页无法进入
- 位置：`src/backend/cbrowser/next_core/desktop_runtime.py:180-183`（生成随机口令）；`src/frontend/src/features/auth/LoginPage.tsx:75`（未改动，仍为 “enter access token”，无桌面分支）
- 问题：实测冷启动生成 32 字符口令写入 `auth/admin_password`（`0600`），日志只记录路径不记口令；首屏登录页没有提示口令文件位置，也没有“首启口令”引导，唯一线索是 `docs/guides/desktop_app.md:55`。用户不读文档就无法登录；同时登录页文案仍是 Docker 版“访问令牌”语义。
- 建议：桌面能力态下在登录页展示口令文件路径/首启提示（或由桌面壳在首启时展示一次），并把文案改为管理员口令。

### t0349_code_f0006 - 桌面壳失败弹窗回显未脱敏的后端 stderr

- 严重度：minor
- 锚点：AC-0005「Cookie、密码、令牌…不出现在…错误响应」——用户可见错误面存在未脱敏通道
- 位置：`src/desktop/shell/main.swift:147`（`stderrTail` 进入 alert）、`:172`（保留末尾 4000 字符）；`src/backend/cbrowser/next_core/desktop_runtime.py:293-313`（脱敏只挂在文件 handler）；`src/backend/cbrowser/next_core/cli.py:192`（stderr 仍是未脱敏 `basicConfig`）
- 问题：`redact` 只作用于 `desktop.log` 文件 handler；后端进程 stderr 原样保留并被 Swift 壳在启动失败时整段展示。任何进入 stderr 的敏感形状（代理 URL、令牌、Cookie 片段）都会绕过脱敏直达用户错误面。当前扫描到的 `next_core` 日志未发现明文口令/代理 URL，故按防御缺口记 minor，而非已发生的泄漏。
- 建议：CLI 侧为 stderr 也挂 `RedactingFormatter`（或在壳端对 `stderrTail` 套同类脱敏）后再展示。

### t0349_code_f0007 - 过短的管理员口令文件被静默忽略并替换为新口令

- 严重度：minor
- 锚点：行为缺陷：显式配置的口令被无声弃用，用户配置的正确口令无法登录，应用仍正常启动
- 位置：`src/backend/cbrowser/next_core/desktop_runtime.py:168-173`
- 问题：配置的 `--admin-password-file` / `CBROWSER_ADMIN_PASSWORD_FILE` 内容 < 8 字节时只记 warning，随后回退到本地文件或重新生成随机口令并覆盖 `auth/admin_password`。容器版 `src/backend/cbrowser/next_core/asgi_app.py:96-102` 没有该长度门禁，两种形态口令语义不一致；配置者只会看到登录失败，日志里的 warning 是唯一线索。
- 建议：配置了但过短时显式失败（`SystemExit` 带原因），或与容器形态保持同一语义；不要静默改写管理员口令来源。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：无
- 本轮新发现：7 条（全部 minor）
- 未进表的提示：
    - 文件过大（实现源码阈值 400，本 task 净增）：`src/frontend/src/features/profiles/ProfileForm.tsx` 724 行（+59）、`EnvironmentListPage.tsx` 643 行（+20）、`EnvironmentTable.tsx` 525 行（+24）。按降级规则不单独出 finding；ProfileForm 的表单状态/基线同步已接近需要拆分。
    - 复杂度：`ProfileForm` 组件函数因“平台锁定 + 基线同步 + 平台切换保持分辨率”三组分支，近似 CC ≥ 10，建议后续抽成独立 hook；未产生可观测缺陷，仅提示。
    - 零引用导出：`useDesktopCapabilities.ts:46 isPlatformRunnable`、`:55 lockedPlatform` 无引用，而 `ProfileForm.tsx:253-260` 与 `EnvironmentTable.tsx:382-384` 各自内联了同一规则（漂移风险）；`i18n.tsx:693/1360 ipProtectionContainerNetns`、`desktop_runtime.py:285 read_runtime_descriptor` 亦为零引用。
    - 端口选择 `port_is_available` 采用 bind-close-bind 探测（`desktop_runtime.py:191-207`），存在 TOCTOU；`_ephemeral_port` 去重 `while` 无上界（`desktop_runtime.py:226-239`）。实际失败时 uvicorn 退出并由壳弹错，未观察到静默错误，仅提示。
    - 范围外观察：无。Docker 模式前端未削弱（全量 Vitest 823 passed），`test:types`、`design:lint`、`design:check`、`check:api` 均通过。
- 总体判断：AC-0001..AC-0005 均有真实实现与可复验证据，未发现 critical/important；7 条 minor 不阻断 PASS，建议 f0001/f0002 随收尾文档同步修正（前者改断言或加归属校验，后者收敛日志目录来源）。
- 系统性 follow-up：无；如后续处理 f0001 的链接归属与 f0002 的日志目录作用域，可并入桌面版运维/安装后续切片。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`pytest tests/unit/test_t0349_desktop_build.py` 4 passed（布局/版本戳/`engine_bundled=false`/无 `Chromium.app`）；实测 `.scratch/desktop_build/cbrowser.app`：`Contents/Resources/python/bin/python3` 的 `sys.prefix` 指向包内（可重定位），以包内 Python + `Resources/backend` + `Resources/static` 运行 `serve --desktop` 后 `/api/v1/health` 200 且 `/` 返回 SPA，零 Docker 依赖路径；Swift 壳为 arm64 Mach-O。GUI 窗口首启属人工/[deploy]。
- AC-0002：TICK-VALID，re_verified。`pytest tests/unit/test_t0349_desktop_install.py` 7 passed（创建链接/同名拒绝/`--replace` 切换目标与版本/真实应用包拒绝/卸载保留数据/`--yes` 才 purge）；额外实测 `install_link` 走 `os.replace` 原子替换、`link_target` 以 `realpath` 解析、`--replace` 覆盖外部软链（见 f0001）。经软链启动等价与 `/Applications`+Gatekeeper 属 `task.md:47` 声明的 `[deploy]`/人工。
- AC-0003：TICK-VALID，re_verified。实测 CLI `serve --desktop`：数据根/子目录 `0700`，`auth/admin_password` 与 `admin_sessions.json` `0600`，`runtime.json` `0600` 且无口令，`/api/v1/health` 200，未认证 `GET /api/v1/profiles` 401，缺 CSRF 写 403，`Origin: http://evil.test` 403 `origin_forbidden`，合法 Origin+CSRF 创建成功；`tests/integration/test_t0349_desktop_cold_start.py` 2 passed 覆盖缺口令文件生成与 56661 占位回退。
- AC-0004：TICK-VALID，re_verified。`t0349_desktop_ui.test.tsx` 6 + `t0349_desktop_settings.test.tsx` 1 passed（导航隐藏、`/session` 重定向、open→activate、windows 不可运行标记、创建锁定 macos、设置 IP 文案）；全量前端 823 passed 证明 Docker 模式未被削弱；实测 capabilities 返回 `runtime_mode=desktop`、`remote_display_supported=false`、`window_activation_supported=true`、`runnable_platforms=["macos"]`、`ip_protection_level="browser_args_only"`。残留：f0003（等级文案写死）。
- AC-0005：TICK-VALID，re_verified。`tests/unit/test_t0349_desktop_redaction.py` 3 passed + `test_t0349_desktop_runtime.py` 的两条脱敏/日志权限用例；实测桌面日志 `0600`、生成口令与 home 路径均未出现（路径被替换为 `<home>`）；前端 `redactLogText` 用例通过。残留：f0006（stderr 回显通道）。

coverage = 5 / 5
reviewed_scope: 52f2129b4e02e734
verdict: PASS

## Round 2 (2026-12-08T20:42:28+08:00)

- target：`git diff 1c480c909f96df546e0c523538824a1fe137451b`
- round：2
- reviewed_at：2026-12-08T20:42:28+08:00

### Findings

#### t0349_code_f0008 - `purge_desktop_data` 上级目录防护条件写反，可误删数据根的父目录

- 严重度：important
- 锚点：行为缺陷（数据丢失）：当 `--log-root` 或 `CBROWSER_DESKTOP_LOG_DIR` 指向 `data_root` 的上级目录时，`purge_desktop_data` 未能拦截，连带删除整个父目录及其无关兄弟目录
- 位置：`scripts/desktop_app.py:239-244`（第 241 行 `root not in path.parents`）
- 问题：第 240 行注释声明「Never remove the same tree twice or a parent of the data root」，但第 241 行写反为 `root not in path.parents`（检查 `path` 是否在 `root` 下，而非 `path` 是否为 `root` 的父目录），且未对 `root` 与 `path` 先做 `.resolve()` 归一（相对路径或符号链接别名也可绕过 `path not in removed`）。在临时目录以 `data_root=parent/"data"`、`log_root=parent` 复现调用 `purge_desktop_data(data, confirm=True, log_root=parent)`，结果 `parent` 与同级目录 `sibling_keep` 被整棵删除。
- 建议：对 `root` 与 `path` 先执行 `.resolve()` 归一，改为判定 `resolved_path not in resolved_root.parents` 且 `resolved_path != resolved_root`（并按已解析路径去重后再执行 `shutil.rmtree`）。

#### t0349_code_f0009 - `CBROWSER_DESKTOP_DATA_ROOT` 下的日志目录判定回落到真实 `~/Library/Logs/cbrowser`，触发跨作用域日志写入与误删

- 严重度：important
- 锚点：行为缺陷（`t0349_code_f0002` / `f0004` 修复不彻底；跨作用域日志写入与数据丢失）：通过 `CBROWSER_DESKTOP_DATA_ROOT` 指定自定义数据根（`src/desktop/shell/main.swift` 与 `cli.py` 使用的环境变量入口）时，运行日志仍写向用户真实 `~/Library/Logs/cbrowser`，且 `purge-data --yes` 会删掉用户真实日志目录
- 位置：`src/backend/cbrowser/next_core/desktop_runtime.py:111-114`（`desktop_log_dir_for`）；`scripts/desktop_app.py:64-67`（`log_root_for`）
- 问题：两处函数在未设 `CBROWSER_DESKTOP_LOG_DIR` 时均执行 `if resolved == desktop_data_root().expanduser().resolve():`（`scripts/desktop_app.py` 为 `default_data_root()`），试图区分默认数据根与自定义数据根。但 `desktop_data_root()`（`desktop_runtime.py:85-88`）和 `default_data_root()`（`scripts/desktop_app.py:38-41`）本身都会优先读取 `CBROWSER_DESKTOP_DATA_ROOT`。当仅通过 `CBROWSER_DESKTOP_DATA_ROOT=<custom>` 指定自定义根时，`resolved` 与上述返回值恒相等，导致两处都误判为默认用户数据根并返回真实 `~/Library/Logs/cbrowser`。实测仅设 `CBROWSER_DESKTOP_DATA_ROOT=<tmp>`（未设 `CBROWSER_DESKTOP_LOG_DIR`）启动 `cbrowser.next_core.cli serve --desktop` 后，`<tmp>/logs/desktop.log` 未创建，日志写入用户真实日志目录；同期 `desktop_app.log_root_for(desktop_app.default_data_root())` 也返回真实 `~/Library/Logs/cbrowser`，`purge-data --yes` 会直接清空它。
- 建议：提取不读取环境变量的固定默认数据根辅助函数（`Path.home() / "Library" / "Application Support" / "cbrowser"`），仅当 `resolved` 等于该固定默认根时映射 `~/Library/Logs/cbrowser`，其余自定义数据根（无论经 CLI 参数还是 `CBROWSER_DESKTOP_DATA_ROOT` 指定）一律落入 `resolved / "logs"`。

#### t0349_code_f0010 - Swift 壳 `readabilityHandler` 在 EOF 未置空导致空转，且与 `terminationHandler` 竞态及截断先于脱敏

- 严重度：minor
- 锚点：行为缺陷（后台线程空转与失败诊断丢失 / AC-0005 边界防御缺口）——子进程退出后两个管道读处理器在 EOF 忙等，失败弹窗可能因调度竞态丢失 `stderrTail`，且先截断后脱敏在长 stderr 下可能切断凭据前缀
- 位置：`src/desktop/shell/main.swift:171-186`（`readabilityHandler` / `terminationHandler`）、`:208-210`（`consumeStderr`）、`:257`（`fail`）
- 问题：（1）`outPipe` 与 `errPipe` 的 `readabilityHandler` 在 `data.isEmpty`（EOF）时直接 `return` 而未将 `handle.readabilityHandler = nil`；在 macOS 上实测 `/usr/bin/swift` 验证管道关闭后 `readabilityHandler` 会持续以空数据重复触发（直至用户关闭弹窗、进程在 `applicationWillTerminate` 停止）。（2）`terminationHandler` 与 `errPipe.readabilityHandler` 分别在不同并发队列向 `DispatchQueue.main.async` 投递任务，后端快速失败退出时 `fail()` 可能早于最后一段 `consumeStderr` 执行而丢失 `stderrTail`。（3）`consumeStderr` 先取 `.suffix(4000)` 再在 `fail()` 调用 `redactSecrets`，若超过 4000 字符的 stderr 在截断处恰好切掉 `password=`/`Bearer ` 前缀，尾段密文将逃逸脱敏。
- 建议：在 `data.isEmpty` 分支设置 `handle.readabilityHandler = nil`；在 `terminationHandler` 读尽管道剩余字节后再展示 `fail` 弹窗，并在写入 `stderrTail` 前或截断前执行 `redactSecrets`。

#### t0349_code_f0011 - `uninstall_guidance` 输出的 `purge-data` 命令未加引号且遗漏 `--log-root`

- 严重度：minor
- 锚点：AC-0002「提供卸载清理指引」可用性缺陷——默认数据路径包含空格（`Application Support`），直接复制指引命令在 shell 执行失败
- 位置：`scripts/desktop_app.py:202-216`（第 213 行）
- 问题：macOS 默认桌面数据根为 `~/Library/Application Support/cbrowser`，第 213 行直接拼接 `--data-root {root} --yes` 未用 `shlex.quote` 转义。实测 `desktop_app.py uninstall` 对含 `Application Support` 路径输出的 `purge-data` 指引命令在 `zsh`/`bash` 中会因空格拆分成多个参数而报错；此外显式传入 `log_root` 时，打印的 `purge-data` 命令也未附带 `--log-root`。
- 建议：使用 `shlex.quote(str(root))` 转义路径，并在传入非空 `log_root` 时追加 `--log-root {shlex.quote(str(logs))}`。

### 结论

- 前轮 finding 复核：
    - `t0349_code_f0001`（`--replace` 覆盖非本工具软链）：**已消除**。`scripts/desktop_app.py:95-137` 新增 `is_managed_link` 检查 `desktop_build.json` 中 `product == "cbrowser"`，`--replace` 拒绝外部软链并要求显式 `--force`，`docs/guides/desktop_app.md:32` 已同步；已实测及单测验证。
    - `t0349_code_f0002`（`purge-data` 自定义根误删真实日志）：**修不彻底（引入 `t0349_code_f0008` / `t0349_code_f0009`）**。仅当用 `--data-root` 且未设 `CBROWSER_DESKTOP_DATA_ROOT` 时收敛至 `<root>/logs`；设 `CBROWSER_DESKTOP_DATA_ROOT` 时仍指向真实 `~/Library/Logs/cbrowser`（见 `f0009`），且新增上级目录防误删判断写反（见 `f0008`）。
    - `t0349_code_f0003`（设置页 IP 防护等级写死）：**已消除**。`src/frontend/src/features/settings/SettingsDialog.tsx:24-35, 226` 已按 `IP_PROTECTION_KEYS` 动态映射 `capabilities.ip_protection_level` 并回退未知值，`t0349_desktop_settings.test.tsx` 2 passed。
    - `t0349_code_f0004`（`configure_desktop_logging(root)` 未用 `root`）：**修不彻底（同 `t0349_code_f0009`）**。`src/backend/cbrowser/next_core/desktop_runtime.py:325-338` 已接入 `desktop_log_dir_for(root)` 与 `log_dir` 并更新 docstring，但 `desktop_log_dir_for`（`:112`）与 `desktop_data_root()` 比较仍受 `CBROWSER_DESKTOP_DATA_ROOT` 污染（已实测）。
    - `t0349_code_f0005`（首启管理员口令无应用内指引）：**已消除**。`src/desktop/shell/main.swift:132-133, 217-242` 在首启时弹窗指引用户打开 `auth/admin_password` 路径且不展示口令；`src/frontend/src/i18n.tsx:84, 765` 登录页引导文案已改为管理员口令。
    - `t0349_code_f0006`（失败弹窗回显未脱敏 stderr）：**已消除**。`src/desktop/shell/main.swift:18-40, 257` 新增 `redactSecrets` 在 `fail()` 弹窗前屏蔽凭据与家目录路径（长输出先截断后脱敏边缘见 `f0010`）。
    - `t0349_code_f0007`（过短口令文件被静默忽略并替换）：**已消除**。`src/backend/cbrowser/next_core/desktop_runtime.py:188-196` 显式抛 `RuntimeError`，`cli.py:267-268` 转为 `SystemExit` 退出，实测过短口令文件返回码 1 且不落盘替代凭据。
- 本轮新发现：4 条（2 条 important：`t0349_code_f0008`、`t0349_code_f0009`；2 条 minor：`t0349_code_f0010`、`t0349_code_f0011`）。
- 未进表的提示：
    - 文件过大（阈值 400）：`src/frontend/src/features/profiles/ProfileForm.tsx` 724 行（+59）、`EnvironmentListPage.tsx` 643 行（+20）、`EnvironmentTable.tsx` 525 行（+24）与上轮一致；`i18n.tsx` 1429 行（+26，纯文案映射表）。
    - 零引用符号（延续上轮）：`useDesktopCapabilities.ts:46 isPlatformRunnable`、`:55 lockedPlatform` 仍未被组件调用，`desktop_runtime.py:310 read_runtime_descriptor` 与 `SettingsPage.tsx:214` 仍独立于 `SettingsDialog`。
    - 次要边缘观察：`cli.py:270` 在 `bootstrap_desktop` 之后才调用 `ensure_loopback_host(args.host)`；`main.swift:127` 对 `CBROWSER_DESKTOP_DATA_ROOT` 未忽略空串或展开 `~`，且在同时设置了 `CBROWSER_ADMIN_PASSWORD_FILE` 与缺失 `auth/admin_password` 时 `firstRun` 仍提示 `auth/admin_password` 路径；`cli.py:192` 的 `basicConfig` 仍未挂 `RedactingFormatter`（由 `main.swift` `redactSecrets` 保护界面弹窗，扫描 `next_core` 日志未见口令或代理 URL）。
- 总体判断：Round 1 七项中 `f0001`/`f0003`/`f0005`/`f0006`/`f0007` 已真实修复，但 `f0002`/`f0004` 修复不彻底且引入两项可导致数据/日志目录跨作用域误删的 `important` 缺陷（`f0008`、`f0009`），阻断 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`pytest tests/unit -q -k t0349` 含 5 条构建测试通过；实测 `scripts/build_desktop_app.py --skip-python --skip-frontend-build` 产出 `.app` 与 `desktop_build.json`（`engine_bundled=false`）；`/usr/bin/swiftc -O -warnings-as-errors` 编译 `src/desktop/shell/main.swift` 零告警；核验已构建 `.scratch/desktop_build/cbrowser.app` 内置 Python 3.15 `otool -L` 仅链接系统库且 `sys.prefix` 指向包内。GUI 双击首启属人工/[deploy]。
- AC-0002：TICK-VALID，re_verified。`pytest tests/unit -q -k t0349` 通过；实测 `scripts/desktop_app.py` 对外部软链 `--replace` 拒绝（退出码 2），`--replace --force` 覆盖、升级到 `2.0.2` 后 `installed_version` 切至新版、`uninstall` 保留数据均成立（残留缺陷 `f0008`/`f0009`/`f0011` 仅影响 `purge-data` 边缘路径防护与指引引号，阻断整体 verdict）。真实 `/Applications` 与 LaunchServices 属人工/[deploy]。
- AC-0003：TICK-VALID，re_verified。实测 `cbrowser.next_core.cli serve --desktop` 在阻塞端口时自动切换动态回环端口、`data_root` `0700`、`auth/admin_password` 与 `runtime.json` `0600`、未认证 `/api/v1/profiles` 返回 401、非法 `Origin` 返回 403 `origin_forbidden`、过短 `CBROWSER_ADMIN_PASSWORD_FILE` 返回码 1 不生成替代口令；`main.swift` 首启弹窗提示路径不回显口令（残留 `f0009` 影响环境变量自定义根下的日志目录隔离）。
- AC-0004：TICK-VALID，re_verified。`npm --prefix src/frontend test` 全量 106 files / 825 passed（含 `t0349_desktop_ui.test.tsx` 与 `t0349_desktop_settings.test.tsx`）、`design:lint` 0 error / 0 warning、`design:check` 与 `check:api` 通过；实测 `/api/v1/system/capabilities` 返回 `runtime_mode="desktop"`、`remote_display_supported=false`、`window_activation_supported=true`、`runnable_platforms=["macos"]`、`ip_protection_level="browser_args_only"`，设置页按能力键值渲染。
- AC-0005：TICK-VALID，re_verified。`test_t0349_desktop_redaction.py` 与前端 `redactLogText` 用例通过；实测开启 `CBROWSER_DESKTOP_LOG_DIR` 运行后 `desktop.log`（`0600`）与 `runtime.json` 均无明文口令及 `/Users/` 路径；`main.swift` 对失败弹窗执行 `redactSecrets`（边界截断顺序见 `f0010`）。

coverage = 5 / 5
reviewed_scope: ecf0c16b48cf72ac
verdict: FAIL

## Round 3 (2026-12-08T21:01:11+08:00)

- target：`git diff 1c480c909f96df546e0c523538824a1fe137451b`
- round：3
- reviewed_at：2026-12-08T21:01:11+08:00

### Findings

无。

### 结论

- 前轮 finding 复核：
    - `t0349_code_f0008`（`purge_desktop_data` 上级目录防护条件写反）：**已消除**。`scripts/desktop_app.py:252-277` 已对 `root`、`logs` 与 `home_dir` 统一执行 `.expanduser().resolve()` 归一，显式拒绝 `resolved_logs in resolved_root.parents`、`resolved_logs == home_dir` 或 `resolved_logs in home_dir.parents`（以及对应 `resolved_root` 守卫），并按已解析路径去重与跳过父路径已删除的子目录。实测 `log_root=parent` 与指向 `parent` 的符号链接均抛出 `InstallError` 且保留 `sibling`，`log_root=data/logs` 仅清理一次；`tests/unit/test_t0349_desktop_install.py` 通过。
    - `t0349_code_f0009`（`CBROWSER_DESKTOP_DATA_ROOT` 下日志回落到真实用户日志目录）：**已消除**。`src/backend/cbrowser/next_core/desktop_runtime.py:83-122` 提取 `canonical_desktop_data_root()` / `canonical_desktop_log_dir()`，`scripts/desktop_app.py:38-73` 同步提取 `canonical_data_root()` / `canonical_log_root()`，仅当解析后的根等于固定用户默认根时才映射 `~/Library/Logs/cbrowser`。在沙箱 `HOME` + 仅设 `CBROWSER_DESKTOP_DATA_ROOT`（未设 `CBROWSER_DESKTOP_LOG_DIR`）下实测 `cbrowser.next_core.cli serve --desktop` 与 `scripts/desktop_app.py purge-data --yes`，运行日志落在 `<env_root>/logs/desktop.log`，`purge-data` 仅删除 `env_root` 且真实/沙箱 `~/Library/Logs/cbrowser` 哨兵完好。
    - `t0349_code_f0010`（Swift 壳 `readabilityHandler` EOF 空转、退出竞态与截断先于脱敏）：**已消除**。`src/desktop/shell/main.swift:172, 179-210` 在 `outPipe`/`errPipe` 的 `data.isEmpty` 分支置空 `readabilityHandler`，以 `stderrEOF` 信号量在 `terminationHandler` 最多等待 250ms 排空 stderr 后再读取并展示弹窗；`:232-247` 在 `stderrLock` 内先执行 `redactSecrets` 再截取 `.suffix(16384)` / `.suffix(4000)`；同时 `:128-140` 已处理空环境变量、`~` 展开与显式口令文件首启提示判断。`/usr/bin/swiftc -O -warnings-as-errors` 编译 `src/desktop/shell/main.swift` 零告警产出 arm64 Mach-O；独立编译 Swift 探针实测子进程异常退出时 EOF 回调仅触发 1 次（无忙等）、`stderr` 尾段完整捕获且跨越 32768/4000 字符边界的拆段凭据完全脱敏。
    - `t0349_code_f0011`（`uninstall_guidance` 路径未加引号且遗漏 `--log-root`）：**已消除**。`scripts/desktop_app.py:216-222` 已使用 `shlex.quote(str(root))` 并在传入非空 `log_root` 时追加 `--log-root {shlex.quote(str(logs))}`。实测含空格路径生成的指引命令可被 `shlex.split` 与 `desktop_app.build_parser().parse_args` 原样解析。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大（实现源码阈值 400，本 task 净增，延续前轮）：`src/frontend/src/features/profiles/ProfileForm.tsx` 724 行（+59）、`src/frontend/src/features/profiles/EnvironmentListPage.tsx` 643 行（+20）、`src/frontend/src/features/profiles/EnvironmentTable.tsx` 525 行（+24）；`src/frontend/src/i18n.tsx` 1429 行（+26，纯双语字典映射表）。未发现因此导致的分支遗漏或行为不一致。
    - 零引用导出（延续前轮）：`src/frontend/src/features/desktop/useDesktopCapabilities.ts:46 isPlatformRunnable`、`:55 lockedPlatform` 与 `src/backend/cbrowser/next_core/desktop_runtime.py:317 read_runtime_descriptor` 暂无外部调用。
    - 次要边缘观察：`scripts/desktop_app.py:200, 216, 245` 对显式传入 `data_root` 字符串参数未调用 `.expanduser()`（CLI 经 shell 展开及 `CBROWSER_DESKTOP_DATA_ROOT` 路径均正常）；`cli.py:192` 的 stderr `basicConfig` 仍未挂 `RedactingFormatter`（由 `main.swift` `redactSecrets` 保护失败弹窗，且扫描 `next_core` 日志调用未见明文凭据或代理 URL）。
    - 范围外观察：无。`npm --prefix src/frontend test -- --run` 全量 106 files / 825 passed，`design:lint` 0 error / 0 warning、`design:check` 与 `check:api` 均通过，`git diff --check` 与变更文档的 `md_format.py --check` 均通过。
- 总体判断：Round 2 的 2 条 `important`（`f0008`、`f0009`）与 2 条 `minor`（`f0010`、`f0011`）均已彻底修复并经独立实测与单测复验通过，未引入新缺陷；全部 5 条 AC 实现完整且验证成立，准予 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`pytest` `tests/unit/test_t0349_desktop_build.py` 5 passed；临时输出目录实测 `scripts/build_desktop_app.py --skip-python --skip-frontend-build --version 2.0.9` 产出 `.app`（`engine_bundled=false`，无内置内核）并通过 `codesign --verify --deep --strict`；`/usr/bin/swiftc -O -warnings-as-errors` 编译 `src/desktop/shell/main.swift` 零告警；核验 `.scratch/desktop_build/cbrowser.app` 内置 `python3` `otool -L` 仅链接系统库并以包内 Python + `Resources/backend` + `Resources/static` 启动 `serve --desktop` 返回 `/api/v1/health` 200 及 `/` SPA。真实 GUI 窗口首启属人工/[deploy]。
- AC-0002：TICK-VALID，re_verified。`pytest` `tests/unit/test_t0349_desktop_install.py` 13 passed（含祖先 `log_root`/符号链接防护、`CBROWSER_DESKTOP_DATA_ROOT` 隔离与引号回归）；实测 `purge_desktop_data` 拦截 `parent`/符号链接不误删兄弟目录、`uninstall_guidance` 含空格路径可被 CLI 参数解析器还原，以及沙箱 `CBROWSER_DESKTOP_DATA_ROOT` 下 `purge-data --yes` 仅清自定义根而不触及沙箱用户日志目录。真实 `/Applications` 写入与 LaunchServices 路径解析属 `task.md` 声明的人工/[deploy]。
- AC-0003：TICK-VALID，re_verified。`pytest` `tests/unit/test_t0349_desktop_runtime.py` 14 passed 与 `tests/integration/test_t0349_desktop_cold_start.py` 2 passed；沙箱 `HOME` + `CBROWSER_DESKTOP_DATA_ROOT` 实测打包内置后端冷启动：拒绝 `--host 0.0.0.0` 与 7 字节口令文件（不落盘替代口令）、回避占用的默认端口、输出 `CBROWSER_DESKTOP_READY`、落盘 `0600` `auth/admin_password` 与无凭据 `runtime.json`、日志写入 `<env_root>/logs/desktop.log`（`0600`）、未认证 `/api/v1/profiles` 返回 401，以及鉴权后 `/api/v1/system/capabilities` 契约完整（integration 用例覆盖 CSRF/Origin 403）。
- AC-0004：TICK-VALID，re_verified。`npm --prefix src/frontend test -- --run` 全量 106 files / 825 passed（含 `t0349_desktop_ui.test.tsx` 与 `t0349_desktop_settings.test.tsx` 9 passed）、`test:types`、`design:lint`（0 error / 0 warning）、`design:check` 与 `check:api` 通过；实测桌面端 `/api/v1/system/capabilities` 返回 `runtime_mode="desktop"`、`remote_display_supported=false`、`window_activation_supported=true`、`runnable_platforms=["macos"]`、`ip_protection_level="browser_args_only"`，前端隐藏 `/session` 入口并重定向深链、激活本机窗口、锁定创建 `macos`、标注 `windows` 不可运行及按能力渲染 IP 防护等级。
- AC-0005：TICK-VALID，re_verified。`pytest` `tests/unit/test_t0349_desktop_redaction.py` 3 passed；实测打包后端冷启动生成的 `desktop.log`（`0600`）与 `runtime.json` 均无明文口令及沙箱家目录路径；独立 Swift 探针验证 `main.swift` 的 `consumeStderr`/`redactedStderrTail` 在 EOF 排空与跨越 32768/4000 字符截断边界下均完成凭据脱敏。

coverage = 5 / 5
reviewed_scope: 48e5e7c2bcdbb07d
verdict: PASS
