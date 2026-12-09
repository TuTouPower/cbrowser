# Task review t0359（reviewer_focus: 测试）

- task：`t0359_desktop_app_oms_gui_e2e_final`
- spec：`docs/tasks/t0359_desktop_app_oms_gui_e2e_final/task.md`
- diff_anchor：`5f682b2f946330834088aabd12ee78d55c1a9064`
- target：`git diff 5f682b2f946330834088aabd12ee78d55c1a9064`
- round：1
- reviewed_at：2026-12-09T13:30:00+08:00

reviewed_scope: 312d105087e57766

## Findings

### t0359_test_f0001 - 步骤日志引用的校验异常与编辑截图同所述行为不符

- 严重度：important
- 锚点：AC-0001（「留存完整截图与脱敏步骤日志；异常情况具备可复现步骤」）
- 位置：`docs/tasks/t0359_desktop_app_oms_gui_e2e_final/evidence/27-gui-e2e-step-log.txt:16`、`:17`；证据图 `evidence/18-gui-create-validation.png`、`evidence/19-gui-created-env.png`
- 问题：步骤 05 写明「提交空名，观察 `Name is required` / `Please fix the highlighted fields`（`18-gui-create-validation.png`）」，但 18 是未提交状态的空「New environment」对话框：Name 为空、无任何校验文案、无错误态。步骤 06 写明「创建后编辑为 `T0359-GUI-Edited` 并保存（`19-gui-created-env.png`）」，但 19 显示的仍是 `T0359-GUI-Final`，编辑后的名称只出现在 `21-gui-preview-captured.png`。两条「已观察」与所指截图不匹配，当前构建（2.0.4/906）实际没有校验异常截图；唯一展示该异常的 `08-gui-create-validation-error.png` 属于 t0351/build 904。
- 建议：在当前构建上重新提交空名并覆盖 18（保留错误文案与时间戳）；编辑步骤补一张保存后的列表图，或把 19 的说明改成「创建完成」并把编辑结果指向 21；删除与截图不符的描述。

### t0359_test_f0002 - evidence 目录混放旧构建产物，证据归属不可辨

- 严重度：minor
- 锚点：AC-0001 / AC-0002 证据归属（无法区分哪些截图来自交付构建）
- 位置：`evidence/gui-e2e-step-log.txt:1`、`evidence/01-environments-list.png`–`evidence/12-gui-deleted-cleanup.png`、`evidence/migration-report.json`、`evidence/chromium-crash-summary.txt`
- 问题：同一目录同时存放 t0351 旧日志（`2.0.2 build 904`，git `226d5a78`）、旧截图 01–12（10、12 可见 `T0351-Preview` 环境）、旧迁移报告与崩溃摘要，和本次 2.0.4/906 的截图 13–27 混放且无构建归属前缀。旧 08 恰好补上了 f0001 缺失的校验证据，读者容易误把旧构建结果当作当前构建证据。`05-card-preview.png`、`chromium-crash-summary.txt` 在 `progress.md` 里被说明为「修复前故障复现」，但该说明不在证据目录内。
- 建议：把历史素材移到 `evidence/historical_t0351/` 或删除；当前 evidence 只保留 07 与 13–27，并让 27 日志逐条引用现存文件。

### t0359_test_f0003 - AC-0003 并存/回退证据是无序摘要，且与现存符号链接状态矛盾

- 严重度：minor
- 锚点：AC-0003（「移除符号链接并退出应用后桌面数据完整保留」）
- 位置：`evidence/07-coexistence-rebuild-rollback.txt:6`–`:13`
- 问题：文件把替换、卸载、purge、Docker 状态压成无序清单。按字面同时成立「installed_symlink: /Applications/CBrowser.app」与「uninstall_exit: 0 / uninstall_link_exists: no」，但 `/Applications/CBrowser.app` 现存且链接 mtime 为 2026-12-09 07:15:10，早于该证据文件自身 mtime 07:15:14，之后也没有再次安装（`install_link` 替换会重建链接并更新 mtime）。因此卸载只能发生在 2.0.4 安装之前（移除 2.0.3 链接），或记录本身有误，文件未交代顺序，无法据此复现 AC-0003 的删链接步骤。另「源 Docker 栈仍可正常启动」未验证：栈全程未停，只记录了运行中的 health 200。
- 建议：按时间戳重写为有序步骤并附原始命令输出；若要覆盖「仍可启动」，执行 `docker compose -f compose.core.yaml down` 后重新 `up -d`，记录 health 与 profile 数。

### t0359_test_f0004 - 默认命名变更无断言固定，重命名回归不会被测试发现

- 严重度：minor
- 锚点：行为缺陷（本 task 交付的 `CBrowser.app` 默认命名无回归保护）
- 位置：`tests/unit/test_t0349_desktop_install.py:41`、`:44`、`:51`、`:55`、`:72`、`:90`、`:96`、`:113`、`:123`、`:141`；`tests/unit/test_t0349_desktop_build.py:42`、`:61`、`:113`
- 问题：安装测试把字面量 `"cbrowser"` 全部改成 `desktop_app.APP_NAME_DEFAULT` 自身，构建测试显式传入 `bundle_name`，Info.plist 断言只查版本/构建号/bundle id，不查 `CFBundleDisplayName` / `CFBundleName`。把三个默认名改回 `cbrowser`，测试仍全绿（本地执行 `python -m pytest tests/unit/test_t0349_desktop_build.py tests/unit/test_t0349_desktop_install.py -q` → 18 passed）。默认安装路径 `/Applications/CBrowser.app`、应用菜单标题等产品可见行为没有测试锚点。
- 建议：补 `assert desktop_app.APP_NAME_DEFAULT == "CBrowser"`、默认 `install_link` 产出 `CBrowser.app` 的断言，并在 Info.plist 断言中加入 `CFBundleDisplayName` / `CFBundleName` 为 `CBrowser`。

### t0359_test_f0005 - 「仅通过桌面 GUI」只有自述，缺 driver 动作日志

- 严重度：minor
- 锚点：AC-0001（「仅通过桌面 GUI 端到端完成」）与 spec 约束「严禁绕过桌面 GUI 直接调内部写接口」
- 位置：`evidence/27-gui-e2e-step-log.txt:7`–`:10`；`task.md:76`
- 问题：日志只有一句「Steps executed through the desktop GUI」，未留存 cua-driver 的动作序列（启动、点击、键入的 AX 选择器或坐标与时间戳）。截图只能证明界面最终状态，无法区分是 GUI 输入还是内部写接口，GUI-only 约束不可独立复核。
- 建议：落盘脱敏后的 driver 动作日志（每步 action + target + timestamp），与截图编号一一对应。

## 结论

- 前轮 finding 复核：Round 1，无前轮。
- 改测方向复核：无「迁就实现」式改测；测试改动只跟随 t0351 已交付的 `CBrowser` 命名（`DEFAULT_BUNDLE_NAME` / `APP_NAME_DEFAULT` / Info.plist / Swift 菜单），不是为让红灯变绿而改断言。但该命名变更的断言覆盖被一并弱化，见 f0004。
- 本轮新发现：5 条（1 important + 4 minor）。
- 未进表的提示：
    - `26-gui-page-click.png` 是 404 错误页（URL 已变为 `/clicked`），能证明点击触发导航，但页面本身是错误页；测试站点可补 `/clicked` 响应，避免证据依赖错误页。
    - 测试策略写「由 cua-driver 或 kimi-cu 驱动固定验收脚本」，交付中无该脚本，流程只存在于 27 文本日志；下一轮重跑仍需人工复述步骤。
    - E2E 在真实数据根 `~/Library/Application Support/cbrowser` 上创建/编辑/删除 `T0359-GUI-*` 环境；风险/回退条目建议隔离根，实际做到测试前缀 + 删除清理，未用隔离根。
    - 构建戳为 `git_dirty=true`，证据对应未提交工作树，仅凭 `git_commit` 不能复现构建。
- 总体判断：AC-0001 的打勾证据存在虚假步骤引用，当前构建缺校验异常截图；AC-0001 记 `TICK-VOID`，故 FAIL，其余 4 条为 minor。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，trust_prior。27 日志步骤 05/06 引用的 18/19 截图与所述行为不符，当前构建无校验异常截图，异常可复现证据仅旧构建 08 有效。
- AC-0002：TICK-VALID，re_verified。截图 13–16 展示迁移环境 Running、Bitwarden 扩展、语言设置与回环站点访问；独立确认 `cbrowser-core` 在 56661 健康 200，桌面日志 13:16 使用随机端口 60808 与独立数据根。
- AC-0003：TICK-VALID，re_verified。`/Applications/CBrowser.app` 指向 `dist_native/CBrowser.app`（stamp 2.0.4/906/`5f682b2f`）；删链接保留数据与 purge 需显式确认由 `tests/unit/test_t0349_desktop_install.py` 覆盖并通过（18 passed）；数据文件计数仅能 trust_prior 于 07 记录（顺序问题见 f0003）。

coverage = 2/3

建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 2 (2026-12-09T13:55:00+08:00)

reviewed_scope: 9cda5ecf99a33072

### 前轮 finding 复核

- t0359_test_f0001：已消除。`evidence/18-gui-create-validation.png` 已重拍（mtime 2026-12-09 13:30:56），图内可见 `Name is required` 与 `Please fix the highlighted fields`；`evidence/27-gui-e2e-step-log.txt:17` 改为「created `T0359-GUI-Final` and captured the pre-edit list row (`19-gui-created-env.png`), then edited …」，与 19 仍显示 `T0359-GUI-Final` 一致，不再有虚假映射。
- t0359_test_f0002：已消除。t0351/build 904 素材全部移入 `evidence/t0351_legacy/`，当前目录只剩 07 与 13–28；27 日志末行显式指向 legacy 目录；`08-gui-create-validation-error.png` 不再与当前构建证据混放。
- t0359_test_f0003：已消除。`evidence/07-coexistence-rebuild-rollback.txt` 改为有序 8 步（build→install→uninstall→数据保持→purge→reinstall→并存→Docker 重启）。`/Applications/CBrowser.app` 的 birth/mtime 均为 2026-12-09 07:15:10，与「卸载后重装」时间线吻合；独立核对链接指向 `dist_native/CBrowser.app`（stamp 2.0.4/906）。Docker 侧 `cbrowser-core` StartedAt 2026-12-09T05:32:12Z（13:32:12+08:00，07 文件 mtime 13:32:20），health 200，重启路径确有执行。
- t0359_test_f0004：已消除。新增 `test_default_bundle_name_is_cbrowser_capitalized`、`test_install_link_uses_the_cbrowser_default_name` 及 Info.plist `<string>CBrowser</string>` 出现 2 次的断言；重跑 `pytest tests/unit/test_t0349_desktop_build.py tests/unit/test_t0349_desktop_install.py -q` → 20 passed。默认名回退会被捕获。
- t0359_test_f0005：同意撤回。`evidence/28-gui-interaction-notes.txt` 撤回虚构坐标/pid 记录，明确以截图 13–26 为权威，并列出实际使用的 driver 动作类型；当前工具链无法产出可复核的逐动作留痕，该点原为 minor，接受撤回。GUI-only 的不可复核性记入「未进表的提示」。

### 本轮新发现

0 条。

### 未进表的提示

- 18 补拍于 13:30:56，晚于 23（13:17:41），画面背景仍有 `Deleting 1 environment(s)` 与 `OMS-MacOS-E2E Stopped 7m ago`，而 27 日志仍把它叙述为步骤 05；作为当前构建行为证据可接受，但非原始连续会话帧，建议日志注明补拍。
- 新交付文件 `docs/tasks/t0359_desktop_app_oms_gui_e2e_final/evidence/28-gui-interaction-notes.txt` 与 `docs/blueprint/decisions/20261209_desktop_bundle_naming.md` 仍是未跟踪状态（`git status` 显示 `??`），未按 prompt 要求 `git add -N`，不出现在 `git diff`；提交前须纳入。`28-gui-driver-actions.txt` 已在工作树删除（仍留暂存记录），`progress.md` 仍写「`28-gui-driver-actions.txt` 记录 cua-driver 动作轨迹」，与实际不符。
- `26-gui-page-click.png` 仍是 404 页（URL 已变为 `/clicked`），点击导航成立但页面为错误页；测试站点可补 `/clicked` 响应。
- E2E 仍在真实数据根上创建/编辑/删除 `T0359-GUI-*` 环境，未使用隔离根，仅做测试前缀与删除清理。
- 测试策略写「固定验收脚本」，交付仍无该脚本，流程只在 27 文本日志。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。当前构建截图 13–26 覆盖符号链接启动、登录、迁移环境、创建（17/18/19）、编辑（19→21）、浏览器输入与点击（20/26）、预览（21）、停止与重启保持（22）、删除（23），18 为 2.0.4 实图显示空名校验；无独立 GUI 重跑，依赖上述部署证据。
- AC-0002：TICK-VALID，re_verified。截图 13–16 展示迁移环境 Running、Bitwarden 扩展、语言设置与回环站点访问；独立确认 `cbrowser-core` 在 56661 健康 200、桌面日志使用随机端口 60808/60809 与独立数据根。
- AC-0003：TICK-VALID，re_verified。链接指向 2.0.4/906 构建；`uninstall` 数据计数/哈希不变与 purge 需显式确认由 `tests/unit/test_t0349_desktop_install.py` 覆盖并通过（20 passed）；独立确认 Docker 于 13:32:12 重启后 health 200、桌面 profiles 保留。

coverage = 2/3

建议合并前人工抽查 trust_prior 项。

verdict: PASS

## Round 3 (2026-12-09T13:59:00+08:00)

reviewed_scope: 13b528baadb48d3d

### 前轮 finding 复核

- t0359_test_f0001（important）：已消除，未回退。`evidence/18-gui-create-validation.png` 哈希 `8308317250a5606a2c9ddbd438124f50c7540e53bd73ac9581778ad1cf93ae7e`、mtime 2026-12-09 13:30:56 未变，图内仍含 `Name is required` 与 `Please fix the highlighted fields`；`evidence/27-gui-e2e-step-log.txt` 步骤 06 仍把 19 描述为编辑前截图，与 19 的 `T0359-GUI-Final` 一致。
- t0359_test_f0002（minor）：已消除，未回退。t0351/build 904 素材仍在 `evidence/t0351_legacy/`，当前目录只有 07 与 13–28，`evidence/27-gui-e2e-step-log.txt:23` 仍指向 legacy 目录。
- t0359_test_f0003（minor）：已消除，未回退。`evidence/07-coexistence-rebuild-rollback.txt`（mtime 13:32:20）有序记录未变；独立复核 `/Applications/CBrowser.app` birth/mtime 07:15:10、目标 `dist_native/CBrowser.app` 2.0.4/906；`cbrowser-core` StartedAt 2026-12-09T05:32:12Z（13:32:12+08:00）且 health 200，与「Docker 重启」步骤一致。
- t0359_test_f0004（minor）：已消除，未回退。两组单测文件自 13:43 未变，重跑 `pytest tests/unit/test_t0349_desktop_build.py tests/unit/test_t0349_desktop_install.py -q` → 20 passed；默认名、Info.plist 显示名、安装链接名断言仍在。
- t0359_test_f0005（minor）：同意撤回（R2 结论，本轮复核维持）。`evidence/28-gui-interaction-notes.txt` 内容未变，仍声明「summary, not a verbatim driver transcript」；GUI-only 的不可复核性继续记入提示。
- 上轮未进表提示复核：`evidence/28-gui-interaction-notes.txt` 与 `docs/blueprint/decisions/20261209_desktop_bundle_naming.md` 已被 `git add`（状态 `A`），不再以 `??` 缺席 `git diff`；`progress.md:41` 已改指新文件名，`28-gui-driver-actions.txt` 仅存于旧 review 报告的历史文本。

### 本轮新发现

0 条。

### 未进表的提示

- 18 为 13:30:56 补拍，晚于 23（13:17:41），画面背景仍有 `Deleting 1 environment(s)` 与 `OMS-MacOS-E2E Stopped 7m ago`，而 27 日志仍按步骤 05 顺序叙述；建议日志注明补拍，不影响校验行为证据。
- `26-gui-page-click.png` 仍是 404 页（URL 已变为 `/clicked`），点击导航成立但页面为错误页；测试站点可补 `/clicked` 响应。
- E2E 仍在真实数据根上创建/编辑/删除 `T0359-GUI-*` 环境，未使用隔离根，只做测试前缀与删除清理。
- 测试策略写「固定验收脚本」，交付仍无脚本入口，流程只在 27 文本日志与 28 交互说明。
- `review_code.md` 的 Round 2 绑定旧指纹 `9cda5ecf99a33072`，未覆盖本轮 `13b528baadb48d3d`；代码轴报告需同轮重审后 repo 级门禁才会一致（本报告只给 test 轴判定）。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。当前构建截图 13–26 覆盖符号链接启动、登录、迁移环境、创建（17/18/19）、编辑（19→21）、浏览器输入与点击（20/26）、预览（21）、停止与重启保持（22）、删除（23）；无独立 GUI 重跑，依赖截图、27 步骤日志与 28 交互说明。
- AC-0002：TICK-VALID，re_verified。截图 13–16 展示迁移环境 Running、Bitwarden 扩展、语言设置与回环站点访问；独立确认 `cbrowser-core` 在 56661 健康 200、桌面使用随机端口 60808/60809 与独立数据根，迁移报告 10 个 profile。
- AC-0003：TICK-VALID，re_verified。链接指向 2.0.4/906 构建；`uninstall` 数据计数/哈希不变与 purge 需显式确认由 `tests/unit/test_t0349_desktop_install.py` 覆盖并通过（20 passed）；独立确认 Docker 13:32:12 重启后 health 200、桌面 profiles 保留。

coverage = 2/3

建议合并前人工抽查 trust_prior 项。

verdict: PASS
