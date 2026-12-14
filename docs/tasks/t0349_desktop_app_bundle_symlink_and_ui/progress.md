---
tid: "t0349"
slug: "desktop_app_bundle_symlink_and_ui"
title: "打包 macOS 桌面应用（符号链接安装、冷启动鉴权与前端适配）"
kind: "entry"
created_at: "2026-12-08T13:55:37+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0349_desktop_app_bundle_symlink_and_ui"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "1c480c909f96df546e0c523538824a1fe137451b"
spec_source_sha: "54c01c8846bc1d45421914bffe27d9276835fa85"
depends_on: "t0175"
conflicts_with: "t0353"
spec: "standalone_desktop_app"
note: "从 t0175 拆出：桌面壳打包、应用目录符号链接安装、冷启动口令与端口共存、前端桌面模式适配"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- **打包（AC-0001）**：新增 `scripts/build_desktop_app.py` 与 `src/desktop/{shell/main.swift,Info.plist.template}`。`/usr/bin/swiftc` 编译 `AppKit+WKWebView` 壳；`Contents/Resources/python` 为可重定位 CPython 前缀（复制 `sys.base_prefix` 后安装 `config/docker/api_runtime/requirements.txt`），`Resources/backend` 为 `cbrowser` 包，`Resources/static` 为 `src/frontend/dist`，`Resources/desktop_build.json` 记录版本/构建号/Git commit/构建时间/架构/Python 版本，并显式 `engine_bundled=false`。Swift 壳以 `-B`/`PYTHONDONTWRITEBYTECODE=1` 启动 `cbrowser.next_core.cli serve --desktop`，避免运行期写入 `__pycache__` 破坏 adhoc 签名封印。构建后 adhoc `codesign`，`codesign --verify --deep --strict` 通过。
- **安装/卸载（AC-0002）**：新增 `scripts/desktop_app.py`（`install`/`uninstall`/`status`/`purge-data`）。`install` 原子替换符号链接；同名项默认拒绝，`--replace` 只替换带 `desktop_build.json` 构建戳的工具链接，外部软链需 `--force`，真实应用包始终拒绝删除；`uninstall` 只删链接并通过 `UninstallReceipt` 报告保留的数据/日志根；`purge-data` 必须 `--yes`，按数据根解析配对日志根（自定义根只清 `<root>/logs`），并输出清理指引。`status` 以 `realpath` 与构建戳报告目标与版本。
- **冷启动（AC-0003）**：新增 `src/backend/cbrowser/next_core/desktop_runtime.py` 并改造 `next_core/cli.py` 增加 `--desktop`。数据根 `~/Library/Application Support/cbrowser` 目录 `0700`、凭据 `0600`；口令优先级为显式 `--admin-password-file`/`CBROWSER_ADMIN_PASSWORD_FILE` → 既有 `auth/admin_password` → 随机生成并落盘，缺失口令文件不再崩溃，显式配置但短于 8 字节则明确报错；管理接口强制回环，默认端口被占用时动态回退并生成匹配 `allowed_origins`，运行描述写入 `runtime.json`（不含凭据）。桌面日志路径由数据根/`CBROWSER_DESKTOP_LOG_DIR` 推导，`RedactingFormatter` 脱敏；Swift 壳首启弹窗只提示 `auth/admin_password` 路径，不显示口令。
- **前端桌面模式（AC-0004）**：新增 `features/desktop/{useDesktopCapabilities.ts,DesktopSessionGuard.tsx}`；`AppLayout` 按 `remote_display_supported` 隐藏工作台导航，`/session` 深链经真实 `routes` 重定向；列表/详情「打开」在桌面模式调用 `profiles.activate`；新建环境默认并锁定 `runnable_platforms` 单平台（macos）；不可运行平台显示带原因的标记并禁用启停；设置页按 `ip_protection_level` 映射展示防护等级并替换 Docker 端口说明。登录文案改为管理员口令。
- **脱敏（AC-0005）**：`shared/logging.ts` 新增 `redactLogText`，前端日志写入前屏蔽 Cookie/`Bearer`/敏感键值；后端桌面日志复用 `cbrowser.redact`；Swift 壳在失败弹窗展示 stderr 前套用本地脱敏规则。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-08T20:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0349_code_f0001|minor|已修|`is_managed_link` 校验目标 `desktop_build.json` 的 `product=cbrowser`；`--replace` 拒绝外部软链，新增 `--force` 显式覆盖。|`scripts/desktop_app.py:95`|
|t0349_code_f0002|minor|已修|新增 `log_root_for`：自定义数据根只清 `<root>/logs`，仅默认根映射真实日志；`purge-data`/`uninstall` 支持 `--log-root`。|`scripts/desktop_app.py:51`|
|t0349_code_f0003|minor|已修|`ip_protection_level` 经 `IP_PROTECTION_KEYS` 映射，未知值回退原始等级文本。|`src/frontend/src/features/settings/SettingsDialog.tsx:24`|
|t0349_code_f0004|minor|已修|`configure_desktop_logging(root)` 使用 `desktop_log_dir_for(root)`，自定义根写 `<root>/logs`。|`src/backend/cbrowser/next_core/desktop_runtime.py:325`|
|t0349_code_f0005|minor|已修|首启弹窗只展示 `auth/admin_password` 路径；登录文案改为管理员口令。|`src/desktop/shell/main.swift:227`|
|t0349_code_f0006|minor|已修|失败弹窗展示 stderr 前执行 `redactSecrets`（Bearer/Basic/Cookie/敏感键值/URL userinfo/home）。|`src/desktop/shell/main.swift:18`|
|t0349_code_f0007|minor|已修|显式口令文件短于 8 字节时抛 `RuntimeError`，CLI 转为 `SystemExit`，不再静默改写。|`src/backend/cbrowser/next_core/desktop_runtime.py:168`|
|t0349_test_f0001|important|已修|卸载接收 `data_root` 并返回 `UninstallReceipt`；测试注入 `data_root` 且把 `shutil.rmtree` 替换为抛错，断言哨兵存活。|`tests/unit/test_t0349_desktop_install.py:104`|
|t0349_test_f0002|important|已修|测试把 `HOME` 指向沙箱并预置 `~/Library/Logs/cbrowser` 标记，断言自定义根 purge 不触碰真实日志；生产侧同步收敛日志根。|`tests/unit/test_t0349_desktop_install.py:165`|
|t0349_test_f0003|minor|已修|新增真实 `swiftc` 编译 + `codesign --verify --deep --strict` 用例；`git_commit` 断言 40 位 hex 或 `unknown`；`read_version` 与测试内解析 `pyproject.toml` 比对。|`tests/unit/test_t0349_desktop_build.py:106`|
|t0349_test_f0004|minor|已修|用导出的 `routes` + `createMemoryRouter` 渲染 `/session/p1`，断言落到环境列表且不渲染 `SessionPage`。|`src/frontend/src/features/desktop/t0349_desktop_ui.test.tsx:303`|
|t0349_test_f0005|minor|已修|断言标记 `title` 为原因文案；新增桌面能力态列表页用例，windows 行禁用、macos 行可启动，验证能力下发链路。|`src/frontend/src/features/desktop/t0349_desktop_ui.test.tsx:365`|

### Round 2 (2026-12-08T20:42:28+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0349_code_f0008|important|已修|`purge_desktop_data` 先对 `data_root`/`log_root` 做 `.resolve()` 归一，拒绝删除 `data_root` 的上级目录（含符号链接别名）或用户主目录并按解析路径去重。|`scripts/desktop_app.py:252`|
|t0349_code_f0009|important|已修|抽离不读环境变量的固定默认根函数 `canonical_desktop_data_root` / `canonical_data_root`；通过 `CBROWSER_DESKTOP_DATA_ROOT` 或参数指定的自定义根一律落入 `<root>/logs`。|`src/backend/cbrowser/next_core/desktop_runtime.py:83`|
|t0349_code_f0010|minor|已修|Swift 壳管道在 EOF 时置空 `readabilityHandler`、用 `DispatchSemaphore` 协调退出排空，并在 `stderrLock` 内先 `redactSecrets` 再截取尾段。|`src/desktop/shell/main.swift:178`|
|t0349_code_f0011|minor|已修|`uninstall_guidance` 使用 `shlex.quote` 转义路径，并在传入 `log_root` 时附带 `--log-root`。|`scripts/desktop_app.py:216`|

### Round 3 (2026-12-08T21:06:39+08:00)

Round 3 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：AC-0001..AC-0005 均已有自动化或构建证据；真实 `/Applications` 写入、Gatekeeper 首次放行与 LaunchServices 路径解析仍需目标机人工验证（见结果摘要「剩余风险」）。
- 测试：`scripts/run_gates.sh` 全量门禁通过（`contract` 408 passed / 1 skipped，`unit` 705 cases = 704 parallel + 1 serial / 34 subtests，`integration` 23 passed，`frontend_test` 106 files / 825 passed，`design:lint` 0 告警，`design:check` / `check:api` / `requirements_check` / `frontend_build` 全绿）；`pytest -k t0349` 37 passed；`swiftc -O -warnings-as-errors` 与 `cbrowser.app` `codesign --verify --deep --strict` 通过；`CBROWSER_DESKTOP_DATA_ROOT` 实启日志隔离与 `CbrowserDesktop` 实启健康检查 200 通过；`md_format.py --check` 与 `git diff --check` 通过。
- 黑盒：GUI 端到端（`open` 符号链接启动、窗口前置、设置/创建页交互）属 `[deploy]` 人工/GUI 自动化范围，本会话未执行；后端黑盒以打包产物及原生窗口壳真实启动与 HTTP 健康检查替代。
- review：Round 1 代码 7 minor + 测试 2 important/3 minor 已修复；Round 2 测试 PASS（5/5）、代码 FAIL（2 important + 2 minor）已修复；Round 3 代码与测试独立复审均 PASS（`reviewed_scope: 48e5e7c2bcdbb07d`，coverage 5/5，0 新增 finding）。
- AC 判定：见 `task.md` 行内打勾。

### 结果摘要

- 交付可脚本化重建的 macOS `.app`、应用目录符号链接安装/卸载 CLI、桌面冷启动数据与口令引导、端口共存、能力驱动前端外壳与脱敏。
- 剩余风险：真实 `/Applications`（或 `~/Applications`）写入、Gatekeeper 首次放行、LaunchServices 对软链升级的缓存行为需目标机人工验证；桌面版未做签名/公证/自动更新（非范围）。
- specs_index：`standalone_desktop_app` 的 front matter `tasks` 已含 `t0349`。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。

- `docs/blueprint/frontend.md` 增补能力驱动桌面外壳契约。
- `docs/blueprint/architecture.md` 模块表登记 `desktop_runtime` 冷启动边界。
- `docs/blueprint/decisions/20261026_google_chrome.md` 修订 ADR 003 适用范围。
- `docs/blueprint/decisions/20261205_single_core_cbsf_http_architecture.md` 增补桌面运行形态并存说明。
- `docs/guides/desktop_app.md` 新增安装、升级、冷启动与卸载清理指南。
- `docs/specs/standalone_desktop_app.md` front matter 已登记 `t0349`。
