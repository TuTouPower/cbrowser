# Task review t0359（reviewer_focus: 代码）

- task：`t0359_desktop_app_oms_gui_e2e_final`
- spec：`docs/tasks/t0359_desktop_app_oms_gui_e2e_final/task.md`
- diff_anchor：`5f682b2f946330834088aabd12ee78d55c1a9064`
- target：`git diff 5f682b2f946330834088aabd12ee78d55c1a9064`
- round：1
- reviewed_at：2026-12-09T13:42:00+08:00

reviewed_scope: 5a4f8ec032d6061f

> 派审快照为 `312d105087e57766`。评审期间实施方并行修复了 test review Round 1 的 f0001/f0002/f0003/f0005（重拍 18、重排 07、把 t0351 素材移入 `evidence/t0351_legacy/`、新增 28、补命名断言），worktree 指纹已变为 `5a4f8ec032d6061f`；本报告按当前 worktree 审查。若要求严格按原快照派审，需要重新派发。

## Findings

### t0359_code_f0001 - 28 号 driver 动作轨迹与截图坐标/进程号不一致，无法支撑「仅通过桌面 GUI」

- 严重度：important

- 锚点：AC-0001（「仅通过桌面 GUI 端到端完成……并留存完整截图与脱敏步骤日志」）

- 位置：`docs/tasks/t0359_desktop_app_oms_gui_e2e_final/evidence/28-gui-driver-actions.txt:2`、`:11`、`:14`、`:16`、`:18`；对应截图 `evidence/19-gui-created-env.png`、`evidence/22-gui-restart-preview-persisted.png`

- 问题：28 第 2 行声明「Coordinates are window-local pixels of the matching screenshot」，但多处动作与截图对不上：

    - `:11` 记录 `click 761,75 (Start)`；19 截图同一坐标落在顶部「All platforms」筛选控件，`Start` 实际约在 `(1049,229)`。
    - `:14` 记录 `click 691,75 (Stop)`；22 截图该坐标仍在筛选区，Stop 位于卡片操作区约 `(280,493)`。
    - `:18` 记录 `click 460,491 (Delete)`；22 截图 `(460,491)` 是铅笔编辑按钮，删除按钮约在 `(503,493)`，随后不可能出现 Delete 确认框。
    - `:16` 在 `invoke_menu ... Quit` 后立即以同一 `pid 10487`「relaunch」，与真实退出再启动的进程语义不符。

    这些不是排版问题：28 是当前构建唯一用于证明「GUI-only、未绕过内部写接口」的机械动作轨迹。坐标与进程号自相矛盾，无法独立复核 AC-0001 的 GUI 约束；27 日志和 18/19/21/22 截图只能证明最终界面状态，不能区分 GUI 操作与内部写接口。

- 建议：用真实 `cua-driver` transcript 重新生成 28，逐条带实际 selector/坐标与时间戳；若 28 只是人工摘要，删除「driver tool call / matching screenshot」的精确声明并降级为说明文档。重跑后重新截取 restart 的进程号与动作序列。

### t0359_code_f0002 - 验收 task 内改动默认打包/安装命名，超出 spec 非范围且无迁移说明

- 严重度：minor
- 锚点：非范围「新增桌面运行时或打包功能特性（由 `t0175`/`t0349`/`t0350`/`t0356`/`t0357` 交付）」+ 命名变更
- 位置：`scripts/build_desktop_app.py:37`、`scripts/desktop_app.py:27`、`src/desktop/Info.plist.template:8,16`、`src/desktop/shell/main.swift:64-68`、`tests/unit/test_t0349_desktop_build.py:137`、`tests/unit/test_t0349_desktop_install.py:261`
- 问题：t0359 是验收 task，却把默认产物/安装链接从 `cbrowser.app` 改为 `CBrowser.app`，并同步改写 t0349 既有测试字面量、补默认命名断言。`progress.md:33` 的「消除大小写敏感文件系统假绿」理由不成立：锚点 `DEFAULT_BUNDLE_NAME` / `APP_NAME_DEFAULT` 与测试字面量本来都是 `cbrowser`，不存在大小写不一致。改名后，大小写敏感卷上已有的 `/Applications/cbrowser.app` 不会被默认 `desktop_app.py status/uninstall` 命中，且没有迁移说明或 ADR。当前 docs 与测试已同步、20 条 t0349 单测通过，故按命名/范围问题记 minor，而非行为阻断。
- 建议：若命名变更不是本 task 目标，回退默认名并把 `CBrowser.app` 命名交回 t0349 后续或独立 task；若必须保留，在 `docs/specs/standalone_desktop_app.md` 或 `docs/blueprint/decisions/` 记录命名决策与旧链接迁移方式。

### t0359_code_f0003 - 收尾报告仍写 review 未执行、AC-0001/0002 挂起，与已打勾 AC 矛盾

- 严重度：minor
- 锚点：文档与规格一致性
- 位置：`docs/tasks/t0359_desktop_app_oms_gui_e2e_final/progress.md:64`、`:69`
- 问题：`progress.md:64` 仍写「review：待 AC-0001/AC-0002 补跑后执行」，`:69` 仍写「AC-0001/AC-0002 因系统锁屏挂起」，但 `task.md` 三条 AC 均为 `[x]`，同文件 `:61` 也写「结果：全部满足」。这是自相矛盾的收尾记录，后续 handoff 无法判断当前验收状态。
- 建议：在 Review 处置与收尾报告更新为当前实际状态；若本轮 code review 判 FAIL，按 finding 处置表记录并推进下一轮。

## 结论

- 前轮 finding 复核：Round 1，无前轮 code finding。并行 test review 的 f0001/f0002/f0003/f0005 在当前 worktree 已可见修复（18 为空名校验实图、27 修正 19 引用、07 改为有序并补 Docker 重启、t0351 素材隔离、28 动作轨迹），但 28 引入了本轮 f0001 的新证据不一致；`review_test.md` 仍绑定旧指纹 `312d105087e57766`，需按当前内容重审。
- 本轮新发现：3 条（1 important + 2 minor）。
- 未进表的提示：
    - 文件过大/圈复杂度：本 task 触及文件均未达阈值；`scripts/desktop_app.py`、`src/desktop/shell/main.swift`、`tests/unit/test_t0349_desktop_*.py` 未出现超阈值本 task 净增。
    - `26-gui-page-click.png` 是 404 错误页（URL 已变为 `/clicked`），能证明点击触发导航，但测试站点未提供 `/clicked` 响应；属测试素材改进。
    - 测试策略要求「固定验收脚本」，交付只有 27/28 文本与截图，没有可重跑的脚本入口；下一轮仍需人工复述。
    - 应用窗口标题/菜单已显示 `CBrowser`，但登录页与侧栏仍显示 `cbrowser`（24/25），属命名变更后的 UI 品牌不一致。
    - `Info.plist` 的 `CFBundleDisplayName` / `CFBundleName` 尚无断言固定（t0349 构建测试只查版本、构建号与 bundle id），由 test review 覆盖。
- 总体判断：f0001 使 AC-0001 的「仅通过桌面 GUI」证据不可信，APP 其余链路与 t0349 单测正常；存在未解决 important，FAIL。
- 系统性 follow-up：建议 `desktop_app_bundle_naming`（非阻断，归 t0349 后续或 spec/decision）；无既有等价 tid。

### AC 复验方式

- AC-0001：TICK-VOID，trust_prior。18/27 已展示当前构建的空名校验与生命周期截图，但 28 的动作坐标、pid 与截图矛盾，无法独立证明「仅通过桌面 GUI」及动作轨迹真实。
- AC-0002：TICK-VALID，re_verified。13–16 截图展示迁移环境 Running、Bitwarden 扩展、语言设置与回环测试站点；独立复核 Docker `cbrowser-core` 56661 health 200，迁移报告 10 个 profile。
- AC-0003：TICK-VALID，trust_prior。07 已改为有序替换/卸载/purge/重装/Docker 重启记录，t0349 安装/卸载单测 20 passed；32331 文件与 checkpoint 哈希等运行态数据依赖 07 记录，未独立重跑破坏性步骤。

coverage = 1/3

建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 2 (2026-12-09T13:53:35+08:00)

reviewed_scope: 9cda5ecf99a33072

### Findings

#### t0359_code_f0004 - 包名迁移说明在默认大小写不敏感 APFS 上不成立

- 严重度：minor
- 锚点：文档与规格一致性（非范围命名变更的迁移说明）
- 位置：`docs/specs/standalone_desktop_app.md:68`、`docs/blueprint/decisions/20261209_desktop_bundle_naming.md:20`（同文件 `:15` 已限定「大小写敏感卷上」）
- 问题：spec 与 ADR 影响段都写「旧 `cbrowser.app` 链接不会被默认 `status`/`uninstall` 命中」。该结论只在大小写敏感卷成立；macOS 默认 APFS 大小写不敏感，`desktop_app.py` 默认构造的 `/Applications/CBrowser.app` 与旧 `cbrowser.app` 是同一目录项，`status`/`uninstall` 会命中旧链接。ADR 决策第 4 条已正确限定，但影响段与 spec 新章节没有同步，读者会按错误前提规划迁移。
- 建议：把 spec `:68` 与 ADR `:20` 改为「在大小写敏感卷上……」，并补一句默认 APFS 下按同一路径处理；迁移步骤保持 `status` 核对后 `--replace`/`--force`。

### 结论

- 前轮 finding 复核：
    - `t0359_code_f0001`：**已消除**。`evidence/28-gui-driver-actions.txt` 已删除，新的 `evidence/28-gui-interaction-notes.txt:1` 明确声明「summary, not a verbatim driver transcript」，不再声明精确坐标/pid；`27-gui-e2e-step-log.txt:23` 改指新文件。原先坐标与截图矛盾、pid 10487 复用同一进程的证据缺陷不再存在；GUI-only 仍只能 trust_prior（无 verbatim transcript，属 test review f0005 的 minor 范畴）。
    - `t0359_code_f0002`：**主体已消除**。`docs/blueprint/decisions/20261209_desktop_bundle_naming.md` 记录了包名决策，`docs/specs/standalone_desktop_app.md:65-68` 补了迁移说明，`tests/unit/test_t0349_desktop_build.py` 新增 `CFBundleDisplayName`/`CFBundleName` 断言，`test_t0349_desktop_install.py` 固定默认安装链接名；t0349 两组单测 20 passed。残余的 case-sensitive 措辞另记 f0004。
    - `t0359_code_f0003`：**修不彻底，仍存在（minor）**。`progress.md:64/69` 已改，但 `:74` 仍写「AC-0001/AC-0002 因系统锁屏挂起」，`:41` 仍指向已删除的 `28-gui-driver-actions.txt`（现为 `28-gui-interaction-notes.txt`，`git status` 显示旧文件 `D`、新文件 `??`）。收尾记录仍与 `task.md` 全 `[x]` 及 `:66`「结果：全部满足」矛盾。
- 本轮新发现：1 条（`f0004`，minor）。
- 未进表的提示：
    - `docs/blueprint/decisions/20261209_desktop_bundle_naming.md` 与 `evidence/28-gui-interaction-notes.txt` 当前为未跟踪文件（`??`），未执行 `git add -N` 时不会出现在 `git diff 5f682b2f...`；`reviewed_scope` 已按 worktree 计入，本轮已直接读取，提交前须纳入版本库，否则 target diff 不完整。
    - 文件过大/圈复杂度：本 task 触及文件仍未达阈值；`scripts/desktop_app.py`、`src/desktop/shell/main.swift`、`tests/unit/test_t0349_desktop_*.py` 无本 task 超阈值净增。
    - `26-gui-page-click.png` 仍是 404 错误页（URL 已变为 `/clicked`）；可证明点击触发导航，但测试站点未提供 `/clicked` 响应。
    - 测试策略要求「固定验收脚本」，交付仍只有 27/28 文本与截图，没有可重跑的脚本入口；GUI-only 依赖 trust_prior。
    - 应用窗口标题/菜单为 `CBrowser`，登录页与侧栏仍显示 `cbrowser`（24/25），命名变更后的 UI 品牌仍不一致。
- 总体判断：`f0001`/`f0002` 的实现层 blocker 已消除，`f0003` 为 residual minor，`f0004` 为新增 minor，无未解决 critical/important；按当前代码/交付内容 PASS。
- 系统性 follow-up：无（包名决策已由 ADR 承接，无需另立 tid）。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。当前 18/19/21/22/24/27 截图覆盖空名校验、创建/编辑、预览、停止重启与登录；28 交互说明已撤回虚构坐标，GUI-only 无 verbatim driver transcript，无法独立重跑，依赖截图与步骤日志。
- AC-0002：TICK-VALID，re_verified。13–16 截图展示迁移环境 Running、Bitwarden 扩展、语言设置与回环测试站点；独立复核 Docker `cbrowser-core` 56661 health 200，迁移报告 10 个 profile。
- AC-0003：TICK-VALID，trust_prior。07 为有序替换/卸载/purge/重装/Docker 重启记录，t0349 安装/卸载单测 20 passed；32331 文件与 checkpoint 哈希等运行态数据依赖 07 记录，未独立重跑破坏性步骤。

coverage = 1/3

建议合并前人工抽查 trust_prior 项。

verdict: PASS

## Round 3 (2026-12-09T14:00:03+08:00)

reviewed_scope: 13b528baadb48d3d

### 结论

- 前轮 finding 复核：
    - `t0359_code_f0003`：**已消除**。`progress.md:41` 已改指 `28-gui-interaction-notes.txt`；`:74` 的「AC-0001/AC-0002 因系统锁屏挂起」已删除，`:74`/`:81` 改为完整验收；`:76` 记录 Round 2 双 PASS。当前收尾记录与 `task.md` 三条 `[x]` 一致。
    - `t0359_code_f0004`：**已消除**。`docs/specs/standalone_desktop_app.md:68` 已限定「在大小写敏感卷上」，并补充默认大小写不敏感 APFS 下同一路径处理；`docs/blueprint/decisions/20261209_desktop_bundle_naming.md:20` 同步；ADR 决策 `:15` 与影响段一致。
    - 前轮 `t0359_code_f0001`/`f0002` 维持 Round 2 结论：f0001 的虚假坐标/pid 轨迹已撤回并改为 summary 说明；f0002 的包名决策由 ADR、spec 和 t0349 测试断言承接。无回退。
- 本轮新发现：0 条。
- 未进表的提示：
    - `review_status` 的 code/test verdict 均为 PASS、`ac_review=ok`、`review_scope=ok`、`overall=PASS`；`review_test.md` Round 3 亦已绑定 `13b528baadb48d3d`。
    - `ADR` 与 `28-gui-interaction-notes.txt` 已从 `??` 转为 `A`，`git diff` 可见；`review_code.md`/`review_test.md` 是流程文件，排除在指纹外。
    - `26-gui-page-click.png` 是 `/clicked` 的 404 页；能证明点击触发导航，但测试站点未提供该路径响应，属可选素材改进。
    - 测试策略要求的「固定验收脚本」仍未交付；GUI-only 依赖 27/28 文本、截图与 cua-driver 自述，属 test review 的 trust_prior 范畴。
    - 窗口标题/菜单为 `CBrowser`，登录页与侧栏仍显示 `cbrowser`（24/25），属既有命名外观差异，不影响 AC。
    - 文件大小与圈复杂度：本 task 触及文件未达阈值，无新增超阈值文件；`scripts/desktop_app.py`、`src/desktop/shell/main.swift`、`tests/unit/test_t0349_desktop_*.py` 均在门限内。
- 总体判断：前两轮 blocker/minor 均已消除，本轮无新发现；当前代码与交付内容无未解决 critical/important，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。18/19/21/22/24/27 截图覆盖空名校验、创建/编辑、预览、停止重启与登录；28 交互说明已撤回虚构坐标，GUI-only 无 verbatim driver transcript，无法独立重跑，依赖截图与步骤日志。
- AC-0002：TICK-VALID，re_verified。13–16 截图展示迁移环境 Running、Bitwarden 扩展、语言设置与回环测试站点；独立复核 Docker `cbrowser-core` 56661 health 200，迁移报告 10 个 profile。
- AC-0003：TICK-VALID，trust_prior。07 为有序替换/卸载/purge/重装/Docker 重启记录，t0349 安装/卸载单测 20 passed；32331 文件与 checkpoint 哈希等运行态数据依赖 07 记录，未独立重跑破坏性步骤。

coverage = 1/3

建议合并前人工抽查 trust_prior 项。

verdict: PASS
